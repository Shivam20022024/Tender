"""Pure parser for GeM bid-document text and corrigendum pages.

No network, no file writes, no side effects on import. Nothing here raises on
unknown layouts: whatever is found is returned, the rest is simply absent.

Public API
----------
parse_bid_text(text, source="bid_document") -> dict
parse_corrigendum_page(html) -> list[entry]
merge_parameters(base, corrigenda) -> dict
"""
from __future__ import annotations

import copy
import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
PAGE_FOOTER = re.compile(r"^\s*\d+\s*/\s*\d+\s*$")
PAGE_MARKER = re.compile(r"^\s*--- PAGE \d+ ---\s*$")
STOP_PREFIXES =("/", "*In case", "1. ", "(a).", "Bid Number:", "Dated:")

LIGATURES = {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"}


# --------------------------------------------------------------------------
# value converters
# --------------------------------------------------------------------------
def _num(s: str) -> Optional[float]:
    m = re.search(r"-?\d[\d,]*\.?\d*", s or "")
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _int_or_float(x: Optional[float]) -> Any:
    if x is None:
        return None
    return int(x) if float(x).is_integer() else x


def parse_inr(s: str) -> Optional[float]:
    """'15 Lakh (s)' -> 1500000; '1.5 Crore (s)' -> 15000000; '58368' -> 58368."""
    n = _num(s)
    if n is None:
        return None
    low = (s or "").lower()
    if re.search(r"crore|\bcr\b", low):
        n *= 10_000_000
    elif re.search(r"lakh|lac", low):
        n *= 100_000
    return _int_or_float(n)


def parse_datetime(s: str) -> Optional[str]:
    """'DD-MM-YYYY HH:MM:SS' or 'YYYY-MM-DD HH:MM:SS' -> ISO 'YYYY-MM-DDTHH:MM:SS'."""
    s = (s or "").strip()
    for fmt in ("%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M", "%d-%m-%Y", "%Y-%m-%d"):
        m = re.match(r"\d{1,4}-\d{1,2}-\d{1,4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?", s)
        if not m:
            return None
        try:
            return datetime.strptime(m.group(0), fmt).isoformat()
        except ValueError:
            continue
    return None


def parse_yesno(s: str) -> Optional[str]:
    m = re.match(r"\s*(yes|no)\b", s or "", re.I)
    return m.group(1).capitalize() if m else None


def parse_relaxation(s: str) -> Dict[str, Any]:
    """Relaxation object: granted, type complete|partial|none, relaxed years / INR."""
    t = re.sub(r"\s+", " ", s or "").strip()
    out: Dict[str, Any] = {
        "granted": False, "type": "none",
        "relaxed_experience_years": None, "relaxed_turnover_inr": None,
    }
    if not re.match(r"yes", t, re.I):
        return out
    out["granted"] = True
    if re.search(r"\bpartial\b", t, re.I):
        out["type"] = "partial"
        m = re.search(r"Experience\s*-\s*([\d.]+)", t, re.I)
        if m:
            out["relaxed_experience_years"] = _int_or_float(float(m.group(1).rstrip(".")))
        m = re.search(r"Turn\s*over\s*value\s*-\s*([\d.,]+)\s*(?:\(\s*in\s+([a-z]+)\s*\))?", t, re.I)
        if m:
            val = float(m.group(1).replace(",", "").rstrip("."))
            unit = (m.group(2) or "").lower()
            if unit.startswith("crore"):
                val *= 10_000_000
            elif unit.startswith("lakh") or unit.startswith("lac"):
                val *= 100_000
            out["relaxed_turnover_inr"] = _int_or_float(val)
    else:
        out["type"] = "complete"
    return out


def split_outside_parens(s: str) -> List[str]:
    parts: List[str] = []
    depth, cur = 0, []
    for ch in s or "":
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return [re.sub(r"\s+", " ", p).strip() for p in parts if p.strip()]


def _c_text(raw: str) -> Optional[str]:
    return raw or None


def _c_number(raw: str) -> Any:
    return _int_or_float(_num(raw))


def _c_years(raw: str) -> Any:
    return _int_or_float(_num(raw))


def _c_list_comma(raw: str) -> Optional[List[str]]:
    items = split_outside_parens(raw)
    return items or None


def _c_geo_states(raw: str) -> Optional[List[str]]:
    if re.match(r"\s*not\s+applicable", raw or "", re.I):
        return []
    return split_outside_parens(raw) or None


# --------------------------------------------------------------------------
# label matching
# --------------------------------------------------------------------------
def _lab(label: str) -> str:
    """Build a regex from a plain label: words joined by \\s+, '/' tolerant of whitespace."""
    toks = label.split()
    pieces = []
    for t in toks:
        esc = re.escape(t).replace(r"\/", r"\s*/\s*")
        pieces.append(esc)
    return r"\s+".join(pieces)


def _clean_text(text: str) -> str:
    text = text or ""
    for k, v in LIGATURES.items():
        text = text.replace(k, v)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(ln for ln in text.split("\n") if not PAGE_FOOTER.match(ln))


def _gemarpts_block(text: str, heading: str) -> Optional[str]:
    """Lines under the English 'Strings used in GeMARPTS' / 'Result generated in GeMARPTS' heading, up to the next
    GeMARPTS heading, Hindi (garbled) heading or '/' label. The Hindi text of these headings is unusable, so only the English label is matched."""
    m = re.search(heading, text, re.I)
    if not m:
        return None
    nl = text.find("\n", m.end())
    lines: List[str] = []
    for ln in (text[nl + 1:].split("\n") if nl != -1 else []):
        if not ln.strip():
            continue
        if _is_stop(ln) or ln.strip().casefold() == "gemarpts" or len(lines) >= 6:
            break
        lines.append(ln.strip())
    return " ".join(lines) or None


def _is_stop(line: str) -> bool:
    if DEVANAGARI.search(line) or PAGE_FOOTER.match(line) or PAGE_MARKER.match(line):
        return True
    s = line.lstrip()
    return s.startswith(STOP_PREFIXES)


def _value_after(text: str, pos: int, max_lines: int) -> str:
    """Collect value lines that follow a label ending at ``pos``."""
    nl = text.find("\n", pos)
    rest = text[pos:nl] if nl != -1 else text[pos:]
    lines: List[str] = []
    first = rest.strip()
    if first:
        if _is_stop(rest):
            return ""
        lines.append(first)
    if nl != -1:
        for ln in text[nl + 1:].split("\n"):
            if len(lines) >= max_lines:
                break
            if not ln.strip():
                continue
            if _is_stop(ln):
                break
            lines.append(ln.strip())
    return " ".join(lines[:max_lines])


def _find_raw(text: str, label_re: str, max_lines: int = 1, anchor: bool = True) -> Optional[str]:
    """First match of the label whose value is non-empty."""
    pattern = (r"/\s*" if anchor else "") + label_re
    try:
        for m in re.finditer(pattern, text, re.I):
            raw = _value_after(text, m.end(), max_lines)
            if raw:
                return raw
    except re.error:
        return None
    return None


# --------------------------------------------------------------------------
# field table: key -> (display label, label regex, converter, max_lines, anchor)
# --------------------------------------------------------------------------
Spec = tuple


def _f(key: str, label: str, rx: str, conv: Callable[[str], Any], lines: int = 1, anchor: bool = True) -> Spec:
    return (key, label, rx, conv, lines, anchor)


_RELAX_E_T = r"{who}\s+Relaxation\s+for\s+Years\s+of\s+Experience\s+and\s+Turnover"
_RELAX_E = r"{who}\s+Relaxation\s+for\s+Years\s+of\s+Experience(?!\s+and\b)"
_RELAX_T = r"{who}\s+Relaxation\s+for\s+Turnover"

MAIN_FIELDS: List[Spec] = [
    _f("bid_end_datetime", "Bid end date/time", _lab("Bid End Date/Time"), parse_datetime),
    _f("bid_opening_datetime", "Bid opening date/time", _lab("Bid Opening Date/Time"), parse_datetime),
    _f("bid_offer_validity", "Bid offer validity", _lab("Bid Offer Validity (From End Date)"), _c_text),
    _f("ministry_state", "Ministry/State", _lab("Ministry/State Name"), _c_text),
    _f("department_name", "Department", _lab("Department Name"), _c_text),
    _f("organisation_name", "Organisation", _lab("Organisation Name"), _c_text),
    _f("office_name", "Office", _lab("Office Name"), _c_text),
    _f("total_quantity", "Total quantity", _lab("Total Quantity"), _c_number),
    _f("item_category", "Item category", _lab("Item Category"), _c_text, 8),
    _f("primary_product_category", "Primary product category", _lab("Primary product category"), _c_text, 3),
    _f("similar_category", "Similar category", _lab("Similar Category"), _c_text, 3),
    _f("contract_period", "Contract period", _lab("Contract Period"), _c_text),
    _f("bidder_min_avg_turnover", "Minimum average annual turnover (bidder)",
       r"Minimum\s+Average\s+Annual\s+Turnover\s+of\s+the\s+bidder\s*\([^)]*\)", parse_inr),
    _f("oem_avg_turnover", "OEM average turnover", r"OEM\s+Average\s+Turnover\s*\([^)]*\)", parse_inr),
    _f("years_past_experience", "Years of past experience required",
       _lab("Years of Past Experience Required for same/similar service"), _c_years),
    _f("past_experience_similar_required", "Past experience of similar services required",
       _lab("Past Experience of Similar Services required"), parse_yesno),
    _f("turnover_eligibility_criteria", "Turnover eligibility criteria", _lab("Turnover eligibility criteria"), _c_text, 3),
    _f("mse_relaxation", "MSE relaxation (experience & turnover)", _RELAX_E_T.format(who="MSE"), parse_relaxation, 3),
    _f("mse_relaxation_experience", "MSE relaxation (experience)", _RELAX_E.format(who="MSE"), parse_relaxation, 3),
    _f("mse_relaxation_turnover", "MSE relaxation (turnover)", _RELAX_T.format(who="MSE"), parse_relaxation, 3),
    _f("startup_relaxation", "Startup relaxation (experience & turnover)", _RELAX_E_T.format(who="Startup"), parse_relaxation, 3),
    _f("startup_relaxation_experience", "Startup relaxation (experience)", _RELAX_E.format(who="Startup"), parse_relaxation, 3),
    _f("startup_relaxation_turnover", "Startup relaxation (turnover)", _RELAX_T.format(who="Startup"), parse_relaxation, 3),
    _f("documents_required", "Documents required from seller", _lab("Document required from seller"), _c_list_comma, 12),
    _f("past_performance", "Past performance (%)", _lab("Past Performance"), _c_number),
    _f("bid_to_ra_enabled", "Bid to RA enabled", _lab("Bid to RA enabled"), parse_yesno),
    _f("ra_qualification_rule", "RA qualification rule", _lab("RA Qualification Rule"), _c_text, 2),
    _f("type_of_bid", "Type of bid", _lab("Type of Bid"), _c_text),
    _f("evaluation_method", "Evaluation method", _lab("Evaluation Method"), _c_text),
    _f("technical_clarification_time", "Technical clarification time",
       _lab("Time allowed for Technical Clarifications during technical evaluation"), _c_text),
    _f("inspection_required", "Inspection required",
       r"Inspection\s+Required\s*\([^)]*\)", parse_yesno),
    _f("estimated_bid_value", "Estimated bid value",
       r"Estimated\s+Bid\s+Value(?:\s+in\s+INR\s*\([^)]*\))?", parse_inr),
    _f("price_breakup_required", "Price breakup required",
       _lab("Financial Document Indicating Price Breakup Required"), parse_yesno),
    _f("arbitration_clause", "Arbitration clause", _lab("Arbitration Clause"), parse_yesno),
    _f("mediation_clause", "Mediation clause", _lab("Mediation Clause"), parse_yesno),
    _f("mii_compliance", "MII compliance", _lab("MII Compliance"), parse_yesno),
    _f("mii_purchase_preference", "MII purchase preference", _lab("MII Purchase Preference"), parse_yesno),
    _f("mse_purchase_preference", "MSE purchase preference", _lab("MSE Purchase Preference"), parse_yesno),
    _f("mse_preference_margin", "MSE preference margin (L1+X%)",
       _lab("Purchase Preference to MSE OEMs available upto price within L1+X%"), _c_number),
    _f("mse_preference_quantity_pct", "MSE preference: % of bid quantity",
       r"(?:Maximum\s+)?Percentage\s+of\s+Bid\s+quantity(?:\s*/\s*amount)?\s+for\s+MSE"
       r"(?:\s+OEMs\s*/\s*Service\s+Provider)?\s+Purchase\s+preference", _c_number),
    _f("mii_preference_quantity_pct", "MII preference: max % of bid quantity",
       _lab("Maximum Percentage of Bid quantity for MII purchase preference"), _c_number),
    _f("office_in_consignee_state_required", "Office in consignee state required",
       _lab("Geographical presence of the Service Provider's office required in the consignee's State"),
       parse_yesno, 1, False),
    _f("geographic_presence_states", "States/UT where presence is required",
       _lab("Name of states/ UT for geographical presence is required"), _c_geo_states, 3, False),
]

EMD_FIELDS: List[Spec] = [
    _f("emd_advisory_bank", "EMD advisory bank", _lab("Advisory Bank"), _c_text),
    _f("emd_amount", "EMD amount", r"EMD\s+Amount(?:\s*\(\s*In\s+INR\s*\))?", parse_inr),
]
EPBG_FIELDS: List[Spec] = [
    _f("epbg_advisory_bank", "ePBG advisory bank", _lab("Advisory Bank"), _c_text),
    _f("epbg_percentage", "ePBG percentage", r"ePBG\s+Percentage\s*\(\s*%\s*\)", lambda r: _float(r)),
    _f("epbg_duration_months", "ePBG duration (months)",
       r"Duration\s+of\s+ePBG\s+required\s*\(\s*Months\s*\)\.?", _c_number),
]


def _float(raw: str) -> Optional[float]:
    n = _num(raw)
    return float(n) if n is not None else None


def _param(label: str, value: Any, raw: str, source: str) -> Dict[str, Any]:
    return {"label": label, "value": value, "raw": raw, "source": source}


def _apply(out: Dict[str, Any], text: str, specs: List[Spec], source: str) -> None:
    for key, label, rx, conv, lines, anchor in specs:
        try:
            raw = _find_raw(text, rx, lines, anchor)
            if raw is None:
                continue
            value = conv(raw)
            if value is None:
                continue
            out[key] = _param(label, value, raw, source)
        except Exception:  # never raise on odd layouts
            continue


# --------------------------------------------------------------------------
# parse_bid_text
# --------------------------------------------------------------------------
def parse_bid_text(text: str, source: str = "bid_document") -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    try:
        text = _clean_text(text)
        if not text.strip():
            return out
        _apply(out, text, MAIN_FIELDS, source)

        # EMD / ePBG sections
        emd = re.search(r"/\s*EMD\s+Detail", text, re.I)
        if emd:
            epbg = re.search(r"/\s*ePBG\s+Detail", text[emd.end():], re.I)
            epbg_pos = emd.end() + epbg.start() if epbg else None
            emd_text = text[emd.start():epbg_pos] if epbg_pos else text[emd.start():emd.start() + 800]
            _apply(out, emd_text, EMD_FIELDS, source)
            amount = out.get("emd_amount", {}).get("value")
            req = parse_yesno(_find_raw(emd_text, r"Required\b", 1, True) or "")
            if amount is not None:
                out["emd_required"] = _param("EMD required", bool(amount > 0), str(amount), source)
            elif req is not None:
                # some bids print "आवश्यकता/Required  No" instead of an amount
                out["emd_required"] = _param("EMD required", req == "Yes", req, source)
            if epbg_pos is not None:
                _apply(out, text[epbg_pos:epbg_pos + 1200], EPBG_FIELDS, source)
        else:
            out["emd_required"] = _param("EMD required", False, "no EMD Detail section", source)

        m = re.search(r"EMD\s+EXEMPTION\s*:\s*(.*?Policy\.)", text, re.S | re.I)
        if m:
            clause = re.sub(r"\s+", " ", m.group(1)).strip()
            out["emd_exemption_clause"] = _param("EMD exemption clause", clause, clause, source)

        m = re.search(r"Bid\s+splitting\s+(?:not\s+)?applied\.?", text, re.I)
        if m:
            t = re.sub(r"\s+", " ", m.group(0)).strip()
            out["bid_splitting"] = _param("Bid splitting", t, t, source)

        # Pre-bid: datetime on the line after the label, venue after that
        pb = re.search(r"/\s*Pre-Bid\s+Venue", text, re.I)
        if pb:
            lines = [ln.strip() for ln in text[pb.end():].split("\n")[1:] if ln.strip()]
            if lines:
                iso = parse_datetime(lines[0])
                if iso:
                    out["pre_bid_datetime"] = _param("Pre-bid date/time", iso, lines[0], source)
                    venue: List[str] = []
                    for ln in lines[1:5]:
                        if _is_stop(ln):
                            break
                        venue.append(ln)
                    if venue:
                        v = " ".join(venue)
                        out["pre_bid_venue"] = _param("Pre-bid venue", v, v, source)

        # The portal's GeMARPTS category search: what was searched and the catalogue categories it returned.
        for key in ("item_category", "primary_product_category", "similar_category"):
            field = out.get(key)
            if isinstance(field, dict) and isinstance(field.get("value"), str):
                cleaned = re.sub(r"\s*GeMARPTS\s*$", "", field["value"]).strip()  # the next block's heading can stick to the value
                if cleaned and cleaned != field["value"]:
                    field["value"] = cleaned
        searched = _gemarpts_block(text, r"Strings\s+used\s+in\s+GeMARPTS")
        if searched:
            out["gemarpts_search_strings"] = _param("GeMARPTS searched strings", split_outside_parens(searched), searched, source)
        found = _gemarpts_block(text, r"Result\s+generated\s+in\s+GeMARPTS")
        if found:
            out["gemarpts_result_categories"] = _param("GeMARPTS result categories", split_outside_parens(found), found, source)

        m = re.search(r"Bid\s+Number\s*:\s*(GEM/\d{4}/B/\d+)", text, re.I)
        if m:
            out["bid_number"] = _param("Bid number", m.group(1), m.group(1), source)
        m = re.search(r"Dated\s*:\s*(\d{2}-\d{2}-\d{4})", text)
        if m:
            iso = parse_datetime(m.group(1))
            if iso:
                out["bid_document_date"] = _param("Bid document date", iso[:10], m.group(1), source)

        # Consignee locations (text after the asterisks)
        cons = re.search(r"Consignees\s*/\s*Reporting\s+Officer", text, re.I)
        if cons:
            seen: List[str] = []
            for ln in text[cons.start():].split("\n"):
                mm = re.match(r"^\s*\*{3,}\s*(\S.*?)\s*$", ln)
                if mm and mm.group(1) not in seen:
                    seen.append(mm.group(1))
            if seen:
                out["consignee_locations"] = _param("Consignee locations", seen, ", ".join(seen), source)
    except Exception:
        pass
    return out


# --------------------------------------------------------------------------
# corrigendum page
# --------------------------------------------------------------------------
def parse_corrigendum_page(html: str) -> List[Dict[str, Any]]:
    """Each ``span_<corrId>`` starts one entry that runs to the next one."""
    entries: List[Dict[str, Any]] = []
    try:
        html = html or ""
        marks = list(re.finditer(r"<span\s+id=[\"']?span_(\d+)[\"']?\s*>", html, re.I))
        for i, mk in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(html)
            chunk = html[mk.start():end]
            mod = re.search(r"Modified\s+On:.*?<span>\s*([^<]+?)\s*</span>", chunk, re.S | re.I)
            ext = re.search(r"Bid\s+extended\s+to\s*<strong>\s*([^<]+?)\s*</strong>", chunk, re.I)
            opn = re.search(r"Bid\s+Opening\s+Date\s*:\s*<strong>\s*([^<]+?)\s*</strong>", chunk, re.I)
            pdfs = re.findall(r"href=[\"']([^\"']*showcorrigendumpdf[^\"']*)[\"']", chunk, re.I)
            entries.append({
                "corrigendum_id": mk.group(1),
                "modified_on": parse_datetime(mod.group(1)) if mod else None,
                "bid_extended_to": parse_datetime(ext.group(1)) if ext else None,
                "bid_opening_date": parse_datetime(opn.group(1)) if opn else None,
                "pdf_paths": pdfs,
            })
    except Exception:
        pass
    return entries


# --------------------------------------------------------------------------
# merge
# --------------------------------------------------------------------------
def _override(merged: Dict[str, Any], key: str, new: Dict[str, Any], source: str) -> None:
    old = merged.get(key)
    item = dict(new)
    item["source"] = source
    if isinstance(old, dict) and "value" in old:
        item["original_value"] = old.get("original_value", old["value"])
    merged[key] = item


def merge_parameters(base: Dict[str, Any], corrigenda: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Apply corrigenda oldest first (by modified_on) so the latest wins."""
    try:
        merged = copy.deepcopy(base or {})
        ordered = sorted(corrigenda or [], key=lambda e: (e.get("modified_on") or "", str(e.get("corrigendum_id") or "")))
        for e in ordered:
            src = "corrigendum %s" % (e.get("modified_on") or e.get("corrigendum_id") or "")
            for key, p in (e.get("params") or {}).items():
                if isinstance(p, dict) and "value" in p:
                    _override(merged, key, p, src)
            if e.get("bid_extended_to"):
                v = e["bid_extended_to"]
                _override(merged, "bid_end_datetime",
                          _param("Bid end date/time", v, v, src), src)
            if e.get("bid_opening_date"):
                v = e["bid_opening_date"]
                _override(merged, "bid_opening_datetime",
                          _param("Bid opening date/time", v, v, src), src)
        return merged
    except Exception:
        return copy.deepcopy(base or {})
