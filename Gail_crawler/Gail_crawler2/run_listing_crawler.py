
import json
from pathlib import Path
from datetime import datetime

from crawler.listing_crawler import GailListingCrawler


# -----------------------------
# CONFIGURATION
# -----------------------------

FILTER_VALUE = 4

# None means crawl every available page.
MAX_PAGES = None

DELAY_SECONDS = 2.2


# -----------------------------
# OUTPUT CONFIGURATION
# -----------------------------

OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_FILE = OUTPUT_DIR / "gail_active_tenders.json"


# -----------------------------
# RUN CRAWLER
# -----------------------------

def main():

    crawler = GailListingCrawler(
        delay=DELAY_SECONDS
    )

    result = crawler.crawl(
        filter_value=FILTER_VALUE,
        max_pages=MAX_PAGES
    )

    output_data = {
        "crawler": "GAIL Tender Intelligence",
        "run_timestamp": datetime.now().astimezone().isoformat(),
        "filter_value": result["filter_value"],
        "total_pages_available": result["total_pages"],
        "pages_crawled": result["pages_crawled"],
        "total_records_collected": result["total_records"],
        "unique_records": result["unique_records"],
        "tenders": result["records"]
    }

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            output_data,
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\nJSON file saved successfully!")
    print("Location:", OUTPUT_FILE.resolve())


if __name__ == "__main__":
    main()
