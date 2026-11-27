
import asyncio
from playwright.async_api import async_playwright

URL = "https://eproc2.bihar.gov.in/EPSV2Web/openarea/tenderListingPage.action"

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)

        page = await browser.new_page()

        try:
            print("Opening Bihar tender portal...")
            response = await page.goto(
                URL,
                wait_until="domcontentloaded",
                timeout=60000
            )

            if response and response.status in (403, 429):
                print(f"Access restriction: HTTP {response.status}")
                return

            await page.wait_for_timeout(5000)

            search = page.locator(
                'input[ng-model="tenderFilter"]'
            )

            await search.wait_for(state="visible", timeout=20000)

            print("Entering keyword: construction")

            await search.fill("construction")

            # Allow the portal's own filtering to finish.
            await page.wait_for_timeout(2000)

            table = page.locator("#myTablebyrTl")

            rows = table.locator("tbody tr")
            count = await rows.count()

            print(f"\nMatching displayed rows: {count}")

            for i in range(count):
                cells = await rows.nth(i).locator("td").all_inner_texts()

                if cells and "No record found" not in " ".join(cells):
                    print("\nTender:", {
                        "tender_id": cells[1].strip() if len(cells) > 1 else "",
                        "description": cells[2].strip() if len(cells) > 2 else "",
                        "reference_no": cells[3].strip() if len(cells) > 3 else "",
                    })

            print("\nKeyword UI test completed.")

            await page.wait_for_timeout(2000)

        except Exception as e:
            print("Test error:", str(e))

        finally:
            await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
