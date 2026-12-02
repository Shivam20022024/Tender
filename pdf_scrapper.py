
import json
import re
import time
from datetime import datetime, timezone
from email.message import Message
from io import BytesIO
from pathlib import Path

import requests
from pypdf import PdfReader

try:
    from gem_corrigendum import fetch_corrigenda
except Exception as _corrigendum_import_error:  # corrigendum support is optional
    fetch_corrigenda = None

ROOT = Path(__file__).resolve().parent
INPUT_FILE = ROOT / "tender_results.json"
OUTPUT_FILE = ROOT / "pdf_results.json"
DOWNLOAD_DIR = ROOT / "downloaded_pdfs"

# Configuration
CONFIG_FILE = ROOT / "scheduler_config.json"

def load_config():
    defaults = {
        "keywords": ["solar", "construction", "electrical"],
        "pdf_keywords": None,
        "max_tenders_to_check": None,
        "max_pdf_size_mb": None,
        "request_delay_seconds": 1,
        "fetch_corrigenda": True,
    }
    try:
        if CONFIG_FILE.exists():
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Warning: could not read {CONFIG_FILE}: {exc}")
    return defaults

CONFIG = load_config()
KEYWORDS = [
    str(k).strip() for k in (CONFIG.get("pdf_keywords") or CONFIG.get("keywords") or [])
    if str(k).strip()
]
if not KEYWORDS:
    KEYWORDS = ["solar", "construction", "electrical"]

MAX_TENDERS_TO_CHECK = CONFIG.get("max_tenders_to_check")  # None = check every tender
MAX_PDF_SIZE_MB = CONFIG.get("max_pdf_size_mb")  # None = no size limit
if MAX_TENDERS_TO_CHECK is not None:
    MAX_TENDERS_TO_CHECK = int(MAX_TENDERS_TO_CHECK)
if MAX_PDF_SIZE_MB is not None:
    MAX_PDF_SIZE_MB = int(MAX_PDF_SIZE_MB)
REQUEST_DELAY_SECONDS = max(1, int(CONFIG.get("request_delay_seconds", 1)))

DOWNLOAD_DIR.mkdir(exist_ok=True)

MAX_PDF_BYTES = float("inf") if MAX_PDF_SIZE_MB is None else MAX_PDF_SIZE_MB * 1024 * 1024


def matches_keywords(text):
    """Match any configured keyword, ignoring case."""

    if not KEYWORDS:
        return True

    text = text.lower()
    return any(keyword.lower() in text for keyword in KEYWORDS)


def get_filename(response, bid_id):
    """Get a safe filename from Content-Disposition."""

    disposition = response.headers.get("Content-Disposition", "")
    message = Message()
    message["Content-Disposition"] = disposition

    filename = message.get_filename()

    if not filename:
        filename = f"{bid_id or 'tender'}.pdf"

    # Prevent directory traversal and unsafe filename characters.
    filename = Path(filename.replace("\\", "/")).name
    filename = re.sub(r"[^A-Za-z0-9._-]", "_", filename)

    if not filename.lower().endswith(".pdf"):
        filename += ".pdf"

    return filename


def read_pdf_text(pdf_bytes):
    """Extract text from a text-based PDF."""

    reader = PdfReader(BytesIO(pdf_bytes))

    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")

    return "\n".join(pages), len(reader.pages)


def process_tender(session, tender):
    """Inspect one tender document and save it only if it matches."""

    bid_id = tender.get("bid_id", "unknown")
    url = tender.get("bid_url")

    result = {
        "bid_id": bid_id,
        "url": url,
        "status": "error",
        "filename": None,
        "size_bytes": None,
        "pages": None,
        "matched_keywords": [],
        "saved_path": None,
        "error": None,
    }

    if not url:
        result["error"] = "Missing bid_url"
        return result

    try:
        with session.get(
            url,
            stream=True,
            timeout=(10, 30),
            allow_redirects=True,
        ) as response:

            result["http_status"] = response.status_code
            response.raise_for_status()

            content_type = response.headers.get("Content-Type", "")
            result["content_type"] = content_type

            # Reject non-PDF responses instead of saving error pages.
            if "application/pdf" not in content_type.lower():
                result["status"] = "skipped_not_pdf"
                return result

            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > MAX_PDF_BYTES:
                result["status"] = "skipped_too_large"
                return result

            chunks = []
            total_bytes = 0

            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue

                total_bytes += len(chunk)

                if total_bytes > MAX_PDF_BYTES:
                    result["status"] = "skipped_too_large"
                    return result

                chunks.append(chunk)

            pdf_bytes = b"".join(chunks)

        result["size_bytes"] = len(pdf_bytes)

        if not pdf_bytes.startswith(b"%PDF-"):
            result["status"] = "skipped_invalid_pdf"
            return result

        filename = get_filename(response, bid_id)
        result["filename"] = filename

        text, page_count = read_pdf_text(pdf_bytes)
        result["pages"] = page_count

        # Search both the server-provided filename and extracted text.
        searchable_text = f"{filename}\n{text}"
        matched = [
            keyword for keyword in KEYWORDS
            if keyword.lower() in searchable_text.lower()
        ]

        result["matched_keywords"] = matched

        # GeM has already matched this tender against the configured search
        # keyword. Do not apply a second PDF-text keyword filter: download any
        # valid, accessible PDF for this tender. Keep matched_keywords as
        # informational metadata only.

        # Prefix the filename with the bid ID to reduce collisions.
        safe_bid_id = re.sub(r"[^A-Za-z0-9_-]", "_", bid_id)
        destination = DOWNLOAD_DIR / f"{safe_bid_id}_{filename}"

        destination.write_bytes(pdf_bytes)

        result["status"] = "downloaded"
        result["saved_path"] = str(destination)

        return result

    except Exception as error:
        result["status"] = "error"
        result["error"] = str(error)
        return result


def main():
    if not INPUT_FILE.exists():
        raise SystemExit(
            "tender_results.json not found. Run tender_scraper.py first."
        )

    data = json.loads(INPUT_FILE.read_text(encoding="utf-8"))
    if isinstance(data, list):
        tenders = data
    elif isinstance(data, dict):
        tenders = data.get("tenders", data.get("records", data.get("results", [])))
    else:
        tenders = []

    if not isinstance(tenders, list):
        tenders = []

    tenders = [t for t in tenders if isinstance(t, dict)]

    if not tenders:
        raise SystemExit(
            "No tenders found. Check the keywords and records in tender_results.json."
        )

    if MAX_TENDERS_TO_CHECK is not None and MAX_TENDERS_TO_CHECK < 1:
        raise SystemExit("MAX_TENDERS_TO_CHECK must be at least 1 or None.")

    selected_tenders = tenders if MAX_TENDERS_TO_CHECK is None else tenders[:MAX_TENDERS_TO_CHECK]
    results = []

    session = requests.Session()
    session.headers.update({
        "User-Agent": "TenderResearchBot/1.0"
    })

    for index, tender in enumerate(selected_tenders):
        print(
            f"Checking {index + 1}/{len(selected_tenders)}: "
            f"{tender.get('bid_id')}"
        )

        result = process_tender(session, tender)
        results.append(result)

        print("Status:", result["status"])

        if result["error"]:
            print("Error:", result["error"])

        if index < len(selected_tenders) - 1:
            time.sleep(REQUEST_DELAY_SECONDS)

    # Corrigenda (optional, failure-isolated): one browser session, sequential.
    corrigenda_checked = 0
    tenders_with_corrigendum = 0
    corrigendum_pdfs_downloaded = 0
    if CONFIG.get("fetch_corrigenda", True):
        corr = {}
        corr_error = None
        try:
            if fetch_corrigenda is None:
                raise RuntimeError("gem_corrigendum could not be imported")
            print(f"\nFetching corrigenda for {len(selected_tenders)} tenders")
            corr = fetch_corrigenda(
                selected_tenders,
                DOWNLOAD_DIR / "corrigenda",
                REQUEST_DELAY_SECONDS,
                MAX_PDF_BYTES,
            )
        except Exception as error:
            corr_error = str(error)
            print("Corrigendum step failed:", corr_error)

        for result in results:
            info = corr.get(result["bid_id"]) or {
                "checked": False,
                "available": False,
                "doc_id": None,
                "entries": [],
                "error": corr_error or "not processed",
            }
            result["corrigendum"] = info
            if info.get("checked"):
                corrigenda_checked += 1
            if info.get("available"):
                tenders_with_corrigendum += 1
            corrigendum_pdfs_downloaded += sum(
                1 for entry in info.get("entries", [])
                if entry.get("status") == "downloaded"
            )

    report = {
        "source_file": str(INPUT_FILE),
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "keywords": KEYWORDS,
        "max_tenders_to_check": MAX_TENDERS_TO_CHECK,
        "max_pdf_size_mb": MAX_PDF_SIZE_MB,
        "tenders_checked": len(results),
        "pdfs_downloaded": sum(
            result["status"] == "downloaded" for result in results
        ),
        "results": results,
        "corrigenda_checked": corrigenda_checked,
        "tenders_with_corrigendum": tenders_with_corrigendum,
        "corrigendum_pdfs_downloaded": corrigendum_pdfs_downloaded,
    }

    OUTPUT_FILE.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print("\nFinished.")
    print("PDFs downloaded:", report["pdfs_downloaded"])
    print("Audit report:", OUTPUT_FILE.resolve())
    print("PDF folder:", DOWNLOAD_DIR.resolve())


if __name__ == "__main__":
    main()
