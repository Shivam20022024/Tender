import asyncio
import re
import traceback
from urllib.parse import urlparse

from playwright.async_api import async_playwright

URL = (
    "https://eproc2.bihar.gov.in/"
    "EPSV2Web/openarea/tenderListingPage.action"
)
KEYWORD = "construction"

# Conservative interaction limits.
INITIAL_SETTLE_MS = 5000
FILTER_SETTLE_MS = 2000
MORE_CLICK_DELAY_MIN_MS = 3000
MORE_CLICK_JITTER_MS = 1500
MAX_MORE_CLICKS = 30  # Safety ceiling; stop rather than loop indefinitely.


def clean(value):
    return re.sub(r"\s+", " ", value or "").strip()


async def main():
    print("Starting Bihar keyword + More diagnostic.", flush=True)
    print("This test will not open tender previews or download files.", flush=True)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        page = await browser.new_page()

        observed_requests = []

        def record_request(request):
            # Keep only request method and path; avoid logging query strings/tokens.
            parsed = urlparse(request.url)
            observed_requests.append((request.method, parsed.path))

        page.on("request", record_request)

        try:
            print("\nOpening Latest Tenders once...", flush=True)
            response = await page.goto(
                URL,
                wait_until="domcontentloaded",
                timeout=60000,
            )

            if response:
                print(f"Main document HTTP status: {response.status}", flush=True)
                if response.status in (403, 429):
                    print("Access restriction detected. Stopping.", flush=True)
                    return

            await page.wait_for_timeout(INITIAL_SETTLE_MS)

            search = page.locator(
                'input[ng-model="tenderFilter"][ng-change]'
            )
            await search.wait_for(state="visible", timeout=20000)

            print(f"Applying portal keyword: {KEYWORD}", flush=True)
            await search.fill(KEYWORD)
            await page.wait_for_timeout(FILTER_SETTLE_MS)

            table = page.locator("#myTablebyrTl")
            await table.wait_for(state="visible", timeout=10000)
            rows = table.locator("tbody tr")

            all_records = {}
            more_clicks = 0

            async def collect_visible_rows():
                count = await rows.count()
                added = 0

                for index in range(count):
                    cells = [
                        clean(x)
                        for x in await rows.nth(index).locator("td").all_inner_texts()
                    ]

                    if len(cells) < 4:
                        continue
                    if not any(cells) or "No record found" in " ".join(cells):
                        continue

                    tender_id = cells[1] if len(cells) > 1 else ""
                    if not tender_id or not tender_id.isdigit():
                        continue

                    record = {
                        "tender_id": tender_id,
                        "description": cells[2] if len(cells) > 2 else "",
                        "reference_no": cells[3] if len(cells) > 3 else "",
                        "department": cells[4] if len(cells) > 4 else "",
                        "end_date": cells[5] if len(cells) > 5 else "",
                    }

                    if tender_id not in all_records:
                        all_records[tender_id] = record
                        added += 1

                return added

            added = await collect_visible_rows()
            print(
                f"Initial visible rows: {await rows.count()} "
                f"| unique tender records collected: {len(all_records)}",
                flush=True,
            )

            while more_clicks < MAX_MORE_CLICKS:
                more = page.get_by_text("More...", exact=True)
                visible_more = None

                for index in range(await more.count()):
                    candidate = more.nth(index)
                    if await candidate.is_visible():
                        visible_more = candidate
                        break

                if visible_more is None:
                    print("No visible More... control. Reached the end.", flush=True)
                    break

                before_rows = await rows.count()
                before_unique = len(all_records)
                request_count_before = len(observed_requests)

                # Conservative pause before each user-interface interaction.
                import random
                delay_ms = MORE_CLICK_DELAY_MIN_MS + random.randint(
                    0, MORE_CLICK_JITTER_MS
                )
                print(
                    f"\nWaiting {delay_ms / 1000:.1f}s before More click "
                    f"{more_clicks + 1}...",
                    flush=True,
                )
                await page.wait_for_timeout(delay_ms)

                print("Clicking More... once.", flush=True)
                await visible_more.click(timeout=10000)
                more_clicks += 1

                # Wait for the table to reveal more rows. This is a DOM wait,
                # not a repeated network poll.
                try:
                    await page.wait_for_function(
                        """({selector, previous}) => {
                            const table = document.querySelector(selector);
                            return table &&
                                   table.querySelectorAll('tbody tr').length > previous;
                        }""",
                        arg={
                            "selector": "#myTablebyrTl",
                            "previous": before_rows,
                        },
                        timeout=10000,
                    )
                except Exception:
                    # The control may have reached the end or may not add rows.
                    await page.wait_for_timeout(1000)

                newly_added = await collect_visible_rows()
                after_rows = await rows.count()
                new_requests = observed_requests[request_count_before:]

                print(
                    f"After click {more_clicks}: rendered rows={after_rows}, "
                    f"new unique tenders={newly_added}, "
                    f"total unique tenders={len(all_records)}",
                    flush=True,
                )

                if new_requests:
                    print("Network requests observed during this click:", flush=True)
                    for method, path in new_requests:
                        print(f"  {method} {path}", flush=True)
                else:
                    print(
                        "No new browser requests observed during this click.",
                        flush=True,
                    )

                if after_rows <= before_rows and len(all_records) == before_unique:
                    print(
                        "No additional rows appeared. Stopping pagination test.",
                        flush=True,
                    )
                    break

            print("\n========== SUMMARY ==========", flush=True)
            print(f"Keyword: {KEYWORD}", flush=True)
            print(f"More clicks performed: {more_clicks}", flush=True)
            print(f"Unique matching tender IDs collected: {len(all_records)}", flush=True)
            print("Tender IDs:", ", ".join(all_records.keys()), flush=True)
            print(
                "Note: this is a diagnostic run. No View previews, attachment "
                "downloads, or corrigendum requests were made.",
                flush=True,
            )
            print("Test completed.", flush=True)

        finally:
            await browser.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception:
        print("\nDiagnostic failed:", flush=True)
        traceback.print_exc()
