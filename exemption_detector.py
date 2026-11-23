"""Startup / MSE exemption detection for turnover and years-of-experience criteria.

A pure library: it reads nothing from disk and writes nothing. The only optional
heavy dependency is an already loaded sentence-transformers model, passed in by
the caller (``model=``). Without a model every decision falls back to rules.

Startup and MSE are detected and stored separately. Evidence for one beneficiary
is never copied to the other.

Public API
    detect_company_status(profile)
    detect_exemptions(bid_parameters, texts, model=None, threshold=0.55)
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

try:  # parsing helpers only; the detector still works without them
    import gem_bid_parser as _gp
except Exception:  # pragma: no cover
    _gp = None

BENEFICIARIES = ("startup", "mse")
SCOPES = ("turnover", "experience")

# --------------------------------------------------------------------------
# company status
# --------------------------------------------------------------------------
PROFILE_FIELDS = ("licenses_approvals", "certifications", "tax_registrations", "custom_fields_text",
                  "custom_fields", "description", "legal_entity_type")

_STARTUP_CO = re.compile(r"start[\s-]?ups?\b|\bDPIIT\b", re.I)
_MSE_CO = re.compile(r"\bMSMEs?\b|\bMSEs?\b|\bUdyam\b|\bNSIC\b|micro\s+enterprises?|small\s+enterprises?", re.I)
_MSE_GENERIC = re.compile(r"\bMSMEs?\b|\bMSEs?\b|\bUdyam\b|\bNSIC\b", re.I)
_CO_NEG_BEFORE = re.compile(r"(?:\bnot\b|\bno\b|\bnon\b|\bnever\b|\bwithout\b|n't)[\w\s,/&-]{0,25}$", re.I)
_CO_NEG_AFTER = re.compile(r"^[\s:=\-–(]{0,4}(?:not\s+(?:applicable|registered|available|a\b)|n/?a\b|nil\b|none\b|no\b)", re.I)
_CO_CONTEXT = re.compile(
    r"\b(?:for|to|serv\w*|help\w*|support\w*|clients?|customers?|mentor\w*|incubat\w*|fund\w*|like|such\s+as)\s+(?:\w+\s+){0,1}$", re.I)


def _flatten(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        out: List[str] = []
        for k, v in value.items():
            out.extend(_flatten(v) or [])
            if isinstance(v, (bool, int, float)):
                out.append(str(k))
        return out
    if isinstance(value, (list, tuple, set)):
        out = []
        for v in value:
            out.extend(_flatten(v))
        return out
    return [str(value)]


def _explicit_flag(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "yes", "y", "1"):
            return True
        if low in ("false", "no", "n", "0"):
            return False
    return None


def detect_company_status(profile: Dict[str, Any]) -> Dict[str, Any]:
    profile = profile or {}
    result = {"startup": {"is": False, "evidence": []}, "mse": {"is": False, "evidence": [], "notes": []}}
    for field in PROFILE_FIELDS:
        for chunk in _flatten(profile.get(field)):
            text = re.sub(r"\s+", " ", chunk).strip()
            if not text:
                continue
            medium_only = bool(re.search(r"\bmedium\b", text, re.I)) and not re.search(r"\b(?:micro|small)\b", text, re.I)
            for flag, rx in (("startup", _STARTUP_CO), ("mse", _MSE_CO)):
                for m in rx.finditer(text):
                    before, after = text[max(0, m.start() - 40):m.start()], text[m.end():m.end() + 30]
                    if _CO_NEG_BEFORE.search(before) or _CO_NEG_AFTER.search(after) or _CO_CONTEXT.search(before):
                        continue
                    if flag == "mse" and medium_only and _MSE_GENERIC.fullmatch(m.group(0)):
                        note = "'%s' appears with 'Medium' only (%s: %s); Medium enterprises do not get MSE benefits." % (m.group(0), field, text[:60])
                        if note not in result["mse"]["notes"]:
                            result["mse"]["notes"].append(note)
                        continue
                    evidence = "%s: %s" % (field, text[:80])
                    result[flag]["is"] = True
                    if evidence not in result[flag]["evidence"]:
                        result[flag]["evidence"].append(evidence)
                    break
            if re.search(r"medium\s+enterprise", text, re.I) and not re.search(r"\b(?:micro|small)\b", text, re.I):
                note = "Medium enterprise recorded (%s); it does not count as MSE." % field
                if note not in result["mse"]["notes"]:
                    result["mse"]["notes"].append(note)
    for flag, key in (("startup", "is_startup"), ("mse", "is_mse")):  # explicit keys, if the profile has them
        explicit = _explicit_flag(profile.get(key))
        if explicit is not None:
            result[flag]["is"] = explicit
            result[flag]["evidence"] = ["%s = %s (explicit profile key)" % (key, explicit)]
    if result["mse"]["is"] is False and not result["mse"]["notes"] and re.search(r"medium\s+enterprise", " ".join(_flatten(profile.get("legal_entity_type"))), re.I):
        result["mse"]["notes"].append("Medium enterprise recorded; it does not count as MSE.")
    return result


# --------------------------------------------------------------------------
# sentence handling and rules
# --------------------------------------------------------------------------
_PAGE_NOISE = re.compile(r"-{2,}\s*PAGE\s*\d+\s*-{2,}|\bPage\s*-?\s*\d+\s*-?\s*(?:of|/)\s*\d+|-{5,}|\|\s*P\s*a\s*g\s*e\s*\d+", re.I)
_SPLIT = re.compile(r"(?<=[.;?!])(?<!\bNo\.)(?<!\bNos\.)\s+(?=[A-Z(\[\d•])")
_CLAUSE = re.compile(r"\s+and\s+hence\s+|,\s*however,?\s+|;\s+|\s+whereas\s+|\s+but\s+|\s+except\s+", re.I)
_WHETHER = re.compile(r"[\[(]?\s*whether\s+micro\s*(?:and|&)\s*small\s+enterprises?\s*(?:\(\s*MSEs?\s*\))?\s*or\s+otherwise\s*[\])]?", re.I)
_STARTUP_W = re.compile(r"start[\s-]?ups?\b|\bDPIIT\b", re.I)
_MSE_W = re.compile(r"\bMSEs?\b|\bMSMEs?\b|micro\s*(?:and|&)\s*small|\bUdyam\b|\bNSIC\b", re.I)
_BEN_RX = {"startup": _STARTUP_W, "mse": _MSE_W}

_SC_T = re.compile(r"turn\s?over|financial\s+criteria", re.I)
_SC_E = re.compile(r"experience|similar\s+(?:work|job|service|nature)", re.I)
_SC_G = re.compile(r"eligibility\s+criteria|qualifying\s+criteria|\bPQC\b|\bBEC\b|pre-?qualification|evaluation\s+criteria", re.I)
_NONCRIT = re.compile(r"\bEMD\b|earnest|bid\s+security|tender\s+fee|document\s+fee|purchase\s+preference|\bPPP\b|free\s+of\s+cost|performance\s+security|\bMII\b", re.I)
_EXEMPT_W = re.compile(r"relax|exempt|waive|waiver|applicable|allowed|concession|\bprior\b", re.I)

_DENY = re.compile(
    r"not\s+applicable|non[\s-]?applicable"
    r"|\bno\s+(?:further\s+)?(?:relaxation|exemption|waiver|concession)"
    r"|without\s+any\s+(?:relaxation|exemption)"
    r"|\bnot\s+(?:be\s+)?(?:exempt|relax|waiv|allow|given|granted|provided|available|entitled|eligible|considered)\w*"
    r"|\b(?:withdrawn|deleted|omitted|cancelled|stands?\s+deleted)\b"
    r"|\b(?:shall|will)\s+not\b(?!\s+be\s+required)|\bis\s+not\b|\bare\s+not\b", re.I)
_GRANT = re.compile(
    r"relaxed\s+(?:from|to)|exempt(?:ed)?\s+from|exemption\s+from|relaxation\s+in\b|\bwaived\b|shall\s+be\s+relaxed"
    r"|\b(?:are|is|be|shall\s+be)\s+exempt(?:ed)?\b|(?:shall|will|need)\s+not\s+be\s+required|not\s+required\s+(?:to|for)\b"
    r"|\bis\s+applicable\b|\bare\s+applicable\b|applicable\s+(?:to|in|for)\s+(?:this|the\s+instant)"
    r"|\b(?:is|are|will|shall)\s+(?:to\s+be\s+)?(?:given|allowed|granted)\b|^\W*(?:yes|applicable)\b", re.I)
_HEADING_VALUE = re.compile(r"^\W*(not\s+applicable|not\s+allowed|nil\b|no\b|applicable|allowed|yes\b)", re.I)
_PARTIAL = re.compile(r"\bpartial\w*|relaxed\s+to|reduced\s+to|\d+(?:\.\d+)?\s*%\s*of", re.I)
_COND = re.compile(
    r"specific\s+(?:goods|job|domain)|domain\s+specified|following\s+industr|operating\s+in\s+the\s+domain"
    r"|registered\s+(?:under|for|in)\s+(?:the\s+)?(?:following|specific)|industry\s+(?:and|&)\s+sectors?", re.I)
_FIELD = {
    "startup": re.compile(r"Start[\s-]?up\s+Relaxation\s+for\s+(Years\s+of\s+Experience\s+and\s+Turnover|Years\s+of\s+Experience|Turnover)\W{0,12}(Yes|No)\b(.{0,160})", re.I | re.S),
    "mse": re.compile(r"MSE\s+Relaxation\s+for\s+(Years\s+of\s+Experience\s+and\s+Turnover|Years\s+of\s+Experience|Turnover)\W{0,12}(Yes|No)\b(.{0,160})", re.I | re.S),
}
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def split_sentences(text: str) -> List[str]:
    text = _PAGE_NOISE.sub(" ", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return [p.strip() for p in _SPLIT.split(text) if p.strip()]


def _scopes_in(sentence: str) -> List[str]:
    t, e = bool(_SC_T.search(sentence)), bool(_SC_E.search(sentence))
    if t or e:
        return [s for s, on in (("turnover", t), ("experience", e)) if on]
    if _SC_G.search(sentence) and not _NONCRIT.search(sentence):
        return ["turnover", "experience"]
    return []


def _rule_polarity(sentence: str) -> Optional[str]:
    if _DENY.search(sentence):
        return "deny"
    if _GRANT.search(sentence):
        return "grant"
    return None


def _values(sentence: str, scopes: List[str]) -> Tuple[Any, Any]:
    years = amount = None
    if _gp is None:
        return years, amount
    if "experience" in scopes:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\b", sentence, re.I)
        if m:
            years = _gp._int_or_float(float(m.group(1)))
    if "turnover" in scopes:
        m = re.search(r"((?:rs\.?|inr|₹)?\s*[\d,]+(?:\.\d+)?\s*(?:lakhs?|lacs?|crores?|cr)\b)", sentence, re.I)
        if m:
            amount = _gp.parse_inr(m.group(1))
    return years, amount


# --------------------------------------------------------------------------
# semantic templates (extend with real sentences found in GeM / GAIL documents)
# --------------------------------------------------------------------------
POSITIVE_TEMPLATES = {
    "startup": [
        "Startups are exempted from the prior experience and turnover criteria",
        "If the bidder is a DPIIT registered Startup, the bidder shall be relaxed from the eligibility criteria of Experience Criteria",
        "Startups shall be relaxed to 50% of the turnover requirement",
        "Relaxation of prior experience and turnover for start-ups is applicable to this tender",
        "Startup firms shall be exempted from experience criteria mentioned in clause of BEC",
        "Prior turnover and prior experience shall not be required for all Start-ups",
    ],
    "mse": [
        "MSEs are exempted from the requirement of prior turnover and experience",
        "If the bidder is a Micro or Small Enterprise, the bidder shall be relaxed from the eligibility criteria of Bidder Turnover",
        "If the bidder itself is MSE OEM of the offered products, it would be relaxed from the OEM Average Turnover criteria",
    ],
}
NEGATIVE_TEMPLATES = {
    "startup": [
        "Startup Relaxation for Years of Experience and Turnover: No",
        "The exemption to Startups is not applicable for this tender",
        "Relaxation of prior experience and turnover for start-ups is not applicable to this tender",
        "No relaxation of prior turnover and prior experience for startups is allowed",
    ],
    "mse": [
        "MSE Relaxation for Years of Experience and Turnover: No",
        "No relaxation in turnover and experience criteria shall be given to MSEs",
    ],
    "both": [
        "No relaxation in turnover and experience criteria shall be given to MSEs or Startups",
        "MSEs are exempted from payment of EMD only",
        "Exemption from submission of bid security is available to MSEs",
        "BEC relaxation to MSEs and Startup enterprises is not applicable",
    ],
}
_TEMPLATE_CACHE: Dict[int, Any] = {}


def _template_vectors(model: Any):
    key = id(model)
    if key not in _TEMPLATE_CACHE:
        names, texts = [], []
        for ben in BENEFICIARIES:
            for t in POSITIVE_TEMPLATES[ben]:
                names.append(("pos", ben)); texts.append(t)
            for t in NEGATIVE_TEMPLATES[ben] + NEGATIVE_TEMPLATES["both"]:
                names.append(("neg", ben)); texts.append(t)
        _TEMPLATE_CACHE[key] = (names, model.encode(texts, normalize_embeddings=True))
    return _TEMPLATE_CACHE[key]


def _semantic_scores(model: Any, sentence: str, ben: str) -> Optional[Tuple[float, float]]:
    try:
        import numpy as np
        names, vectors = _template_vectors(model)
        vec = model.encode([sentence[:400]], normalize_embeddings=True)[0]
        sims = np.dot(vectors, vec)
        pos = max(float(s) for (kind, b), s in zip(names, sims) if kind == "pos" and b == ben)
        neg = max(float(s) for (kind, b), s in zip(names, sims) if kind == "neg" and b == ben)
        return pos, neg
    except Exception:
        return None


# --------------------------------------------------------------------------
# candidate extraction
# --------------------------------------------------------------------------
def _clauses(sentence: str) -> List[str]:
    if len(sentence) > 450:  # long run-on chunk: keep the window around the first scope word
        m = _SC_T.search(sentence) or _SC_E.search(sentence) or _SC_G.search(sentence)
        if m:
            sentence = sentence[max(0, m.start() - 220):m.end() + 220]
    return [c.strip() for c in _CLAUSE.split(sentence) if c.strip()]


def _text_records(item: Dict[str, Any], model: Any, threshold: float, used: Dict[str, bool]) -> List[Dict[str, Any]]:
    text = item.get("text") or ""
    source = item.get("source") or "document"
    is_corr = bool(item.get("is_corrigendum"))
    date = item.get("date")
    level = 3 if is_corr else 1
    records: List[Dict[str, Any]] = []
    seen = set()

    def add(ben, scopes, polarity, rel_type, sentence, sim, years=None, amount=None, note=None, spec=0):
        for scope in scopes:
            key = (ben, scope, polarity, re.sub(r"\W+", "", sentence.lower())[:160], source)
            if key in seen:
                continue
            seen.add(key)
            records.append({"ben": ben, "scope": scope, "polarity": polarity, "type": rel_type, "sentence": sentence[:400],
                            "source": source, "similarity": sim, "level": level, "date": date, "spec": spec, "structured": False,
                            "relaxed_experience_years": years if scope == "experience" or len(scopes) == 2 else None,
                            "relaxed_turnover_inr": amount if scope == "turnover" or len(scopes) == 2 else None, "note": note})

    # "Startup Relaxation for ... Yes | Complete" label style (GeM sheets reproduced in other documents)
    blanked = text
    for ben, rx in _FIELD.items():
        for m in rx.finditer(text):
            label, yn, rest = m.group(1).lower(), m.group(2).lower(), _DEVANAGARI.split(re.split(r"Relaxation|Start[\s-]?up|\bMSE\b", m.group(3), 1, flags=re.I)[0])[0]
            scopes = list(SCOPES) if "and" in label else (["experience"] if "experience" in label else ["turnover"])
            sentence = re.sub(r"\s+", " ", m.group(0)[:m.start(3) - m.start(0)] + rest).strip()
            if yn == "no":
                add(ben, scopes, "deny", "none", sentence, None, spec=0 if len(scopes) == 2 else 1)
            else:
                parsed = _gp.parse_relaxation("Yes " + rest) if _gp else {"type": "complete"}
                add(ben, scopes, "grant", parsed.get("type", "complete"), sentence, None, parsed.get("relaxed_experience_years"),
                    parsed.get("relaxed_turnover_inr"), spec=0 if len(scopes) == 2 else 1)
        blanked = rx.sub(" ", blanked)

    chunks = split_sentences(blanked)
    for idx, chunk in enumerate(chunks):
        for clause in _clauses(chunk):
            stripped = _WHETHER.sub(" ", clause)
            bens = [b for b in BENEFICIARIES if _BEN_RX[b].search(stripped)]
            if not bens or not _EXEMPT_W.search(stripped):
                continue
            scopes = _scopes_in(stripped)
            if not scopes:
                continue
            polarity = _rule_polarity(clause)
            probe = clause
            if polarity is None and clause.rstrip().endswith(":") and idx + 1 < len(chunks):
                hv = _HEADING_VALUE.match(chunks[idx + 1][:80])
                if hv:
                    probe = clause + " " + chunks[idx + 1][:80]
                    polarity = "deny" if re.match(r"(?:not|nil|no\b)", hv.group(1), re.I) else "grant"
            for ben in bens:
                pol, sim = polarity, None
                if model is not None:
                    scores = _semantic_scores(model, probe, ben)
                    if scores is not None:
                        used["model"] = True
                        pos, neg = scores
                        if polarity == "deny":
                            sim = neg
                        elif polarity == "grant":
                            if pos >= threshold and pos > neg:
                                sim = pos
                            else:
                                pol = None  # rules say grant, the model does not agree: a mention only
                        # no rule match: the model alone never creates a denial (it can only confirm one)
                if pol is None:
                    continue
                rel_type, years, amount, note = "none", None, None, None
                if pol == "grant":
                    rel_type = "complete"
                    if _PARTIAL.search(probe):
                        rel_type = "partial"
                        years, amount = _values(probe, scopes)
                    if _COND.search(probe):
                        rel_type, note = "unknown", "relaxation depends on the bidder's registered domain/sector"
                add(ben, scopes, pol, rel_type, probe, sim, years, amount, note)
    return records


def _structured_records(params: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, bool]]:
    records: List[Dict[str, Any]] = []
    present = {b: False for b in BENEFICIARIES}
    for ben in BENEFICIARIES:
        for key, scopes in ((ben + "_relaxation", list(SCOPES)), (ben + "_relaxation_turnover", ["turnover"]), (ben + "_relaxation_experience", ["experience"])):
            item = (params or {}).get(key)
            value = item.get("value") if isinstance(item, dict) else None
            if not isinstance(value, dict):
                continue
            present[ben] = True
            source = str(item.get("source") or "bid document").replace("bid_document", "bid document")
            corr = source.lower().startswith("corrigendum")
            date = source[len("corrigendum"):].strip() or None if corr else None
            granted = bool(value.get("granted"))
            for scope in scopes:
                records.append({
                    "ben": ben, "scope": scope, "polarity": "grant" if granted else "deny",
                    "type": value.get("type", "complete") if granted else "none",
                    "sentence": "%s: %s" % (item.get("label") or key, item.get("raw") or ("Yes" if granted else "No")),
                    "source": source, "similarity": None, "level": 3 if corr else 2, "date": date,
                    "spec": 0 if len(scopes) == 2 else 1, "structured": True,
                    "relaxed_experience_years": value.get("relaxed_experience_years"), "relaxed_turnover_inr": value.get("relaxed_turnover_inr"), "note": None})
    return records, present


# --------------------------------------------------------------------------
# resolution
# --------------------------------------------------------------------------
def _clean_amount(value: Any) -> Any:
    """gem_bid_parser multiplies lakhs in floating point (35.52 lakh -> 3552000.0000000005); tidy that."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = round(float(value), 2)
        return int(value) if value.is_integer() else value
    return value


def _empty_scope() -> Dict[str, Any]:
    return {"type": "none", "relaxed_turnover_inr": None, "relaxed_experience_years": None, "evidence": [],
            "source": None, "confidence": 0.0, "denied": False}


def _evidence(rec: Dict[str, Any]) -> Dict[str, Any]:
    return {"sentence": rec["sentence"], "source": rec["source"], "similarity": None if rec["similarity"] is None else round(rec["similarity"], 3),
            "polarity": rec["polarity"], "level": {1: "document text", 2: "structured field", 3: "corrigendum"}[rec["level"]]}


def _resolve(recs: List[Dict[str, Any]], ben: str, scope: str, conflicts: List[Dict[str, Any]]) -> Dict[str, Any]:
    result = _empty_scope()
    if not recs:
        return result
    ranked = sorted(recs, key=lambda r: (r["level"], r["date"] or "", r["spec"]), reverse=True)
    top_key = (ranked[0]["level"], ranked[0]["date"] or "", ranked[0]["spec"])
    top = [r for r in ranked if (r["level"], r["date"] or "", r["spec"]) == top_key]
    result["evidence"] = [_evidence(r) for r in ranked[:6]]
    polarities = {r["polarity"] for r in top}
    if polarities == {"grant", "deny"}:
        result.update(type="unknown", denied=True, confidence=0.3, source=top[0]["source"])
        conflicts.append({"beneficiary": ben, "scope": scope, "detail": "Grant and denial found at the same level and cannot be ordered; treated as unclear.",
                          "sources": sorted({r["source"] for r in top})})
        return result
    if polarities == {"deny"}:
        result.update(type="none", denied=True, source=top[0]["source"], confidence=0.95 if top[0]["level"] == 2 else 0.8)
        return result
    grants = top
    types = {r["type"] for r in grants}
    pick = next((r for r in grants if r["type"] == "partial"), grants[0]) if "partial" in types else grants[0]
    rel_type = "unknown" if types == {"unknown"} else ("partial" if "partial" in types else "complete" if "complete" in types else "unknown")
    structured = bool(pick.get("structured"))
    result.update(type=rel_type, source=pick["source"], relaxed_turnover_inr=_clean_amount(pick["relaxed_turnover_inr"]) if scope == "turnover" or rel_type == "partial" else None,
                  relaxed_experience_years=pick["relaxed_experience_years"] if scope == "experience" or rel_type == "partial" else None)
    if scope == "turnover":
        result["relaxed_experience_years"] = None
    else:
        result["relaxed_turnover_inr"] = None
    result["confidence"] = 0.95 if structured else round(0.6 + 0.4 * min(1.0, max(0.0, pick["similarity"] or 0.0)), 2) if pick["similarity"] is not None else 0.6
    if rel_type == "unknown":
        result["confidence"] = min(result["confidence"], 0.5)
    if pick.get("note"):
        result["note"] = pick["note"]
    return result


# --------------------------------------------------------------------------
# criteria present
# --------------------------------------------------------------------------
_REQ_T = re.compile(r"(?:minimum|average|annual)\s+(?:average\s+)?(?:annual\s+)?turn\s?over|turn\s?over[^.]{0,80}?(?:not\s+less\s+than|at\s+least|minimum|of)\s*(?:rs\.?|inr|₹)?\s*[\d,.]+", re.I)
_REQ_E = re.compile(r"(?:\d+|one|two|three|four|five)\s*(?:\(\w+\))?\s*years?['’]?\s+(?:of\s+)?(?:relevant\s+|similar\s+|prior\s+)?experience"
                    r"|experience[^.]{0,60}?(?:\d+|one|two|three|five)\s*years?|prior\s+experience|past\s+experience|similar\s+(?:work|job|service)s?\s+(?:of|for|in|experience)", re.I)


def _criteria_present(params: Dict[str, Any], texts: List[Dict[str, Any]]) -> Dict[str, bool]:
    def val(key):
        item = (params or {}).get(key)
        return item.get("value") if isinstance(item, dict) else None
    turnover = bool(val("bidder_min_avg_turnover"))
    experience = bool(val("years_past_experience")) or str(val("past_experience_similar_required") or "").strip().lower() == "yes"
    if not (turnover and experience):
        for item in texts or []:
            for sentence in split_sentences(item.get("text") or ""):
                if _STARTUP_W.search(sentence) or _MSE_W.search(sentence) or re.search(r"relax|exempt|waive", sentence, re.I):
                    continue  # exemption sentences are not requirement sentences
                turnover = turnover or bool(_REQ_T.search(sentence))
                experience = experience or bool(_REQ_E.search(sentence))
                if turnover and experience:
                    break
    return {"turnover": turnover, "experience": experience}


# --------------------------------------------------------------------------
# public
# --------------------------------------------------------------------------
def detect_exemptions(bid_parameters: Optional[Dict[str, Any]], texts: Optional[List[Dict[str, Any]]], model: Any = None,
                      threshold: float = 0.55) -> Dict[str, Any]:
    params = bid_parameters or {}
    texts = [t for t in (texts or []) if isinstance(t, dict)]
    records, structured_for = _structured_records(params)
    used = {"model": False}
    for item in texts:
        for rec in _text_records(item, model, threshold, used):
            if rec["level"] == 1 and structured_for.get(rec["ben"]):
                continue  # structured GeM fields are authoritative over body text for this beneficiary
            records.append(rec)
    conflicts: List[Dict[str, Any]] = []
    out: Dict[str, Any] = {}
    for ben in BENEFICIARIES:
        out[ben] = {scope: _resolve([r for r in records if r["ben"] == ben and r["scope"] == scope], ben, scope, conflicts) for scope in SCOPES}
    out["criteria_present"] = _criteria_present(params, texts)
    out["conflicts"] = conflicts
    structured = any(structured_for.values())
    out["method"] = ("structured+semantic" if used["model"] else "structured+rules") if structured else ("semantic+rules" if used["model"] else "rules")
    return out
