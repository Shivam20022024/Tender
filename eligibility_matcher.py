"""Local, explainable company–tender screening for TenderCrawl.

This script does not determine legal eligibility. It ranks opportunities using
profile/tender text overlap and includes evidence for human verification.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
PROFILE_FILE = ROOT / "company_profile.json"
TENDERS_FILE = ROOT / "tender_results.json"
PDF_RESULTS_FILE = ROOT / "pdf_results.json"
PDF_DIR = ROOT / "downloaded_pdfs"
OUTPUT_FILE = ROOT / "eligibility_results.json"

STOPWORDS = set("""
a an the and or but if then than to of in on for from by with without as at into
is are was were be been being it its this that these those their they them we our
your you company business services service supply supplies supplied providing
provide provided including include may shall should must will can could would
required requirement requirements tender bid bidder buyer department government
work works item items quantity date start end contract project projects experience
certificate certificates document documents submit submitted submission bidder's
""".split())

# Broad phrases that help distinguish sectors when they occur in the tender text.
SECTOR_HINTS = {
    "IT services": ["software", "application", "website", "portal", "cloud", "cybersecurity", "database", "network", "IT support", "system integration", "AI", "machine learning"],
    "Electrical contracting": ["electrical", "substation", "transformer", "cabling", "switchgear", "earthing", "voltage", "street lighting", "commissioning"],
    "Civil construction": ["construction", "building", "road", "bridge", "civil work", "earthwork", "drainage", "renovation", "infrastructure"],
    "Equipment supply": ["supply", "equipment", "machinery", "spare parts", "OEM", "dealer", "distributor"],
    "Consultancy & professional services": ["consultancy", "consultant", "professional services", "advisory", "assessment", "feasibility"],
    "Manufacturing": ["manufacture", "manufacturing", "production", "factory", "plant", "quality control"],
    "Healthcare & medical supplies": ["medical", "hospital", "healthcare", "clinical", "medical device", "pharmaceutical", "diagnostic"],
    "Facility management": ["housekeeping", "facility management", "building maintenance", "HVAC", "pest control", "waste management"],
    "Transport & logistics": ["transport", "logistics", "fleet", "vehicle", "warehouse", "freight", "delivery"],
    "Security services": ["security guard", "guarding", "CCTV", "access control", "surveillance", "security agency"],
    "Education & training": ["training", "education", "course", "faculty", "trainer", "classroom", "learning"],
    "Agriculture & food supply": ["agriculture", "food supply", "food safety", "grain", "produce", "cold chain", "FSSAI"],
}


def load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default
    except (OSError, json.JSONDecodeError):
        return default


def tender_records(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("tenders", "records", "results", "data"):
            if isinstance(data.get(key), list):
                return [x for x in data[key] if isinstance(x, dict)]
    return []


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return str(value)
    if isinstance(value, list):
        return " ".join(clean_text(v) for v in value)
    if isinstance(value, dict):
        return " ".join(clean_text(v) for v in value.values())
    return ""


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9+#./-]{2,}", text.casefold())
    return [w.strip("-./") for w in words if w.strip("-./") not in STOPWORDS and len(w.strip("-./")) >= 3]


def profile_corpus(profile: dict[str, Any]) -> str:
    parts: list[str] = []
    # Keep capability/qualification text in the similarity denominator. Purely
    # administrative numbers (turnover, employee count, dates) are not keywords.
    shared_fields = (
        "description", "business_sectors", "operating_regions", "completed_projects",
        "certifications", "licenses_approvals", "technical_staff", "equipment_facilities",
        "tax_registrations", "custom_fields_text",
    )
    for key in shared_fields:
        if key == "known_limitations":
            continue  # limitations are reported separately, not treated as capabilities
        parts.append(clean_text(profile.get(key)))
    sector_details = profile.get("sector_details", {})
    if isinstance(sector_details, dict):
        for sector in profile.get("business_sectors", []):
            parts.append(str(sector))
            details = sector_details.get(sector, {})
            if isinstance(details, dict):
                parts.extend(clean_text(v) for v in details.values())
    custom_fields = profile.get("custom_fields", [])
    if isinstance(custom_fields, list):
        for field in custom_fields:
            if isinstance(field, dict):
                parts.append(clean_text(field.get("name")))
                parts.append(clean_text(field.get("value")))
    return " ".join(x for x in parts if x)



_OCR_MODULES: list[Any] = []  # filled on first OCR need: [pytesseract, PIL.Image], or [None] when unavailable


def _ocr_modules() -> list[Any] | None:
    """Import the OCR stack only when a page needs OCR. Any failure (not installed, or a DLL blocked by
    an OS policy such as Windows Smart App Control) disables OCR only; text-layer pages still extract."""
    if not _OCR_MODULES:
        try:
            import pytesseract
            from PIL import Image
            _OCR_MODULES.extend([pytesseract, Image])
        except Exception:
            _OCR_MODULES.append(None)
    return _OCR_MODULES if _OCR_MODULES[0] is not None else None


def extract_pdf_text(path: Path) -> tuple[str, str, int | None]:
    """Extract searchable PDF text and use Tesseract for scanned pages."""
    try:
        import fitz
        from io import BytesIO
    except ImportError as exc:
        return f"", f"missing_dependency: {exc.name}", None

    try:
        doc = fitz.open(path)
        page_count = len(doc)
        extracted_pages = []
        ocr_used = False
        ocr_skipped = False
        max_ocr_pages = 10
        ocr_attempts = 0

        try:
            for index, page in enumerate(doc):
                text = (page.get_text("text") or "").strip()

                if text:
                    extracted_pages.append(text)
                    continue

                # Limit OCR to the first 10 pages that need it.
                if ocr_attempts >= max_ocr_pages:
                    extracted_pages.append("")
                    ocr_skipped = True
                    continue

                ocr = _ocr_modules()
                if ocr is None:  # OCR stack unavailable: skip this page, keep the text-layer pages
                    extracted_pages.append("")
                    ocr_skipped = True
                    continue
                pytesseract, Image = ocr
                ocr_attempts += 1
                try:
                    pix = page.get_pixmap(
                        matrix=fitz.Matrix(2, 2),
                        alpha=False
                    )
                    image = Image.open(BytesIO(pix.tobytes("png")))
                    ocr_text = pytesseract.image_to_string(
                        image,
                        config="--psm 3"
                    ).strip()

                    extracted_pages.append(ocr_text)
                    ocr_used = True

                except Exception:
                    extracted_pages.append("")
                    ocr_skipped = True

        finally:
            doc.close()

        text = "\n".join(extracted_pages).strip()

        if not text:
            if ocr_skipped:
                return "", "ocr_failed_or_unavailable", page_count
            return "", "scanned_or_textless_pdf_no_text_found", page_count

        if ocr_used and ocr_skipped:
            status = "text_extracted_with_partial_ocr"
        elif ocr_used:
            status = "text_extracted_tesseract_ocr"
        else:
            status = "text_extracted_pymupdf"

        return text, status, page_count

    except Exception as exc:
        return "", f"pdf_read_error: {exc}", None



def load_pdf_texts() -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    text_by_bid: dict[str, str] = {}
    status_by_bid: dict[str, dict[str, Any]] = {}
    pdf_report = load_json(PDF_RESULTS_FILE, {})
    report_rows = tender_records(pdf_report.get("results", [])) if isinstance(pdf_report, dict) else []
    files_to_read: dict[str, tuple[Path, str]] = {}
    for row in report_rows:
        bid = str(row.get("bid_id") or "").strip()
        if not bid:
            continue
        status_by_bid[bid] = {"status": row.get("status", "unknown"), "filename": row.get("filename"), "error": row.get("error")}
        saved_path = row.get("saved_path")
        if saved_path:
            candidate = Path(str(saved_path))
            if not candidate.is_absolute():
                candidate = ROOT / candidate
            if candidate.is_file():
                files_to_read[bid] = (candidate, bid)

    # Also include PDFs in the download folder that aren't listed in the latest report.
    if PDF_DIR.exists():
        for path in sorted(PDF_DIR.glob("*.pdf")):
            if not any(existing_path == path for existing_path, _ in files_to_read.values()):
                # The scraper prefixes names with a sanitized bid ID. This fallback is
                # only used when pdf_results.json does not give us a bid-to-file mapping.
                bid = path.name.split("_", 1)[0]
                if bid:
                    files_to_read.setdefault(bid, (path, bid))

    for bid, (path, _) in files_to_read.items():
        text, status, page_count = extract_pdf_text(path)
        if text:
            text_by_bid[bid] = (text_by_bid.get(bid, "") + "\n" + text).strip()
        status_by_bid[bid] = {
            "status": status,
            "filename": path.name,
            "pages": page_count,
            "text_characters": len(text),
        }
    return text_by_bid, status_by_bid


def profile_terms(profile_text: str) -> set[str]:
    counts = Counter(tokenize(profile_text))
    # Retain terms repeated in profile or longer domain-specific terms.
    return {term for term, count in counts.items() if count >= 1 and (len(term) >= 5 or count >= 2)}


def snippets_for(text: str, terms: list[str], limit: int = 5) -> list[str]:
    if not text:
        return []
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    found: list[str] = []
    for sentence in sentences:
        compact = re.sub(r"\s+", " ", sentence).strip()
        if len(compact) < 25:
            continue
        if any(term.casefold() in compact.casefold() for term in terms):
            found.append(compact[:320])
        if len(found) >= limit:
            break
    return found


@lru_cache(maxsize=1)
def _load_semantic_model(model_name: str):
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(model_name)


def _similarity_scores(profile_text: str, tender_text: str) -> dict[str, Any]:
    """Optional TF-IDF and sentence-transformer similarities; graceful fallbacks."""
    result: dict[str, Any] = {
        "tfidf_cosine_similarity": None,
        "semantic_similarity": None,
        "semantic_model": None,
        "similarity_notes": [],
    }
    if not profile_text.strip() or not tender_text.strip():
        result["similarity_notes"].append("Insufficient text for document similarity.")
        return result

    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
        matrix = TfidfVectorizer(ngram_range=(1, 2), max_features=30000, sublinear_tf=True).fit_transform([profile_text, tender_text])
        result["tfidf_cosine_similarity"] = round(float(cosine_similarity(matrix[0:1], matrix[1:2])[0][0]), 4)
    except ImportError:
        result["similarity_notes"].append("TF-IDF unavailable: install scikit-learn.")
    except ValueError:
        result["similarity_notes"].append("TF-IDF skipped because the text had no usable terms.")

    # SentenceTransformers is optional because its model download can be large.
    try:
        import numpy as np
        model_name = "sentence-transformers/all-MiniLM-L6-v2"
        model = _load_semantic_model(model_name)
        embeddings = model.encode([profile_text[:100000], tender_text[:100000]], normalize_embeddings=True)
        result["semantic_similarity"] = round(float(np.dot(embeddings[0], embeddings[1])), 4)
        result["semantic_model"] = model_name
    except ImportError:
        result["similarity_notes"].append("Semantic embeddings unavailable: optional sentence-transformers package is not installed.")
    except Exception as exc:
        result["similarity_notes"].append(f"Semantic embeddings unavailable: {type(exc).__name__}: {str(exc)[:180]}")
    return result


REQUIREMENT_PATTERNS = [
    ("minimum_turnover", r"(?:average\s+)?annual\s+turnover[^.\n]{0,180}"),
    ("minimum_experience", r"(?:minimum\s+)?(?:relevant\s+)?experience[^.\n]{0,180}"),
    ("certification_or_registration", r"(?:certification|certificate|registration|license|licence|empanelment)[^.\n]{0,180}"),
    ("earnest_money_deposit", r"(?:earnest\s+money\s+deposit|\bEMD\b)[^.\n]{0,180}"),
    ("performance_security", r"(?:performance\s+(?:bank\s+)?guarantee|performance\s+security)[^.\n]{0,180}"),
    ("prior_similar_work", r"(?:similar\s+work|past\s+performance|completed\s+contracts|work\s+order)[^.\n]{0,180}"),
    ("technical_staff_or_equipment", r"(?:qualified\s+staff|technical\s+personnel|equipment|machinery)[^.\n]{0,180}"),
    ("geographic_or_site_condition", r"(?:site\s+visit|work\s+location|service\s+location|operating\s+region)[^.\n]{0,180}"),
]
# Named requirements, extracted in their own pass (own 10-row cap) so the rows above stay exactly as before.
# The OEM clause keeps up to 120 characters before the phrase so "shall submit ..." / "if ..." wording can be judged.
NAMED_REQUIREMENT_ROWS = [
    ("oem_authorization", r"[^.\n]{0,120}?(?:" + r"(?:OEM|manufacturer'?s?)\s+authori[sz]ation|\bMAF\b"
     r"|authori[sz]ed\s+(?:channel\s+|business\s+|service\s+)?(?:partner|dealer|distributor|reseller)s?\s+(?:of|from)\s+(?:the\s+)?(?:OEM|manufacturer)"
     r"|(?:OEM|manufacturer)'?s?\s+authori[sz]ed\s+(?:channel\s+|business\s+|service\s+)?(?:partner|dealer|distributor|reseller)"
     r")[^.\n]{0,180}"),
    ("bec_bcc_requirement", r"\b(?:BEC|BCC)\b[^.\n]{0,180}"),
]


def extract_requirements(text: str) -> list[dict[str, Any]]:
    """Conservative pattern-based extraction of potentially mandatory clauses."""
    return _pattern_rows(text, REQUIREMENT_PATTERNS, 40) + _pattern_rows(text, NAMED_REQUIREMENT_ROWS, 10)


def _pattern_rows(text: str, patterns: list[tuple[str, str]], cap: int) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for category, pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            clause = re.sub(r"\s+", " ", match.group(0)).strip(" :-;,.\t")
            if len(clause) < 12:
                continue
            key = (category, clause.casefold())
            if key in seen:
                continue
            seen.add(key)
            found.append({
                "category": category,
                "clause": clause[:300],
                "status": "Needs verification",
                "reason": "Potential requirement detected by a text pattern; verify the complete official clause and amendments.",
            })
            if len(found) >= cap:
                return found
    # Remove shorter overlapping matches from the same category (e.g. both
    # "average annual turnover ..." and "annual turnover ..." for one clause).
    filtered: list[dict[str, Any]] = []
    for item in sorted(found, key=lambda row: len(row["clause"]), reverse=True):
        normalized = re.sub(r"\W+", " ", item["clause"].casefold()).strip()
        if any(
            prior["category"] == item["category"]
            and normalized in re.sub(r"\W+", " ", prior["clause"].casefold()).strip()
            for prior in filtered
        ):
            continue
        filtered.append(item)
    return filtered


# Named certifications/registrations that can be compared with the profile text. Generic wording
# ("certificate", "registration") is never judged, and optional preferences such as MSE/MII are excluded.
CERTIFICATION_PATTERNS = [
    ("ISO 9001", r"ISO[\s/:-]*9001"),
    ("ISO 14001", r"ISO[\s/:-]*14001"),
    ("ISO 20000", r"ISO[\s/:-]*(?:IEC[\s/:-]*)?20000"),
    ("ISO 27001", r"ISO[\s/:-]*(?:IEC[\s/:-]*)?27001"),
    ("ISO 45001", r"ISO[\s/:-]*45001"),
    ("CMMI", r"\bCMMI\b"),
    ("GST", r"\bGST(?:IN)?\b"),
]


INDIAN_REGIONS = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana", "Himachal Pradesh",
    "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha",
    "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
    "Delhi", "Jammu", "Kashmir", "Ladakh", "Chandigarh", "Puducherry", "Andaman", "Lakshadweep",
]


def _amount_inr(text: str) -> float | None:
    """An explicit rupee amount in text (₹/INR/Rs prefix or crore/lakh unit); percentages are ignored."""
    match = re.search(r"(?:INR|Rs\.?|₹)\s*([\d,]+(?:\.\d+)?)\s*(crore|crores|lakh|lakhs)?(?!\s*%)", text, re.I) \
        or re.search(r"([\d,]+(?:\.\d+)?)\s*(crore|crores|lakh|lakhs)\b", text, re.I) \
        or re.search(r"amount\W{0,6}([\d,]{3,}(?:\.\d+)?)(?!\s*%)()", text, re.I)
    if not match:
        return None
    try:
        value = float(match.group(1).replace(",", ""))
    except ValueError:
        return None
    unit = (match.group(2) or "").lower()
    return value * (10_000_000 if unit.startswith("crore") else 100_000 if unit.startswith("lakh") else 1)


def _profile_amount(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if value > 0 else None
    amount = _amount_inr(clean_text(value)) if re.search(r"[A-Za-z₹]", clean_text(value)) else None
    if amount is None:
        digits = re.sub(r"[,\s]", "", clean_text(value))
        amount = float(digits) if re.fullmatch(r"\d+(?:\.\d+)?", digits) else None
    return amount if amount else None


def _check_deposit(clause: str, profile: dict[str, Any]) -> tuple[str, str] | None:
    """EMD / performance security amount against the profile's financial capacity (or net worth)."""
    if re.search(r"exempt|waive|not\s+required|nil", clause, re.I):
        return None
    required = _amount_inr(clause)
    capacity = _profile_amount(profile.get("financial_capacity")) or _profile_amount(profile.get("net_worth_inr"))
    if not required or not capacity:
        return None
    ok = capacity >= required
    return ("Potentially meets" if ok else "Potentially does not meet",
            f"Clause amount approximately ₹{required:,.0f}; profile financial capacity ₹{capacity:,.0f}. Verify the exact amount, exemptions and instrument accepted.")


def _check_similar_work(clause: str, profile: dict[str, Any]) -> tuple[str, str] | None:
    """Required number of similar/completed works against the 'Client:' entries listed in completed_projects."""
    need = re.search(r"(\d{1,2})\s*(?:\(\w+\)\s*)?(?:similar|completed|work\s+orders?|contracts?|projects?)", clause, re.I)
    listed = len(re.findall(r"\bClient\s*:", clean_text(profile.get("completed_projects")), re.I))
    if not need or not listed:
        return None
    required = int(need.group(1))
    return ("Potentially meets" if listed >= required else "Potentially does not meet",
            f"Clause mentions {required}; the profile lists {listed} completed project(s). Verify that they are similar in nature and value.")


def _check_staff(clause: str, profile: dict[str, Any]) -> tuple[str, str] | None:
    """Required head-count of staff against employee_count (equipment clauses are never judged)."""
    need = re.search(r"(\d{1,4})\s*(?:\(\w+\)\s*)?(?:\w+\s+){0,3}(?:staff|personnel|engineers?|technicians?|employees|professionals)", clause, re.I)
    employees = profile.get("employee_count")
    if not need or not isinstance(employees, (int, float)) or isinstance(employees, bool) or employees <= 0:
        return None
    required = int(need.group(1))
    return ("Potentially meets" if employees >= required else "Potentially does not meet",
            f"Clause mentions {required}; profile lists {employees:g} employees. Verify qualifications and who is deployable on this contract.")


def _check_region(clause: str, profile: dict[str, Any]) -> tuple[str, str] | None:
    """A named state/UT in the clause against the profile's operating regions and head office."""
    named = [region for region in INDIAN_REGIONS if re.search(r"\b" + re.escape(region) + r"\b", clause, re.I)]
    covered = (clean_text(profile.get("operating_regions")) + " " + clean_text(profile.get("head_office"))).casefold()
    if not named or not covered.strip():
        return None
    if re.search(r"\b(?:pan[\s-]*india|all\s+india|across\s+india|nationwide|india)\b", covered) or any(region.casefold() in covered for region in named):
        return "Potentially meets", "Clause names " + ", ".join(named) + "; the profile's operating regions/head office cover it. Verify the site conditions."
    return "Potentially does not meet", "Clause names " + ", ".join(named) + ", which is not among the profile's operating regions or head office."


_NONE_VALUE = re.compile(r"\s*(?:|not\s+any|none|nil|n/?a|no|-)\W*", re.I)
_OEM_AUTH_PROFILE = re.compile(r"\b(?:OEM|manufacturer'?s?)\b[\w\s'/-]{0,20}authori[sz]|\bMAF\b"
                               r"|authori[sz]ed\s+(?:channel\s+|business\s+|service\s+)?(?:partner|dealer|distributor|reseller)", re.I)
_MANDATORY_WORDS = re.compile(r"\b(?:mandatory|must|shall|compulsor\w*|required|essential)\b", re.I)
_CONDITIONAL_WORDS = re.compile(r"\b(?:if|in\s+case|incase|(?:where(?:ver)?|as)\s+(?:applicable|required|necessary)|optional|unless|either)\b|\bnot\s+(?:required|mandatory)\b", re.I)


def profile_oem_authorizations(profile: dict[str, Any]) -> str:
    """OEM authorizations recorded in the profile ('' when none): sector software_authorizations, or an
    'OEM/manufacturer authorization' mention in certifications, licences or custom fields."""
    parts: list[str] = []
    details = profile.get("sector_details") if isinstance(profile.get("sector_details"), dict) else {}
    for detail in details.values():
        if isinstance(detail, dict):
            parts.append(clean_text(detail.get("software_authorizations")))
    for key in ("certifications", "licenses_approvals", "custom_fields_text"):
        text = clean_text(profile.get(key))
        if _OEM_AUTH_PROFILE.search(text):
            parts.append(text)
    return "; ".join(part.strip() for part in parts if not _NONE_VALUE.fullmatch(part))


def _oem_authorization_result(profile: dict[str, Any], basis: str) -> tuple[str, str]:
    held = profile_oem_authorizations(profile)
    if held:
        return "Potentially meets", f"{basis} The profile records: {held[:160]}. Verify that it covers the offered products/OEM."
    return ("Potentially does not meet",
            f"{basis} The company profile has no OEM authorization (sector software authorizations, certifications or licences). "
            "Not needed if the company is itself the OEM of the offered product; add the authorization to the profile if it holds one.")


def _check_oem_authorization(clause: str, profile: dict[str, Any]) -> tuple[str, str] | None:
    """Hard check only when the clause makes the OEM authorization mandatory without a condition."""
    if not _MANDATORY_WORDS.search(clause) or _CONDITIONAL_WORDS.search(clause):
        return None  # optional, conditional or unclear wording stays "Needs verification"
    return _oem_authorization_result(profile, "The tender makes an OEM authorization mandatory.")


EXTRA_CHECKS = {
    "earnest_money_deposit": _check_deposit,
    "performance_security": _check_deposit,
    "prior_similar_work": _check_similar_work,
    "technical_staff_or_equipment": _check_staff,
    "geographic_or_site_condition": _check_region,
    "oem_authorization": _check_oem_authorization,
}

# Named licences/registrations that are only surfaced for manual verification (never auto-rejected).
NAMED_REQUIREMENT_PATTERNS = [
    ("CERT-In empanelment", r"\bCERT[\s-]?In\b"),
    ("MeitY empanelment", r"\bMeitY\b"),
    ("STQC certification", r"\bSTQC\b"),
    ("BIS certification/licence", r"\bBIS\b"),
    ("NABL accreditation", r"\bNABL\b"),
    ("PSARA licence", r"\bPSARA\b"),
    ("Electrical contractor licence", r"electrical\s+(?:contractor'?s?\s+)?licen[cs]e"),
    ("Labour licence", r"labou?r\s+licen[cs]e"),
    ("Trade licence", r"trade\s+licen[cs]e"),
    ("FSSAI licence", r"\bFSSAI\b"),
    ("Drug licence", r"drug\s+licen[cs]e"),
    ("EPF registration", r"\bE?PF\b\s*(?:registration|code|no)"),
    ("ESI registration", r"\bESIC?\b"),
    ("PAN", r"\bPAN\b"),
    ("Incorporation / firm registration", r"certificate\s+of\s+incorporation|registration\s+of\s+(?:the\s+)?(?:firm|company)"),
]


def named_requirements(clause: str) -> list[str]:
    return [name for name, pattern in NAMED_REQUIREMENT_PATTERNS if re.search(pattern, clause, re.I)]


def assess_profile_requirements(requirements: list[dict[str, Any]], profile: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Only mark a few directly comparable numeric checks; never infer legal compliance."""
    output: list[dict[str, Any]] = []
    flags: list[str] = []
    turnover = profile.get("annual_turnover_inr")
    years = profile.get("years_experience")
    profile_text = profile_corpus(profile).casefold()
    credential_text = " ".join(clean_text(profile.get(k)) for k in ("certifications", "licenses_approvals", "tax_registrations", "custom_fields_text"))
    for item in requirements:
        row = dict(item)
        clause = row["clause"]
        # Parse an explicit INR / rupee turnover threshold only when clear.
        if row["category"] == "minimum_turnover":
            amount_match = re.search(r"(?:INR|Rs\.?|₹)\s*([\d,]+(?:\.\d+)?)\s*(crore|crores|lakh|lakhs)?", clause, re.I) \
                or re.search(r"([\d,]+(?:\.\d+)?)\s*(crore|crores|lakh|lakhs)\b", clause, re.I)
            if amount_match:
                amount = float(amount_match.group(1).replace(",", ""))
                unit = (amount_match.group(2) or "").lower()
                threshold = amount * (10_000_000 if unit.startswith("crore") else 100_000 if unit.startswith("lakh") else 1)
                if isinstance(turnover, (int, float)) and turnover > 0:
                    row["status"] = "Potentially meets" if turnover >= threshold else "Potentially does not meet"
                    row["reason"] = f"Profile turnover ₹{turnover:,.0f}; detected threshold approximately ₹{threshold:,.0f}. Verify financial years, average calculation and tender wording."
                else:
                    row["status"] = "Needs verification"
                    row["reason"] = "Turnover is not provided in the company profile."
            else:
                row["reason"] = "Turnover clause detected, but a reliable numeric threshold could not be parsed automatically."
        elif row["category"] == "minimum_experience":
            exp_match = re.search(r"(\d{1,3})\s*(?:years?|yrs?)", clause, re.I)
            if exp_match and isinstance(years, (int, float)) and years > 0:
                required_years = int(exp_match.group(1))
                row["status"] = "Potentially meets" if years >= required_years else "Potentially does not meet"
                row["reason"] = f"Profile lists {years:g} years; clause mentions {required_years} years. Verify whether the tender requires similar-work experience and which period counts."
            else:
                row["reason"] = "Experience clause detected; its exact criteria or profile evidence need manual verification."
        elif row["category"] == "certification_or_registration" and any(re.search(pat, clause, re.I) for _, pat in CERTIFICATION_PATTERNS):
            named = [name for name, pat in CERTIFICATION_PATTERNS if re.search(pat, clause, re.I)]
            held = [name for name, pat in CERTIFICATION_PATTERNS if name in named and re.search(pat, credential_text, re.I)]
            if not credential_text.strip():
                row["reason"] = "Clause names " + ", ".join(named) + ", but no certifications or registrations are provided in the company profile."
            elif held:
                row["status"] = "Potentially meets"
                row["reason"] = "Clause names " + ", ".join(named) + "; the company profile mentions " + ", ".join(held) + ". Verify the actual certificate and validity."
            else:
                row["status"] = "Potentially does not meet"
                row["reason"] = "Clause names " + ", ".join(named) + ", which is not mentioned in the company profile's certifications, licences or tax registrations."
        elif row["category"] in EXTRA_CHECKS and (extra := EXTRA_CHECKS[row["category"]](clause, profile)) is not None:
            row["status"], row["reason"] = extra
        else:
            row["reason"] = "Requirement detected; compare the exact clause with supporting company documents."
            named = named_requirements(clause) if row["category"] == "certification_or_registration" else []
            if named:
                row["reason"] = "Clause names " + ", ".join(named) + "; verify that the company holds it. Named licences/registrations are not rejected automatically."
            elif row["category"] == "bec_bcc_requirement":
                row["reason"] = "BEC/BCC requirement detected; it has no profile mapping yet, so verify it manually against the tender."
            elif row["category"] == "oem_authorization":
                row["reason"] = "OEM authorization mentioned without clear mandatory wording (or with a condition); verify whether it applies to this bid."
            # Keep this as verification even if words appear; keyword presence is not proof.
            if any(word in clause.casefold() for word in ("mandatory", "shall", "must", "required")):
                flags.append(f"Review mandatory clause: {clause[:180]}")
        output.append(row)
    return output, flags


# ---------------------------------------------------------------------------
# Structured GeM bid parameters, corrigenda and MSE/Startup-aware checks.
# Everything below is additive and failure-isolated: it never affects the score.
# ---------------------------------------------------------------------------
try:
    import gem_bid_parser
except Exception:  # the parser is optional; without it only the old checks run
    gem_bid_parser = None

EXEMPTION_NOTE = "Verify Udyam/DPIIT certificate; Medium enterprises do not get MSE benefits."
_MSE_RE = re.compile(r"\b(?:MSME|MSE|Udyam|NSIC|micro|small\s+enterprise)", re.I)
_STARTUP_RE = re.compile(r"start-?up|DPIIT", re.I)
_NEGATION_RE = re.compile(r"\b(?:not|no|non|never|without)\b[\w\s-]{0,20}$", re.I)


def load_corrigendum_texts() -> dict[str, list[dict[str, Any]]]:
    """Per-bid corrigendum entries from pdf_results.json, each with its PDF text and parsed params."""
    entries_by_bid: dict[str, list[dict[str, Any]]] = {}
    try:
        report = load_json(PDF_RESULTS_FILE, {})
        rows = tender_records(report.get("results", [])) if isinstance(report, dict) else []
        for row in rows:
            bid = str(row.get("bid_id") or "").strip()
            info = row.get("corrigendum")
            if not bid or not isinstance(info, dict):
                continue
            items: list[dict[str, Any]] = []
            for entry in info.get("entries") or []:
                if not isinstance(entry, dict):
                    continue
                item = {key: entry.get(key) for key in ("corrigendum_id", "modified_on", "bid_extended_to", "bid_opening_date", "pdf_url", "saved_path", "status")}
                item["text"] = ""
                item["params"] = {}
                saved = entry.get("saved_path")
                if saved:
                    path = Path(str(saved))
                    if not path.is_absolute():
                        path = ROOT / path
                    if path.is_file():
                        try:
                            text, _status, _pages = extract_pdf_text(path)
                            item["text"] = text
                            if text and gem_bid_parser is not None:
                                # A corrigendum has no "/EMD Detail" section: that is missing data, not "EMD not required".
                                item["params"] = {
                                    key: value for key, value in gem_bid_parser.parse_bid_text(text, source="corrigendum").items()
                                    if not (key == "emd_required" and value.get("raw") == "no EMD Detail section")
                                }
                        except Exception:
                            pass
                items.append(item)
            if items:
                entries_by_bid[bid] = items
    except Exception:
        pass
    return entries_by_bid


def build_bid_parameters(pdf_text: str, corrigendum_entries: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Bid-document parameters with corrigenda applied oldest-first (latest wins)."""
    if gem_bid_parser is None:
        return {}
    try:
        entries = [
            {**entry, "params": entry.get("params") or {}}
            for entry in (corrigendum_entries or [])
        ]
        return gem_bid_parser.merge_parameters(gem_bid_parser.parse_bid_text(pdf_text or ""), entries)
    except Exception:
        return {}


def _company_status(profile: dict[str, Any]) -> dict[str, Any]:
    """Detect MSE / Startup registration in the profile, ignoring negated mentions."""
    keys = ("licenses_approvals", "certifications", "tax_registrations", "custom_fields_text", "custom_fields", "description")
    found: dict[str, str] = {}
    for key in keys:
        text = clean_text(profile.get(key))
        for flag, regex in (("mse", _MSE_RE), ("startup", _STARTUP_RE)):
            if flag in found:
                continue
            for match in regex.finditer(text):
                if not _NEGATION_RE.search(text[max(0, match.start() - 30):match.start()]):
                    found[flag] = key + ": " + re.sub(r"\s+", " ", text).strip()[:80]
                    break
    return {"mse": "mse" in found, "startup": "startup" in found, "mse_source": found.get("mse"), "startup_source": found.get("startup")}


def _pval(params: dict[str, Any], key: str) -> Any:
    item = params.get(key)
    return item.get("value") if isinstance(item, dict) else None


def _psrc(params: dict[str, Any], key: str) -> str:
    item = params.get(key)
    source = item.get("source") if isinstance(item, dict) else None
    return str(source or "bid document").replace("bid_document", "bid document")


def _relaxation(params: dict[str, Any], status: dict[str, Any], kind: str) -> dict[str, Any] | None:
    """Best MSE/Startup relaxation that applies to this company for 'turnover' or 'experience'."""
    candidates: list[tuple[str, str, dict[str, Any]]] = []
    for who, flag in (("MSE", "mse"), ("Startup", "startup")):
        if not status.get(flag):
            continue
        for key in (f"{flag}_relaxation", f"{flag}_relaxation_{kind}"):
            obj = _pval(params, key)
            if isinstance(obj, dict) and obj.get("granted"):
                candidates.append((who, key, obj))
    if not candidates:
        return None
    value_key = "relaxed_turnover_inr" if kind == "turnover" else "relaxed_experience_years"
    for who, key, obj in candidates:
        if obj.get("type") == "complete":
            return {"type": "complete", "who": who, "raw": params[key].get("raw"), "value": None}
    partial = [(who, key, obj) for who, key, obj in candidates if obj.get("type") == "partial"]
    if not partial:
        return None
    partial.sort(key=lambda c: (c[2].get(value_key) is None, c[2].get(value_key) or 0))
    who, key, obj = partial[0]
    return {"type": "partial", "who": who, "raw": params[key].get("raw"), "value": obj.get(value_key)}


def _row(category: str, clause: str, status: str, reason: str) -> dict[str, Any]:
    return {"category": category, "clause": clause[:300], "status": status, "reason": reason}


def _listing_end(tender: dict[str, Any] | None) -> str | None:
    text = str((tender or {}).get("end_date") or "").strip()
    for fmt in ("%d-%m-%Y %I:%M %p", "%d-%m-%Y %H:%M", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).isoformat()
        except ValueError:
            continue
    return None


def _deadline_row(params: dict[str, Any], tender: dict[str, Any] | None) -> dict[str, Any]:
    iso = _pval(params, "bid_end_datetime")
    source = _psrc(params, "bid_end_datetime") if iso else "listing end date"
    if not iso:
        iso = _listing_end(tender)
    if not iso:
        return _row("gem_bid_deadline", "Bid end date not found", "Needs verification", "No bid end date was found in the bid document, corrigenda or listing.")
    try:
        end = datetime.fromisoformat(str(iso))
    except ValueError:
        return _row("gem_bid_deadline", f"Bid end {iso} ({source})", "Needs verification", "The bid end date could not be read.")
    clause = f"Bid ends {end:%d-%m-%Y %H:%M} ({source})"
    now = datetime.now()
    if end < now:
        return _row("gem_bid_deadline", clause, "Potentially does not meet", f"Bid closed: the latest end date has passed ({(now - end).days} day(s) ago).")
    days = (end - now).days
    return _row("gem_bid_deadline", clause, "Potentially meets", f"Bid is open; {days} day(s) left until the latest end date.")


def structured_checks(params: dict[str, Any] | None, profile: dict[str, Any], tender: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Rows comparing extracted GeM bid parameters with the profile (category names start with gem_)."""
    params = params or {}
    rows: list[dict[str, Any]] = []
    try:
        rows.append(_deadline_row(params, tender))
        if not params:
            return rows
        status = _company_status(profile)
        company_bits = []
        if status["mse"]:
            company_bits.append(f"MSE ({status['mse_source']})")
        if status["startup"]:
            company_bits.append(f"Startup ({status['startup_source']})")
        turnover = _profile_amount(profile.get("annual_turnover_inr"))
        years = profile.get("years_experience")
        years = float(years) if isinstance(years, (int, float)) and not isinstance(years, bool) and years > 0 else None
        capacity = _profile_amount(profile.get("financial_capacity")) or _profile_amount(profile.get("net_worth_inr"))

        # --- minimum turnover
        required = _pval(params, "bidder_min_avg_turnover")
        if required is not None:
            clause = f"Minimum average annual turnover ₹{required:,.0f} ({_psrc(params, 'bidder_min_avg_turnover')})"
            criteria = _pval(params, "turnover_eligibility_criteria")
            extra = f" Tender criteria: {criteria}." if criteria else ""
            threshold = float(required)
            if turnover is None:
                rows.append(_row("gem_minimum_turnover", clause, "Needs verification", f"Annual turnover is not provided in the company profile.{extra}"))
            else:
                ok = turnover >= threshold
                rows.append(_row("gem_minimum_turnover", clause, "Potentially meets" if ok else "Potentially does not meet", f"Profile annual turnover ₹{turnover:,.0f} against ₹{threshold:,.0f}.{extra}"))

        # --- OEM turnover
        oem = _pval(params, "oem_avg_turnover")
        if oem is not None:
            rows.append(_row("gem_oem_turnover", f"OEM average turnover ₹{oem:,.0f} ({_psrc(params, 'oem_avg_turnover')})", "Needs verification",
                             "OEM turnover is not captured in the company profile. An MSE or DPIIT-startup OEM is relaxed from this criterion too. " + EXEMPTION_NOTE))

        # --- minimum experience
        req_years = _pval(params, "years_past_experience")
        if req_years is not None:
            clause = f"Past experience {req_years:g} year(s) required ({_psrc(params, 'years_past_experience')})"
            threshold = float(req_years)
            if years is None:
                rows.append(_row("gem_minimum_experience", clause, "Needs verification", "Years of experience are not provided in the company profile."))
            else:
                ok = years >= threshold
                rows.append(_row("gem_minimum_experience", clause, "Potentially meets" if ok else "Potentially does not meet", f"Profile lists {years:g} year(s) against {threshold:g}."))

        # --- similar services
        if _pval(params, "past_experience_similar_required") == "Yes":
            clause = f"Past experience of similar services required ({_psrc(params, 'past_experience_similar_required')})"
            projects = clean_text(profile.get("completed_projects"))
            listed = len(re.findall(r"\bClient\s*:", projects, re.I))
            if listed >= 1:
                rows.append(_row("gem_similar_services", clause, "Needs verification", f"The profile lists {listed} completed project(s) with a Client; verify they are similar services."))
            elif re.fullmatch(r"\s*(?:|not\s+any|none|nil|n/?a|no)\W*", projects, re.I):
                rows.append(_row("gem_similar_services", clause, "Potentially does not meet", f"No completed projects in the profile (completed_projects: '{projects.strip() or 'empty'}') and no MSE/Startup exemption applies."))
            else:
                rows.append(_row("gem_similar_services", clause, "Needs verification", "Completed projects are free text without 'Client:' entries; verify manually."))

        # --- past performance
        perf = _pval(params, "past_performance")
        if perf is not None:
            rows.append(_row("gem_past_performance", f"Past performance {perf:g}% of bid quantity ({_psrc(params, 'past_performance')})", "Needs verification",
                             f"The bidder or its OEM must already have supplied {perf:g}% of the bid quantity in one financial year; this is not captured in the profile."))

        # --- EMD
        emd_required = _pval(params, "emd_required")
        if emd_required is True:
            amount = _pval(params, "emd_amount")
            clause = f"EMD ₹{amount:,.0f} ({_psrc(params, 'emd_amount')})" if amount else "EMD required"
            if status["mse"] or status["startup"]:
                rows.append(_row("gem_emd", clause, "Potentially meets",
                                 f"EMD exemption: profile shows {', '.join(company_bits)}. MSE service providers/manufacturers are exempt, traders are excluded; DPIIT startups are exempt under GeM GTC/GFR; upload proof with the bid. {EXEMPTION_NOTE}"))
            elif not amount or not capacity:
                rows.append(_row("gem_emd", clause, "Needs verification", "Financial capacity or EMD amount is not available to compare."))
            else:
                ok = capacity >= amount
                rows.append(_row("gem_emd", clause, "Potentially meets" if ok else "Potentially does not meet", f"EMD ₹{amount:,.0f}; profile financial capacity ₹{capacity:,.0f}."))
        elif emd_required is False:
            rows.append(_row("gem_emd", "No EMD required", "Potentially meets", "The bid document has no EMD requirement."))

        # --- ePBG (no MSE/Startup exemption)
        pct = _pval(params, "epbg_percentage")
        if pct:
            months = _pval(params, "epbg_duration_months")
            est = _pval(params, "estimated_bid_value")
            tail = f" for {months:g} month(s)" if months else ""
            if est:
                amount = pct / 100.0 * est
                clause = f"ePBG {pct:g}% of ₹{est:,.0f} = ₹{amount:,.0f}{tail}"
                if capacity:
                    ok = capacity >= amount
                    rows.append(_row("gem_epbg", clause, "Potentially meets" if ok else "Potentially does not meet", f"Profile financial capacity ₹{capacity:,.0f}. ePBG applies to every winning bidder; there is no MSE/Startup exemption."))
                else:
                    rows.append(_row("gem_epbg", clause, "Needs verification", "Financial capacity is not provided in the profile. ePBG has no MSE/Startup exemption."))
            else:
                rows.append(_row("gem_epbg", f"ePBG {pct:g}% of the contract value{tail}", "Needs verification", "The estimated bid value is not available to compute the ePBG amount. ePBG has no MSE/Startup exemption."))

        # --- documents required
        docs = _pval(params, "documents_required")
        if isinstance(docs, list) and docs:
            has_auth = bool(profile_oem_authorizations(profile))
            certs = clean_text(profile.get("certifications")).strip()
            coverage = {
                "bidder turnover": turnover is not None,
                "experience criteria": years is not None,
                "oem authorization certificate": has_auth,
                "certificate (requested in atc)": bool(certs) and not re.fullmatch(r"(?:not\s+any|none|nil|n/?a|no)\W*", certs, re.I),
            }
            marked = []
            for doc in docs:
                key = doc.strip().casefold()
                marked.append(doc + (" [profile seems to cover]" if coverage.get(key) else " [not in profile]" if key in coverage else ""))
            rows.append(_row("gem_documents_required", "Documents required from seller: " + "; ".join(marked), "Needs verification", "Checklist only: prepare every document listed and verify each against the bid."))
            # A listed OEM authorization usually applies only to resellers, so by default it is a review row;
            # matching_policy.json "oem_authorization_gem_list_mandatory": true makes it a hard check.
            oem_docs = [doc for doc in docs if re.search(r"(?:OEM|manufacturer'?s?)\s+authori[sz]ation", str(doc), re.I)]
            if oem_docs:
                basis = f"The bid lists '{oem_docs[0]}' among the documents required from the seller."
                if load_matching_policy().get("oem_authorization_gem_list_mandatory", False):
                    status_, reason_ = _oem_authorization_result(profile, basis)
                else:
                    status_, reason_ = "Needs verification", basis + " The GeM list alone does not reject (it usually applies to resellers, not to the OEM itself); verify whether the company needs an OEM authorization for this bid."
                rows.append(_row("gem_oem_authorization", f"{oem_docs[0]} required from seller ({_psrc(params, 'documents_required')})", status_, reason_))

        # --- location
        states = _pval(params, "geographic_presence_states") or []
        office_required = _pval(params, "office_in_consignee_state_required") == "Yes"
        ministry = _pval(params, "ministry_state")
        consignees = _pval(params, "consignee_locations") or []
        place_text = " ".join([str(ministry or "")] + [str(c) for c in consignees])
        covered = (clean_text(profile.get("operating_regions")) + " " + clean_text(profile.get("head_office"))).casefold()
        covers_india = bool(re.search(r"\b(?:pan[\s-]*india|all\s+india|across\s+india|nationwide|india)\b", covered))
        if office_required or states:
            target = ", ".join(states) if states else place_text
            clause = f"Office presence required in: {target or 'consignee state'} ({_psrc(params, 'office_in_consignee_state_required')})"
            check = _check_region(target, profile)
            if check:
                rows.append(_row("gem_location", clause, check[0], check[1]))
            else:
                rows.append(_row("gem_location", clause, "Needs verification", "Could not compare the required state(s) with the profile's operating regions and head office."))
        elif place_text.strip():
            rows.append(_row("gem_location", f"Buyer/consignee location: {place_text.strip()[:200]}", "Potentially meets" if covers_india else "Needs verification",
                             "The profile's operating regions/head office cover India." if covers_india else "The profile's operating regions do not clearly cover this location."))

        # --- purchase preferences (never reject)
        if _pval(params, "mse_purchase_preference") == "Yes":
            margin, qty = _pval(params, "mse_preference_margin"), _pval(params, "mse_preference_quantity_pct")
            clause = "MSE purchase preference" + (f" up to L1+{margin:g}%" if margin is not None else "") + (f", {qty:g}% of quantity" if qty is not None else "")
            if status["mse"]:
                rows.append(_row("gem_mse_purchase_preference", clause, "Potentially meets", f"Profile shows MSE registration ({status['mse_source']}). {EXEMPTION_NOTE}"))
            else:
                rows.append(_row("gem_mse_purchase_preference", clause, "Needs verification", "The profile does not show MSE registration, so the preference may not apply."))
        if _pval(params, "mii_compliance") == "Yes" or _pval(params, "mii_purchase_preference") == "Yes":
            rows.append(_row("gem_mii_local_content", "Make in India (MII) compliance / purchase preference applies", "Needs verification",
                             "Class 1/Class 2 local supplier declaration may be required; local-content status is not captured in the profile."))
    except Exception as exc:  # never let new checks break the matcher
        rows.append(_row("gem_checks_error", "Structured checks", "Needs verification", f"Structured checks could not complete: {type(exc).__name__}: {str(exc)[:120]}"))
    return rows


try:
    import exemption_detector
except Exception:  # without the detector no exemption checks are added
    exemption_detector = None

MATCHING_POLICY_FILE = ROOT / "matching_policy.json"
_POLICY_DEFAULTS = {"startup_reject_without_exemption": True, "mse_reject_without_exemption": False, "semantic_threshold": 0.55, "gail_keyword_semantic_threshold": 0.50,
                    "prefilter_skip_stage2": True, "oem_authorization_gem_list_mandatory": False}
_SCOPE_CATEGORIES = {
    "turnover": ("gem_minimum_turnover", "minimum_turnover"),
    "experience": ("gem_minimum_experience", "gem_similar_services", "minimum_experience", "prior_similar_work"),
}
_EXEMPTION_MODEL: list[Any] = [None, False]


def load_matching_policy() -> dict[str, Any]:
    """matching_policy.json merged over the defaults (defaults if the file is missing or broken)."""
    policy = dict(_POLICY_DEFAULTS)
    try:
        loaded = load_json(MATCHING_POLICY_FILE, {})
        if isinstance(loaded, dict):
            for key, default in _POLICY_DEFAULTS.items():
                if isinstance(loaded.get(key), type(default)):
                    policy[key] = loaded[key]
    except Exception:
        pass
    return policy


def _exemption_model():
    """The sentence-transformers model the matcher already loads (None when unavailable)."""
    if not _EXEMPTION_MODEL[1]:
        _EXEMPTION_MODEL[1] = True
        try:
            _EXEMPTION_MODEL[0] = _load_semantic_model("sentence-transformers/all-MiniLM-L6-v2")
        except Exception:
            _EXEMPTION_MODEL[0] = None
    return _EXEMPTION_MODEL[0]


def _exemption_texts(pdf_text: str, corrigendum_text: str, corrigendum_entries: list | None, extra_texts: list | None) -> list[dict[str, Any]]:
    texts: list[dict[str, Any]] = []
    if pdf_text:
        texts.append({"text": pdf_text, "source": "bid document", "is_corrigendum": False, "date": None})
    with_text = [e for e in (corrigendum_entries or []) if isinstance(e, dict) and e.get("text")]
    for entry in with_text:
        when = entry.get("modified_on")
        texts.append({"text": entry["text"], "source": "corrigendum " + str(when or entry.get("corrigendum_id") or ""), "is_corrigendum": True, "date": str(when) if when else None})
    if corrigendum_text and not with_text:
        texts.append({"text": corrigendum_text, "source": "corrigendum", "is_corrigendum": True, "date": None})
    for item in extra_texts or []:
        if isinstance(item, dict) and item.get("text"):
            texts.append(item)
    return texts


def _scope_label(scope: str) -> str:
    return "turnover" if scope == "turnover" else "years of experience"


def _first_evidence(res: dict[str, Any]) -> str:
    evidence = res.get("evidence") or []
    if not evidence:
        return ""
    item = evidence[0]
    return f' "{str(item.get("sentence") or "")[:180]}" ({item.get("source")})'


def _exemption_check(requirements: list[dict[str, Any]], detection: dict[str, Any], flag: str, who: str, company: dict[str, Any],
                     profile: dict[str, Any], reject_without_exemption: bool) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Rows for one beneficiary (flag = 'startup' or 'mse'). Never reads the other beneficiary's result."""
    rows: list[dict[str, Any]] = []
    outcome: dict[str, Any] = {"company_is": bool(company["is"]), "scopes": {}}
    det = detection[flag]
    turnover = _profile_amount(profile.get("annual_turnover_inr"))
    years = profile.get("years_experience")
    years = float(years) if isinstance(years, (int, float)) and not isinstance(years, bool) and years > 0 else None
    parts: list[str] = []
    for scope in ("turnover", "experience"):
        res = det[scope]
        criterion = detection["criteria_present"][scope]
        info = {"type": res["type"], "denied": bool(res.get("denied")), "criterion_present": bool(criterion), "status": None, "action": "not applicable"}
        outcome["scopes"][scope] = info
        parts.append(f"{scope}: {res['type']}" + (" (tender states no relaxation)" if res["type"] == "none" and res.get("denied") else ""))
        if not company["is"] or not criterion:
            info["action"] = "company is not a " + who if not company["is"] else "tender has no " + scope + " criterion"
            continue
        category, clause = f"{flag}_exemption_{scope}", f"{who} exemption of {_scope_label(scope)}"
        found = _first_evidence(res)
        kind = res["type"]
        if kind == "complete":
            status, reason, action = "Potentially meets", f"{who} exemption: the tender relaxes the {_scope_label(scope)} criterion completely for {who}s;{found} The criterion is ignored for matching. {EXEMPTION_NOTE}", "criterion ignored"
        elif kind == "partial":
            relaxed = res.get("relaxed_turnover_inr") if scope == "turnover" else res.get("relaxed_experience_years")
            have = turnover if scope == "turnover" else years
            if relaxed is None:
                status, reason, action = "Needs verification", f"{who} partial relaxation of {_scope_label(scope)} found but its relaxed value could not be read;{found} Verify the relaxed requirement in the tender.", "relaxed value unreadable"
            elif have is None:
                status, reason, action = "Needs verification", f"{who} partial relaxation lowers the {_scope_label(scope)} requirement but the company profile has no {_scope_label(scope)} value to compare;{found}", "profile value missing"
            else:
                ok = have >= float(relaxed)
                shown = f"₹{float(relaxed):,.0f} (profile ₹{have:,.0f})" if scope == "turnover" else f"{float(relaxed):g} year(s) (profile {have:g})"
                status = "Potentially meets" if ok else "Potentially does not meet"
                reason, action = f"{who} partial relaxation: relaxed {_scope_label(scope)} requirement is {shown};{found} {EXEMPTION_NOTE}", "compared with relaxed value"
        elif kind == "unknown":
            status, reason, action = "Needs verification", f"The {who} exemption of {_scope_label(scope)} is unclear or conflicting in the tender;{found} Verify manually.", "unclear, needs review"
        else:
            how = "the tender states that no relaxation applies" if res.get("denied") else "no relaxation was found in the tender text"
            if flag == "startup":
                status = "Potentially does not meet" if reject_without_exemption else "Needs verification"
                reason = f"Startup profile: tender gives no Startup relaxation for {_scope_label(scope)} ({how});{found} The company is a Startup, so this tender is treated as not matching."
                action = "rejected: no Startup relaxation" if reject_without_exemption else "no Startup relaxation (rejection disabled)"
            else:
                status = "Potentially does not meet" if reject_without_exemption else "Needs verification"
                reason = (f"MSE profile: tender gives no MSE relaxation for {_scope_label(scope)} ({how});{found} " + ("The company is an MSE, so this tender is treated as not matching." if reject_without_exemption else "The normal criterion applies and is compared with the profile."))
                action = "rejected: no MSE relaxation" if reject_without_exemption else "no MSE relaxation, normal criterion applies"
        info.update(status=status, action=action)
        rows.append(_row(category, clause, status, reason))
        if kind == "unknown":
            rows.append(_row("exemption_review", f"Unclear {who} exemption of {_scope_label(scope)}", "Needs verification", f"{who} exemption wording for {_scope_label(scope)} is unclear or conflicting;{found} It never rejects the tender by itself."))
    statuses = [r["status"] for r in rows if r["category"] != "exemption_review"]
    if not company["is"]:
        summary_status, action = "Needs verification", f"Not applicable: the company profile does not show a {who} registration."
    elif "Potentially does not meet" in statuses:
        summary_status, action = "Potentially does not meet", "This check rejects the tender."
    elif "Needs verification" in statuses or any(r["category"] == "exemption_review" for r in rows):
        summary_status, action = "Needs verification", "Some exemption points need manual verification."
    else:
        summary_status, action = "Potentially meets", "Nothing fails in this check." if statuses else f"The tender has no turnover or experience criterion to relax."
    evidence_src = next((det[s]["source"] for s in ("turnover", "experience") if det[s].get("source")), None)
    status_text = (f"{who}: yes ({'; '.join(company['evidence'][:2])})" if company["is"] else f"{who}: no")
    rows.append(_row(f"{flag}_exemption_check", f"{who} exemption check", summary_status, f"Company status — {status_text}. Exemption found — {'; '.join(parts)}" + (f" (source: {evidence_src})" if evidence_src else "") + f". Action: {action}"))
    outcome["status"] = summary_status
    return rows, outcome


def apply_startup_exemption_check(requirements: list[dict[str, Any]], detection: dict[str, Any], company_status: dict[str, Any], profile: dict[str, Any], policy: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Check 1: Startup exemption of turnover / years of experience (uses only Startup evidence)."""
    return _exemption_check(requirements, detection, "startup", "Startup", company_status["startup"], profile, bool(policy.get("startup_reject_without_exemption", True)))


def apply_mse_exemption_check(requirements: list[dict[str, Any]], detection: dict[str, Any], company_status: dict[str, Any], profile: dict[str, Any], policy: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Check 2: MSE exemption of turnover / years of experience (uses only MSE evidence)."""
    return _exemption_check(requirements, detection, "mse", "MSE", company_status["mse"], profile, bool(policy.get("mse_reject_without_exemption", False)))


def apply_exemption_supersession(requirements: list[dict[str, Any]], startup_outcome: dict[str, Any], mse_outcome: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Complete exemption -> original criterion rows 'Potentially meets'; partial -> 'Needs verification'. Check rows always count."""
    applied: list[dict[str, Any]] = []
    output = list(requirements)
    for scope, categories in _SCOPE_CATEGORIES.items():
        def hits(outcome: dict[str, Any], kind: str) -> bool:
            info = outcome["scopes"][scope]
            return bool(outcome["company_is"] and info["criterion_present"] and info["type"] == kind)
        complete = [name for name, out in (("Startup", startup_outcome), ("MSE", mse_outcome)) if hits(out, "complete")]
        partial = [name for name, out in (("Startup", startup_outcome), ("MSE", mse_outcome)) if hits(out, "partial")]
        if complete:
            new_status, label = "Potentially meets", "exemption check"
            by = complete
        elif partial:
            new_status, label = "Needs verification", "partial relaxation check"
            by = partial
        else:
            continue
        changed = []
        for i, row in enumerate(output):
            if row.get("category") in categories:
                new = dict(row)
                new["original_status"] = row.get("original_status", row.get("status"))
                new["status"] = new_status
                new["reason"] = f"Superseded by {' + '.join(by)} {label} ({scope}). Original: {row.get('reason')}"
                output[i] = new
                changed.append(row.get("category"))
        applied.append({"scope": scope, "by": by, "type": "complete" if complete else "partial", "categories_changed": changed})
    return output, applied


def exemption_context(pdf_text: str, corrigendum_text: str, corrigendum_entries: list | None, extra_texts: list | None,
                      bid_parameters: dict | None, profile: dict[str, Any]) -> dict[str, Any] | None:
    """One exemption detection per tender, shared by the Stage-0 gate and the full assessment.
    None when the detector is unavailable; {"error": ...} when it failed."""
    if exemption_detector is None:
        return None
    try:
        policy = load_matching_policy()
        company = exemption_detector.detect_company_status(profile)
        texts = _exemption_texts(pdf_text, corrigendum_text, corrigendum_entries, extra_texts)
        detection = exemption_detector.detect_exemptions(bid_parameters or {}, texts, model=_exemption_model(), threshold=float(policy["semantic_threshold"]))
        if any(key in (bid_parameters or {}) for key in ("bidder_min_avg_turnover", "years_past_experience", "past_experience_similar_required")):
            # A GeM-format bid sheet states its criteria explicitly, so it decides whether a criterion exists
            # (the regex requirement rows also match boilerplate such as 'Experience Criteria as defined above').
            detection["criteria_present"] = {"turnover": bool(_pval(bid_parameters, "bidder_min_avg_turnover")),
                                             "experience": bool(_pval(bid_parameters, "years_past_experience")) or _pval(bid_parameters, "past_experience_similar_required") == "Yes"}
            criteria_basis = "bid sheet fields"
        else:
            criteria_basis = "document text"
        # The checks never read the requirement rows, so they can run before requirement extraction.
        startup = apply_startup_exemption_check([], detection, company, profile, policy)
        mse = apply_mse_exemption_check([], detection, company, profile, policy)
        return {"policy": policy, "company": company, "detection": detection, "criteria_basis": criteria_basis, "startup": startup, "mse": mse}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def _exemption_view(context: dict[str, Any], applied: list[dict[str, Any]]) -> dict[str, Any]:
    detection, policy = context["detection"], context["policy"]

    def view(flag: str, out: dict[str, Any]) -> dict[str, Any]:
        data: dict[str, Any] = {"company_is": out["company_is"], "status": out["status"]}
        for scope in ("turnover", "experience"):
            res = detection[flag][scope]
            data[scope] = {**{k: res.get(k) for k in ("type", "denied", "relaxed_turnover_inr", "relaxed_experience_years", "source", "confidence", "note")},
                           "evidence": (res.get("evidence") or [])[:3], "criterion_present": out["scopes"][scope]["criterion_present"],
                           "action": out["scopes"][scope]["action"], "row_status": out["scopes"][scope]["status"]}
        return data
    return {"company_status": context["company"], "startup": view("startup", context["startup"][1]), "mse": view("mse", context["mse"][1]), "applied": applied,
            "conflicts": detection.get("conflicts", []), "criteria_present": detection.get("criteria_present"), "criteria_basis": context["criteria_basis"], "method": detection.get("method"),
            "policy": {k: policy[k] for k in ("startup_reject_without_exemption", "mse_reject_without_exemption")}}


def exemption_assessment_for(requirements: list[dict[str, Any]], pdf_text: str, corrigendum_text: str, corrigendum_entries: list | None,
                             extra_texts: list | None, bid_parameters: dict | None, profile: dict[str, Any],
                             context: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Run Startup check, MSE check and supersession; returns (requirements, exemption_assessment). Failure-isolated.
    Pass the Stage-0 ``context`` to reuse its detection instead of detecting again."""
    if context is None:
        context = exemption_context(pdf_text, corrigendum_text, corrigendum_entries, extra_texts, bid_parameters, profile)
    if context is None:
        return requirements, None
    if "error" in context:
        return requirements, {"error": context["error"]}
    try:
        (startup_rows, startup_out), (mse_rows, mse_out) = context["startup"], context["mse"]
        updated, applied = apply_exemption_supersession(requirements, startup_out, mse_out)
        return updated + list(startup_rows) + list(mse_rows), _exemption_view(context, applied)
    except Exception as exc:
        return requirements, {"error": f"{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------------------
# Prequalification: Stage-0 (closed bid, explicit Startup/MSE denial), Stage-1 (hard criteria),
# Stage-2 (similarity and scoring) only for POTENTIAL tenders.
# ---------------------------------------------------------------------------
FAIL_STATUS, PASS_STATUS = "Potentially does not meet", "Potentially meets"
STAGE_CLOSED, STAGE_REJECTED_EARLY, STAGE_NON_POTENTIAL, STAGE_POTENTIAL = "CLOSED", "REJECTED_EARLY", "NON_POTENTIAL", "POTENTIAL"
STAGES = (STAGE_POTENTIAL, STAGE_NON_POTENTIAL, STAGE_REJECTED_EARLY, STAGE_CLOSED)
_STAGE_LEVEL = {STAGE_CLOSED: "Bid closed", STAGE_REJECTED_EARLY: "Rejected early", STAGE_NON_POTENTIAL: "Not potential"}
_STAGE2_STEPS = ["token_overlap", "sector_heuristics", "similarity", "scoring", "evidence_snippets"]
_STAGE1_STEPS = ["requirement_extraction", "profile_checks", "structured_checks"]

# (met label, failed label) per requirement category, for why_potential / why_non_potential.
_CRITERION_LABELS = {
    "minimum_turnover": ("Turnover matched", "Minimum turnover not met"),
    "gem_minimum_turnover": ("Turnover matched", "Minimum turnover not met"),
    "minimum_experience": ("Experience matched", "Minimum experience not met"),
    "gem_minimum_experience": ("Experience matched", "Minimum experience not met"),
    "prior_similar_work": ("Similar work experience matched", "Similar work experience not met"),
    "gem_similar_services": ("Similar work experience matched", "Similar work experience not met"),
    "earnest_money_deposit": ("EMD / financial capacity matched", "Financial capacity below EMD"),
    "gem_emd": ("EMD / financial capacity matched", "Financial capacity below EMD"),
    "performance_security": ("Performance security / financial capacity matched", "Financial capacity below performance security"),
    "gem_epbg": ("ePBG / financial capacity matched", "Financial capacity below ePBG"),
    "technical_staff_or_equipment": ("Technical staff matched", "Technical staff count not met"),
    "geographic_or_site_condition": ("Location matched", "Location not covered"),
    "gem_location": ("Location / office presence matched", "Location / office presence not covered"),
    "oem_authorization": ("OEM authorization held", "OEM authorization missing"),
    "gem_oem_authorization": ("OEM authorization held", "OEM authorization missing"),
    "gem_bid_deadline": ("Bid open", "Bid closed"),
    "gem_mse_purchase_preference": ("MSE purchase preference applies", "MSE purchase preference does not apply"),
    "startup_exemption_turnover": ("Startup turnover relaxation applies", "Startup turnover relaxation not available"),
    "startup_exemption_experience": ("Startup experience relaxation applies", "Startup experience relaxation not available"),
    "mse_exemption_turnover": ("MSE turnover relaxation applies", "MSE turnover relaxation not available"),
    "mse_exemption_experience": ("MSE experience relaxation applies", "MSE experience relaxation not available"),
    "gail_keyword_match": ("Service keyword matched", "Service keyword not matched"),
}
_SUMMARY_CATEGORIES = {"startup_exemption_check", "mse_exemption_check", "exemption_review"}  # summarise other rows


def _criterion_label(row: dict[str, Any], met: bool) -> str:
    category = str(row.get("category") or "requirement")
    if category in _CRITERION_LABELS:
        return _CRITERION_LABELS[category][0 if met else 1]
    if category == "certification_or_registration":
        names = [name for name, pattern in CERTIFICATION_PATTERNS if re.search(pattern, str(row.get("clause") or ""), re.I)]
        if names:
            return ", ".join(names) + (" matched" if met else " not in profile")
    return category.replace("_", " ").capitalize() + (" matched" if met else " not met")


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in items if item))


# "Needs verification" phrasing per category (gap analysis) and the profile field a missing value points to.
_VERIFY_LABELS = {
    "minimum_turnover": "Turnover requirement needs verification", "gem_minimum_turnover": "Turnover requirement needs verification",
    "minimum_experience": "Experience requirement needs verification", "gem_minimum_experience": "Experience requirement needs verification",
    "prior_similar_work": "Similar project proof required", "gem_similar_services": "Similar project proof required",
    "gem_past_performance": "Past supply performance proof required",
    "certification_or_registration": "Certificate / registration verification required",
    "earnest_money_deposit": "EMD amount or exemption proof to verify", "gem_emd": "EMD amount or exemption proof to verify",
    "performance_security": "Performance security to verify", "gem_epbg": "ePBG amount to verify",
    "gem_documents_required": "Buyer-specific document verification required",
    "oem_authorization": "OEM authorization requirement to verify", "gem_oem_authorization": "OEM authorization requirement to verify",
    "gem_oem_turnover": "OEM turnover proof required",
    "technical_staff_or_equipment": "Technical staff / equipment to verify",
    "geographic_or_site_condition": "Location requirement to verify", "gem_location": "Location / office presence to verify",
    "gem_mii_local_content": "Make in India local-content declaration required",
    "gem_mse_purchase_preference": "MSE purchase preference eligibility to verify",
    "bec_bcc_requirement": "BEC / BCC requirement to verify",
    "gem_bid_deadline": "Bid end date to confirm",
    "startup_exemption_turnover": "Startup turnover relaxation to verify", "startup_exemption_experience": "Startup experience relaxation to verify",
    "mse_exemption_turnover": "MSE turnover relaxation to verify", "mse_exemption_experience": "MSE experience relaxation to verify",
    "gail_keyword_match": "Service keyword gate not configured",
    "gem_checks_error": "Structured checks failed; verify manually",
}
_PROFILE_FIELD = {
    "minimum_turnover": "annual_turnover_inr", "gem_minimum_turnover": "annual_turnover_inr",
    "minimum_experience": "years_experience", "gem_minimum_experience": "years_experience",
    "earnest_money_deposit": "financial_capacity", "performance_security": "financial_capacity", "gem_emd": "financial_capacity", "gem_epbg": "financial_capacity",
    "certification_or_registration": "certifications", "prior_similar_work": "completed_projects", "gem_similar_services": "completed_projects",
    "technical_staff_or_equipment": "employee_count", "geographic_or_site_condition": "operating_regions", "gem_location": "operating_regions",
    "oem_authorization": "sector_details.software_authorizations", "gem_oem_authorization": "sector_details.software_authorizations",
    "gem_oem_turnover": "OEM turnover (not captured in the profile)", "gem_past_performance": "past supply quantities (not captured in the profile)",
    "gem_mii_local_content": "local-content status (not captured in the profile)",
}
_PROFILE_GAP = re.compile(r"not\s+(?:provided|captured)\s+in\s+the\s+(?:company\s+)?profile|profile\s+has\s+no|no\s+certifications|"
                          r"not\s+available\s+to\s+compare|free\s+text\s+without|is\s+not\s+provided", re.I)
_RECOMMENDATIONS = ("Strong Candidate", "Proceed with Caution", "Manual Review Required", "Not Recommended")


def _verify_label(row: dict[str, Any]) -> str:
    category = str(row.get("category") or "requirement")
    if category == "certification_or_registration":
        clause = str(row.get("clause") or "")
        names = [name for name, pattern in CERTIFICATION_PATTERNS if re.search(pattern, clause, re.I)] + named_requirements(clause)
        if names:
            return ", ".join(_unique(names)) + " verification required"
    return _VERIFY_LABELS.get(category) or category.replace("_", " ").capitalize() + " needs verification"


def _criteria(rows: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    """One entry per criterion label: how many rows support it and the first clause (rows stay in potential_requirements)."""
    out: dict[str, dict[str, Any]] = {}
    for label, row in rows:
        item = out.setdefault(label, {"criterion": label, "categories": [], "count": 0, "clause": str(row.get("clause") or "")[:160]})
        item["count"] += 1
        if row.get("category") not in item["categories"]:
            item["categories"].append(row.get("category"))
    return list(out.values())


def missing_information(requirements: list[dict[str, Any]]) -> list[str]:
    """Profile fields whose absence stopped a check from deciding (rows already met, e.g. by an exemption, are ignored)."""
    found: dict[str, str] = {}
    for row in requirements:
        category = str(row.get("category") or "")
        if row.get("status") != PASS_STATUS and category in _PROFILE_FIELD and _PROFILE_GAP.search(str(row.get("reason") or "")):
            found.setdefault(_PROFILE_FIELD[category], _verify_label(row))
    return [f"{field}: needed for '{label}'" for field, label in found.items()]


def stage1_summary(stage: str, requirements: list[dict[str, Any]]) -> dict[str, Any]:
    """Stage-1 view of the requirement rows: matched / failed / needs-verification criteria and a potential score
    (share of distinct criteria that are matched: 100 * matched / (matched + failed + needs verification))."""
    rows = [row for row in requirements if row.get("category") not in _SUMMARY_CATEGORIES]
    matched = _criteria([(_criterion_label(r, True), r) for r in rows if r.get("status") == PASS_STATUS])
    failed = _criteria([(_criterion_label(r, False), r) for r in rows if r.get("status") == FAIL_STATUS])
    verify = _criteria([(_verify_label(r), r) for r in rows if r.get("status") not in (PASS_STATUS, FAIL_STATUS)])
    total = len(matched) + len(failed) + len(verify)
    return {"stage1_status": stage, "potential_score": round(100.0 * len(matched) / total, 1) if total else 0.0,
            "matched_criteria": matched, "failed_criteria": failed, "needs_verification": verify,
            "missing_information": missing_information(requirements)}


def _days_left(params: dict[str, Any], tender: dict[str, Any] | None) -> float | None:
    iso = _pval(params, "bid_end_datetime") or _listing_end(tender)
    try:
        return (datetime.fromisoformat(str(iso)) - datetime.now()).total_seconds() / 86400 if iso else None
    except ValueError:
        return None


def _present(values: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in values.items() if v not in (None, "", [], {})}


def deep_analysis(tender: dict[str, Any], params: dict[str, Any], requirements: list[dict[str, Any]], requirement_flags: list[str],
                  corrigendum_entries: list | None, stage2: dict[str, Any], pdf_text: str, profile: dict[str, Any],
                  exemption_assessment: dict[str, Any] | None) -> dict[str, Any]:
    """Stage-2 structured view, built from the already parsed bid parameters, requirement rows and review flags."""
    pv = lambda key: _pval(params, key)  # noqa: E731
    est, pct = pv("estimated_bid_value"), pv("epbg_percentage")
    docs = pv("documents_required") if isinstance(pv("documents_required"), list) else []
    atc_docs = [d for d in docs if re.search(r"\bATC\b", str(d), re.I)]
    clauses = lambda cats: _unique([str(r.get("clause") or "")[:200] for r in requirements if r.get("category") in cats])[:8]  # noqa: E731

    risks: list[str] = []
    if not pdf_text:
        risks.append("Tender PDF text is unavailable; requirements may be incomplete.")
    if corrigendum_entries:
        risks.append(f"{len(corrigendum_entries)} corrigendum(s) changed the bid terms; review them.")
    days = _days_left(params, tender)
    if days is not None and 0 <= days < 3:
        risks.append(f"Bid closes in {days:.1f} day(s).")
    if pct:
        risks.append(f"ePBG of {pct:g}% must be furnished by the winning bidder (no MSE/Startup exemption).")
    if any(r.get("category") == "exemption_review" for r in requirements) or (exemption_assessment or {}).get("conflicts"):
        risks.append("Startup/MSE exemption wording is unclear or conflicting.")
    if any(r.get("category") in ("oem_authorization", "gem_oem_authorization") and r.get("status") != PASS_STATUS for r in requirements) and not profile_oem_authorizations(profile):
        risks.append("An OEM authorization may be required and none is recorded in the profile.")
    if pv("mii_compliance") == "Yes":
        risks.append("Make in India local-content declaration required.")
    if stage2.get("suitability_score", 0) < 30:
        risks.append("Low text match between the company profile and the tender.")
    unverified = len({_verify_label(r) for r in requirements if r.get("status") not in (PASS_STATUS, FAIL_STATUS) and r.get("category") not in _SUMMARY_CATEGORIES})
    if unverified >= 8:
        risks.append(f"{unverified} criteria need manual verification.")

    return {
        "scope_of_work": _present({"item_description": tender.get("item_description"), "item_category": pv("item_category"),
                                   "primary_product_category": pv("primary_product_category"), "similar_category": pv("similar_category"),
                                   "total_quantity": pv("total_quantity"), "contract_period": pv("contract_period"), "consignee_locations": pv("consignee_locations")}),
        "technical_requirements": clauses({"technical_staff_or_equipment", "certification_or_registration", "oem_authorization"}),
        "financial_obligations": _present({"estimated_bid_value_inr": est, "bidder_min_avg_turnover_inr": pv("bidder_min_avg_turnover"),
                                           "emd_required": pv("emd_required"), "emd_amount_inr": pv("emd_amount"),
                                           "epbg_percentage": pct, "epbg_duration_months": pv("epbg_duration_months"),
                                           "epbg_amount_inr": round(pct / 100.0 * est) if pct and est else None}),
        "mandatory_documents": docs,
        "compliance_requirements": _present({k: pv(k) for k in ("mii_compliance", "mii_purchase_preference", "mse_purchase_preference", "inspection_required", "price_breakup_required")}),
        "contract_clauses": _present({k: pv(k) for k in ("type_of_bid", "evaluation_method", "bid_offer_validity", "bid_to_ra_enabled", "ra_qualification_rule", "arbitration_clause", "mediation_clause", "bid_splitting")}),
        "special_conditions": clauses({"bec_bcc_requirement", "geographic_or_site_condition"}) + [f"Additional document requested in the ATC: {d}" for d in atc_docs],
        "hidden_mandatory_clauses": [flag.split(": ", 1)[1] for flag in requirement_flags if flag.startswith("Review mandatory clause: ")][:15],
        "buyer_specific_requirements": _present({k: pv(k) for k in ("ministry_state", "department_name", "organisation_name", "office_name")} | {"atc_documents": atc_docs}),
        "risk_factors": risks,
    }


def recommendation_for(stage: str, stage1: dict[str, Any], stage2: dict[str, Any] | None, deep: dict[str, Any] | None,
                       why_potential: list[str], why_non_potential: list[str], corrigendum_entries: list | None) -> dict[str, Any]:
    """Strong Candidate: POTENTIAL, score >= 60, at most 2 risks. Proceed with Caution: POTENTIAL, score >= 30.
    Manual Review Required: POTENTIAL otherwise (or no PDF text). Not Recommended: every other stage."""
    risks = list((deep or {}).get("risk_factors") or [])
    score = (stage2 or {}).get("suitability_score")
    verify = [item["criterion"] for item in stage1["needs_verification"]]
    missing = stage1["missing_information"]
    actions: list[str] = []
    if stage == STAGE_CLOSED:
        verdict, actions = "Not Recommended", ["Skip: the bid has closed."]
    elif stage == STAGE_REJECTED_EARLY:
        verdict, actions = "Not Recommended", ["Skip unless the company meets the normal turnover/experience criteria without the denied relaxation."]
    elif stage == STAGE_NON_POTENTIAL:
        verdict = "Not Recommended"
        actions = [f"Resolve: {item}" for item in why_non_potential[:5]]
    else:
        no_text = any(r.startswith("Tender PDF text is unavailable") for r in risks)
        if no_text or score is None:
            verdict = "Manual Review Required"
        elif score >= 60 and len(risks) <= 2:
            verdict = "Strong Candidate"
        elif score >= 30:
            verdict = "Proceed with Caution"
        else:
            verdict = "Manual Review Required"
        actions = [f"Verify: {label}" for label in verify[:6]]
        if corrigendum_entries:
            actions.append("Review every corrigendum before preparing the bid.")
        if any("relaxation applies" in item for item in why_potential):
            actions.append("Upload the Udyam / DPIIT certificate with the bid to claim the relaxation.")
        if (deep or {}).get("financial_obligations", {}).get("epbg_amount_inr"):
            actions.append(f"Arrange the ePBG of about ₹{deep['financial_obligations']['epbg_amount_inr']:,} if awarded.")
    if missing:
        actions.append("Complete the company profile: " + ", ".join(m.split(":", 1)[0] for m in missing[:6]) + ".")
    strengths = list(why_potential)
    if score is not None and score >= 60:
        strengths.append("Strong text match with the company profile")
    return {"recommendation": verdict, "strengths": _unique(strengths), "risks": risks,
            "missing_requirements": _unique(list(why_non_potential) + missing), "recommended_actions": _unique(actions)}


def early_exemption_reasons(context: dict[str, Any] | None) -> list[str]:
    """Stage-0: reasons to reject when the tender explicitly denies the Startup/MSE relaxation the company needs.
    Missing or unclear relaxation wording never rejects here, and rejection follows the policy flags."""
    if not context or "error" in context:
        return []
    reasons = []
    for flag, who in (("startup", "Startup"), ("mse", "MSE")):
        outcome = context[flag][1]
        if not outcome["company_is"]:
            continue
        for info in outcome["scopes"].values():
            if info["type"] == "none" and info["denied"] and info["criterion_present"] and info["status"] == FAIL_STATUS:
                reasons.append(f"{who} exemption unavailable")
                break
    return reasons


def prequalification_rows(full_text: str, corrigendum_text: str, bid_parameters: dict | None, profile: dict[str, Any],
                          tender: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[str]]:
    """Stage-1 rows: the existing text-pattern checks and GeM bid-sheet checks."""
    requirements = extract_requirements(full_text + "\n" + corrigendum_text)
    requirements, requirement_flags = assess_profile_requirements(requirements, profile)
    requirements.extend(structured_checks(bid_parameters, profile, tender))
    return requirements, requirement_flags


def classify_prequalification(rows: list[dict[str, Any]], gate_reasons: list[str]) -> tuple[str, str]:
    """CLOSED > REJECTED_EARLY > NON_POTENTIAL (any hard failure) > POTENTIAL.
    'Needs verification' never makes a tender non-potential."""
    failed = [row for row in rows if row.get("status") == FAIL_STATUS]
    if any(row.get("category") == "gem_bid_deadline" for row in failed):
        return STAGE_CLOSED, "Bid closed: the latest end date has passed."
    if gate_reasons:
        return STAGE_REJECTED_EARLY, "; ".join(gate_reasons)
    if failed:
        return STAGE_NON_POTENTIAL, "Fails: " + ", ".join(_unique([_criterion_label(row, False) for row in failed if row.get("category") not in _SUMMARY_CATEGORIES]) or ["exemption check"])
    return STAGE_POTENTIAL, "No hard eligibility criterion failed."


def _review_flags(pdf_text: str, profile: dict[str, Any], requirement_flags: list[str], base_requirement_count: int,
                  sector_hits: list[dict[str, Any]] | None) -> list[str]:
    limitations = clean_text(profile.get("known_limitations"))
    review_flags = ["Suitability is a screening score, not a legal eligibility decision."]
    if not pdf_text:
        review_flags.append("Tender PDF text was unavailable; the score relies mainly on listing details.")
    if limitations:
        review_flags.append("Check company limitations against bid conditions: " + limitations[:250])
    if sector_hits is not None and not sector_hits:  # None: Stage-2 did not run
        review_flags.append("No clear sector-specific phrase was detected in the tender text.")
    review_flags.extend(requirement_flags[:10])
    if base_requirement_count:
        review_flags.append(f"{base_requirement_count} potential requirement clause(s) extracted; review each against the official tender document.")
    return review_flags


def _stage2(listing_text: str, full_text: str, pdf_text: str, profile: dict[str, Any], terms: set[str]) -> dict[str, Any]:
    """Similarity and scoring (unchanged logic); runs only for POTENTIAL tenders unless the prefilter is disabled."""
    tender_tokens = set(tokenize(full_text))
    matched = sorted(terms & tender_tokens)
    listing_tokens = set(tokenize(listing_text))
    listing_matches = terms & listing_tokens
    pdf_tokens = set(tokenize(pdf_text))
    pdf_matches = terms & pdf_tokens
    denominator = max(1, len(terms))
    overlap_score = min(100.0, (len(listing_matches) / denominator) * 35 + (len(pdf_matches) / denominator) * 65)

    sectors = profile.get("business_sectors", [])
    sector_hits = []
    lower_text = full_text.casefold()
    for sector in sectors if isinstance(sectors, list) else []:
        hits = [hint for hint in SECTOR_HINTS.get(str(sector), []) if hint.casefold() in lower_text]
        if hits:
            sector_hits.append({"sector": sector, "matched_terms": hits[:8]})
    sector_score = min(100.0, len(sector_hits) * 12.0)
    similarity = _similarity_scores(profile_corpus(profile), full_text)
    tfidf = similarity.get("tfidf_cosine_similarity")
    semantic = similarity.get("semantic_similarity")
    # Available components are normalized to 0-100. Weights are explicit and renormalized if optional models are unavailable.
    components = [(0.25, overlap_score), (0.15, sector_score)]
    if tfidf is not None:
        components.append((0.30, float(tfidf) * 100))
    if semantic is not None:
        components.append((0.30, max(0.0, min(1.0, float(semantic))) * 100))
    total_weight = sum(weight for weight, _ in components)
    score = round(sum(weight * value for weight, value in components) / total_weight, 1) if total_weight else 0.0
    evidence_terms = sorted(set(matched), key=lambda x: (-len(x), x))[:12]
    return {
        "suitability_score": score,
        "match_level": "Strong text match" if score >= 60 else "Possible match — review" if score >= 30 else "Low text match",
        "score_components": {"token_overlap": round(overlap_score, 1), "sector_heuristics": round(sector_score, 1), "tfidf_cosine_similarity": tfidf, "semantic_similarity": semantic, "weights_used": {"token_overlap": 0.25, "sector_heuristics": 0.15, "tfidf_cosine_similarity": 0.30 if tfidf is not None else 0, "semantic_similarity": 0.30 if semantic is not None else 0}},
        "matched_capabilities": matched[:30], "matched_sector_hints": sector_hits,
        "evidence_snippets": snippets_for(full_text, evidence_terms),
        "unmatched_profile_terms": sorted(terms - tender_tokens)[:30],
        "similarity_notes": similarity.get("similarity_notes", []),
    }


def _skipped_stage2(stage: str) -> dict[str, Any]:
    return {
        "suitability_score": 0.0,
        "match_level": _STAGE_LEVEL[stage],
        "score_components": {"token_overlap": None, "sector_heuristics": None, "tfidf_cosine_similarity": None, "semantic_similarity": None,
                             "weights_used": {"token_overlap": 0, "sector_heuristics": 0, "tfidf_cosine_similarity": 0, "semantic_similarity": 0}},
        "matched_capabilities": [], "matched_sector_hints": [], "evidence_snippets": [], "unmatched_profile_terms": [],
        "similarity_notes": [f"Similarity and scoring skipped: prequalification stage {stage}. The score 0.0 is a placeholder, not a match result."],
    }


def _result_row(tender: dict[str, Any], pdf_status: dict[str, Any], bid_parameters: dict | None, corrigendum_entries: list | None,
                requirements: list[dict[str, Any]], exemption_assessment: dict[str, Any] | None, review_flags: list[str],
                gate_reasons: list[str], stage2: dict[str, Any] | None, skipped_steps: list[str],
                deep: dict[str, Any] | None = None) -> dict[str, Any]:
    """The one result-row builder: same keys and order as before, prequalification keys appended."""
    stage, stage_reason = classify_prequalification(requirements, gate_reasons)
    ran = stage2 is not None
    scores = stage2 if ran else _skipped_stage2(stage)
    met = [_criterion_label(r, True) for r in requirements if r.get("status") == PASS_STATUS and r.get("category") not in _SUMMARY_CATEGORIES]
    failed = [_criterion_label(r, False) for r in requirements if r.get("status") == FAIL_STATUS and r.get("category") not in _SUMMARY_CATEGORIES]
    why_potential, why_non_potential = _unique(met), _unique(gate_reasons + failed)
    stage1 = stage1_summary(stage, requirements)
    return {
        "bid_id": tender.get("bid_id"), "item_description": tender.get("item_description"),
        "department": tender.get("department"), "bid_url": tender.get("bid_url"),
        "start_date": tender.get("start_date"), "end_date": tender.get("end_date"),
        "suitability_score": scores["suitability_score"],
        "match_level": scores["match_level"],
        "score_components": scores["score_components"],
        "matched_capabilities": scores["matched_capabilities"], "matched_sector_hints": scores["matched_sector_hints"],
        "evidence_snippets": scores["evidence_snippets"],
        "potential_requirements": requirements,
        "requirement_summary": dict(Counter(row["status"] for row in requirements)),
        "unmatched_profile_terms": scores["unmatched_profile_terms"],
        "pdf_text_status": pdf_status.get("status", "no_saved_pdf_found"),
        "pdf_filename": pdf_status.get("filename"), "pdf_pages": pdf_status.get("pages"),
        "similarity_notes": scores["similarity_notes"],
        "review_flags": review_flags,
        "bid_parameters": bid_parameters or {},
        "exemption_assessment": exemption_assessment,
        "corrigendum": {
            "available": bool(corrigendum_entries),
            "entries": [
                {
                    "modified_on": entry.get("modified_on"), "bid_extended_to": entry.get("bid_extended_to"),
                    "bid_opening_date": entry.get("bid_opening_date"),
                    "filename": Path(str(entry["saved_path"])).name if entry.get("saved_path") else None,
                    "status": entry.get("status"),
                }
                for entry in (corrigendum_entries or [])
            ],
            "latest_bid_end_datetime": _pval(bid_parameters or {}, "bid_end_datetime"),
        },
        "status": stage.lower(),
        "prequalification": {
            "stage": stage, "reason": stage_reason,
            "failed": [{"category": r.get("category"), "clause": r.get("clause"), "reason": r.get("reason")} for r in requirements if r.get("status") == FAIL_STATUS],
            "needs_verification": sum(1 for r in requirements if r.get("status") not in (PASS_STATUS, FAIL_STATUS)),
            "stage2_ran": ran, "skipped_stages": [] if ran else skipped_steps,
        },
        "why_potential": why_potential,
        "why_non_potential": why_non_potential,
        "stage1": stage1,
        "gap_analysis": {"matched": [c["criterion"] for c in stage1["matched_criteria"]],
                         "failed": _unique(gate_reasons + [c["criterion"] for c in stage1["failed_criteria"]]),
                         "needs_verification": [c["criterion"] for c in stage1["needs_verification"]]},
        "deep_analysis": deep,
        "recommendation": recommendation_for(stage, stage1, stage2, deep, why_potential, why_non_potential, corrigendum_entries),
    }


PREQUALIFICATION_METHOD = (" Prequalification runs first: CLOSED (bid end date passed), REJECTED_EARLY (tender explicitly denies the Startup/MSE relaxation"
                           " the company relies on), NON_POTENTIAL (a hard criterion fails), POTENTIAL; similarity and scoring run for POTENTIAL tenders only"
                           " unless prefilter_skip_stage2 is false.")


def prequalification_summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Report-level counts per stage (both matchers)."""
    counts = Counter((row.get("prequalification") or {}).get("stage") for row in results)
    recs = Counter((row.get("recommendation") or {}).get("recommendation") for row in results)
    return {"prequalification_counts": {stage: counts.get(stage, 0) for stage in STAGES},
            "recommendation_counts": {rec: recs.get(rec, 0) for rec in _RECOMMENDATIONS},
            "prefilter_skip_stage2": bool(load_matching_policy().get("prefilter_skip_stage2", True))}


def score_tender(tender: dict[str, Any], pdf_text: str, pdf_status: dict[str, Any], profile: dict[str, Any], terms: set[str], corrigendum_text: str = "", bid_parameters: dict | None = None, corrigendum_entries: list | None = None, extra_texts: list | None = None,
                 pre_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Stage-0 (closed bid, explicit Startup/MSE denial) -> Stage-1 (hard criteria) -> Stage-2 (similarity, score) for POTENTIAL only.
    ``pre_rows`` are caller rows (GAIL keyword gate) placed first and counted in the classification.
    With prefilter_skip_stage2 = false every stage runs for every tender, exactly as before, and only the labels are added."""
    listing_text = " ".join(clean_text(tender.get(k)) for k in ("bid_id", "item_description", "department", "quantity", "start_date", "end_date"))
    full_text = (listing_text + "\n" + pdf_text).strip()
    skip = bool(load_matching_policy().get("prefilter_skip_stage2", True))
    pre = [dict(row) for row in (pre_rows or [])]
    common = {"tender": tender, "pdf_status": pdf_status, "bid_parameters": bid_parameters, "corrigendum_entries": corrigendum_entries}

    # Stage-0a: closed bid. Nothing after this is actionable.
    deadline = _deadline_row(bid_parameters or {}, tender)
    if skip and deadline["status"] == FAIL_STATUS:
        return _result_row(**common, requirements=pre + [deadline], exemption_assessment=None, review_flags=_review_flags(pdf_text, profile, [], 0, None),
                           gate_reasons=[], stage2=None, skipped_steps=["exemption_detection"] + _STAGE1_STEPS + _STAGE2_STEPS)

    # Stage-0b: the tender explicitly denies the Startup/MSE relaxation the company relies on.
    context = exemption_context(pdf_text, corrigendum_text, corrigendum_entries, extra_texts, bid_parameters, profile)
    gate_reasons = early_exemption_reasons(context)
    if skip and gate_reasons:
        (startup_rows, startup_out), (mse_rows, mse_out) = context["startup"], context["mse"]
        _, applied = apply_exemption_supersession([], startup_out, mse_out)
        return _result_row(**common, requirements=pre + [deadline] + list(startup_rows) + list(mse_rows), exemption_assessment=_exemption_view(context, applied),
                           review_flags=_review_flags(pdf_text, profile, [], 0, None), gate_reasons=gate_reasons, stage2=None, skipped_steps=_STAGE1_STEPS + _STAGE2_STEPS)

    # Stage-1: hard eligibility criteria (existing checks), then the exemption supersession.
    requirements, requirement_flags = prequalification_rows(full_text, corrigendum_text, bid_parameters, profile, tender)
    base_requirement_count = len(requirements)
    requirements, exemption_assessment = exemption_assessment_for(requirements, pdf_text, corrigendum_text, corrigendum_entries, extra_texts, bid_parameters, profile, context=context)
    requirements = pre + requirements
    stage, _reason = classify_prequalification(requirements, gate_reasons)
    if skip and stage != STAGE_POTENTIAL:
        return _result_row(**common, requirements=requirements, exemption_assessment=exemption_assessment,
                           review_flags=_review_flags(pdf_text, profile, requirement_flags, base_requirement_count, None),
                           gate_reasons=gate_reasons, stage2=None, skipped_steps=list(_STAGE2_STEPS))

    # Stage-2: similarity and scoring; the deep analysis view is built for POTENTIAL tenders only.
    stage2 = _stage2(listing_text, full_text, pdf_text, profile, terms)
    deep = (deep_analysis(tender, bid_parameters or {}, requirements, requirement_flags, corrigendum_entries, stage2, pdf_text, profile, exemption_assessment)
            if stage == STAGE_POTENTIAL else None)
    return _result_row(**common, requirements=requirements, exemption_assessment=exemption_assessment,
                       review_flags=_review_flags(pdf_text, profile, requirement_flags, base_requirement_count, stage2["matched_sector_hints"]),
                       gate_reasons=gate_reasons, stage2=stage2, skipped_steps=[], deep=deep)


def main() -> None:
    profile = load_json(PROFILE_FILE, {})
    if not isinstance(profile, dict) or not profile.get("company_name"):
        raise SystemExit("Company profile missing. Save Company Profile in the dashboard first.")
    data = load_json(TENDERS_FILE, {})
    tenders = tender_records(data)
    if not tenders:
        raise SystemExit("No tender records found. Run tender_scrapper.py first.")

    pdf_texts, pdf_statuses = load_pdf_texts()
    terms = profile_terms(profile_corpus(profile))
    if not terms:
        raise SystemExit("Company profile has too little capability information to compare. Add description, sectors, and capabilities first.")

    corrigenda = load_corrigendum_texts()

    results = []
    for tender in tenders:
        bid = str(tender.get("bid_id") or "").strip()
        entries = corrigenda.get(bid, [])
        corrigendum_text = "\n".join(entry.get("text") or "" for entry in entries).strip()
        bid_parameters = build_bid_parameters(pdf_texts.get(bid, ""), entries)
        results.append(score_tender(tender, pdf_texts.get(bid, ""), pdf_statuses.get(bid, {}), profile, terms, corrigendum_text, bid_parameters, entries))
    results.sort(key=lambda row: row["suitability_score"], reverse=True)

    report = {
        "company_name": profile.get("company_name"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "Hybrid screening: token overlap, sector heuristics, optional TF-IDF/cosine similarity, optional sentence embeddings, and rule-based requirement extraction. Human verification required; not a legal eligibility decision." + PREQUALIFICATION_METHOD,
        "profile_terms_compared": len(terms),
        "tenders_evaluated": len(results),
        "pdfs_with_extractable_text": sum(bool(pdf_texts.get(str(row.get("bid_id") or ""))) for row in results),
        "tenders_with_corrigendum": sum(bool(row["corrigendum"]["available"]) for row in results),
        "tenders_with_bid_parameters": sum(bool(row["bid_parameters"]) for row in results),
        **prequalification_summary(results),
        "results": results,
    }
    temp = OUTPUT_FILE.with_suffix(OUTPUT_FILE.suffix + ".tmp")
    temp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(OUTPUT_FILE)
    print(f"Company: {report['company_name']}")
    print(f"Tenders evaluated: {len(results)}")
    print(f"PDFs with extractable text: {report['pdfs_with_extractable_text']}")
    print("Prequalification: " + ", ".join(f"{stage} {count}" for stage, count in report["prequalification_counts"].items())
          + f" (Stage-2 skipped for non-potential: {report['prefilter_skip_stage2']})")
    print(f"Report saved: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
