"""Match GAIL tenders with TenderCrawl's existing matcher and company profile.

This is only an adapter: it maps GAIL crawler output (read-only, in the GAIL
folder) into the inputs of ``eligibility_matcher.score_tender`` and calls that
function. No scoring or checking logic lives here.

Run with TenderCrawl's Python, cwd = TenderCrawl:   python gail_matcher.py
Writes gail_eligibility_results.json (same format as eligibility_results.json).
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import eligibility_matcher as em
import gem_bid_parser as gp

ROOT = em.ROOT
CONFIG_FILE = ROOT / "gail_config.json"
OUTPUT_FILE = ROOT / "gail_eligibility_results.json"
GAIL_SITE = "https://gailtenders.in/"
# GAIL's detail page is a session-bound POST (tender_report_details.asp), so it has
# no stable link of its own; the tender list page is the page a user can open.
GAIL_LISTING_URL = GAIL_SITE + "tender_report.asp?val=4"
PAGE_MARKER = re.compile(r"^\s*--- PAGE \d+ ---\s*$", re.M)


def gail_root() -> Path | None:
    env = os.environ.get("TENDERCRAWL_GAIL_ROOT")
    if env:
        return Path(env)
    cfg = em.load_json(CONFIG_FILE, {})
    value = cfg.get("gail_root") if isinstance(cfg, dict) else None
    return Path(value) if value else None


def gail_date(value: Any) -> str | None:
    """'Monday, November 9, 2026 2:00:00 PM IST' -> '2026-11-09T14:00:00'."""
    text = re.sub(r"\s+IST\s*$", "", str(value or "").strip())
    for fmt in ("%A, %B %d, %Y %I:%M:%S %p", "%A, %B %d, %Y %I:%M %p", "%A, %B %d, %Y"):
        try:
            return datetime.strptime(text, fmt).isoformat()
        except ValueError:
            continue
    return None


def _read_texts(folder: Path) -> list[tuple[str, str]]:
    if not folder.is_dir():
        return []
    out = []
    for path in sorted(folder.glob("*.txt")):
        try:
            out.append((path.name, path.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return out


def _param(label: str, value: Any, raw: Any, source: str) -> dict[str, Any]:
    return {"label": label, "value": value, "raw": str(raw), "source": source}


def _is_gem_sheet(text: str) -> bool:
    return "Bid End Date/Time" in text or "/Bid Details" in text


class GailData:
    """Everything read from the GAIL output folder (never written)."""

    def __init__(self, root: Path):
        self.root = root
        out = root / "output"
        details = em.load_json(out / "gail_tender_details.json", {})
        self.tenders = [t for t in (details.get("tenders") or []) if isinstance(t, dict)] if isinstance(details, dict) else []
        report = em.load_json(out / "document_download_report.json", {})
        self.local_by_url: dict[tuple[str, str], str] = {}
        if isinstance(report, dict):
            for key in ("successful", "skipped"):
                for item in report.get(key) or []:
                    if isinstance(item, dict) and item.get("tender_id") and item.get("url") and item.get("file_path"):
                        self.local_by_url[(str(item["tender_id"]), str(item["url"]))] = str(item["file_path"])
        extraction = em.load_json(out / "pdf_extraction_report.json", {})
        self.pages_by_tender: dict[str, int] = {}
        if isinstance(extraction, dict):
            for rec in extraction.get("records") or []:
                if isinstance(rec, dict) and "/tender/" in str(rec.get("source_pdf", "")):
                    self.pages_by_tender[str(rec.get("tender_id"))] = self.pages_by_tender.get(str(rec.get("tender_id")), 0) + int(rec.get("total_pages") or 0)
        intel = em.load_json(out / "tender_intelligence_candidates.json", {})
        self.intel_by_tender: dict[str, list[dict[str, Any]]] = {}
        if isinstance(intel, dict):
            for doc in intel.get("documents") or []:
                if isinstance(doc, dict):
                    self.intel_by_tender.setdefault(str(doc.get("tender_id")), []).append(doc)


def _documents(data: GailData, tender_id: str, docs: list[dict[str, Any]], category: str) -> list[dict[str, Any]]:
    result = []
    for doc in docs or []:
        href = str(doc.get("href") or "")
        url = GAIL_SITE + href.lstrip("/")
        local = data.local_by_url.get((tender_id, url))
        available = bool(local and (data.root / local).is_file())
        result.append({"label": doc.get("label"), "category": category, "filename": Path(local).name if local else None, "available": available, "url": url})
    return result


def build_inputs(data: GailData, rec: dict[str, Any]) -> dict[str, Any]:
    """Map one GAIL record to the arguments of eligibility_matcher.score_tender."""
    tender_id = str(rec.get("tender_id"))
    details = rec.get("details") or {}
    listing = rec.get("listing") or {}
    reference = str(details.get("Tender Reference No") or "").strip()
    location = str(details.get("Tender Receiving Location") or "").strip()
    inviting = str(details.get("Inviting Officer") or "").strip()
    tender = {
        "bid_id": reference or "GAIL-" + tender_id,
        "item_description": details.get("Tender Subject") or listing.get("subject"),
        "department": "GAIL India Limited — " + (inviting if inviting and not location else location or inviting),
        "bid_url": GAIL_LISTING_URL,
        "quantity": None,
        "start_date": details.get("Tender Publication Date"),
        "end_date": details.get("Tender Closing Date"),
    }
    text_root = data.root / "output" / "extracted_text" / tender_id
    tender_files = _read_texts(text_root / "tender")
    corr_files = _read_texts(text_root / "corrigenda")
    pdf_text = "\n".join(text for _, text in tender_files).strip()
    corrigendum_text = "\n".join(text for _, text in corr_files).strip()

    def clean(text: str) -> str:  # page markers only matter to the bid-sheet parser
        return PAGE_MARKER.sub("", text)

    # --- bid parameters: GeM-format sheets via the existing parser
    base: dict[str, Any] = {}
    for _, text in tender_files:
        if _is_gem_sheet(text):
            for key, value in gp.parse_bid_text(clean(text)).items():
                base.setdefault(key, value)
    corrigenda_meta = [c for c in (rec.get("corrigenda") or []) if isinstance(c, dict)]
    entries = []
    for name, text in corr_files:
        match = re.match(r"corrigendum_(\d+)_", name)
        seq = int(match.group(1)) if match else None
        meta = next((c for c in corrigenda_meta if c.get("seq") == seq), {})
        # A corrigendum letter has no "/EMD Detail" section, so the parser would report
        # "EMD not required"; that is absence of data, not a change, so it must not override.
        corr_params = {
            key: value for key, value in gp.parse_bid_text(clean(text), source="corrigendum").items()
            if not (key == "emd_required" and value.get("raw") == "no EMD Detail section")
        }
        entries.append({
            "corrigendum_id": str(seq if seq is not None else name),
            "modified_on": gail_date(meta.get("date_raw")),
            "bid_extended_to": None, "bid_opening_date": None,
            "params": corr_params,
            "text": text, "saved_path": None, "status": "extracted_text",
        })
    params = gp.merge_parameters(base, entries)

    # --- GAIL detail-page fields: only fill gaps, except a later closing date wins
    opening = gail_date(details.get("Tender Opening Date"))
    closing = gail_date(details.get("Tender Closing Date"))
    pre_bid = gail_date(details.get("Pre-Bid Meeting Date / Pre-Tender Meeting Date"))
    for key, label, iso, raw in (
        ("bid_end_datetime", "Bid end date/time", closing, details.get("Tender Closing Date")),
        ("bid_opening_datetime", "Bid opening date/time", opening, details.get("Tender Opening Date")),
        ("pre_bid_datetime", "Pre-bid date/time", pre_bid, details.get("Pre-Bid Meeting Date / Pre-Tender Meeting Date")),
    ):
        if not iso:
            continue
        current = params.get(key)
        if not current:
            params[key] = _param(label, iso, raw, "gail_detail_page")
        elif key == "bid_end_datetime" and str(current.get("value")) < iso:
            item = _param(label, iso, raw, "gail_detail_page (latest)")
            item["original_value"] = current.get("original_value", current.get("value"))
            params[key] = item
    for key, label, field in (
        ("gail_tender_type", "GAIL tender type", "Tender Type"),
        ("gail_tender_category", "GAIL tender category", "Tender Category"),
        ("gail_form_contract", "GAIL form of contract", "Form Contract"),
        ("gail_product_category", "GAIL product category", "Product Category"),
        ("gail_receiving_location", "GAIL receiving location", "Tender Receiving Location"),
    ):
        if details.get(field):
            params[key] = _param(label, details[field], details[field], "gail_detail_page")

    documents = _documents(data, tender_id, rec.get("documents") or [], "tender")
    first_doc = next((d["filename"] for d in documents if d.get("filename")), None)
    pdf_status = {"status": "text_extracted_gail" if pdf_text else "no_saved_pdf_found", "filename": first_doc, "pages": data.pages_by_tender.get(tender_id) or None}
    return {
        "tender": tender, "pdf_text": pdf_text, "pdf_status": pdf_status,
        "corrigendum_text": corrigendum_text, "bid_parameters": params, "corrigendum_entries": entries,
        "tender_id": tender_id, "reference": reference, "documents": documents, "corrigenda_meta": corrigenda_meta,
    }


INTEL_CATEGORIES = ("eligibility", "turnover", "experience", "corrigendum_changes")


def gail_extra_texts(data: GailData, inputs: dict[str, Any]) -> list[dict[str, Any]]:
    """GAIL tender_intelligence_candidates.json evidence for one tender, as extra texts for the exemption checks."""
    dates = {}
    for meta in inputs.get("corrigenda_meta") or []:
        if meta.get("seq") is not None:
            dates[int(meta["seq"])] = gail_date(meta.get("date_raw"))
    texts = []
    for doc in data.intel_by_tender.get(inputs["tender_id"], []):
        is_corr = doc.get("document_category") == "corrigenda"
        match = re.match(r"corrigendum_(\d+)_", str(doc.get("document_name") or ""))
        date = dates.get(int(match.group(1))) if is_corr and match else None
        for category in INTEL_CATEGORIES:
            for item in (doc.get("extracted_information") or {}).get(category) or []:
                if isinstance(item, dict) and item.get("evidence"):
                    texts.append({"text": str(item["evidence"]), "source": "gail_intelligence " + category, "is_corrigendum": is_corr, "date": date})
    return texts


SCHEDULER_CONFIG = em.ROOT / "scheduler_config.json"
KEYWORD_ROW = "gail_keyword_match"
SEMANTIC_SKIP_FIELDS = ("Tender Type", "Tender Category")


def load_keywords(path: Path | None = None) -> list[str]:
    """The same keyword list GeM uses (scheduler_config.json -> keywords). Read only."""
    config = em.load_json(path or SCHEDULER_CONFIG, {})
    raw = config.get("keywords") if isinstance(config, dict) else None
    return [str(k).strip() for k in raw if str(k).strip()] if isinstance(raw, list) else []


def _norm(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def service_fields(data: GailData, rec: dict[str, Any], inputs: dict[str, Any]) -> list[tuple[str, str]]:
    """Named service/product-type texts of one GAIL tender."""
    details = rec.get("details") or {}
    listing = rec.get("listing") or {}
    fields = [("Tender Subject", details.get("Tender Subject") or listing.get("subject")), ("Tender Type", details.get("Tender Type")),
              ("Tender Category", details.get("Tender Category")), ("Product Category", details.get("Product Category"))]
    params = inputs.get("bid_parameters") or {}
    for key in ("item_category", "primary_product_category", "similar_category"):
        item = params.get(key)
        if isinstance(item, dict) and item.get("value"):
            fields.append((key, item["value"] if isinstance(item["value"], str) else ", ".join(map(str, item["value"])) if isinstance(item["value"], list) else str(item["value"])))
    scope = []
    for doc in data.intel_by_tender.get(inputs["tender_id"], []):
        for item in (doc.get("extracted_information") or {}).get("scope_of_work") or []:
            if isinstance(item, dict) and item.get("evidence"):
                scope.append(re.sub(r"\s+", " ", str(item["evidence"])).strip()[:300])
    fields.extend((f"scope_of_work[{i + 1}]", text) for i, text in enumerate(scope[:3]))
    return [(name, str(text).strip()) for name, text in fields if text and str(text).strip()]


def keyword_gate(keywords: list[str], fields: list[tuple[str, str]], threshold: float, model: Any = None) -> dict[str, Any]:
    """Match service-type fields to the keywords: exact phrase, then all tokens, then semantic. First hit wins."""
    result: dict[str, Any] = {"matched": False, "keyword": None, "method": None, "field": None, "text": None, "similarity": None,
                              "keywords_checked": list(keywords), "fields_checked": [name for name, _ in fields]}
    for kw in keywords:
        phrase = " " + _norm(kw) + " "
        for name, text in fields:
            if phrase.strip() and phrase in " " + _norm(text) + " ":
                result.update(matched=True, keyword=kw, method="exact phrase", field=name, text=text[:200])
                return result
    for kw in keywords:
        tokens = set(em.tokenize(kw))
        for name, text in fields:
            if tokens and tokens <= set(em.tokenize(text)):
                result.update(matched=True, keyword=kw, method="all tokens", field=name, text=text[:200])
                return result
    # Semantic matching skips the generic one-word fields ("Services", "Goods"): they sit close to any '... services' keyword.
    fields = [(name, text) for name, text in fields if name not in SEMANTIC_SKIP_FIELDS]
    if model is not None and keywords and fields:
        try:
            import numpy as np
            kv = model.encode(keywords, normalize_embeddings=True)
            fv = model.encode([text[:400] for _, text in fields], normalize_embeddings=True)
            sims = np.dot(kv, fv.T)
            i, j = np.unravel_index(int(np.argmax(sims)), sims.shape)
            best = float(sims[i, j])
            result["similarity"] = round(best, 3)
            if best >= threshold:
                result.update(matched=True, keyword=keywords[i], method="semantic", field=fields[j][0], text=fields[j][1][:200])
        except Exception:
            pass
    return result


def keyword_row(gate: dict[str, Any]) -> dict[str, Any]:
    kws = ", ".join(gate["keywords_checked"])
    if not gate["keywords_checked"]:
        return {"category": KEYWORD_ROW, "clause": "GAIL service type vs keywords", "status": "Needs verification", "reason": "no keywords configured; the keyword gate was skipped."}
    if gate["matched"]:
        extra = f" (similarity {gate['similarity']})" if gate["method"] == "semantic" else ""
        return {"category": KEYWORD_ROW, "clause": "GAIL service type vs keywords", "status": "Potentially meets",
                "reason": f"Service type matches keyword '{gate['keyword']}' via {gate['method']}{extra} in {gate['field']}: {gate['text']}"}
    return {"category": KEYWORD_ROW, "clause": "GAIL service type vs keywords", "status": "Potentially does not meet",
            "reason": f"Service type does not match any keyword ({kws}); checked {', '.join(gate['fields_checked']) or 'no service-type fields'}."}


def gail_extras(data: GailData, inputs: dict[str, Any], gem_ids: set[str]) -> dict[str, Any]:
    tender_id = inputs["tender_id"]
    corrigenda = []
    for meta in inputs["corrigenda_meta"]:
        corrigenda.append({
            "seq": meta.get("seq"), "date_raw": meta.get("date_raw"), "date_iso": gail_date(meta.get("date_raw")),
            "subject": meta.get("subject"), "documents": _documents(data, tender_id, meta.get("documents") or [], "corrigenda"),
        })
    all_docs = inputs["documents"] + [d for c in corrigenda for d in c["documents"]]
    evidence: dict[str, list[dict[str, Any]]] = {}
    for doc in data.intel_by_tender.get(tender_id, []):
        for category, items in (doc.get("extracted_information") or {}).items():
            for item in items or []:
                if len(evidence.setdefault(category, [])) < 5:
                    evidence[category].append({"document": doc.get("document_name"), "document_category": doc.get("document_category"), **item})
    evidence = {k: v for k, v in evidence.items() if v}
    return {
        "source": "gail", "gail_tender_id": tender_id, "gail_reference_no": inputs["reference"] or None,
        "gail_documents": all_docs, "gail_corrigenda": corrigenda, "gail_evidence": evidence,
        "also_on_gem": bool(inputs["reference"]) and inputs["reference"] in gem_ids,
    }


def main() -> None:
    profile = em.load_json(em.PROFILE_FILE, {})
    if not isinstance(profile, dict) or not profile.get("company_name"):
        raise SystemExit("Company profile missing. Save Company Profile in the dashboard first.")
    root = gail_root()
    if root is None or not (root / "output" / "gail_tender_details.json").exists():
        raise SystemExit("GAIL output not found. Check gail_config.json and run the GAIL crawler first.")
    terms = em.profile_terms(em.profile_corpus(profile))
    if not terms:
        raise SystemExit("Company profile has too little capability information to compare. Add description, sectors, and capabilities first.")
    data = GailData(root)
    if not data.tenders:
        raise SystemExit("No GAIL tender records found. Run the GAIL crawler first.")
    gem_ids = {str(t.get("bid_id") or "").strip() for t in em.tender_records(em.load_json(em.TENDERS_FILE, {}))}

    keywords = load_keywords()
    gate_threshold = float(em.load_matching_policy().get("gail_keyword_semantic_threshold", 0.50))
    gate_model = em._exemption_model() if keywords else None

    results = []
    for rec in data.tenders:
        inputs = build_inputs(data, rec)
        gate = keyword_gate(keywords, service_fields(data, rec, inputs), gate_threshold, gate_model)  # keyword gate runs before profile matching
        row = em.score_tender(
            inputs["tender"], inputs["pdf_text"], inputs["pdf_status"], profile, terms,
            corrigendum_text=inputs["corrigendum_text"], bid_parameters=inputs["bid_parameters"],
            corrigendum_entries=inputs["corrigendum_entries"], extra_texts=gail_extra_texts(data, inputs),
            pre_rows=[keyword_row(gate)],  # first row, and part of the prequalification (a failed gate skips Stage-2)
        )
        row.update(gail_extras(data, inputs, gem_ids))
        row["keyword_match"] = {k: gate[k] for k in ("matched", "keyword", "method", "field", "text", "similarity", "keywords_checked")}
        if not keywords:
            row["keyword_match"]["matched"] = None
        results.append(row)
    results.sort(key=lambda row: row["suitability_score"], reverse=True)

    report = {
        "company_name": profile.get("company_name"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "GAIL tenders screened with the same matcher as GeM: token overlap, sector heuristics, optional TF-IDF/cosine similarity, optional sentence embeddings, and rule-based requirement extraction. Human verification required; not a legal eligibility decision." + em.PREQUALIFICATION_METHOD,
        "profile_terms_compared": len(terms),
        "tenders_evaluated": len(results),
        "pdfs_with_extractable_text": sum(1 for row in results if row.get("pdf_text_status") == "text_extracted_gail"),
        "tenders_with_corrigendum": sum(bool(row["corrigendum"]["available"]) for row in results),
        "tenders_with_bid_parameters": sum(bool(row["bid_parameters"]) for row in results),
        "gail_keyword_matched": sum(1 for row in results if row["keyword_match"]["matched"] is True),
        "gail_keyword_not_matched": sum(1 for row in results if row["keyword_match"]["matched"] is False),
        **em.prequalification_summary(results),
        "source": "gail",
        "gail_root": str(root),
        "results": results,
    }
    temp = OUTPUT_FILE.with_suffix(OUTPUT_FILE.suffix + ".tmp")
    temp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(OUTPUT_FILE)
    print(f"Company: {report['company_name']}")
    print(f"GAIL tenders evaluated: {len(results)}")
    print(f"Tenders with extractable text: {report['pdfs_with_extractable_text']}")
    print(f"Tenders with corrigenda: {report['tenders_with_corrigendum']}")
    print(f"Keyword gate: {report['gail_keyword_matched']} matched, {report['gail_keyword_not_matched']} not matched ({', '.join(keywords) or 'no keywords'})")
    print(f"Report saved: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
