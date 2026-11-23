"""Create a separate writable live installation from inspected local sources.

Existing live profiles, assessments, crawler results and scheduler settings are
never replaced. No virtual environment is copied and no job/scheduler is run.
"""
from pathlib import Path
import hashlib
import json
import os
import shutil

DELIVERY = Path(__file__).resolve().parents[2]
APP = DELIVERY / "app"
LIVE = DELIVERY / "runtime/live"
ORIGINAL = Path(os.environ.get("TENDERCRAWL_DATA_SOURCE", r"E:\NOVALINTIS\Anurags Work\TenderCrawl\TenderCrawl"))
GAIL_SOURCE = Path(os.environ.get("TENDERCRAWL_GAIL_SOURCE", r"E:\NOVALINTIS\Integration\Gail_crawler2"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seed(source, target):
    if source.is_file() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def main():
    if not (ORIGINAL / "eligibility_results.json").is_file():
        raise SystemExit("Set TENDERCRAWL_DATA_SOURCE to the inspected original data folder.")
    required = ["run_listing_crawler.py", "run_detail_crawler.py", "run_document_downloader.py", "run_pdf_extraction.py", "run_tender_information_extractor.py", "crawler/listing_crawler.py", "crawler/detail_parser.py"]
    missing = [name for name in required if not (GAIL_SOURCE / name).is_file()]
    if missing:
        raise SystemExit("GAIL source is incomplete: " + ", ".join(missing))
    LIVE.mkdir(parents=True, exist_ok=True)
    sources = {}
    # Application entry points run from their own isolated ROOT; unchanged engines.
    for source in APP.glob("*.py"):
        target = LIVE / source.name
        if not target.exists() or digest(source) != digest(target):
            shutil.copy2(source, target)
        sources["app/" + source.name] = digest(source)
    for name in ["tender_results.json", "pdf_results.json", "eligibility_results.json", "gail_eligibility_results.json", "company_profile.json"]:
        seed(ORIGINAL / name, LIVE / name)
    for source in (ORIGINAL / "downloaded_pdfs").glob("*.pdf"):
        seed(source, LIVE / "downloaded_pdfs" / source.name)
    config = LIVE / "scheduler_config.json"
    if not config.exists():
        settings = json.loads((ORIGINAL / "scheduler_config.json").read_text(encoding="utf-8"))
        settings.update(enabled=False, run_pdf_after_crawl=False, max_pages=1, max_results=3, max_tenders_to_check=3)
        settings["keywords"] = settings.get("keywords", ["software development"])[:1]
        config.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    gail = LIVE / "gail"
    # Actual inspected GAIL entry points and modules, byte-identical to source.
    for source in GAIL_SOURCE.rglob("*.py"):
        rel = source.relative_to(GAIL_SOURCE)
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        target = gail / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or digest(source) != digest(target):
            shutil.copy2(source, target)
        sources["gail/" + rel.as_posix()] = digest(source)
    for folder in ["output", "config"]:
        for source in (GAIL_SOURCE / folder).rglob("*"):
            if source.is_file() and source.suffix.lower() in {".json", ".txt", ".pdf"}:
                seed(source, gail / source.relative_to(GAIL_SOURCE))
    seed(GAIL_SOURCE / "requirements.txt", gail / "requirements.txt")
    (LIVE / "gail_config.json").write_text(json.dumps({"gail_root": str(gail)}, indent=2) + "\n", encoding="utf-8")
    (DELIVERY / "runtime/source-provenance.json").write_text(json.dumps({"app_source": str(APP), "data_seed": str(ORIGINAL), "gail_source": str(GAIL_SOURCE), "source_sha256": sources, "limits": "GeM 1 page / 3 results on first preparation; GAIL original defaults (all available pages, tenders and PDFs) unless explicitly overridden by TENDERCRAWL_GAIL_MAX_*", "scheduler_started": False}, indent=2) + "\n", encoding="utf-8")
    print("Live root prepared:", LIVE)
    print("GAIL source copied byte-for-byte:", GAIL_SOURCE)
    print("Existing profile, assessment, result and schedule files were preserved.")


if __name__ == "__main__":
    main()
