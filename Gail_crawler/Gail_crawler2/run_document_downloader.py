
import json
from pathlib import Path
from datetime import datetime

from crawler.document_downloader import GailDocumentDownloader


INPUT_FILE = Path("output/gail_tender_details.json")

OUTPUT_DIR = Path("output/documents")
REPORT_FILE = Path("output/document_download_report.json")

DELAY_SECONDS = 1.5

# Process all available tenders.
MAX_TENDERS = None


def main():

    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            "Tender details file not found: " + str(INPUT_FILE)
        )

    with open(INPUT_FILE, "r", encoding="utf-8") as file:
        data = json.load(file)

    tenders = data.get("tenders", [])

    if not tenders:
        print("No tender records found.")
        return

    print("Total tenders available:", len(tenders))

    downloader = GailDocumentDownloader(
        output_dir=str(OUTPUT_DIR),
        delay=DELAY_SECONDS
    )

    result = downloader.crawl(
        tenders=tenders,
        max_tenders=MAX_TENDERS
    )

    report = {
        "crawler": "GAIL Document Downloader",
        "run_timestamp": datetime.now().astimezone().isoformat(),
        "source_file": str(INPUT_FILE),
        "tenders_processed": result["tenders_processed"],
        "successful_downloads": result["successful_downloads"],
        "failed_downloads": result["failed_downloads"],
        "skipped_downloads": result["skipped_downloads"],
        "successful": result["successful"],
        "failed": result["failed"],
        "skipped": result["skipped"]
    }

    with open(REPORT_FILE, "w", encoding="utf-8") as file:
        json.dump(
            report,
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\n========== DOWNLOAD SUMMARY ==========")
    print("Tenders processed:", result["tenders_processed"])
    print("Successful downloads:", result["successful_downloads"])
    print("Failed downloads:", result["failed_downloads"])
    print("Skipped downloads:", result["skipped_downloads"])
    print("======================================")

    print("\nDownloaded documents:", OUTPUT_DIR.resolve())
    print("Download report:", REPORT_FILE.resolve())


if __name__ == "__main__":
    main()
