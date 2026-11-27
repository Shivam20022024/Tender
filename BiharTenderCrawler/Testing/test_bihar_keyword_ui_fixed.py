import asyncio
import traceback
from playwright.async_api import async_playwright

URL = (
    "https://eproc2.bihar.gov.in/"
    "EPSV2Web/openarea/tenderListingPage.action"
)
KEYWORD = "construction"


async def main():
    print("Opening Bihar tender portal...", flush=True)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        page = await browser.new_page()

        try:
            response = await page.goto(
                URL,
                wait_until="domcontentloaded",
                timeout=60000,
            )

            if response:
                print(f"Main document HTTP status: {response.status}", flush=True)
                if response.status in (403, 429):
                    print("Access restriction detected; stopping immediately.", flush=True)
                    return

            print("Waiting 5 seconds for page initialization...", flush=True)
            await page.wait_for_timeout(5000)

            # The page has two inputs bound to tenderFilter.
            # The one with ng-change is the active Latest Tenders filter.
            search = page.locator(
                'input[ng-model="tenderFilter"][ng-change]'
            )

            await search.wait_for(state="visible", timeout=20000)

            print(f"Entering keyword: {KEYWORD}", flush=True)
            await search.fill(KEYWORD)

            # Let the portal's own AngularJS filter update the table.
            await page.wait_for_timeout(2000)

            table = page.locator("#myTablebyrTl")
            await table.wait_for(state="visible", timeout=10000)

            rows = table.locator("tbody tr")
            row_count = await rows.count()
            print(f"\nRows currently present in Latest Tenders table: {row_count}", flush=True)

            extracted = 0
            for index in range(row_count):
                cells = await rows.nth(index).locator("td").all_inner_texts()
                values = [cell.strip() for cell in cells]

                if not values or "No record found" in " ".join(values):
                    continue

                record = {
                    "tender_id": values[1] if len(values) > 1 else "",
                    "description": values[2] if len(values) > 2 else "",
                    "reference_no": values[3] if len(values) > 3 else "",
                    "department": values[4] if len(values) > 4 else "",
                    "end_date": values[5] if len(values) > 5 else "",
                }
                print(record, flush=True)
                extracted += 1

            print(f"\nMatching rows extracted: {extracted}", flush=True)
            print(
                "This is the currently rendered table only. Pagination/total "
                "matching count has not yet been verified.",
                flush=True,
            )
            print("Test completed.", flush=True)

        finally:
            await browser.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception:
        print("Test failed with the following error:", flush=True)
        traceback.print_exc()
