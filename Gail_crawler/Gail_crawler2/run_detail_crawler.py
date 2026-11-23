
import json
from pathlib import Path
from datetime import datetime

from crawler.detail_crawler import GailDetailCrawler


INPUT_FILE = Path("output/gail_active_tenders.json")

OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

DETAIL_OUTPUT = OUTPUT_DIR / "gail_tender_details.json"
FAILURE_OUTPUT = OUTPUT_DIR / "detail_failures.json"

DELAY_SECONDS = 2.2

# None means process every tender.
MAX_TENDERS = None


def main():

    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            "Listing JSON not found: " + str(INPUT_FILE)
        )

    with open(INPUT_FILE, "r", encoding="utf-8") as file:
        listing_data = json.load(file)

    tenders = listing_data.get("tenders", [])

    if not tenders:
        print("No tenders found in the input JSON.")
        return

    print("Total listing records:", len(tenders))

    crawler = GailDetailCrawler(delay=DELAY_SECONDS)

    result = crawler.crawl(
        tenders=tenders,
        max_tenders=MAX_TENDERS
    )

    output_data = {
        "crawler": "GAIL Tender Intelligence",
        "run_timestamp": datetime.now().astimezone().isoformat(),
        "source_file": str(INPUT_FILE),
        "total_processed": result["total_processed"],
        "successful": result["successful"],
        "failed": result["failed"],
        "tenders": result["records"]
    }

    with open(DETAIL_OUTPUT, "w", encoding="utf-8") as file:
        json.dump(
            output_data,
            file,
            indent=4,
            ensure_ascii=False
        )

    with open(FAILURE_OUTPUT, "w", encoding="utf-8") as file:
        json.dump(
            result["failures"],
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\nOutput files saved successfully.")
    print("Details:", DETAIL_OUTPUT.resolve())
    print("Failures:", FAILURE_OUTPUT.resolve())


if __name__ == "__main__":
    main()
