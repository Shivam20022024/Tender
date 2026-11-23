
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

INPUT_FILE = Path("tenders.json")
INSPECTION_DIR = Path("pdf_inspection")
INSPECTION_DIR.mkdir(exist_ok=True)


def main():
    if not INPUT_FILE.exists():
        print("tenders.json not found. Run tender_scraper.py first.")
        return

    data = json.loads(INPUT_FILE.read_text(encoding="utf-8"))
    tenders = data.get("tenders", [])

    if not tenders:
        print("No tenders found in tenders.json.")
        return

    tender = tenders[0]
    bid_url = tender.get("bid_url")

    if not bid_url:
        print("The selected tender has no bid_url.")
        return

    print("Tender:", tender.get("bid_id"))
    print("URL:", bid_url)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

        try:
            with page.expect_download(timeout=15000) as download_info:
                page.goto(
                    bid_url,
                    wait_until="commit",
                    timeout=30000,
                )

            download = download_info.value
            suggested_name = download.suggested_filename

            print("Result: Direct download")
            print("Suggested filename:", suggested_name)

            # Save only this one test file for inspection.
            safe_name = Path(suggested_name).name or "inspection_download"
            destination = INSPECTION_DIR / safe_name
            download.save_as(str(destination))

            print("Saved test file:", destination.resolve())
            print("File size:", destination.stat().st_size, "bytes")

        except Exception as error:
            print("No confirmed download detected:", repr(error))
            print("The URL may require a different inspection method.")

        finally:
            context.close()
            browser.close()


if __name__ == "__main__":
    main()
