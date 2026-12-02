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


def _max_emd(profile: dict[str, Any]) -> float | None:
    """The company's maximum acceptable EMD (0 means a zero EMD is the most it accepts); None when it did not say."""
    value = profile.get("max_emd_inr")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


def _emd_against_maximum(amount: float, maximum: float) -> tuple[str, str]:
    if amount > maximum:
        return "Potentially does not meet", f"EMD {_inr(amount)} exceeds the company's maximum acceptable EMD {_inr(maximum)}."
    return "Potentially meets", f"EMD {_inr(amount)} is within the company's maximum acceptable EMD {_inr(maximum)}."


def _check_deposit(clause: str, profile: dict[str, Any], emd: bool = False) -> tuple[str, str] | None:
    """EMD / performance security amount against the profile's financial capacity (or net worth). For an EMD the company's
    maximum acceptable EMD is used when it has one."""
    if re.search(r"exempt|waive|not\s+required|nil", clause, re.I):
        return None
    required = _amount_inr(clause)
    maximum = _max_emd(profile)
    if emd and required and maximum is not None:
        return _emd_against_maximum(required, maximum)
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
    "earnest_money_deposit": lambda clause, profile: _check_deposit(clause, profile, emd=True),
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
                    row["status"] = "Potentially does not meet"
                    row["reason"] = f"Turnover ₹0 (treated as ₹0 because turnover is not in the company profile); detected threshold approximately ₹{threshold:,.0f}. Verify financial years, average calculation and tender wording."
            else:
                row["reason"] = "Turnover clause detected, but a reliable numeric threshold could not be parsed automatically."
        elif row["category"] == "minimum_experience":
            exp_match = re.search(r"(\d{1,3})\s*(?:years?|yrs?)", clause, re.I)
            if exp_match and isinstance(years, (int, float)) and years > 0:
                required_years = int(exp_match.group(1))
                row["status"] = "Potentially meets" if years >= required_years else "Potentially does not meet"
                row["reason"] = f"Profile lists {years:g} years; clause mentions {required_years} years. Verify whether the tender requires similar-work experience and which period counts."
            elif exp_match:
                row["status"] = "Potentially does not meet"
                row["reason"] = f"Experience 0 years (treated as 0 because experience is not in the company profile); clause mentions {int(exp_match.group(1))} years. Verify whether the tender requires similar-work experience and which period counts."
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


_FACT_KEYS = ("annual_turnover_inr", "turnover_financial_years", "turnover_years_used", "turnover_note", "turnover_unusable_note", "years_experience_note", "net_worth_inr", "max_emd_inr",
              "years_experience", "years_experience_source", "onboarding_mode", "startup_status", "mse_status")


def _with_profile_facts(profile: dict[str, Any]) -> dict[str, Any]:
    """The profile plus the facts computed from its company_profile_v1 block (turnover average, net worth, maximum EMD, years,
    onboarding mode and the separate Startup / MSE status with its basis). A profile without that block is returned unchanged."""
    try:
        import company_profile
        facts = company_profile.facts_from_saved(profile)
    except Exception:
        return profile
    if not facts:
        return profile
    merged = dict(profile)
    for key in _FACT_KEYS:
        if facts.get(key) not in (None, ""):
            merged[key] = facts[key]
    return merged


def _status_text(status: dict[str, Any]) -> str:
    return str(status.get("basis") or "") + (f"; {status['note']}" if status.get("note") else "")


def _company_status(profile: dict[str, Any]) -> dict[str, Any]:
    """Startup / MSE status. A profile with startup_status / mse_status (from its recognition or onboarding mode) uses them, with their
    basis; otherwise MSE / Startup registration is detected in the profile text, ignoring negated mentions."""
    if isinstance(profile.get("startup_status"), dict) or isinstance(profile.get("mse_status"), dict):
        out: dict[str, Any] = {}
        for flag in ("startup", "mse"):
            status = profile.get(flag + "_status") if isinstance(profile.get(flag + "_status"), dict) else {}
            out[flag] = bool(status.get("is"))
            out[flag + "_source"] = _status_text(status) if status.get("is") else None
            out[flag + "_basis"] = status.get("basis")
        out["mode"] = profile.get("onboarding_mode")
        return out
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
                rows.append(_row("gem_minimum_turnover", clause, "Potentially does not meet", f"Turnover ₹0 (treated as ₹0 because turnover is not in the company profile) against ₹{threshold:,.0f}.{extra}"))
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
                rows.append(_row("gem_minimum_experience", clause, "Potentially does not meet", f"Experience 0 years (treated as 0 because experience is not in the company profile) against {threshold:g}."))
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
            # The EMD is compared for every company, Startups and MSEs included: a relaxation of turnover or experience never waives it.
            if amount and _max_emd(profile) is not None:
                emd_status, emd_reason = _emd_against_maximum(amount, _max_emd(profile))
                rows.append(_row("gem_emd", clause, emd_status, emd_reason))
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
                    "prefilter_skip_stage2": True, "oem_authorization_gem_list_mandatory": False,
                    # criteria coverage checks (Stage-1): each *_rejects key can turn a hard failure into "Needs verification"
                    "restricted_participation_rejects": True, "scope_mismatch_rejects": False, "scope_match_high": 0.55, "scope_match_low": 0.30,
                    "manufacturer_only_rejects": True,
                    # matching engine: "openai" (default: the API is tried first; openai_matcher matches tenders that survive Stage-0) or "legacy" (rule-based Stage-1 + similarity Stage-2,
                    # also the automatic fallback when the API cannot be used)
                    "matching_engine": "openai", "openai_model": "gpt-4.1-mini-2025-04-14", "openai_chunk_tokens": 12000,
                    "openai_max_chunks_per_tender": 25, "openai_max_concurrency": 4}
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
    turnover = _profile_amount(profile.get("annual_turnover_inr")) or 0.0  # no usable turnover counts as ₹0
    years = profile.get("years_experience")
    years = float(years) if isinstance(years, (int, float)) and not isinstance(years, bool) and years > 0 else 0.0  # no usable experience counts as 0 years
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
                shown = f"₹{float(relaxed):,.0f} (profile ₹{have:,.0f}{'; treated as ₹0 because turnover is not in the company profile' if scope == 'turnover' and not _profile_amount(profile.get('annual_turnover_inr')) else ''})" if scope == "turnover" else f"{float(relaxed):g} year(s) (profile {have:g})"
                status = "Potentially meets" if ok else "Potentially does not meet"
                reason, action = f"{who} partial relaxation: relaxed {_scope_label(scope)} requirement is {shown};{found} {EXEMPTION_NOTE}", "compared with relaxed value"
        elif kind == "unknown":
            status, reason, action = "Needs verification", f"The {who} exemption of {_scope_label(scope)} is unclear or conflicting in the tender;{found} Verify manually.", "unclear, needs review"
        else:
            how = "the tender states that no relaxation applies" if res.get("denied") else "no relaxation was found in the tender text"
            # No relaxation for this beneficiary: the full requirement applies and is compared in the Stage-0b comparison.
            # (startup_reject_without_exemption / mse_reject_without_exemption no longer have an effect.)
            status = "Needs verification"
            reason = f"{who}: tender gives no {who} relaxation for {_scope_label(scope)} ({how});{found} The full requirement applies and is compared with the profile in the Stage-0b comparison."
            action = f"no {who} relaxation, full requirement compared"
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


def _inr(value: float) -> str:
    """Rupee amount with Indian digit grouping, e.g. ₹75,00,000."""
    digits = f"{abs(float(value)):.0f}"
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ("-" if value < 0 else "") + ",".join(groups + [tail])


def early_requirement_comparison(detection: dict[str, Any], company: dict[str, Any], bid_parameters: dict | None, profile: dict[str, Any]) -> dict[str, Any]:
    """Stage-0b: per criterion (turnover, years of experience) compare the profile with the full requirement, or with the Startup / MSE
    relaxation that applies to THIS company (each beneficiary uses only its own status and its own tender wording).
    A failed comparison is an early rejection. A missing turnover counts as ₹0 and a missing experience as 0 years; unclear relaxation wording never rejects."""
    rows: list[dict[str, Any]] = []
    reasons: list[str] = []
    info: dict[str, Any] = {}
    turnover_known = _profile_amount(profile.get("annual_turnover_inr"))
    years = profile.get("years_experience")
    years = float(years) if isinstance(years, (int, float)) and not isinstance(years, bool) and years > 0 else None
    mode = profile.get("onboarding_mode")
    standing = "; ".join(f"{who} ({_status_text(profile.get(flag + '_status') or {}) or company[flag].get('basis') or 'recorded'})" for flag, who in (("startup", "Startup"), ("mse", "MSE")) if company[flag]["is"])
    company_text = (f"company: {standing}" if standing else f"company: {mode or 'no Startup/MSE status recorded'}; neither Startup nor MSE")
    for scope in ("turnover", "experience"):
        required = _pval(bid_parameters or {}, "bidder_min_avg_turnover" if scope == "turnover" else "years_past_experience")
        entry: dict[str, Any] = {"criterion_present": bool(detection["criteria_present"][scope]), "required_value": required, "compared_value": None,
                                 "effective_required_value": None, "applied": None, "basis": None, "result": "not applicable", "beneficiaries": {}}
        info[scope] = entry
        if not entry["criterion_present"] or not isinstance(required, (int, float)) or isinstance(required, bool) or required <= 0:
            continue
        required = float(required)
        label = "turnover" if scope == "turnover" else "years of experience"
        show = (lambda v: _inr(v)) if scope == "turnover" else (lambda v: f"{v:g} year(s)")
        have = (turnover_known or 0.0) if scope == "turnover" else (years or 0.0)  # a missing value counts as 0
        entry["compared_value"] = have
        note = profile.get("turnover_unusable_note" if scope == "turnover" else "years_experience_note")
        have_text = show(have) + ("" if (turnover_known if scope == "turnover" else years) else f" (treated as {'₹0' if scope == 'turnover' else '0 years'} because {label.replace('years of experience', 'experience')} is not in the company profile" + (f"; {note}" if note else "") + ")")
        waived: list[str] = []
        partial: list[tuple[float, str]] = []
        undecided: list[str] = []
        offered: list[str] = []
        for flag, who in (("startup", "Startup"), ("mse", "MSE")):
            res = detection[flag][scope]
            applies = bool(company[flag]["is"])
            relaxed = res.get("relaxed_turnover_inr") if scope == "turnover" else res.get("relaxed_experience_years")
            entry["beneficiaries"][flag] = {"applies": applies, "tender_offers": res["type"], "required_value": (float(relaxed) if res["type"] == "partial" and relaxed is not None else required),
                                            "compared_value": have, "basis": company[flag].get("basis")}
            if res["type"] in ("complete", "partial"):
                offered.append(f"{who} {res['type']}" + ("" if applies else " (company is not a " + who + ")"))
            if not applies:
                continue
            if res["type"] == "complete":
                waived.append(who)
            elif res["type"] == "partial":
                (partial.append((float(relaxed), who)) if relaxed is not None else undecided.append(who))
            elif res["type"] == "unknown":
                undecided.append(who)
        offered_text = ("tender offers " + ", ".join(offered)) if offered else "the tender offers no Startup/MSE relaxation"
        status = reason = None
        if have >= required:
            status, reason = PASS_STATUS, f"{label.capitalize()} {have_text} meets the full requirement {show(required)}."
        elif waived:
            entry["applied"] = waived
            entry["basis"] = [company["startup" if w == "Startup" else "mse"].get("basis") for w in waived]
            status, reason = PASS_STATUS, f"The {label} criterion is waived for {' + '.join(waived)} ({'; '.join(str(b) for b in entry['basis'])}); required {show(required)}. {EXEMPTION_NOTE}"
        elif partial:
            relaxed_value, who = min(partial)
            entry["applied"], entry["effective_required_value"] = [who], relaxed_value
            entry["basis"] = [company["startup" if who == "Startup" else "mse"].get("basis")]
            if have >= relaxed_value:
                status, reason = PASS_STATUS, f"{label.capitalize()} {have_text} meets the {who} relaxed requirement {show(relaxed_value)} (full requirement {show(required)}; {entry['basis'][0]}). {EXEMPTION_NOTE}"
            else:
                status, reason = FAIL_STATUS, f"{label.capitalize()} {have_text} < {who} relaxed requirement {show(relaxed_value)} (full requirement {show(required)}); {company_text}"
        elif undecided:
            status, reason = "Needs verification", f"The {' / '.join(undecided)} relaxation of {label} is unclear or its value could not be read; verify the tender. Full requirement {show(required)}."
        else:
            entry["effective_required_value"] = required
            status, reason = FAIL_STATUS, f"{label.capitalize()} {have_text} < required {show(required)}; no Startup/MSE relaxation applies ({offered_text}; {company_text})"
        entry["result"] = status
        rows.append(_row(f"stage0b_{scope}", f"Stage-0b {label} comparison (required {show(required)})", status, reason))
        if status == FAIL_STATUS:
            reasons.append(reason)
    return {"rows": rows, "reasons": reasons, "info": info}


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
        for flag in ("startup", "mse"):  # the profile's own status (recognition or onboarding mode) decides, with its basis
            status = profile.get(flag + "_status")
            if isinstance(status, dict):
                company[flag] = {**company[flag], "is": bool(status.get("is")), "basis": status.get("basis"),
                                 "evidence": [_status_text(status)] if status.get("is") else []}
                if status.get("note") and flag == "mse" and not status.get("is"):
                    company[flag].setdefault("notes", []).append(status["note"])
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
        try:
            early = early_requirement_comparison(detection, company, bid_parameters, profile)
        except Exception as exc:  # the comparison must never stop the run
            early = {"rows": [], "reasons": [], "info": {}, "error": f"{type(exc).__name__}: {exc}"}
        return {"policy": policy, "company": company, "detection": detection, "criteria_basis": criteria_basis, "startup": startup, "mse": mse, "early": early,
                "onboarding_mode": profile.get("onboarding_mode")}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def _exemption_view(context: dict[str, Any], applied: list[dict[str, Any]]) -> dict[str, Any]:
    detection, policy = context["detection"], context["policy"]

    def view(flag: str, out: dict[str, Any]) -> dict[str, Any]:
        data: dict[str, Any] = {"company_is": out["company_is"], "applies": out["company_is"], "status": out["status"], "basis": context["company"][flag].get("basis")}
        for scope in ("turnover", "experience"):
            res = detection[flag][scope]
            mine = (context.get("early", {}).get("info", {}).get(scope, {}).get("beneficiaries", {}) or {}).get(flag, {})
            data[scope] = {**{k: res.get(k) for k in ("type", "denied", "relaxed_turnover_inr", "relaxed_experience_years", "source", "confidence", "note")},
                           "evidence": (res.get("evidence") or [])[:3], "criterion_present": out["scopes"][scope]["criterion_present"],
                           "action": out["scopes"][scope]["action"], "row_status": out["scopes"][scope]["status"],
                           "required_value": mine.get("required_value"), "compared_value": mine.get("compared_value"), "basis": mine.get("basis")}
        return data
    return {"company_status": context["company"], "onboarding_mode": context.get("onboarding_mode"), "startup": view("startup", context["startup"][1]), "mse": view("mse", context["mse"][1]), "applied": applied,
            "conflicts": detection.get("conflicts", []), "criteria_present": detection.get("criteria_present"), "criteria_basis": context["criteria_basis"], "method": detection.get("method"),
            "early_comparison": context.get("early", {}).get("info"),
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
        return updated + list(startup_rows) + list(mse_rows) + list(context.get("early", {}).get("rows") or []), _exemption_view(context, applied)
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
    "stage0b_turnover": ("Turnover matched (early check)", "Minimum turnover not met"),
    "stage0b_experience": ("Experience matched (early check)", "Minimum experience not met"),
    "minimum_experience": ("Experience matched", "Minimum experience not met"),
    "gem_minimum_experience": ("Experience matched", "Minimum experience not met"),
    "prior_similar_work": ("Similar work experience matched", "Similar work experience not met"),
    "gem_similar_services": ("Similar work experience matched", "Similar work experience not met"),
    "earnest_money_deposit": ("EMD / financial capacity matched", "Financial capacity below EMD"),
    "gem_emd": ("EMD within the acceptable limit / financial capacity", "EMD above the acceptable limit or financial capacity"),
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
    "restricted_participation": ("Invitation / enlistment requirement matched", "Invitation-only tender: not enlisted"),
    "scope_match": ("Tender scope matches company capabilities", "Tender scope does not match company capabilities"),
    "manufacturer_only": ("Manufacturer / OEM status shown", "Only manufacturers / OEMs may bid"),
    "experience_client_type": ("Govt / PSU client experience matched", "Govt / PSU client experience not shown"),
    "policy_applicability": ("Policy benefit applies", "Policy not applicable"),
    "mandatory_compliance": ("Mandatory declaration provided", "Mandatory declaration missing"),
    "startup_relaxation": ("Startup relaxation applies", "Startup relaxation not available"),
    "mse_relaxation": ("MSE relaxation applies", "MSE relaxation not available"),
    "other_condition": ("Other condition met", "Other condition not met"),
}
_STAGE0B_ROWS = {"stage0b_turnover", "stage0b_experience"}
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
    "restricted_participation": "Invitation / enlistment to confirm", "scope_match": "Tender scope vs company capabilities to verify",
    "manufacturer_only": "OEM / manufacturer status to confirm", "experience_client_type": "Govt / PSU client experience to verify",
    "policy_applicability": "Policy applicability to verify", "policy_applicability_conflict": "Policy applicability conflicts with the early check",
    "mandatory_compliance": "Mandatory declaration / compliance item to prepare",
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


def rejection_info_rows(bid_parameters: dict | None, profile: dict[str, Any], tender: dict[str, Any] | None) -> list[dict[str, Any]]:
    """For a tender rejected early: the other bid-sheet comparisons (EMD against the company's maximum, ePBG, similar services, location, ...) shown
    for information. They never change the stage or its reason (the early rejection comes first); turnover and experience are already in the Stage-0b rows."""
    try:
        skip = {"gem_bid_deadline", "gem_minimum_turnover", "gem_minimum_experience"}
        return [{**row, "informational": True} for row in structured_checks(bid_parameters, profile, tender) if row.get("category") not in skip]
    except Exception:
        return []


def early_exemption_reasons(context: dict[str, Any] | None) -> list[str]:
    """Stage-0b: reasons to reject early = the profile fails the full requirement, or the relaxed requirement of a Startup / MSE
    status the company really has. Missing experience or unclear relaxation wording never rejects; a missing turnover counts as ₹0."""
    if not context or "error" in context:
        return []
    return list((context.get("early") or {}).get("reasons") or [])


# ---------------------------------------------------------------------------
# Criteria coverage (Stage-1 only): criteria the older checks did not look at. Each check is failure-isolated,
# never reads or feeds the Stage-0 exemption detector, and writes "Potentially does not meet" only when the tender
# wording is explicit AND the profile clearly lacks what is required (its own matching_policy.json key can switch
# that off). Rules depend on wording and profile fields only, never on a particular company or tender.
# ---------------------------------------------------------------------------
_PAGE_FOOTER = re.compile(r"^\s*Page\s+(\d+)\s+of\s+\d+", re.I | re.M)
_PAGE_MARK = re.compile(r"^\s*-{2,}\s*PAGE\s+(\d+)\s*-{2,}\s*$", re.I | re.M)


def _page_at(text: str, pos: int) -> int | None:
    """Page number of a position: the next 'Page n of N' footer, else the last '--- PAGE n ---' marker before it."""
    footer = _PAGE_FOOTER.search(text, pos)
    if footer:
        return int(footer.group(1))
    marks = [int(m.group(1)) for m in _PAGE_MARK.finditer(text, 0, pos)]
    return marks[-1] if marks else None


def _locate(ctx: dict[str, Any], pos: int, end: int, limit: int = 220) -> str:
    """'"<quoted text>" (bid document p.N | corrigendum)' for a span of the combined bid + corrigendum text."""
    text = ctx["text"]
    quote = re.sub(r"\s+", " ", text[pos:end]).strip()[:limit]
    if pos >= ctx["corr_at"]:
        return f'"{quote}" (corrigendum)'
    page = _page_at(text, pos)
    return f'"{quote}" (bid document' + (f" p.{page})" if page else ")")


def _profile_blob(profile: dict[str, Any], keys: tuple[str, ...]) -> list[tuple[str, str]]:
    return [(key, clean_text(profile.get(key))) for key in keys if clean_text(profile.get(key)).strip()]


# --- 2.1 restricted participation: invitation-only / limited / enlisted-vendor bidding
_RP_EXPLICIT = [
    re.compile(r"(?i:only)\s+(?:(?i:those|the)\s+)(?:\w+\s+){0,2}?(?i:suppliers?|vendors?|bidders?|contractors?|firms?|parties)\s+(?i:who|which|that|whom)\b"
               r"[^.]{0,200}?\b(?i:intimated|invited|enlisted|empanel+ed|short-?listed)\b[^.]{0,200}?\b(?i:eligible|allowed|permitted|entitled)\b"),
    re.compile(r"(?i:bids?\s+(?:received\s+)?from\s+any\s+other\s+(?:suppliers?|vendors?|bidders?|parties))\b[^.]{0,120}?"
               r"(?i:shall\s+not\s+be\s+(?:considered|accepted|entertained)|(?:shall\s+be\s+)?rejected)"),
    re.compile(r"(?i:only\s+(?:the\s+)?(?:registered|empanel+ed|enlisted|pre-?qualified|listed)\s+(?:\w+\s+){0,2}?(?:vendors?|suppliers?|contractors?|bidders?|firms?)\s+(?:of|with|by)\s+)"
               r"([A-Z][\w&.-]*(?:\s+[A-Z][\w&.-]*){0,3})"),
    re.compile(r"(?i:open\s+only\s+to)\s+([^.\n]{3,100})"),
]
_RP_IMPLICIT = [
    re.compile(r"(?i:limited\s+(?:tender\s+enquir\w+|bidding|tender\b))"),
    re.compile(r"(?i:(?:only|limited\s+to)\s+(?:the\s+)?(?:registered|enlisted|empanel+ed)\s+(?:\w+\s+){0,2}?(?:vendors?|suppliers?|bidders?))\b"),
]
_RP_ORG = re.compile(r"\b([A-Z]{2,}[A-Za-z]*)\s+(?:e-?mail|enlisted|empanel+ed|suppliers?|vendors?|approved|registered)\b")
_RP_ORG_STOP = {"GEM", "THE", "AND", "FOR", "ONLY", "ANY", "ALL", "NOT", "PDF", "GST", "MSE", "OEM", "INR"}
_ENLIST_RE = re.compile(r"enlist\w*|empanel+\w*|vendor\s+(?:registration|code|list)|registered\s+vendor|approved\s+(?:vendor|supplier)|supplier\s+registration", re.I)


def _restricted_orgs(clause: str, context: str) -> list[str]:
    orgs: list[str] = []
    for source in (clause, context):
        for match in _RP_ORG.finditer(source):
            name = match.group(1)
            if name.upper() not in _RP_ORG_STOP and name not in orgs:
                orgs.append(name)
    return orgs


def _enlistment_evidence(profile: dict[str, Any], orgs: list[str]) -> str | None:
    """Profile text recording enlistment / empanelment / vendor registration (with one of ``orgs`` when any are named)."""
    for key, text in _profile_blob(profile, ("licenses_approvals", "custom_fields_text", "custom_fields", "description", "certifications")):
        for match in _ENLIST_RE.finditer(text):
            if _NEGATION_RE.search(text[max(0, match.start() - 30):match.start()]):
                continue
            window = text[max(0, match.start() - 80):match.end() + 80]
            if not orgs or any(re.search(r"\b" + re.escape(org) + r"\b", window, re.I) for org in orgs):
                return f"{key}: {re.sub(chr(32) + '+', ' ', window.strip())[:120]}"
    return None


def _check_restricted_participation(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    text, profile, policy = ctx["text"], ctx["profile"], ctx["policy"]
    hits = [(m, True) for rx in _RP_EXPLICIT for m in rx.finditer(text)]
    hits.sort(key=lambda h: h[0].start())
    if not hits:
        hits = [(m, False) for rx in _RP_IMPLICIT for m in rx.finditer(text)]
        hits.sort(key=lambda h: h[0].start())
    if not hits:
        return []
    match, explicit = hits[0]
    start, end = match.start(), match.end()
    if explicit:  # widen to the neighbouring explicit sentences so one row quotes the whole restriction
        end = max(m.end() for m, _ in hits if m.start() - end < 400) if len(hits) > 1 else end
    clause = _locate(ctx, start, end, 260)
    context = re.sub(r"\s+", " ", text[max(0, start - 300):end + 300])
    orgs = _restricted_orgs(re.sub(r"\s+", " ", text[start:end]), context)
    org = orgs[0] if orgs else "the issuing organisation"
    held = _enlistment_evidence(profile, orgs)
    if not explicit:
        return [_row("restricted_participation", clause, "Needs verification",
                     "The tender mentions limited / registered-vendor bidding but the wording does not clearly bar other bidders; confirm from the tender whether an invitation or enlistment with "
                     + org + " is required.")]
    if held:
        return [_row("restricted_participation", clause, "Needs verification",
                     f"Invitation-only tender: only suppliers invited/enlisted by {org} may bid. The profile mentions enlistment ({held}); confirm you were invited for this enquiry.")]
    reason = f"Invitation-only tender: only suppliers invited/enlisted by {org} may bid; the profile shows no enlistment with {org} (licenses_approvals, custom_fields, description, certifications)."
    if not policy.get("restricted_participation_rejects", True):
        return [_row("restricted_participation", clause, "Needs verification", reason + " Rejection is switched off by the restricted_participation_rejects policy.")]
    return [_row("restricted_participation", clause, FAIL_STATUS, reason)]


# --- 2.2 scope match: the tender's product/service scope against the company's capabilities
_SCOPE_PARAM_KEYS = ("item_category", "primary_product_category", "similar_category", "gail_product_category", "gail_tender_category")
_SCOPE_SECTION = re.compile(r"(?im)^[ \t]*(?:\d+(?:\.\d+)*[.)]?[ \t]*)?scope\s+of\s+(?:work|supply|services?)\b[^\n]*\n+")
_SECTOR_DETAIL_SKIP = {"delivery_models", "support_sla", "supply_capacity", "warranty_service", "inventory_facilities", "authorization_documents", "team_roles"}
_PHRASE_EMBEDDINGS: dict[tuple[str, ...], Any] = {}


def tender_scope_text(params: dict[str, Any], tender: dict[str, Any], text: str) -> tuple[str, str]:
    """The tender's scope as (item/category labels, start of a Scope of Work/Supply section): the listing item description
    plus bid-sheet / GAIL category fields, and about 600 characters after the first Scope heading."""
    parts: list[str] = []
    item = clean_text(tender.get("item_description")).strip()
    if item:
        parts.append(item)
    for key in _SCOPE_PARAM_KEYS:
        value = _pval(params, key)
        if value not in (None, "", [], {}) and clean_text(value).strip() and clean_text(value).strip() not in parts:
            parts.append(clean_text(value).strip())
    section = _SCOPE_SECTION.search(text)
    snippet = re.sub(r"\s+", " ", text[section.end():section.end() + 600]).strip() if section else ""
    return " | ".join(parts), (snippet if len(snippet) >= 40 else "")


def past_work_types(profile: dict[str, Any]) -> list[tuple[str, int]]:
    """Service types derived from the company's completed projects and stored in the profile (company_profile_v1.company.experience.service_types)."""
    block = profile.get("company_profile_v1") if isinstance(profile.get("company_profile_v1"), dict) else {}
    company = block.get("company") if isinstance(block.get("company"), dict) else {}
    experience = company.get("experience") if isinstance(company.get("experience"), dict) else {}
    out: list[tuple[str, int]] = []
    for row in experience.get("service_types") if isinstance(experience.get("service_types"), list) else []:
        label = re.sub(r"\s+", " ", clean_text(row.get("label"))).strip() if isinstance(row, dict) else ""
        count = row.get("project_count") if isinstance(row, dict) else None
        if len(label) >= 3:
            out.append((label[:200], count if isinstance(count, int) and not isinstance(count, bool) and count > 0 else 1))
    return out


def profile_capability_phrases(profile: dict[str, Any]) -> list[str]:
    """Capability phrases: description (split on lines, commas and sentences), business sectors and sector detail values."""
    raw: list[str] = []

    def add(value: Any) -> None:
        if isinstance(value, (list, tuple)):
            for item in value:
                add(item)
            return
        for piece in re.split(r"[\n;,]+|(?<=[.!?])\s+", clean_text(value)):
            piece = re.sub(r"\s+", " ", piece).strip(" -:.\t")
            if len(piece) >= 3 and not _NONE_VALUE.fullmatch(piece):
                raw.append(piece[:200])
    add(profile.get("description"))
    add(profile.get("business_sectors"))
    details = profile.get("sector_details")
    for sector_detail in (details.values() if isinstance(details, dict) else []):
        for key, value in (sector_detail.items() if isinstance(sector_detail, dict) else []):
            if key not in _SECTOR_DETAIL_SKIP:
                add(value)
    base = list(dict.fromkeys(raw))[:60]
    return base + [label for label, _ in past_work_types(profile) if label not in base]  # past-work service types come after the profile text


def _phrase_in_scope(phrase: str, scope: str, scope_tokens: set[str]) -> bool:
    tokens = tokenize(phrase)
    if not tokens or len(re.sub(r"\W", "", phrase)) < 3:
        return False
    if re.search(r"(?<![A-Za-z0-9])" + re.escape(phrase.casefold()) + r"(?![A-Za-z0-9])", scope.casefold()):
        return True
    # all tokens of a multi-word phrase; a phrase that reduces to one token (e.g. "Software Services") must appear whole
    return len(set(tokens)) >= 2 and set(tokens) <= scope_tokens


def _check_scope_match(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    labels, section = tender_scope_text(ctx["params"], ctx["tender"], ctx["text"])
    if not (labels.strip() or section):
        return []
    profile, policy = ctx["profile"], ctx["policy"]
    # Phrase hits look at the labels and the Scope section; the semantic comparison uses the labels (the section is often
    # boilerplate) and falls back to the section only when the tender has no item/category labels.
    scope = " | ".join(x for x in (labels, section) if x)
    semantic_text = labels or section
    label = labels[:160] or section[:160]
    clause = f'Tender scope: "{(labels or section)[:240]}" (' + ("listing / bid sheet" if labels else "Scope section of the bid document") + ")"
    phrases = profile_capability_phrases(profile)
    past = dict(past_work_types(profile))
    source = lambda phrase: f" (a past-work service type from {past[phrase]} completed project(s))" if phrase in past else ""  # noqa: E731
    if not phrases:
        return [_row("scope_match", clause, "Needs verification", "The company profile has no capability text (description, business sectors, sector details) to compare with the tender scope.")]
    scope_tokens = set(tokenize(scope))
    limits = [p for p in (re.sub(r"\s+", " ", x).strip() for x in re.split(r"[\n;]+", clean_text(profile.get("known_limitations")))) if p and not _NONE_VALUE.fullmatch(p)]
    limit_hit = next((p for p in limits if _phrase_in_scope(p, scope, scope_tokens)), None)
    note = f" The profile's known limitation '{limit_hit[:80]}' touches this scope, so verify it." if limit_hit else ""
    hit = next((p for p in phrases if _phrase_in_scope(p, scope, scope_tokens)), None)
    label_hit = next((p for p in phrases if _phrase_in_scope(p, labels, set(tokenize(labels)))), None) if labels else None
    model = _exemption_model()
    if model is None:
        if hit:
            return [_row("scope_match", clause, "Needs verification" if limit_hit else PASS_STATUS, f"The tender scope mentions the company capability '{hit}'{source(hit)} (profile description / sectors / sector details).{note}")]
        return [_row("scope_match", clause, "Needs verification", "No capability phrase appears in the tender scope and the semantic model is unavailable, so the scope could not be compared." + note)]
    # The item description is compared by meaning: the whole text and each of its parts (item descriptions often list several
    # items) against every capability phrase; the best pair decides. A literal phrase hit only supports it.
    import numpy as np
    key = tuple(phrases)
    if key not in _PHRASE_EMBEDDINGS:
        _PHRASE_EMBEDDINGS[key] = model.encode(list(key), normalize_embeddings=True)
    parts = [semantic_text[:1500]] + [x for x in dict.fromkeys(re.sub(r"\s+", " ", y).strip() for y in re.split(r"[|;,\n]+", semantic_text[:1500])) if len(x) >= 3][:12]
    matrix = np.dot(_PHRASE_EMBEDDINGS[key], model.encode(parts, normalize_embeddings=True).T)
    sims = matrix.max(axis=1)
    order = np.argsort(-sims)
    best, top = float(sims[order[0]]), [phrases[i] for i in order[:3]]
    matched_part = parts[int(matrix[order[0]].argmax())]
    high, low = float(policy.get("scope_match_high", 0.55)), float(policy.get("scope_match_low", 0.30))
    if best >= high:
        return [_row("scope_match", clause, "Needs verification" if limit_hit else PASS_STATUS, f"The tender item '{matched_part[:120]}' is close in meaning to the company capability '{top[0]}'{source(top[0])} (semantic similarity {best:.2f} >= {high:g}).{note}")]
    if hit and best > low:
        return [_row("scope_match", clause, "Needs verification" if limit_hit else PASS_STATUS, f"The tender scope mentions the company capability '{hit}'{source(hit)} (profile description / sectors / sector details); semantic similarity {best:.2f}.{note}")]
    categories = [str(c).strip() for c in (_pval(ctx["params"], "gemarpts_result_categories") or []) if str(c).strip()][:12]
    if categories:  # GeMARPTS result categories (portal-generated) can only lift a row that did not already meet; they never lower or reject it
        gem_matrix = np.dot(_PHRASE_EMBEDDINGS[key], model.encode(categories, normalize_embeddings=True).T)
        gem_best = float(gem_matrix.max())
        if gem_best >= high:
            pair = np.unravel_index(int(gem_matrix.argmax()), gem_matrix.shape)
            return [_row("scope_match", clause, "Needs verification" if limit_hit else PASS_STATUS, f"The tender item text alone gave similarity {best:.2f} (< {high:g}), but the GeMARPTS result category '{categories[int(pair[1])][:120]}' on the bid document is close in meaning to the company capability '{phrases[int(pair[0])]}'{source(phrases[int(pair[0])])} (semantic similarity {gem_best:.2f} >= {high:g}); GeMARPTS is supporting evidence only.{note}")]
    if best <= low:
        reason = f"Tender scope '{label}' does not match the company's capabilities ({', '.join(top)}); best semantic similarity {best:.2f} <= {low:g}." + (f" The words of '{label_hit}' appear in the item text but its meaning does not match." if label_hit else "")
        if not policy.get("scope_mismatch_rejects", False):
            return [_row("scope_match", clause, "Needs verification", reason + " Rejection is switched off by the scope_mismatch_rejects policy." + note)]
        return [_row("scope_match", clause, FAIL_STATUS, reason + note)]
    return [_row("scope_match", clause, "Needs verification", f"Tender scope '{label}' only partly resembles the company's capabilities ({', '.join(top)}); best similarity {best:.2f} (between {low:g} and {high:g}).{note}")]


# --- 2.3 manufacturer only: "only the OEM / manufacturer may bid"
_MFR = r"(?:OEMs?|original\s+equipment\s+manufacturers?|manufacturers?)"
_NON_MFR = r"(?:resellers?|traders?|dealers?|distributors?|stockists?|agents?|channel\s+partners?|system\s+integrators?)"
_MO_EXPLICIT = [
    re.compile(r"(?i:\bonly\s+(?:the\s+)?)" + _MFR + r"\s+(?i:are|is|shall\s+be|will\s+be)\s+(?i:eligible|allowed|permitted)"),
    re.compile(r"(?i:\b(?:bidders?|bids?|offers?|suppliers?|tenderers?)\s+(?:must|shall|should|has\s+to|have\s+to|need\s+to)\s+be\s+(?:the\s+|an?\s+)?(?:original\s+equipment\s+manufacturers?|OEMs?|manufacturers?)\b)"),
    re.compile(r"(?i:\b" + _NON_MFR + r"(?:\s*(?:/|,|and|or)\s*" + _NON_MFR + r")*\s+(?:are|is|shall\s+be)\s+not\s+(?:to\s+be\s+)?(?:allowed|permitted|eligible|entertained|accepted)\b)"),
    re.compile(r"(?i:\bbids?\s+(?:from|of|by)\s+(?:the\s+)?" + _NON_MFR + r"(?:\s*(?:/|,|and|or)\s*" + _NON_MFR + r")*[^.]{0,40}?\bshall\s+not\s+be\s+(?:considered|accepted|entertained))"),
]
# A sentence about purchase preference / MSE / policy benefits limits the benefit, not who may participate.
_MO_PREFERENCE = re.compile(r"preference|\bMSEs?\b|\bMSMEs?\b|Udyam|\bPPP\b|\bbenefits?\b|incentive|exempt|\bClass[\s-]*[I1]+\b|local\s+content|purchase\s+policy|price\s+(?:match|discount)", re.I)
# "Bidder should be a Manufacturer / Authorized Distributor / Dealer ..." or "manufacturer of the product or an authorized dealer"
# lists alternatives, so it does not restrict bidding to manufacturers. Looked for in the rest of the same sentence.
_MO_ALTERNATIVE = re.compile(r"authori[sz]ed|distributors?|dealers?|stockists?|stockiest|traders?|resellers?|agency|agent|subsidiary|brand\s+owner|suppliers?|partners?|importers?|associates?|channel|service\s+providers?|system\s+integrators?", re.I)
_MO_NEGATED_TAIL = re.compile(r"\b(?:not|no|nor|except|excluding|excluded|never|neither)\b", re.I)


def _has_alternative_roles(text: str, end: int) -> bool:
    tail = re.split(r"\.\s|\n\s*\n", text[end:end + 300], maxsplit=1)[0]
    return bool(_MO_ALTERNATIVE.search(tail)) and not _MO_NEGATED_TAIL.search(tail)


_MFR_EVIDENCE = re.compile(r"manufactur|\bOEM\b|original\s+equipment|own\s+(?:products?|brand|make|manufactur\w*)|in-?house\s+(?:products?|manufactur\w*)|\bfabricat", re.I)


def _sentence_around(text: str, start: int, end: int) -> tuple[int, int]:
    left = max(text.rfind(".", 0, start), text.rfind("\n\n", 0, start))
    rights = [x for x in (text.find(".", end), text.find("\n\n", end)) if x != -1]
    return (left + 1 if left != -1 else max(0, start - 200)), (min(rights) + 1 if rights else min(len(text), end + 200))


def profile_manufacturing_evidence(profile: dict[str, Any]) -> str | None:
    """Profile text showing the company makes its own products (sectors, description, dealer status / brands)."""
    sources: list[tuple[str, str]] = [("business_sectors", clean_text(profile.get("business_sectors"))), ("description", clean_text(profile.get("description")))]
    details = profile.get("sector_details")
    for sector, detail in (details.items() if isinstance(details, dict) else []):
        if isinstance(detail, dict):
            for key in ("dealer_status", "brands_makes", "manufacturing_capabilities", "production_capacity", "product_standards"):
                sources.append((f"sector_details.{sector}.{key}", clean_text(detail.get(key))))
    for name, text in sources:
        for match in _MFR_EVIDENCE.finditer(text):
            if not _NEGATION_RE.search(text[max(0, match.start() - 30):match.start()]):
                return f"{name}: {re.sub(chr(32) + '+', ' ', text[max(0, match.start() - 30):match.end() + 40]).strip()}"
    return None


def _check_manufacturer_only(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    text, profile, policy = ctx["text"], ctx["profile"], ctx["policy"]
    found: list[tuple[int, int, str]] = []
    for rx in _MO_EXPLICIT:
        for match in rx.finditer(text):
            left, right = _sentence_around(text, match.start(), match.end())
            sentence = text[left:right]
            if _MO_PREFERENCE.search(sentence) or _MO_PREFERENCE.search(text[max(0, match.start() - 300):match.start()]):
                continue  # restricts a preference or benefit, not participation
            if _has_alternative_roles(text, match.end()):
                continue  # other roles (authorized dealer, trader, ...) are allowed as well
            found.append((match.start(), match.end(), sentence))
    if not found:
        return []
    start, end, sentence = min(found)
    clause = _locate(ctx, start, end, 240)
    conditional = _CONDITIONAL_WORDS.search(sentence)
    evidence = profile_manufacturing_evidence(profile)
    if conditional:
        return [_row("manufacturer_only", clause, "Needs verification", f"The tender restricts bidding to manufacturers/OEMs but the wording is conditional ('{conditional.group(0).strip()}'); verify whether it applies to this bid.")]
    if evidence:
        return [_row("manufacturer_only", clause, "Needs verification", f"The tender allows only the OEM / manufacturer to bid. The profile shows manufacturing ({evidence}); verify the offered product is the company's own.")]
    reason = "The tender allows only the OEM / manufacturer to bid; the profile shows no manufacturing or own-product evidence (business_sectors, description, sector_details dealer_status / brands_makes)."
    if not policy.get("manufacturer_only_rejects", True):
        return [_row("manufacturer_only", clause, "Needs verification", reason + " Rejection is switched off by the manufacturer_only_rejects policy.")]
    return [_row("manufacturer_only", clause, FAIL_STATUS, reason)]


# --- 2.4 experience must be with a particular client type (Central / State Govt, PSU)
_ECT_CLAUSE = re.compile(r"(?i:experience)[^.]{0,160}?\b(?i:central|state|govt\.?|government|PSUs?|public\s+sector)\b[^.]{0,80}?(?i:organi[sz]ations?|PSUs?|departments?|undertakings?|entit(?:y|ies)|bod(?:y|ies))")
_GOVT_CLIENT = re.compile(r"\bgovern\w*|\bgovt\b|\bPSUs?\b|ministry|department|public\s+sector|municipal\w*|panchayat|\bauthority\b|\bboard\b|\bcommission\b|\bcorporation\b|\bnagar\s+nigam\b|army|navy|air\s*force|police|railways?|\bdefen[cs]e\b|\bstate\s+of\b", re.I)


def _check_experience_client_type(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    match = _ECT_CLAUSE.search(ctx["text"])
    if not match:
        return []
    clause = _locate(ctx, match.start(), match.end(), 240)
    projects = clean_text(ctx["profile"].get("completed_projects"))
    clients = [c.strip() for c in re.findall(r"\bClient\s*:\s*([^\n;|]+)", projects, re.I) if c.strip()]
    if not clients:
        why = "no completed projects are listed" if _NONE_VALUE.fullmatch(projects) else "the completed projects have no 'Client:' entries"
        return [_row("experience_client_type", clause, "Needs verification",
                     f"The tender wants experience with Central/State Govt or PSU clients; {why} in the profile (completed_projects), so it could not be compared. The similar-services checks judge the missing-projects case.")]
    govt = [c for c in clients if _GOVT_CLIENT.search(c)]
    if govt:
        return [_row("experience_client_type", clause, PASS_STATUS, f"The profile lists a Govt/PSU-type client: {govt[0][:80]} (completed_projects). Verify the work order and that the work is similar.")]
    return [_row("experience_client_type", clause, "Needs verification",
                 "Experience must be with Govt/PSU clients; none of the listed clients appears to be (" + ", ".join(c[:40] for c in clients[:4]) + "). Verify the client type of each completed project.")]


# --- 2.5 policy applicability: "Applicable / Not applicable" lines and tick-box tables (informational, never hard)
# (key, label shown, regex that ends where the value starts). These rows never feed the Stage-0 exemption detector.
_POLICY_LABELS = [
    ("mii", "PPP-MII (Make in India) preference", re.compile(r"\(PPP-?MII\)\s*Policy\s*:?|PPP-?MII\)?\s*Policy\s*:?", re.I)),
    ("mse_pp", "MSE (PPP-2012) purchase preference", re.compile(r"MSE\s*\(PPP-?2012\)\s*Purchase\s+Preference\s*:?", re.I)),
    ("dpiit", "DPIIT policy", re.compile(r"DPIIT\s+Policy\s*:?", re.I)),
    ("startup", "Startup provisions", re.compile(r"Applicability\s+of\s+provisions\s+relating\s+to\s+Startups\s*:?", re.I)),
    ("emd", "EMD / bid security", re.compile(r"(?:BID\s+SECURITY\s*/\s*)?EARNEST\s+MONEY\s+DEPOSIT\s*\(EMD\)", re.I)),
    ("integrity_pact", "Integrity Pact", re.compile(r"Integrity\s+Pact\s+(?:is\s+)?(?=NOT\s+APPLICABLE|APPLICABLE)", re.I)),
    ("tender_fee", "Tender fee", re.compile(r"Tender\s+Fee\b[ \t]*", re.I)),
]
_APPL_SAME_LINE = re.compile(r"[\s:\-\u2013\u2014(\[]*(NOT\s+APPLICABLE|APPLICABLE)\b", re.I)
_APPL_OPTION_LINE = re.compile(r"^[ \t]*(NOT\s+APPLICABLE|APPLICABLE)[ \t.]*$", re.I)


def _applicability_after(text: str, end: int) -> tuple[str, int] | None:
    """('yes' | 'no' | 'tickbox', end of the value) for the text after a policy label, or None when no value is stated.
    A value on the same line decides; option lines on the next lines decide only when exactly one option is listed."""
    line_end = text.find("\n", end)
    line_end = len(text) if line_end == -1 else line_end
    same = _APPL_SAME_LINE.match(text[end:min(line_end, end + 70)])
    if same:
        return ("no" if same.group(1).upper().startswith("NOT") else "yes"), end + same.end()
    options: list[str] = []
    stop = line_end
    seen = 0
    for line in text[line_end:line_end + 300].split("\n")[1:]:
        stop += len(line) + 1
        if not line.strip():
            continue
        seen += 1
        option = _APPL_OPTION_LINE.match(line)
        if not option:
            break
        options.append("no" if option.group(1).upper().startswith("NOT") else "yes")
        if seen >= 4:
            break
    if not options:
        return None
    return (options[0] if len(set(options)) == 1 else "tickbox"), stop


def _check_policy_applicability(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    text, params, profile = ctx["text"], ctx["params"], ctx["profile"]
    status = _company_status(profile)
    rows: list[dict[str, Any]] = []
    startup_applicable: tuple[str, str] | None = None
    for key, label, rx in _POLICY_LABELS:
        if key == "mse_pp" and _pval(params, "mse_purchase_preference") is not None:
            continue  # the GeM bid sheet already has a gem_mse_purchase_preference row
        if key == "mii" and (_pval(params, "mii_compliance") is not None or _pval(params, "mii_purchase_preference") is not None):
            continue  # covered by gem_mii_local_content
        seen: dict[int, tuple[str, int, int]] = {}
        for match in rx.finditer(text):
            read = _applicability_after(text, match.end())
            if read:
                seen.setdefault(match.start(), (read[0], match.start(), read[1]))
        decided = [v for v in seen.values() if v[0] in ("yes", "no")]
        values = {v[0] for v in decided}
        if len(values) > 1:
            first = decided[0]
            rows.append(_row("policy_applicability", f"{label}: conflicting statements {_locate(ctx, first[1], first[2], 120)}", "Needs verification",
                             f"The document states the {label} as both Applicable and Not applicable in different places; verify which one governs."))
            continue
        if decided:
            value, start, end = decided[0]
            word = "Applicable" if value == "yes" else "Not applicable"
            clause = f"{label}: {word} {_locate(ctx, start, end, 130)}"
            benefit, why = False, ""
            if key == "mse_pp" and value == "yes":
                benefit = status["mse"]
                why = f"the profile shows MSE registration ({status['mse_source']})" if benefit else "the profile does not show MSE registration, so the preference may not apply"
            elif key in ("startup", "dpiit") and value == "yes":
                benefit = status["startup"]
                why = f"the profile shows Startup registration ({status['startup_source']})" if benefit else "the profile does not show a Startup registration"
            elif key in ("emd", "tender_fee") and value == "no":
                benefit, why = True, "nothing to pay or submit under this heading"
            else:
                why = "informational: it does not change eligibility by itself" + ("; local-content status is not captured in the profile" if key == "mii" else "")
            rows.append(_row("policy_applicability", clause, PASS_STATUS if benefit else "Needs verification",
                             f"{label} is stated as {word} in the tender document; {why}. Informational only: it does not affect the Startup/MSE exemption gate."))
            if key in ("startup", "dpiit") and value == "yes":
                startup_applicable = (label, clause)
        elif seen:
            start = next(iter(seen.values()))[1]
            page = _page_at(text, start)
            rows.append(_row("policy_applicability", f"{label}: Applicable / Not applicable tick-box {_locate(ctx, start, start + 60, 80)}", "Needs verification",
                             "Tick-box table: the extracted text does not show which option is ticked, so check " + (f"page {page}" if page else "the document") + " visually."))
    gate = " ".join(ctx.get("gate_reasons") or [])
    if startup_applicable and re.search(r"Startup", gate):
        rows.append(_row("policy_applicability_conflict", startup_applicable[1], "Needs verification",
                         f"{startup_applicable[0]} reads Applicable, but the early exemption check concluded '{gate}'. Verify the Startup relaxation wording in the tender."))
    return rows


# --- 2.6 mandatory declarations and compliance checklist (one row per item found; always "Needs verification" unless the profile provides it)
_MC_NEAR = re.compile(r"declar\w*|undertak\w*|certif\w*|affidavit|self[- ]?|\bnot\b", re.I)
_GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
# (item, regex, needs a declaration-type word within 200 characters)
_MANDATORY_ITEMS: list[tuple[str, re.Pattern, bool]] = [
    ("Land-border country declaration", re.compile(r"land\s+border", re.I), False),
    ("Non-blacklisting / banning / holiday self-declaration", re.compile(r"black-?\s?list(?:ed|ing)?|debarred|\bbanned\b|holiday\s+list", re.I), True),
    ("Integrity Pact", re.compile(r"Integrity\s+Pact", re.I), False),
    ("Zero deviation / no deviations", re.compile(r"zero\s+deviation|\bno\s+deviations?\b|without\s+any\s+deviations?", re.I), False),
    ("GST registration updated on GeM", re.compile(r"\bGST(?:IN)?\b[^.\n]{0,100}\b(?:updated|updation|update)\b[^.\n]{0,80}\bGeM\b|\b(?:update[ds]?|updation)\b[^.\n]{0,60}\bGST(?:IN)?\b[^.\n]{0,80}\bGeM\b", re.I), False),
    ("F-6 acknowledgement-cum-consent letter", re.compile(r"\bF-?\s?6\b[^.\n]{0,60}(?:acknowledg|consent)|acknowledg\w*[- ]cum[- ]consent", re.I), False),
    ("Labour-law / Labour Codes compliance", re.compile(r"labou?r\s+(?:laws?|codes?|regulations?|legislation)", re.I), False),
    ("Dedicated / toll-free service-support number", re.compile(r"toll[- ]free|dedicated\s+(?:service\s+)?(?:support|helpline|contact)\s*(?:number|no\b)", re.I), False),
    ("Bid offer validity", re.compile(r"(?:bid|offer)\s+(?:offer\s+)?validity|validity\s+of\s+(?:the\s+)?(?:bid|offer)s?", re.I), False),
    ("Delivery / contract period", re.compile(r"(?:delivery|contract|completion)\s+period", re.I), False),
    ("Offer rejected if a sought certificate / document is not uploaded", re.compile(r"liable\s+to\s+be\s+rejected[^.]{0,200}?(?:certificate|document)|(?:certificate|document)s?[^.]{0,100}?not\s+(?:been\s+)?(?:uploaded|submitted|furnished)[^.]{0,100}?rejected", re.I), False),
]


def _check_mandatory_compliance(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    text, params, profile = ctx["text"], ctx["params"], ctx["profile"]
    rows: list[dict[str, Any]] = []
    na_pact = re.search(r"Integrity\s+Pact\s+(?:is\s+)?NOT\s+APPLICABLE", text, re.I)
    for item, rx, needs_declaration in _MANDATORY_ITEMS:
        if item == "Integrity Pact" and na_pact:
            continue  # stated as not applicable: not a requirement (see the policy_applicability row)
        match = None
        for candidate in rx.finditer(text):
            if needs_declaration and not _MC_NEAR.search(text[max(0, candidate.start() - 200):candidate.end() + 200]):
                continue
            match = candidate
            break
        extra = ""
        if item == "Bid offer validity" and _pval(params, "bid_offer_validity"):
            extra = f" Bid sheet: bid offer validity {_pval(params, 'bid_offer_validity')}."
        elif item == "Delivery / contract period" and _pval(params, "contract_period"):
            extra = f" Bid sheet: contract period {_pval(params, 'contract_period')}."
        if match is None and not extra:
            continue
        if match is not None:
            end = min(len(text), match.end() + 80) if match.end() - match.start() < 60 else match.end()
            clause = f"{item}: {_locate(ctx, match.start(), end, 200)}"
        else:
            clause = f"{item}: bid sheet"
        gstin = _GSTIN.search(clean_text(profile.get("tax_registrations"))) if item.startswith("GST registration") else None
        if gstin:
            rows.append(_row("mandatory_compliance", clause, PASS_STATUS, f"The profile lists a GSTIN ({gstin.group(0)}, tax_registrations); confirm the GST registration is updated on GeM.{extra}"))
        else:
            rows.append(_row("mandatory_compliance", clause, "Needs verification", f"Mandatory declaration / compliance item: prepare and verify it against the tender; the profile does not record it.{extra}"))
    return rows


_COVERAGE_CHECKS: list[tuple[str, Any]] = [
    ("restricted_participation", _check_restricted_participation),
    ("scope_match", _check_scope_match),
    ("manufacturer_only", _check_manufacturer_only),
    ("experience_client_type", _check_experience_client_type),
    ("policy_applicability", _check_policy_applicability),
    ("mandatory_compliance", _check_mandatory_compliance),
]


def criteria_coverage_rows(full_text: str, corrigendum_text: str, bid_parameters: dict | None, profile: dict[str, Any],
                           tender: dict[str, Any] | None, gate_reasons: list[str] | None = None) -> list[dict[str, Any]]:
    """Rows for the criteria coverage checks. A check that raises yields one 'Needs verification' row instead."""
    ctx = {"text": full_text + "\n" + corrigendum_text, "corr_at": len(full_text) + 1, "params": bid_parameters or {}, "profile": profile,
           "tender": tender or {}, "policy": load_matching_policy(), "gate_reasons": list(gate_reasons or [])}
    rows: list[dict[str, Any]] = []
    for name, check in _COVERAGE_CHECKS:
        try:
            rows.extend(check(ctx))
        except Exception as exc:
            rows.append(_row(name + "_error", "Criteria coverage check", "Needs verification", f"The {name} check could not complete: {type(exc).__name__}: {str(exc)[:120]}"))
    return rows


def prequalification_rows(full_text: str, corrigendum_text: str, bid_parameters: dict | None, profile: dict[str, Any],
                          tender: dict[str, Any] | None, gate_reasons: list[str] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """Stage-1 rows: the existing text-pattern checks and GeM bid-sheet checks, then the criteria coverage checks."""
    requirements = extract_requirements(full_text + "\n" + corrigendum_text)
    requirements, requirement_flags = assess_profile_requirements(requirements, profile)
    requirements.extend(structured_checks(bid_parameters, profile, tender))
    requirements.extend(criteria_coverage_rows(full_text, corrigendum_text, bid_parameters, profile, tender, gate_reasons))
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


# ---------------------------------------------------------------------------
# Criterion tiers: a label on every requirement row (additive; never changes a status).
#   early_rejection  knock-out no document can fix        mandatory  must be met; documents/actions can satisfy it
#   potential        could pass if something is provided  benefit    never rejects
# The tier depends only on the row's category and status, never on the company or the tender.
# ---------------------------------------------------------------------------
TIER_EARLY, TIER_MANDATORY, TIER_POTENTIAL, TIER_BENEFIT = "early_rejection", "mandatory", "potential", "benefit"
TIERS = (TIER_EARLY, TIER_MANDATORY, TIER_POTENTIAL, TIER_BENEFIT)
# Default tier per category when the row is not failing; a failing row is early_rejection for the knock-out
# categories below, mandatory for everything else (see _with_tier).
CRITERION_TIERS = {
    "gem_minimum_experience": TIER_MANDATORY, "minimum_experience": TIER_MANDATORY,
    "gem_minimum_turnover": TIER_MANDATORY, "minimum_turnover": TIER_MANDATORY, "stage0b_turnover": TIER_MANDATORY, "stage0b_experience": TIER_MANDATORY,
    "gem_similar_services": TIER_MANDATORY, "prior_similar_work": TIER_MANDATORY,
    "gem_emd": TIER_MANDATORY, "earnest_money_deposit": TIER_MANDATORY,
    "gem_epbg": TIER_MANDATORY, "performance_security": TIER_MANDATORY,
    "oem_authorization": TIER_MANDATORY, "gem_location": TIER_MANDATORY, "geographic_or_site_condition": TIER_MANDATORY,
    "certification_or_registration": TIER_MANDATORY, "gem_documents_required": TIER_MANDATORY, "gem_mii_local_content": TIER_MANDATORY,
    "gem_bid_deadline": TIER_MANDATORY, "gail_keyword_match": TIER_MANDATORY,
    "experience_client_type": TIER_MANDATORY, "mandatory_compliance": TIER_MANDATORY,
    "gem_past_performance": TIER_POTENTIAL, "gem_oem_turnover": TIER_POTENTIAL, "gem_oem_authorization": TIER_POTENTIAL,
    "bec_bcc_requirement": TIER_POTENTIAL, "technical_staff_or_equipment": TIER_POTENTIAL, "exemption_review": TIER_POTENTIAL,
    "gem_checks_error": TIER_POTENTIAL,
    "gem_mse_purchase_preference": TIER_BENEFIT,
}
# A failing row of these categories is a knock-out. Exemption rows are matched by name: startup_/mse_exemption_*.
_EARLY_CATEGORIES = {"gem_bid_deadline", "restricted_participation", "scope_match", "manufacturer_only", "stage0b_turnover", "stage0b_experience"}
_EXEMPTION_ROW = re.compile(r"^(?:startup|mse)_exemption_")


def _with_tier(row: dict[str, Any]) -> dict[str, Any]:
    """Copy of the row with criterion_tier added. The status, reason and every other key are untouched."""
    category, status = str(row.get("category") or ""), row.get("status")
    exemption = bool(_EXEMPTION_ROW.match(category))
    if status == FAIL_STATUS:
        tier = TIER_EARLY if exemption or category in _EARLY_CATEGORIES else TIER_MANDATORY
    elif exemption:  # an exemption that applies is a benefit; an unclear one could still be resolved
        tier = TIER_BENEFIT if status == PASS_STATUS else TIER_POTENTIAL
    elif category == "policy_applicability":  # a benefit that applies to the company, otherwise something to verify
        tier = TIER_BENEFIT if status == PASS_STATUS else TIER_POTENTIAL
    elif category == "gem_emd" and status == PASS_STATUS and (str(row.get("clause") or "").startswith("No EMD") or str(row.get("reason") or "").startswith("EMD exemption")):
        tier = TIER_BENEFIT  # EMD not required, or waived for MSE/Startup
    else:
        tier = CRITERION_TIERS.get(category) or TIER_POTENTIAL  # unknown category that is not failing
        if tier == TIER_MANDATORY and status != PASS_STATUS and category in _PROFILE_FIELD and _PROFILE_GAP.search(str(row.get("reason") or "")):
            tier = TIER_POTENTIAL  # undecided only because the profile lacks the value: the company could supply it
    return {**row, "criterion_tier": tier}


def _by_tier(requirements: list[dict[str, Any]], gate_reasons: list[str]) -> dict[str, list[str]]:
    """gap_analysis labels grouped by tier. Early rejection, mandatory and potential list what is still open
    (failed or needs verification); benefit lists every benefit row."""
    out: dict[str, list[str]] = {tier: [] for tier in TIERS}
    out[TIER_EARLY].extend(gate_reasons)
    for row in requirements:
        if row.get("category") in _SUMMARY_CATEGORIES or (gate_reasons and row.get("category") in _STAGE0B_ROWS and row.get("status") == FAIL_STATUS):
            continue
        status, tier = row.get("status"), row.get("criterion_tier") or TIER_POTENTIAL
        if status == FAIL_STATUS:
            out[tier].append(_criterion_label(row, False))
        elif status == PASS_STATUS:
            if tier == TIER_BENEFIT:
                out[tier].append(_criterion_label(row, True))
        else:
            out[tier].append(_verify_label(row))
    return {tier: _unique(labels) for tier, labels in out.items()}


def _result_row(tender: dict[str, Any], pdf_status: dict[str, Any], bid_parameters: dict | None, corrigendum_entries: list | None,
                requirements: list[dict[str, Any]], exemption_assessment: dict[str, Any] | None, review_flags: list[str],
                gate_reasons: list[str], stage2: dict[str, Any] | None, skipped_steps: list[str],
                deep: dict[str, Any] | None = None) -> dict[str, Any]:
    """The one result-row builder: same keys and order as before, prequalification keys appended."""
    requirements = [_with_tier(r) for r in requirements]  # the one place every stage passes through
    stage, stage_reason = classify_prequalification(requirements, gate_reasons)
    ran = stage2 is not None
    scores = stage2 if ran else _skipped_stage2(stage)
    met = [_criterion_label(r, True) for r in requirements if r.get("status") == PASS_STATUS and r.get("category") not in _SUMMARY_CATEGORIES]
    failed = [_criterion_label(r, False) for r in requirements if r.get("status") == FAIL_STATUS and r.get("category") not in _SUMMARY_CATEGORIES
              and not (gate_reasons and r.get("category") in _STAGE0B_ROWS)]  # a Stage-0b row's reason is already in gate_reasons: not listed twice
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
                         "needs_verification": [c["criterion"] for c in stage1["needs_verification"]],
                         "by_tier": _by_tier(requirements, gate_reasons)},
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
    summary = {"prequalification_counts": {stage: counts.get(stage, 0) for stage in STAGES},
               "recommendation_counts": {rec: recs.get(rec, 0) for rec in _RECOMMENDATIONS},
               "prefilter_skip_stage2": bool(load_matching_policy().get("prefilter_skip_stage2", True))}
    fallback = [row["matching_engine"] for row in results if isinstance(row.get("matching_engine"), dict) and row["matching_engine"].get("fallback")]
    if fallback:  # tenders matched by the legacy approach because the OpenAI API could not be used
        summary["matching_engine_fallback"] = {"tenders": len(fallback), "reasons": dict(Counter(str(e["fallback"])[:140] for e in fallback))}
    engines = [row["matching_engine"] for row in results if isinstance(row.get("matching_engine"), dict) and row["matching_engine"].get("name") == "openai"]
    if engines:  # only reports with OpenAI-matched tenders carry this key
        summary["matching_engine_summary"] = {
            "engine": "openai", "model": next((e.get("model") for e in engines if e.get("calls")), engines[0].get("model")),
            "tenders_matched": sum(1 for e in engines if not e.get("skipped")), "tenders_skipped": sum(1 for e in engines if e.get("skipped")),
            "calls": sum(int(e.get("calls") or 0) for e in engines), "input_tokens": sum(int(e.get("input_tokens") or 0) for e in engines),
            "output_tokens": sum(int(e.get("output_tokens") or 0) for e in engines), "seconds": round(sum(float(e.get("seconds") or 0) for e in engines), 3),
            "cached": sum(1 for e in engines if e.get("cached")), "errors": sum(len(e.get("errors") or []) for e in engines),
            "truncated_tenders": sum(1 for e in engines if e.get("truncated")),
        }
    return summary


# ---------------------------------------------------------------------------
# OpenAI engine (matching_engine = "openai"): replaces Stage-1 criteria checks and the Stage-2 score for tenders that
# survive Stage-0. Stage-0 (CLOSED, REJECTED_EARLY) and classify_prequalification are unchanged.
# ---------------------------------------------------------------------------
OPENAI_FALLBACK_HINT = ("Set OPENAI_API_KEY in the env file (COMPANY_ENV_FILE, default .env) or in the environment. "
                        "Install openai==2.54.0, pydantic==2.14.3 and python-dotenv==1.2.4 into the app Python if they are missing.")
# The matching engine is "openai" by default: the API is tried first. When it cannot be used (no key, package missing, the API check fails)
# the run continues with the legacy (rule-based) approach, and so does any single tender whose OpenAI matching fails.
_ENGINE_STATE: dict[str, Any] = {"fallback": None, "announced": set()}


def _try_openai_module():
    """openai_matcher, or None when it (or its packages) cannot be imported."""
    try:
        import openai_matcher
        return openai_matcher
    except Exception:  # missing openai / pydantic / python-dotenv
        return None


def _openai_module():
    """openai_matcher, or a clear exit when it (or its packages) cannot be imported."""
    module = _try_openai_module()
    if module is None:
        raise SystemExit("openai_matcher could not be loaded. " + OPENAI_FALLBACK_HINT)
    return module


def _announce_fallback(reason: str) -> None:
    if reason not in _ENGINE_STATE["announced"]:
        _ENGINE_STATE["announced"].add(reason)
        print(f"NOTICE: OpenAI matching is not used: {reason}. Matching continues with the legacy (rule-based) approach. {OPENAI_FALLBACK_HINT}", flush=True)


def _resolve_engine(policy: dict[str, Any]) -> bool:
    """True when this tender is matched by OpenAI. matching_engine 'legacy' forces the rule-based approach; otherwise the API is checked first
    (key present and accepted, one cheap model lookup, remembered for a few minutes) and, if it cannot be used, the legacy approach takes over."""
    _ENGINE_STATE["fallback"] = None
    if str(policy.get("matching_engine") or "openai") != "openai":
        return False
    module = _try_openai_module()
    if module is None:
        reason = "the openai_matcher module or its packages are not installed"
    else:
        ready, reason = module.api_probe()
        if ready:
            return True
    _ENGINE_STATE["fallback"] = reason
    _announce_fallback(reason)
    return False


def _tag_fallback(row: dict[str, Any]) -> dict[str, Any]:
    """Mark a row that was matched by the legacy approach only because the API could not be used."""
    if _ENGINE_STATE["fallback"]:
        row["matching_engine"] = {"name": "legacy", "fallback": _ENGINE_STATE["fallback"], "calls": 0}
    return row


def _openai_engine_stub(policy: dict[str, Any], reason: str) -> dict[str, Any]:
    return {"name": "openai", "model": str(policy.get("openai_model")), "calls": 0, "input_tokens": 0, "output_tokens": 0, "seconds": 0.0,
            "cached": False, "truncated": False, "errors": [], "skipped": reason}


def _openai_stage2(output: dict[str, Any]) -> dict[str, Any]:
    """A Stage-2-shaped dict from the OpenAI answer (score = fit_score, old components present and null)."""
    fit = output.get("fit_score")
    score = round(float(fit), 1) if isinstance(fit, (int, float)) else 0.0
    model = (output.get("engine") or {}).get("model")
    return {
        "suitability_score": score,
        "match_level": "Strong text match" if score >= 60 else "Possible match — review" if score >= 30 else "Low text match",
        "score_components": {"token_overlap": None, "sector_heuristics": None, "tfidf_cosine_similarity": None, "semantic_similarity": None,
                             "weights_used": {"token_overlap": 0, "sector_heuristics": 0, "tfidf_cosine_similarity": 0, "semantic_similarity": 0},
                             "engine": "openai", "llm_fit_score": fit},
        "matched_capabilities": list(output.get("matched_capabilities") or []), "matched_sector_hints": [],
        "evidence_snippets": list(output.get("evidence_snippets") or []), "unmatched_profile_terms": [],
        "similarity_notes": [f"Matched by OpenAI {model}"],
    }


def _score_with_openai(common: dict[str, Any], pdf_text: str, corrigendum_text: str, extra_texts: list | None, profile: dict[str, Any],
                       pre: list[dict[str, Any]], deadline: dict[str, Any], context: dict[str, Any] | None, gate_reasons: list[str],
                       policy: dict[str, Any]) -> dict[str, Any]:
    """The survivor branch for matching_engine = 'openai'. Called after Stage-0; closed, early-rejected and keyword-gate-failed
    tenders end here without any OpenAI call."""
    view = _exemption_view(context, []) if isinstance(context, dict) and "error" not in context else None
    flags = _review_flags(pdf_text, profile, [], 0, None)
    tender, bid_parameters, corrigendum_entries = common["tender"], common["bid_parameters"], common["corrigendum_entries"]

    def finish(row: dict[str, Any], engine: dict[str, Any]) -> dict[str, Any]:
        row["matching_engine"] = engine
        return row

    # Stage-0 outcomes are terminal here even when prefilter_skip_stage2 is false (no OpenAI call for them).
    if deadline["status"] == FAIL_STATUS:
        return finish(_result_row(**common, requirements=pre + [deadline], exemption_assessment=None, review_flags=flags, gate_reasons=[], stage2=None,
                                  skipped_steps=["exemption_detection", "openai_matching"] + _STAGE2_STEPS), _openai_engine_stub(policy, "bid closed"))
    if gate_reasons and isinstance(context, dict) and "error" not in context:
        (startup_rows, _s), (mse_rows, _m) = context["startup"], context["mse"]
        return finish(_result_row(**common, requirements=pre + [deadline] + list(startup_rows) + list(mse_rows) + list(context.get("early", {}).get("rows") or []) + rejection_info_rows(bid_parameters, profile, tender), exemption_assessment=view, review_flags=flags,
                                  gate_reasons=gate_reasons, stage2=None, skipped_steps=["openai_matching"] + _STAGE2_STEPS), _openai_engine_stub(policy, "rejected early"))
    if any(row.get("status") == FAIL_STATUS for row in pre):  # GAIL keyword gate failed: NON_POTENTIAL, no call
        return finish(_result_row(**common, requirements=pre + [deadline], exemption_assessment=view, review_flags=flags, gate_reasons=[], stage2=None,
                                  skipped_steps=["openai_matching"] + _STAGE2_STEPS), _openai_engine_stub(policy, "keyword gate failed"))

    # Early deterministic checks (no OpenAI): the bid-sheet criteria (turnover, years of experience, EMD, ePBG, similar services, location, ...)
    # compared with the profile, with the Startup / MSE relaxation applied per criterion. A hard failure ends the tender here.
    try:
        sheet_rows = [r for r in structured_checks(bid_parameters, profile, tender) if r.get("category") != "gem_bid_deadline"]
        early_rows, early_view = exemption_assessment_for(sheet_rows, pdf_text, corrigendum_text, corrigendum_entries, extra_texts, bid_parameters, profile, context=context)
        early_view = early_view or view
    except Exception as exc:  # an early-check error must never stop the run: OpenAI still matches the tender
        early_rows, early_view = [_row("early_checks_error", "Early checks", "Needs verification", f"The early checks could not complete: {type(exc).__name__}: {str(exc)[:120]}")], view
    early_stage, _early_reason = classify_prequalification(pre + [deadline] + early_rows, gate_reasons)
    if early_stage != STAGE_POTENTIAL:
        return finish(_result_row(**common, requirements=pre + [deadline] + early_rows, exemption_assessment=early_view, review_flags=flags, gate_reasons=gate_reasons,
                                  stage2=None, skipped_steps=["openai_matching"] + _STAGE2_STEPS), _openai_engine_stub(policy, "early checks failed"))

    matcher = _openai_module()
    detection = context.get("detection") if isinstance(context, dict) and "error" not in context else None
    output = matcher.match_tender(tender=tender, pdf_text=pdf_text, corrigendum_text=corrigendum_text, corrigendum_entries=corrigendum_entries,
                                  bid_parameters=bid_parameters, profile=profile, company_status=_company_status(profile), exemption_detection=detection,
                                  policy=policy, extra_texts=extra_texts,
                                  already_checked=[{"category": r.get("category"), "status": r.get("status"), "clause": r.get("clause")} for r in early_rows])
    if any(str(r.get("reason") or "").startswith("OpenAI matching failed") for r in output["rows"]):
        # the API failed for this tender (after the retries): the caller continues with the legacy approach for it
        _ENGINE_STATE["fallback"] = "OpenAI matching failed for this tender (" + "; ".join(output["engine"].get("errors") or ["no answer"])[:120] + ")"
        return None
    # The row's own criterion_tier is recomputed from category + status by _with_tier (as for every engine); the model's tier is kept as llm_tier.
    rows = [{**r, "llm_tier": r.get("criterion_tier")} for r in output["rows"]]
    requirements = pre + [deadline] + early_rows + rows
    stage, _reason = classify_prequalification(requirements, gate_reasons)
    stage2 = _openai_stage2(output)
    deep = (deep_analysis(tender, bid_parameters or {}, requirements, [], corrigendum_entries, stage2, pdf_text, profile, early_view) if stage == STAGE_POTENTIAL else None)
    return finish(_result_row(**common, requirements=requirements, exemption_assessment=early_view, review_flags=flags, gate_reasons=gate_reasons, stage2=stage2,
                              skipped_steps=[], deep=deep), output["engine"])


def score_tender(tender: dict[str, Any], pdf_text: str, pdf_status: dict[str, Any], profile: dict[str, Any], terms: set[str], corrigendum_text: str = "", bid_parameters: dict | None = None, corrigendum_entries: list | None = None, extra_texts: list | None = None,
                 pre_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Stage-0 (closed bid, explicit Startup/MSE denial) -> Stage-1 (hard criteria) -> Stage-2 (similarity, score) for POTENTIAL only.
    ``pre_rows`` are caller rows (GAIL keyword gate) placed first and counted in the classification.
    With prefilter_skip_stage2 = false every stage runs for every tender, exactly as before, and only the labels are added."""
    profile = _with_profile_facts(profile)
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
        return _result_row(**common, requirements=pre + [deadline] + list(startup_rows) + list(mse_rows) + list(context.get("early", {}).get("rows") or []) + rejection_info_rows(bid_parameters, profile, tender), exemption_assessment=_exemption_view(context, applied),
                           review_flags=_review_flags(pdf_text, profile, [], 0, None), gate_reasons=gate_reasons, stage2=None, skipped_steps=_STAGE1_STEPS + _STAGE2_STEPS)

    # Survivors of Stage-0 go to OpenAI first (matching_engine "openai", the default). If the API cannot be used, or fails for this tender,
    # the legacy approach below takes over and everything after it runs as before. matching_engine "legacy" forces the legacy approach.
    engine_policy = load_matching_policy()
    if _resolve_engine(engine_policy):
        matched = _score_with_openai(common, pdf_text, corrigendum_text, extra_texts, profile, pre, deadline, context, gate_reasons, engine_policy)
        if matched is not None:
            return matched

    # Stage-1: hard eligibility criteria (existing checks), then the exemption supersession.
    requirements, requirement_flags = prequalification_rows(full_text, corrigendum_text, bid_parameters, profile, tender, gate_reasons)
    base_requirement_count = len(requirements)
    requirements, exemption_assessment = exemption_assessment_for(requirements, pdf_text, corrigendum_text, corrigendum_entries, extra_texts, bid_parameters, profile, context=context)
    requirements = pre + requirements
    stage, _reason = classify_prequalification(requirements, gate_reasons)
    if skip and stage != STAGE_POTENTIAL:
        return _tag_fallback(_result_row(**common, requirements=requirements, exemption_assessment=exemption_assessment,
                                         review_flags=_review_flags(pdf_text, profile, requirement_flags, base_requirement_count, None),
                                         gate_reasons=gate_reasons, stage2=None, skipped_steps=list(_STAGE2_STEPS)))

    # Stage-2: similarity and scoring; the deep analysis view is built for POTENTIAL tenders only.
    stage2 = _stage2(listing_text, full_text, pdf_text, profile, terms)
    deep = (deep_analysis(tender, bid_parameters or {}, requirements, requirement_flags, corrigendum_entries, stage2, pdf_text, profile, exemption_assessment)
            if stage == STAGE_POTENTIAL else None)
    return _tag_fallback(_result_row(**common, requirements=requirements, exemption_assessment=exemption_assessment,
                                     review_flags=_review_flags(pdf_text, profile, requirement_flags, base_requirement_count, stage2["matched_sector_hints"]),
                                     gate_reasons=gate_reasons, stage2=stage2, skipped_steps=[], deep=deep))


def main() -> None:
    profile = load_json(PROFILE_FILE, {})
    if not isinstance(profile, dict) or not profile.get("company_name"):
        raise SystemExit("Company profile missing. Save Company Profile in the dashboard first.")
    data = load_json(TENDERS_FILE, {})
    tenders = tender_records(data)
    if not tenders:
        raise SystemExit("No tender records found. Run tender_scrapper.py first.")

    engine = str(load_matching_policy().get("matching_engine") or "openai")
    if engine == "openai" and not _resolve_engine(load_matching_policy()):  # the API is checked first; if it cannot be used the run continues with the legacy approach
        engine = "legacy"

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

    method = ("Hybrid screening: token overlap, sector heuristics, optional TF-IDF/cosine similarity, optional sentence embeddings, and rule-based requirement extraction. Human verification required; not a legal eligibility decision." + PREQUALIFICATION_METHOD
              if engine != "openai" else
              "OpenAI matching: tenders that survive the closed-bid and Startup/MSE early checks are compared with the company profile by an OpenAI model (verbatim quotes are verified against the document; unverified quotes become Needs verification). Human verification required; not a legal eligibility decision." + PREQUALIFICATION_METHOD)
    report = {
        "company_name": profile.get("company_name"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": method,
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
    if engine == "openai":
        usage = report.get("matching_engine_summary") or {}
        print(f"Matching engine: openai ({usage.get('model')}): {usage.get('tenders_matched', 0)} tender(s) matched, {usage.get('tenders_skipped', 0)} skipped before matching, "
              f"{usage.get('calls', 0)} call(s), {usage.get('input_tokens', 0)} input / {usage.get('output_tokens', 0)} output tokens, {usage.get('seconds', 0)}s, "
              f"{usage.get('cached', 0)} cached, {usage.get('errors', 0)} error(s)")
        if report.get("matching_engine_fallback"):
            print(f"Fallback: {report['matching_engine_fallback']['tenders']} tender(s) were matched with the legacy approach because the OpenAI call failed: {'; '.join(report['matching_engine_fallback']['reasons'])}")
        print("Prequalification: " + ", ".join(f"{stage} {count}" for stage, count in report["prequalification_counts"].items()))
    else:
        note = (report.get("matching_engine_fallback") or {}).get("reasons")
        print("Matching engine: legacy (rule-based criteria checks + similarity score)" + (f" - fallback: {'; '.join(note)}" if note else ""))
        print("Prequalification: " + ", ".join(f"{stage} {count}" for stage, count in report["prequalification_counts"].items())
              + f" (Stage-2 skipped for non-potential: {report['prefilter_skip_stage2']})")
    print(f"Report saved: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
