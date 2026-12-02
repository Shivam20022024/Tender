"""OpenAI matching of one tender against the company profile (replaces the rule-based Stage-1 criteria and Stage-2 score).

``match_tender`` returns requirement rows in the shape the matcher and the UI already use
({category, clause, status, reason}, plus quote / page / source / criterion_tier as extra keys), a 0-100 fit score,
matched capabilities, evidence snippets and a summary. Nothing here decides the stage or the verdict: the caller passes
the rows to ``classify_prequalification`` as before.

How it works (map -> reduce):
  * the redacted company profile, the company status / policy flags, the Stage-0 exemption summary and the structured
    bid parameters are always sent;
  * when the document text is longer than one chunk, each chunk is first read by an extraction call (verbatim quotes of
    every eligibility / compliance / restriction / scope / policy condition); one final call compares the extracted
    conditions (or the whole text, when it fits in one chunk) with the profile and returns the rows;
  * every row is checked in code: the quote must occur in the source text (difflib ratio >= 0.90), enums are validated,
    and rejection guards apply (Startup / MSE policy, conditional wording).

The API key is read the way company_profile_extract.call_provider reads it (COMPANY_ENV_FILE or ./.env with
python-dotenv, then the OPENAI_API_KEY environment variable). It is never printed, logged, cached or written.
"""
from __future__ import annotations

import concurrent.futures
import difflib
import hashlib
import json
import os
import random
import re
import threading
import time
from pathlib import Path
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, Field

PROMPT_VERSION = "2026-11-25.1"
ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / ".cache" / "openai"
DEFAULT_MODEL = "gpt-4.1-mini-2025-04-14"
CHARS_PER_TOKEN = 4.0
API_TIMEOUT_SECONDS = 120
MAX_RETRIES = 3
QUOTE_RATIO = 0.90

CATEGORIES = (
    "minimum_turnover", "minimum_experience", "prior_similar_work", "earnest_money_deposit", "performance_security",
    "certification_or_registration", "technical_staff_or_equipment", "geographic_or_site_condition", "oem_authorization", "bec_bcc_requirement",
    "gem_past_performance", "gem_oem_turnover", "gem_documents_required", "gem_mii_local_content", "gem_mse_purchase_preference",
    "startup_relaxation", "mse_relaxation", "restricted_participation", "scope_match", "manufacturer_only", "experience_client_type",
    "policy_applicability", "mandatory_compliance", "other_condition",
)
STATUSES = ("Potentially meets", "Potentially does not meet", "Needs verification")
TIERS = ("early_rejection", "mandatory", "potential", "benefit")
SOURCES = ("bid_sheet", "bid_text", "corrigendum", "gail_document", "listing")
FAIL, PASS, VERIFY = STATUSES[1], STATUSES[0], STATUSES[2]

CategoryT = Literal[CATEGORIES]  # type: ignore[valid-type]
StatusT = Literal[STATUSES]  # type: ignore[valid-type]
TierT = Literal[TIERS]  # type: ignore[valid-type]
SourceT = Literal[SOURCES]  # type: ignore[valid-type]


class Row(BaseModel):
    category: CategoryT
    clause: str = Field(description="Short description of the tender condition.")
    quote: str = Field(default="", description="Verbatim text from the tender or corrigendum, at most 300 characters.")
    page: Optional[int] = Field(default=None, description="Page number of the quote, when known.")
    source: SourceT
    status: StatusT
    reason: str = Field(description="Names the profile field(s) used and why.")
    criterion_tier: TierT


class MatchOutput(BaseModel):
    rows: List[Row]
    fit_score: Optional[float] = Field(default=None, description="0-100: how well the tender scope fits the company's capabilities.")
    matched_capabilities: List[str] = Field(default_factory=list)
    summary: str = Field(default="", description="At most 400 characters.")


class Condition(BaseModel):
    topic: str = Field(description="eligibility | qualification | financial | compliance | restriction | scope | policy_applicability | other")
    text: str = Field(description="What the condition requires or states, in one sentence.")
    quote: str = Field(description="Verbatim text, at most 300 characters.")
    page: Optional[int] = None
    source: SourceT


class Extraction(BaseModel):
    conditions: List[Condition]


MATCH_PROMPT = """You compare ONE tender with ONE company profile for a bidder-screening tool. Output rows in the given schema.

STATUS RULES
1. "Potentially does not meet" ONLY when the tender condition is explicit and unconditional AND the profile clearly lacks what is required. Missing, unclear, conditional or conflicting information is "Needs verification". "Needs verification" never rejects.
1a. Missing profile data is "Needs verification", NOT a failure, except two values: a missing turnover and a missing number of years of experience count as 0. The profile then says so itself (annual_turnover_inr 0 with turnover_source "not provided — treated as 0"; years_experience 0 with years_experience_source "not provided — treated as 0"): compare that 0 with the requirement and say in the reason that it is treated as 0 because the profile has no value. Every other missing field (net worth, EMD limit, GST number, certificates, "history not established", "requires verification") is "Needs verification" and the reason names the missing profile field. "Potentially does not meet" otherwise needs a profile value that contradicts the requirement (for example 1 year of experience against 3 required) or an explicit statement that the company has none ("completed_projects: Not any").
1d. Profile facts to use: annual_turnover_inr is the average of the latest financial years named in turnover_financial_years; net_worth_inr; years_experience with its years_experience_source; max_emd_inr is the largest EMD the company accepts (0 = none): an EMD above it is "Potentially does not meet" (earnest_money_deposit), an EMD at or below it "Potentially meets"; this applies to Startups and MSEs too (a relaxation of turnover or experience never waives the EMD); company_status_detail gives the separate Startup and MSE status with its basis (document-verified, self-declared in profile, onboarding mode) and the onboarding mode; completed_projects (company_profile_v1.projects) list quantity, unit, completion date and scope: past-performance conditions are judged from them, and with no project quantities the row is "Needs verification".
1b. Rows that only describe applicability, benefits or obligations never reject: policy_applicability (EMD, MSE preference, Startup provisions, MII, integrity pact, tender fee: "not applicable to this company" is information, not a failure), mandatory_compliance (declarations, invoicing and payment rules, delivery duties), experience_client_type and bec_bcc_requirement. Use "Potentially meets" or "Needs verification" for them.
1c. A requirement that can be met by someone other than the bidder, or in several ways, is not unconditional: "the bidder or the OEM must have ISO 9001", "manufacturer / authorized dealer / trader", "or equivalent", "any one of". Use "Needs verification" unless every alternative is ruled out.
2. Startup / MSE relaxation (categories startup_relaxation and mse_relaxation).
   a. company_status says which status the company HOLDS (startup, mse). Emit relaxation rows ONLY for a status the company holds. Never emit one for a status it does not hold, and never describe a relaxation that does not concern this company.
   b. For each held status and each criterion the tender actually has (turnover, experience), emit exactly ONE row and name the criterion in the clause (for example "Startup relaxation of years of experience"). If the tender has no turnover (or no experience) criterion, emit no row for it. Relaxation of "OEM turnover" is a different criterion from the bidder's own turnover.
   c. COMPLETE relaxation for that status: "Potentially meets" (the criterion is waived). PARTIAL relaxation: compare the profile with the relaxed value (years or amount) and say which value you used. NO relaxation, or a "not applicable" line / ticked box in the applicability table or BDS: "Needs verification" (never "Potentially does not meet": without a relaxation the full criterion applies and is judged on its own minimum_turnover / minimum_experience row). Unclear, conditional or conflicting wording: "Needs verification".
   d. The quote of a relaxation row must be the tender's own wording about THAT status: Startup / DPIIT wording for startup_relaxation, MSE / Micro / Small enterprise wording for mse_relaxation. An MSE relaxation never satisfies the Startup rule and the reverse. When there is no relaxation text at all, quote the criterion it would relax.
   e. A criterion that a held status is completely relaxed from must not be "Potentially does not meet" (for example minimum_turnover or minimum_experience); use "Needs verification" or "Potentially meets" with the relaxation in the reason.
   f. Use stage0_exemption_detection as a strong hint, but the quoted tender text decides.
3. Applicability tables decide applicability. A "Not applicable" line or ticked box switches a generic clause off (for example a bidding data sheet ticking "Startup provisions: NOT APPLICABLE" overrides the generic startup clause). If a tick-box cannot be read from the text, use "Needs verification".
4. These are NOT bidder criteria: a bank's net worth (for guarantees); "turnover" inside GST/tax clauses; "start-up" meaning equipment commissioning; blank form templates; the standard MSE purchase-preference wording about OEMs and resellers.
5. Restrictions: the standard GeM / GAIL sentences that limit the MSE PURCHASE PREFERENCE or MSE benefits to manufacturers or service providers ("Traders are excluded from the purview of the Public Procurement Policy…", "if the bidder wants to avail the purchase preference, the bidder must be the manufacturer / OEM") restrict the preference, not participation: never manufacturer_only. Invitation-only or limited bidding where the profile shows no enlistment with the named organisation is "Potentially does not meet" (restricted_participation); an explicit, unconditional "only OEM / manufacturer" restriction where the profile shows no manufacturing is "Potentially does not meet" (manufacturer_only). A list of alternatives ("manufacturer / authorized dealer / trader") is not a restriction.
6. scope_match is "Potentially does not meet" only when the tender's goods or services are clearly outside the whole sector the profile works in; otherwise "Potentially meets" or "Needs verification". A company that works in a sector can supply, resell, install, license and support what belongs to that sector even when the profile does not name the exact product: for a company whose business_sectors or description cover IT services or software, every software product or licence (office, productivity, collaboration, security, engineering, data or cloud software), IT hardware and networking equipment, and IT or technical support services are in scope. Judge the same way for any other sector. Reject on scope only for goods or services from an unrelated sector (for example food-grain warehousing, mechanical spare parts or security guarding for an IT company).
7. Corrigenda override the original text; quote the corrigendum and use source "corrigendum".
8. Never invent amounts, dates, certificates or profile facts. Use only the profile given. The profile has been redacted: gstin_present says whether a GSTIN exists.

CATEGORIES: use the existing category names where they fit (minimum_turnover, minimum_experience, prior_similar_work, earnest_money_deposit, performance_security, certification_or_registration, technical_staff_or_equipment, geographic_or_site_condition, oem_authorization, bec_bcc_requirement, gem_past_performance, gem_oem_turnover, gem_documents_required, gem_mii_local_content, gem_mse_purchase_preference). New: startup_relaxation, mse_relaxation, restricted_participation, scope_match, manufacturer_only, experience_client_type (e.g. Govt/PSU clients only), policy_applicability (EMD / MSE preference / Startup / MII / Integrity Pact / tender fee: Applicable or Not applicable), mandatory_compliance (land-border declaration, non-blacklisting declaration, integrity pact, zero deviation, GST updated on GeM, F-6 letter, labour laws, support number, bid validity, delivery / contract period, "liable to be rejected if not uploaded"), other_condition.

TIERS: early_rejection = a knock-out no document can fix; mandatory = must be met, documents or actions can satisfy it; potential = could pass if the company provides, changes or proves something; benefit = never rejects (preferences, exemptions).

9. already_checked lists criteria that exact rules have ALREADY compared with the profile (bid-sheet turnover, years of experience, EMD, ePBG, similar services, location, and the Startup / MSE relaxation). Do NOT output rows for those criteria; they are only context. Output rows for everything else in the tender document.

EVERY row needs ONE contiguous verbatim quote (at most 300 characters) copied exactly from the tender text, corrigendum or bid parameters: no ellipses (...), no joining of separate passages, no reformatting of table cells, its page when a page marker is visible, and a reason naming the profile field(s) used. Also return fit_score (0-100), matched_capabilities and a summary of at most 400 characters. Cover every eligibility, qualification, financial, compliance, restriction, scope and policy-applicability condition you find; do not list the same condition twice."""

EXTRACT_PROMPT = """You read one part of a tender document and extract EVERY eligibility, qualification, financial, compliance, restriction, scope and policy-applicability condition it states (experience, turnover, EMD / bid security, performance security, certifications, OEM / manufacturer rules, invitation-only bidding, Startup / MSE relaxations and their "not applicable" tables, declarations, integrity pact, bid validity, delivery period, rejection clauses, and the scope of work or supply). For each condition return a short statement, a VERBATIM quote of at most 300 characters copied exactly from the text, the page number when a page marker is visible, and the source ("bid_text", "corrigendum" or "gail_document" as given). Skip blank form templates and pure boilerplate. Do not judge the company; do not invent text."""


# ---------------------------------------------------------------- API key and client

class MissingApiKey(Exception):
    """No OpenAI key is configured."""


def load_api_key() -> str:
    """OPENAI_API_KEY from the env file (COMPANY_ENV_FILE, default ./.env) read with python-dotenv, else from the environment."""
    key = ""
    try:
        from dotenv import dotenv_values
        env_path = Path(os.environ.get("COMPANY_ENV_FILE", ROOT / ".env"))
        values = dotenv_values(env_path, interpolate=False) if env_path.is_file() else {}
        key = str(values.get("OPENAI_API_KEY") or "").strip()
    except Exception:
        key = ""
    return key or os.environ.get("OPENAI_API_KEY", "").strip()


def has_api_key() -> bool:
    return bool(load_api_key())


def _make_client():
    """The OpenAI client, built like company_profile_extract.call_provider. Tests replace this function."""
    key = load_api_key()
    if not key:
        raise MissingApiKey("OPENAI_API_KEY is not configured.")
    from openai import OpenAI
    return OpenAI(api_key=key, base_url="https://api.openai.com/v1", timeout=API_TIMEOUT_SECONDS, max_retries=0)


_PROBE: dict = {"at": 0.0, "ok": None, "reason": ""}
PROBE_TTL_SECONDS = 600


def api_probe(force: bool = False) -> tuple:
    """(ready, reason): is the OpenAI API usable right now? Checks that a key exists and that the API accepts it and the configured model,
    with one model lookup (no tokens are used). The answer is remembered for PROBE_TTL_SECONDS. A client without a models endpoint
    (a test double) is assumed ready."""
    now = time.time()
    if not force and _PROBE["ok"] is not None and now - _PROBE["at"] < PROBE_TTL_SECONDS:
        return _PROBE["ok"], _PROBE["reason"]
    if not has_api_key():
        ok, reason = False, "no OpenAI API key was found"
    else:
        try:
            client = _make_client()
            retrieve = getattr(getattr(client, "models", None), "retrieve", None)
            if retrieve is not None:
                retrieve(os.environ.get("TENDERCRAWL_MATCH_MODEL") or DEFAULT_MODEL)
            ok, reason = True, ""
        except Exception as exc:  # authentication, network, unknown model, rate limit ...
            ok, reason = False, f"the OpenAI API check failed ({type(exc).__name__}: {_scrub(str(exc))})"
    _PROBE.update(at=now, ok=ok, reason=reason)
    return ok, reason


_sleep = time.sleep
_SEMAPHORE: list = [None]
_SEMAPHORE_LOCK = threading.Lock()


def _semaphore(limit: int) -> threading.BoundedSemaphore:
    with _SEMAPHORE_LOCK:
        if _SEMAPHORE[0] is None:
            _SEMAPHORE[0] = threading.BoundedSemaphore(max(1, limit))
        return _SEMAPHORE[0]


def _retryable(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and (status == 429 or status >= 500):
        return True
    return type(exc).__name__ in {"RateLimitError", "APITimeoutError", "APIConnectionError", "InternalServerError", "TimeoutError", "ReadTimeout", "ConnectError"}


def _scrub(message: str) -> str:
    """Never let a key-looking string reach logs or result rows."""
    return re.sub(r"sk-[A-Za-z0-9_\-]{8,}", "[key]", message)[:160]


class _Usage:
    def __init__(self) -> None:
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.lock = threading.Lock()

    def add(self, response: Any) -> None:
        usage = getattr(response, "usage", None)
        with self.lock:
            self.calls += 1
            self.input_tokens += int(getattr(usage, "input_tokens", 0) or 0)
            self.output_tokens += int(getattr(usage, "output_tokens", 0) or 0)


def _call(client, model: str, system: str, user: str, schema, usage: _Usage, limit: int):
    """One structured call with up to MAX_RETRIES retries (exponential backoff). Raises the last error."""
    attempt = 0
    while True:
        try:
            with _semaphore(limit):
                response = client.responses.parse(
                    model=model,
                    input=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                    text_format=schema, store=False)
            usage.add(response)
            parsed = getattr(response, "output_parsed", None)
            if parsed is None:
                raise ValueError("The model returned no parsable answer.")
            return parsed
        except Exception as exc:
            if attempt >= MAX_RETRIES or not _retryable(exc):
                raise
            _sleep(2 ** attempt + random.uniform(0, 0.25))
            attempt += 1


# ---------------------------------------------------------------- redaction and profile payload

_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<![\dA-Za-z])(?:(?:\+91[\s-]?|0)?[6-9]\d{9}|0\d{2,4}[\s-]\d{6,8}|\+\d{1,3}[\s-]\d{6,12})(?![\dA-Za-z])")
_REDACT_KEYS = {"registration_number", "pan", "gstin", "gst_number", "contact_email", "email", "phone", "contact_phone", "mobile", "telephone", "website",
                "cin", "tan", "din", "udyam_number", "number", "reference", "evidence", "document_id", "provenance", "sources", "issues", "review_input"}


def redact_text(text: str) -> str:
    text = _GSTIN.sub("[GSTIN]", text)
    text = _PAN.sub("[PAN]", text)
    text = _EMAIL.sub("[email]", text)
    return _PHONE.sub("[phone]", text)


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, dict):
        return {k: _redact(v) for k, v in value.items() if str(k).lower() not in _REDACT_KEYS}
    return value


FLAT_FIELDS = ("company_name", "legal_entity_type", "description", "head_office", "operating_regions", "years_experience", "employee_count", "business_sectors",
               "annual_turnover_inr", "turnover_financial_years", "net_worth_inr", "bank_solvency", "financial_capacity", "tax_registrations", "completed_projects",
               "certifications", "licenses_approvals", "technical_staff", "equipment_facilities", "known_limitations", "sector_details", "custom_fields_text", "custom_fields")


def gstin_present(profile: dict) -> bool:
    blob = json.dumps(profile, ensure_ascii=False, default=str)
    return bool(_GSTIN.search(blob))


def _fact_payload(profile: dict) -> dict:
    """The numbers and status the matcher itself uses: turnover and years count as 0 when the profile has none (with the source said),
    the maximum acceptable EMD, net worth, and the separate Startup / MSE status with its basis and the onboarding mode."""
    positive = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0  # noqa: E731
    out: dict[str, Any] = {}
    if positive(profile.get("annual_turnover_inr")):
        out["annual_turnover_inr"] = profile["annual_turnover_inr"]
        out["turnover_source"] = "company profile" + (f" (average of the financial years {profile['turnover_financial_years']})" if profile.get("turnover_financial_years") else "")
        if profile.get("turnover_note"):
            out["turnover_note"] = profile["turnover_note"]
    else:
        out["annual_turnover_inr"] = 0
        out["turnover_source"] = "not provided — treated as 0"
        if profile.get("turnover_unusable_note"):
            out["turnover_note"] = profile["turnover_unusable_note"]
    if positive(profile.get("years_experience")):
        out["years_experience"] = profile["years_experience"]
        out["years_experience_source"] = profile.get("years_experience_source") or "company profile"
    else:
        out["years_experience"] = 0
        out["years_experience_source"] = "not provided — treated as 0"
    if positive(profile.get("net_worth_inr")):
        out["net_worth_inr"] = profile["net_worth_inr"]
    maximum = profile.get("max_emd_inr")
    if isinstance(maximum, (int, float)) and not isinstance(maximum, bool) and maximum >= 0:
        out["max_emd_inr"] = maximum
    status = {who: {k: (profile.get(who + "_status") or {}).get(k) for k in ("is", "basis", "number", "category", "note")} for who in ("startup", "mse")}
    if any(isinstance(profile.get(who + "_status"), dict) for who in ("startup", "mse")) or profile.get("onboarding_mode"):
        out["company_status_detail"] = {**status, "onboarding_mode": profile.get("onboarding_mode")}
    return out


def build_profile_payload(profile: dict) -> dict:
    """The redacted profile that is sent: flat matching fields plus the usable parts of company_profile_v1."""
    payload: dict[str, Any] = {key: _redact(profile.get(key)) for key in FLAT_FIELDS if profile.get(key) not in (None, "", [], {})}
    v1 = (profile.get("company_profile_v1") or {}).get("company") if isinstance(profile.get("company_profile_v1"), dict) else None
    if isinstance(v1, dict):
        business = v1.get("business") or {}
        recognition = v1.get("recognition") or {}
        usable = lambda rows: [r for r in (rows or []) if isinstance(r, dict) and r.get("usable") is True]  # noqa: E731
        payload["company_profile_v1"] = _redact({
            "business": {k: business.get(k) for k in ("description", "products_services", "capabilities", "operating_regions", "roles")},
            "recognition": {who: {k: (recognition.get(who) or {}).get(k) for k in ("status", "category", "valid_until", "scope")} for who in ("startup", "msme")},
            "financials": [{k: r.get(k) for k in ("kind", "amount_raw", "currency", "scale", "financial_year", "period", "as_of", "value")} for r in usable(v1.get("financials"))],
            "credentials": [{k: r.get(k) for k in ("name", "type", "issuer", "scope", "status", "issue_date", "expiry_date")} for r in usable(v1.get("credentials"))],
            "projects": [{k: r.get(k) for k in ("title", "scope", "client", "client_category", "contract_value_raw", "executed_value_raw", "currency", "completion_date", "status", "quantity", "unit")}
                         for r in usable((v1.get("experience") or {}).get("projects"))],
            "past_work_service_types": [{k: r.get(k) for k in ("label", "project_count")} for r in ((v1.get("experience") or {}).get("service_types") or []) if isinstance(r, dict)],
        })
    payload.update(_fact_payload(profile))
    payload["gstin_present"] = gstin_present(profile)
    return payload


def exemption_summary(detection: Optional[dict]) -> Optional[dict]:
    """Compact Stage-0 detection (per beneficiary and scope): type, denial, relaxed values and the first quote."""
    if not isinstance(detection, dict):
        return None
    out: dict[str, Any] = {}
    for who in ("startup", "mse"):
        block = detection.get(who)
        if not isinstance(block, dict):
            continue
        out[who] = {}
        for scope in ("turnover", "experience"):
            res = block.get(scope) or {}
            evidence = (res.get("evidence") or [None])[0]
            out[who][scope] = {"type": res.get("type"), "denied": bool(res.get("denied")), "relaxed_turnover_inr": res.get("relaxed_turnover_inr"),
                               "relaxed_experience_years": res.get("relaxed_experience_years"),
                               "quote": str((evidence or {}).get("sentence") or "")[:250] or None, "source": (evidence or {}).get("source")}
    out["criteria_present"] = detection.get("criteria_present")
    out["conflicts"] = (detection.get("conflicts") or [])[:3]
    return out


def params_for_model(params: Optional[dict]) -> dict:
    out = {}
    for key, item in (params or {}).items():
        if isinstance(item, dict):
            out[key] = {"value": item.get("value"), "source": item.get("source"), "label": item.get("label")}
    return out


# ---------------------------------------------------------------- chunking

_PAGE_MARK = re.compile(r"(?m)^\s*-{2,}\s*PAGE\s+(\d+)\s*-{2,}\s*$")
_PAGE_FOOTER = re.compile(r"(?m)^\s*(?:-{2,}\s*)?Page\s+(\d+)\s+of\s+\d+[^\n]*$", re.I)


def _segments(text: str) -> list[tuple[Optional[int], str]]:
    """Split a document into (page, text) segments at '--- PAGE n ---' markers or 'Page n of N' footers."""
    marks = list(_PAGE_MARK.finditer(text))
    if marks:
        segs = [(None, text[:marks[0].start()])] if marks[0].start() else []
        for i, m in enumerate(marks):
            segs.append((int(m.group(1)), text[m.start():marks[i + 1].start() if i + 1 < len(marks) else len(text)]))
        return segs
    feet = list(_PAGE_FOOTER.finditer(text))
    if feet:
        segs, start = [], 0
        for m in feet:
            segs.append((int(m.group(1)), text[start:m.end()]))
            start = m.end()
        if text[start:].strip():
            segs.append((None, text[start:]))
        return segs
    return [(None, text)]


def _split_long(segment: str, max_chars: int) -> list[str]:
    """Cut a segment into pieces of at most max_chars, preferring a line break in the second half of each piece."""
    if len(segment) <= max_chars:
        return [segment]
    pieces, i = [], 0
    while i < len(segment):
        piece = segment[i:i + max_chars]
        if i + max_chars < len(segment):
            cut = piece.rfind("\n")
            if cut > max_chars // 2:
                piece = piece[:cut + 1]
        pieces.append(piece)
        i += len(piece)
    return pieces


def chunk_text(text: str, max_chars: int) -> list[dict]:
    """Greedy page-aware chunks of about max_chars; a page longer than that is cut on line boundaries. Markers stay in the text."""
    chunks: list[dict] = []
    cur, cur_pages = "", []

    def flush() -> None:
        nonlocal cur, cur_pages
        if cur.strip():
            known = [p for p in cur_pages if p is not None]
            chunks.append({"text": cur, "pages": (min(known), max(known)) if known else None})
        cur, cur_pages = "", []

    for page, seg in _segments(text):
        pieces = _split_long(seg, max_chars)
        for piece in pieces:
            if cur and len(cur) + len(piece) > max_chars:
                flush()
            cur += piece
            cur_pages.append(page)
    flush()
    return chunks


def _extras_text(extra_texts: Optional[list]) -> str:
    parts = []
    for item in extra_texts or []:
        if isinstance(item, dict) and item.get("text"):
            parts.append(f"[{item.get('source') or 'document'}{' ' + str(item['date']) if item.get('date') else ''}{' corrigendum' if item.get('is_corrigendum') else ''}] {item['text']}")
    return "\n".join(parts)


def plan_chunks(bid_text: str, corrigendum_text: str, extra_text: str, bid_source: str, chunk_tokens: int, max_chunks: int) -> dict:
    """{'single': bool, 'chunks': [...], 'dropped': [...]}. One chunk worth of text is sent whole; longer text goes through the map step.
    Over the cap, corrigenda and extras are kept first (they override the bid), then the bid text from its start."""
    max_chars = int(chunk_tokens * CHARS_PER_TOKEN)
    pieces = [("bid", bid_source, bid_text), ("corr", "corrigendum", corrigendum_text), ("extra", "gail_document", extra_text)]
    if sum(len(t) for _, _, t in pieces) <= max_chars:
        return {"single": True, "chunks": [], "dropped": []}
    by_kind = {kind: [{**c, "source": source, "kind": kind} for c in chunk_text(text, max_chars)] for kind, source, text in pieces if text.strip()}
    keep = by_kind.get("corr", []) + by_kind.get("extra", [])
    room = max(0, max_chunks - len(keep))
    bid = by_kind.get("bid", [])
    chunks = (bid[:room] + keep) if len(keep) <= max_chunks else keep[:max_chunks]
    dropped = bid[room:] if len(keep) <= max_chunks else bid + keep[max_chunks:]
    return {"single": False, "chunks": chunks, "dropped": dropped}


def _pages_label(chunk: dict) -> str:
    pages = chunk.get("pages")
    return f"pages {pages[0]}-{pages[1]}" if pages else "an unnumbered part"


# ---------------------------------------------------------------- safety checks

def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", _PAGE_MARK.sub(" ", text or "")).strip().casefold()


def _numbers(text: str) -> set:
    return set(re.findall(r"\d[\d,\.]*\d|\d", text))


_ELLIPSIS = re.compile(r"\.{3,}|\u2026|\[\s*\.{3}\s*\]|\[\u2026\]")


def quote_found(quote: str, haystack_norm: str) -> bool:
    """True when the quote occurs in the (normalised) source text, exactly or with a difflib ratio >= QUOTE_RATIO.
    A quote joined with an ellipsis is accepted when every fragment of 12 or more characters is itself found (and one is 20 or more)."""
    if _ELLIPSIS.search(quote or ""):
        parts = [x for x in (_normalise(f) for f in _ELLIPSIS.split(quote)) if len(x) >= 12]
        return bool(parts) and max(len(x) for x in parts) >= 20 and all(quote_found(x, haystack_norm) for x in parts)
    q = _normalise(quote)
    if not q:
        return False
    if q in haystack_norm:
        return True
    anchors = {q[i:i + 14] for i in (0, max(0, len(q) // 3), max(0, 2 * len(q) // 3), max(0, len(q) - 14)) if len(q[i:i + 14]) >= 8}
    for anchor in anchors:
        offset = q.find(anchor)
        start = 0
        for _ in range(25):
            pos = haystack_norm.find(anchor, start)
            if pos == -1:
                break
            for shift in (-3, 0, 3):                      # compare q with equal-length windows around the anchor (a window much longer than q lowers the ratio)
                for extra in (-3, 0, 3):
                    begin = max(0, pos - offset + shift)
                    window = haystack_norm[begin:begin + len(q) + extra]
                    ratio = difflib.SequenceMatcher(None, q, window, autojunk=False).ratio()
                    if ratio >= QUOTE_RATIO and _numbers(q) <= _numbers(window):   # a changed amount or date is not a typo
                        return True
            start = pos + 1
    return False


def quote_found_loose(quote: str, haystack_norm: str) -> bool:
    """For rows that cannot reject: a short quote (a bid-sheet cell such as 'EMD required No') counts when all its words and numbers occur close together."""
    q = _normalise(quote)
    tokens = re.findall(r"[a-z0-9]+", q)
    if len(q) > 120 or len(tokens) < 2:
        return False
    first, window = tokens[0], len(q) * 3 + 80
    start = 0
    for _ in range(200):
        pos = haystack_norm.find(first, start)
        if pos == -1:
            return False
        chunk = haystack_norm[max(0, pos - 40):pos + window]
        if all(t in chunk for t in tokens[1:]):
            return True
        start = pos + 1
    return False


_CONDITIONAL = re.compile(r"\b(?:if|in\s+case|incase|(?:where(?:ver)?|as)\s+(?:applicable|required|necessary)|optional|unless|either)\b|\bnot\s+(?:required|mandatory)\b", re.I)
_CONDITIONAL_GUARDED = {"oem_authorization", "manufacturer_only", "restricted_participation"}


def _flag(value: Any) -> bool:
    return bool(value.get("is")) if isinstance(value, dict) else bool(value)


_NEVER_FAIL = {"policy_applicability", "mandatory_compliance", "experience_client_type", "bec_bcc_requirement", "other_condition"}
_ALT_CATEGORIES = {"certification_or_registration", "minimum_turnover", "minimum_experience", "prior_similar_work", "technical_staff_or_equipment", "oem_authorization", "earnest_money_deposit", "performance_security"}
_ALTERNATIVE_HOLDER = re.compile(r"\b(?:bidder|seller|supplier|service\s+provider)\s+or\s+(?:the\s+|its\s+|their\s+)?(?:OEM|manufacturer)|\bor\s+(?:the\s+|its\s+)?OEM\b|\bor\s+equivalent\b|\bany\s+(?:one\s+)?of\b|\balternatively\b|\beither\b", re.I)
_PREFERENCE_WORDS = re.compile(r"preference|\bMSEs?\b|\bMSMEs?\b|Udyam|\bPPP\b|\bbenefits?\b|incentive|exempt|\bClass[\s-]*[I1]+\b|local\s+content|purchase\s+policy", re.I)
_ALT_ROLES = re.compile(r"authori[sz]ed|distributors?|dealers?|stockists?|stockiest|traders?|resellers?|agency|agents?|subsidiary|brand\s+owner|suppliers?", re.I)
_NEGATED = re.compile(r"\b(?:not|no|nor|except|excluding|excluded|never|neither)\b", re.I)
_UNKNOWN_VALUE = re.compile(r"verif|not\s+established|unknown|tbd|to\s+be\s+(?:provided|confirmed)|pending|not\s+provided", re.I)
_NONE_WORDS = re.compile(r"\s*(?:not\s+any|none|nil|n/?a|no|not\s+applicable)\W*", re.I)


def _flat(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return " ".join(_flat(v) for v in value)
    if isinstance(value, dict):
        return " ".join(_flat(v) for v in value.values())
    return "" if value is None else str(value).strip()


def _positive(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def profile_data_for(category: str, profile: Optional[dict]) -> Optional[tuple]:
    """(has_value, profile field name) for a category whose requirement the profile can be compared with; None for any other category.
    A rejection needs a value that contradicts the requirement, or an explicit 'none' statement; a missing value is only Needs verification."""
    p = profile or {}
    v1 = (p.get("company_profile_v1") or {}).get("company") if isinstance(p.get("company_profile_v1"), dict) else None
    v1 = v1 if isinstance(v1, dict) else {}
    usable = lambda rows: any(isinstance(r, dict) and r.get("usable") is True for r in (rows or []))  # noqa: E731
    money = lambda kind: any(isinstance(r, dict) and r.get("usable") is True and r.get("kind") == kind for r in (v1.get("financials") or []))  # noqa: E731
    if category == "minimum_experience":
        return _positive(p.get("years_experience")) or usable((v1.get("experience") or {}).get("projects")), "years_experience"
    if category == "minimum_turnover":
        return _positive(p.get("annual_turnover_inr")) or money("turnover"), "annual_turnover_inr"
    if category == "earnest_money_deposit" and isinstance(p.get("max_emd_inr"), (int, float)) and not isinstance(p.get("max_emd_inr"), bool) and p["max_emd_inr"] >= 0:
        return True, "max_emd_inr"
    if category in ("earnest_money_deposit", "performance_security"):
        return _positive(p.get("financial_capacity")) or _positive(p.get("net_worth_inr")) or money("net_worth") or money("turnover"), "financial_capacity"
    if category == "prior_similar_work":
        text = _flat(p.get("completed_projects"))
        return bool(text and (_NONE_WORDS.fullmatch(text) or not _UNKNOWN_VALUE.search(text))) or usable((v1.get("experience") or {}).get("projects")), "completed_projects"
    if category == "certification_or_registration":
        texts = [_flat(p.get(k)) for k in ("certifications", "licenses_approvals", "tax_registrations", "custom_fields_text")]
        return any(t and not _NONE_WORDS.fullmatch(t) for t in texts) or usable(v1.get("credentials")), "certifications / licenses_approvals / tax_registrations"
    if category == "geographic_or_site_condition":
        return bool(_flat(p.get("operating_regions")) or _flat(p.get("head_office"))), "operating_regions"
    if category == "technical_staff_or_equipment":
        return _positive(p.get("employee_count")) or bool(_flat(p.get("technical_staff")) or _flat(p.get("equipment_facilities"))), "employee_count / technical_staff"
    return None


def _default_tier(status: str) -> str:
    return "mandatory" if status == FAIL else "potential" if status == VERIFY else "mandatory"


# Words too common outside their sector to prove a tender belongs to it ("pipeline network", "equipment supply", ...).
_GENERIC_HINTS = {"network", "application", "portal", "supply", "equipment", "machinery", "dealer", "distributor", "oem", "ai", "commissioning", "building", "road",
                  "delivery", "training", "course", "production", "plant", "fleet", "vehicle", "transport", "freight", "medical", "produce", "infrastructure"}


def sector_hints_for(profile: Optional[dict]) -> tuple:
    """Specific words that belong to the sectors the profile lists (the matcher's own SECTOR_HINTS table, without generic words); empty when it cannot be loaded."""
    try:
        from eligibility_matcher import SECTOR_HINTS
    except Exception:
        return ()
    sectors = (profile or {}).get("business_sectors") or []
    hints: list[str] = []
    for sector in sectors if isinstance(sectors, list) else []:
        hints += [str(h) for h in SECTOR_HINTS.get(str(sector), [])]
    return tuple(dict.fromkeys(h.casefold() for h in hints if h.casefold() not in _GENERIC_HINTS))


def _item_name(text: str) -> str:
    """The item name at the start of a quote: bid-sheet categories list the item first and boilerplate ("Hardware & Software by the service provider") after it."""
    return re.split(r"\s-\s|;|,|\n", text or "", maxsplit=1)[0]


def _sector_hit(text: str, hints: tuple) -> Optional[str]:
    low = text.casefold()
    return next((h for h in hints if re.search(r"(?<![a-z0-9])" + re.escape(h) + r"(?![a-z0-9])", low)), None)


_BENEFICIARY = {"startup_relaxation": ("startup", re.compile(r"start-?\s?ups?|DPIIT", re.I)),
                "mse_relaxation": ("mse", re.compile(r"\bMSEs?\b|\bMSMEs?\b|micro|small\s+enterprise|udyam|NSIC", re.I))}
_EARLY_TO_MODEL = {"gem_minimum_turnover": "minimum_turnover", "gem_minimum_experience": "minimum_experience", "gem_similar_services": "prior_similar_work",
                   "gem_emd": "earnest_money_deposit", "gem_epbg": "performance_security", "gem_location": "geographic_or_site_condition",
                   "gem_past_performance": "gem_past_performance", "gem_oem_turnover": "gem_oem_turnover", "gem_documents_required": "gem_documents_required",
                   "gem_mii_local_content": "gem_mii_local_content", "gem_mse_purchase_preference": "gem_mse_purchase_preference", "gem_oem_authorization": "oem_authorization"}


def checked_model_categories(already_checked: Optional[list]) -> frozenset:
    """The model categories whose criteria the early rules already evaluated (their rows from the model would only duplicate or contradict them)."""
    out = set()
    for item in already_checked or []:
        category = str((item or {}).get("category") or "")
        if category in _EARLY_TO_MODEL:
            out.add(_EARLY_TO_MODEL[category])
        elif category.startswith("startup_exemption"):
            out.add("startup_relaxation")
        elif category.startswith("mse_exemption"):
            out.add("mse_relaxation")
    return frozenset(out)


_RELAXED_CATEGORY = {"minimum_turnover": "turnover", "minimum_experience": "experience"}


def _relaxation_scope(*texts: str) -> Optional[str]:
    blob = " ".join(texts).casefold()
    if "experience" in blob and "turnover" not in blob:
        return "experience"
    if "turnover" in blob and "experience" not in blob:
        return "turnover"
    return None


def _detected(detection: Optional[dict], who: str, scope: str) -> dict:
    block = detection.get(who) if isinstance(detection, dict) else None
    return (block or {}).get(scope) or {} if isinstance(block, dict) else {}


_DETERMINISTIC_FIRST = {"gem_minimum_turnover": "minimum_turnover", "stage0b_turnover": "minimum_turnover", "gem_minimum_experience": "minimum_experience",
                        "stage0b_experience": "minimum_experience", "gem_emd": "earnest_money_deposit", "gem_epbg": "performance_security"}


def decisive_statuses(already_checked: Optional[list]) -> dict:
    """Model category -> the status an exact numeric rule gave it (turnover, experience, EMD, ePBG): 'Potentially does not meet' if any such row
    fails, 'Potentially meets' if there is a passing row and none fails. Undecided rows are not listed."""
    out: dict[str, str] = {}
    for item in already_checked or []:
        category, status = (item or {}).get("category"), (item or {}).get("status")
        model_category = _DETERMINISTIC_FIRST.get(str(category))
        if not model_category or status not in (FAIL, PASS):
            continue
        out[model_category] = FAIL if FAIL in (status, out.get(model_category)) else PASS
    return out


def check_rows(raw_rows: list, haystack: str, company_status: Optional[dict], policy: Optional[dict], detection: Optional[dict] = None,
               skip_categories: frozenset = frozenset(), sector_hints: tuple = (), profile: Optional[dict] = None, decisive: Optional[dict] = None) -> tuple[list[dict], dict]:
    """Validate the model's rows. Returns (rows, counts of downgrades). ``detection`` is the Stage-0 exemption detection:
    the relaxation guards only ever make a row more conservative (a row is dropped or downgraded to Needs verification, never upgraded)."""
    hay = _normalise(haystack)
    status_info = {who: _flag((company_status or {}).get(who)) for who in ("startup", "mse")}
    policy = policy or {}
    counts = {"quote_not_found": 0, "enum_fixed": 0, "guard_downgrades": 0, "relaxation_dropped": 0, "already_checked_dropped": 0, "precedence_downgrades": 0}
    decisive = decisive or {}
    criteria_present = (detection or {}).get("criteria_present") if isinstance(detection, dict) else None
    seen_relaxation: set = set()
    rows: list[dict] = []
    for item in raw_rows:
        data = item.model_dump() if hasattr(item, "model_dump") else dict(item)
        category, status, tier, source = data.get("category"), data.get("status"), data.get("criterion_tier"), data.get("source")
        if category in skip_categories and category not in decisive:  # an exact early rule already judged this criterion (its row is kept for turnover, experience, EMD and ePBG)
            counts["already_checked_dropped"] += 1
            continue
        if category not in CATEGORIES:
            category = "other_condition"
            counts["enum_fixed"] += 1
        if status not in STATUSES:
            status = VERIFY
            counts["enum_fixed"] += 1
        if tier not in TIERS:
            tier = _default_tier(status)
            counts["enum_fixed"] += 1
        if source not in SOURCES:
            source = "bid_text"
        reason = str(data.get("reason") or "")
        quote = str(data.get("quote") or "")[:300]
        page = data.get("page") if isinstance(data.get("page"), int) else None
        if not quote_found(quote, hay) and not (status != FAIL and quote_found_loose(quote, hay)):
            counts["quote_not_found"] += 1
            reason = "Quote not found in the document. " + reason
            status = VERIFY
        elif status == FAIL:
            guard = None
            if category in ("startup_relaxation", "mse_relaxation"):
                guard = "A missing Startup / MSE relaxation alone does not reject: the full criterion applies and is judged on its own turnover / experience row."
            elif category in _CONDITIONAL_GUARDED and _CONDITIONAL.search(quote):
                guard = "The tender wording is conditional."
            if guard:
                counts["guard_downgrades"] += 1
                reason = f"{guard} {reason}"
                status = VERIFY
        if status == FAIL:
            guard = None
            known = profile_data_for(category, profile) if profile is not None else None
            if category in _NEVER_FAIL:
                guard = "This kind of row describes an obligation, a benefit or an applicability rule and never rejects a tender by itself."
            elif category == "manufacturer_only" and (_PREFERENCE_WORDS.search(quote) or (_ALT_ROLES.search(quote) and not _NEGATED.search(quote))):
                guard = "The wording limits a purchase preference or lists alternative roles; it does not bar other bidders."
            elif category in _ALT_CATEGORIES and _ALTERNATIVE_HOLDER.search(quote):
                guard = "The requirement can be met in more than one way (for example by the OEM), so it is not unconditional."
            elif known is not None and not known[0] and category not in ("minimum_turnover", "minimum_experience"):  # a missing turnover / experience counts as 0
                guard = f"The profile has no value to compare ({known[1]}), so this cannot be judged; complete the profile."
            if guard:
                counts["guard_downgrades"] += 1
                reason = f"{guard} {reason}"
                status = VERIFY
        if status == FAIL and category == "scope_match" and sector_hints:
            hit = _sector_hit(_item_name(quote), sector_hints)
            if hit:  # the tender names something from the company's own sector, so the scope is not clearly outside it
                counts["guard_downgrades"] += 1
                reason = f"The tender scope mentions '{hit}', which belongs to a sector the company works in, so it is not clearly outside the company's scope. {reason}"
                status = VERIFY
        # --- Startup / MSE relaxation guards
        beneficiary = _BENEFICIARY.get(category)
        if beneficiary:
            who, names = beneficiary
            scope = _relaxation_scope(str(data.get("clause") or ""), quote)
            if not status_info.get(who):  # a relaxation for a status the company does not hold does not concern it
                counts["relaxation_dropped"] += 1
                continue
            if scope and isinstance(criteria_present, dict) and criteria_present.get(scope) is False:  # the tender has no such criterion to relax
                counts["relaxation_dropped"] += 1
                continue
            if (category, scope) in seen_relaxation and scope:
                counts["relaxation_dropped"] += 1
                continue
            if scope:
                seen_relaxation.add((category, scope))
            guard = None
            other_names = next(n for c, (w, n) in _BENEFICIARY.items() if c != category)
            label = "MSE" if who == "mse" else "Startup"
            if status == PASS and not names.search(quote):  # a "relaxation applies" claim needs the tender's own wording about this status
                guard = f"The quoted text does not name the {label} status, so it cannot show this relaxation applies."
            elif status == FAIL and other_names.search(quote) and not names.search(quote):  # a rejection quoting only the other status
                guard = f"The quoted text is about the other beneficiary, not the {label} status."
            elif scope:
                found = _detected(detection, who, scope)
                if status == FAIL and found.get("type") == "complete":
                    guard = f"The early check found a complete {who} relaxation of {scope} in the tender."
                elif status == PASS and found.get("type") == "none" and found.get("denied"):
                    guard = f"The early check found the {who} relaxation of {scope} denied by the tender."
            if guard:
                counts["guard_downgrades"] += 1
                reason = f"{guard} {reason}"
                status = VERIFY
        elif status == FAIL and category in _RELAXED_CATEGORY:
            who_waived = next((w for w in ("startup", "mse") if status_info.get(w) and _detected(detection, w, _RELAXED_CATEGORY[category]).get("type") == "complete"
                               and not (isinstance(criteria_present, dict) and criteria_present.get(_RELAXED_CATEGORY[category]) is False)), None)
            if who_waived:
                counts["guard_downgrades"] += 1
                reason = f"The early check found a complete {who_waived} relaxation of {_RELAXED_CATEGORY[category]} that applies to this company; verify the criterion is waived. {reason}"
                status = VERIFY
        exact = decisive.get(category)
        if exact is not None and not (status == FAIL and exact == PASS):
            # An exact numeric rule already decided this criterion. The model's row would only repeat it (same answer or no answer), or it is a pass
            # against an exact failure, which can never override it: either way it is not added a second time. Only a model failure against an
            # exact pass is kept, because that is a real disagreement.
            counts["already_checked_dropped"] += 1
            if status == PASS and exact == FAIL:
                counts["precedence_downgrades"] += 1
            continue
        if tier == "early_rejection" and status == PASS:
            tier = "mandatory"  # a criterion that is met is not a knock-out
        rows.append({"category": category, "clause": str(data.get("clause") or "")[:300], "status": status, "reason": reason.strip()[:600],
                     "quote": quote, "page": page, "source": source, "criterion_tier": tier})
    return rows, counts


def _failure_row(message: str) -> dict:
    return {"category": "other_condition", "clause": "OpenAI matching", "status": VERIFY, "reason": message, "quote": "", "page": None,
            "source": "listing", "criterion_tier": "potential"}


# ---------------------------------------------------------------- cache

def _cache_path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def _cache_read(key: str) -> Optional[dict]:
    try:
        return json.loads(_cache_path(key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _cache_write(key: str, data: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _cache_path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_cache_path(key))
    except OSError:
        pass  # a cache that cannot be written only costs a repeat call


# ---------------------------------------------------------------- main entry points

def _snippets(rows: list[dict]) -> list[str]:
    seen: list[str] = []
    for row in rows:
        quote = row.get("quote") or ""
        if quote and quote not in seen and row.get("status") != VERIFY:
            seen.append(quote)
    for row in rows:
        quote = row.get("quote") or ""
        if quote and quote not in seen:
            seen.append(quote)
    return [q[:320] for q in seen[:8]]


def match_tender(*, tender: dict, pdf_text: str, corrigendum_text: str, corrigendum_entries: Optional[list], bid_parameters: Optional[dict],
                 profile: dict, company_status: dict, exemption_detection: Optional[dict], policy: dict, extra_texts: Optional[list] = None,
                 already_checked: Optional[list] = None) -> dict:
    """Match one tender with OpenAI. Never raises: a failure becomes one 'Needs verification' row and an entry in engine.errors."""
    started = time.perf_counter()
    policy = policy or {}
    model = os.environ.get("TENDERCRAWL_MATCH_MODEL") or str(policy.get("openai_model") or DEFAULT_MODEL)
    chunk_tokens = int(policy.get("openai_chunk_tokens") or 12000)
    max_chunks = int(policy.get("openai_max_chunks_per_tender") or 25)
    limit = int(policy.get("openai_max_concurrency") or 4)
    usage = _Usage()
    errors: list[str] = []
    engine = {"name": "openai", "model": model, "calls": 0, "input_tokens": 0, "output_tokens": 0, "seconds": 0.0, "cached": False, "truncated": False, "errors": errors}

    def finish(rows: list[dict], fit: Optional[float], caps: list, summary: str) -> dict:
        engine.update(calls=usage.calls, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens, seconds=round(time.perf_counter() - started, 3))
        return {"rows": rows, "fit_score": fit, "matched_capabilities": caps, "evidence_snippets": _snippets(rows), "summary": summary, "engine": engine}

    try:
        params = params_for_model(bid_parameters)
        is_gail = any(str(k).startswith("gail_") for k in (bid_parameters or {})) or str((tender or {}).get("bid_url") or "").find("gail") != -1
        bid_source = "gail_document" if is_gail else "bid_text"
        extra_text = _extras_text(extra_texts)
        plan = plan_chunks(pdf_text or "", corrigendum_text or "", extra_text, bid_source, chunk_tokens, max_chunks)
        base = {
            "company_profile": build_profile_payload(profile or {}),
            "company_status": _redact({k: (_flag(v) if k in ("mse", "startup") else v) for k, v in (company_status or {}).items() if k in ("mse", "startup", "mse_source", "startup_source", "mse_basis", "startup_basis", "mode")}),
            "stage0_exemption_detection": exemption_summary(exemption_detection),
            "bid_parameters": params,
            "tender_listing": {k: (tender or {}).get(k) for k in ("bid_id", "item_description", "department", "start_date", "end_date")},
        }
        skip = checked_model_categories(already_checked)
        decisive = decisive_statuses(already_checked)
        if already_checked:
            base["already_checked"] = [{"category": c.get("category"), "status": c.get("status"), "clause": str(c.get("clause") or "")[:160]} for c in already_checked if isinstance(c, dict)]
        haystack = "\n".join([pdf_text or "", corrigendum_text or "", extra_text, json.dumps(params, ensure_ascii=False, default=str), json.dumps(base["tender_listing"], ensure_ascii=False, default=str)])
        key_inputs = {"model": model, "prompt_version": PROMPT_VERSION, "base": base,
                      "plan": {"single": plan["single"], "chunks": [c["text"] for c in plan["chunks"]]},
                      "texts": [pdf_text, corrigendum_text, extra_text] if plan["single"] else None}
        key = hashlib.sha256(json.dumps(key_inputs, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()

        notes: list[dict] = []
        if plan["dropped"]:
            engine["truncated"] = True
            notes.append(_failure_row("Not all of the document was read (limit of %d chunks): %s were skipped, so conditions there are unverified." %
                                      (max_chunks, ", ".join(_pages_label(c) for c in plan["dropped"][:6]))))

        cached = _cache_read(key)
        if cached and isinstance(cached.get("match_output"), dict):
            try:
                output = MatchOutput.model_validate(cached["match_output"])
                rows, _counts = check_rows(output.rows, haystack, company_status, policy, exemption_detection, skip, sector_hints_for(profile), profile, decisive)
                engine["cached"] = True
                return finish(rows + notes, _fit(output.fit_score), list(output.matched_capabilities), output.summary[:400])
            except Exception:
                pass  # a damaged cache entry is ignored

        client = _make_client()
        if plan["single"]:
            document = {"bid_text": pdf_text, "corrigendum_text": corrigendum_text, "other_text": extra_text, "bid_text_source": bid_source}
            payload = {**base, "document": document}
        else:
            def read(chunk: dict):
                user = json.dumps({"source": chunk["source"], "part": _pages_label(chunk), "text": chunk["text"]}, ensure_ascii=False)
                return _call(client, model, EXTRACT_PROMPT, user, Extraction, usage, limit)
            conditions: list[dict] = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, limit)) as pool:
                futures = [(c, pool.submit(read, c)) for c in plan["chunks"]]
                for chunk, future in futures:
                    try:
                        conditions += [c.model_dump() for c in future.result().conditions]
                    except Exception as exc:
                        errors.append(f"{type(exc).__name__}: {_scrub(str(exc))}")
                        notes.append(_failure_row(f"{_pages_label(chunk)} could not be read ({type(exc).__name__}); conditions there are unverified."))
            payload = {**base, "extracted_conditions": conditions}
        output = _call(client, model, MATCH_PROMPT, json.dumps(payload, ensure_ascii=False, default=str), MatchOutput, usage, limit)
        rows, counts = check_rows(output.rows, haystack, company_status, policy, exemption_detection, skip, sector_hints_for(profile), profile, decisive)
        if not errors:  # an answer built from a failed chunk is incomplete, so it is not cached
            _cache_write(key, {"model": model, "prompt_version": PROMPT_VERSION, "match_output": output.model_dump(),
                               "usage": {"calls": usage.calls, "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}, "downgrades": counts})
        return finish(rows + notes, _fit(output.fit_score), list(output.matched_capabilities), output.summary[:400])
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {_scrub(str(exc))}")
        return finish([_failure_row(f"OpenAI matching failed: {type(exc).__name__}")], None, [], "")


def _fit(value: Any) -> Optional[float]:
    try:
        return max(0.0, min(100.0, float(value)))
    except (TypeError, ValueError):
        return None


def match_many(jobs: list[dict], policy: Optional[dict] = None) -> list[dict]:
    """Run match_tender for several tenders with openai_max_concurrency worker threads; results keep the input order.
    Each job is the keyword arguments of match_tender."""
    limit = int((policy or {}).get("openai_max_concurrency") or 4)
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, limit)) as pool:
        return list(pool.map(lambda job: match_tender(**job), jobs))
