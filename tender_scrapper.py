import json
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

# ---------------- CONFIGURATION ----------------

BASE_URL = "https://bidplus.gem.gov.in"
LISTING_URL = f"{BASE_URL}/all-bids"
ROOT = Path(__file__).resolve().parent
OUTPUT_FILE = ROOT / "tender_results.json"
CONFIG_FILE = Path("scheduler_config.json")


def load_config():
    """Load shared dashboard settings, with safe defaults."""
    defaults = {
        "enabled": False,
        "time": "09:30",
        "run_pdf_after_crawl": False,
        "keywords": ["Portal Development"],
        "max_results": None,
        "max_pages": None,
        "page_delay_seconds": 2,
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
    str(k).strip()
    for k in CONFIG.get("keywords", [])
    if str(k).strip()
]
if not KEYWORDS:
    KEYWORDS = ["solar", "construction", "electrical"]

MAX_RESULTS = CONFIG.get("max_results")  # None = no limit
MAX_PAGES = CONFIG.get("max_pages")  # None = no limit
PAGE_DELAY_SECONDS = max(1, int(CONFIG.get("page_delay_seconds", 2)))


def extract_tenders(page):
    """Extract tender details from the currently displayed GeM bid cards."""
    return page.locator("#bidCard .card").evaluate_all("""
        cards => cards.map(card => {
            const bidLink = card.querySelector("a.bid_no_hover");
            const itemLink = card.querySelector(".card-body a[data-content]");

            function fieldValue(label) {
                for (const row of card.querySelectorAll(".card-body .row")) {
                    const strong = row.querySelector("strong");
                    if (strong &&
                        strong.textContent.trim().toLowerCase().startsWith(label.toLowerCase())) {
                        return row.innerText.replace(strong.innerText, "").trim();
                    }
                }
                return null;
            }

            return {
                bid_id: bidLink ? bidLink.textContent.trim() : null,
                bid_url: bidLink
                    ? new URL(bidLink.getAttribute("href"), location.href).href
                    : null,
                item_description: itemLink
                    ? (itemLink.getAttribute("data-content") || itemLink.textContent).trim()
                    : null,
                quantity: fieldValue("Quantity:"),
                department: fieldValue("Department Name And Address:"),
                start_date: fieldValue("Start Date:"),
                end_date: fieldValue("End Date:")
            };
        })
    """)


def get_next_button(page):
    """Return GeM's enabled Next pagination link, if available."""
    candidates = page.locator("a.next")
    for index in range(candidates.count()):
        candidate = candidates.nth(index)
        if not candidate.is_visible():
            continue
        if candidate.get_attribute("aria-disabled") == "true":
            continue
        if candidate.evaluate(
            "el => el.classList.contains('disabled') || !!el.closest('.disabled')"
        ):
            continue
        return candidate
    return None


def wait_for_gem_data(page, timeout=30000):
    """Wait for GeM's own bid-data request to complete."""
    with page.expect_response(
        lambda response: (
            "/all-bids-data" in response.url
            and response.request.method == "POST"
        ),
        timeout=timeout,
    ) as response_info:
        # The triggering action is performed by the caller.
        pass
    return response_info.value


def search_keyword(page, keyword):
    """Submit a keyword through GeM's native Contains search."""
    search_box = page.locator("#searchBid")
    search_box.fill(keyword)

    # GeM submits its native search through this button. Wait for the AJAX
    # response rather than assuming that a fixed sleep means it has finished.
    with page.expect_response(
        lambda response: (
            "/all-bids-data" in response.url
            and response.request.method == "POST"
        ),
        timeout=30000,
    ) as response_info:
        page.locator("#searchBidRA").click()

    response = response_info.value
    if not response.ok:
        raise RuntimeError(
            f"GeM search request failed for {keyword!r}: HTTP {response.status}"
        )

    page.locator("#bidCard .card a.bid_no_hover").first.wait_for(timeout=20000)
    page.wait_for_timeout(400)
    return response


def main():
    if MAX_PAGES is not None and int(MAX_PAGES) < 1:
        raise ValueError("max_pages must be at least 1 or None.")
    if MAX_RESULTS is not None and int(MAX_RESULTS) < 1:
        raise ValueError("max_results must be at least 1 or None.")
    if PAGE_DELAY_SECONDS < 1:
        raise ValueError("Use a page delay of at least 1 second.")

    all_tenders = {}
    pages_visited = 0
    searches_completed = []
    stop_reasons = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        try:
            response = page.goto(
                LISTING_URL,
                wait_until="domcontentloaded",
                timeout=60000,
            )
            if response is None or response.status != 200:
                raise RuntimeError("GeM listing page did not return HTTP 200.")

            page.locator("#searchBid").wait_for(timeout=20000)
            # The initial page's AJAX request populates the cards.
            page.locator("#bidCard .card a.bid_no_hover").first.wait_for(
                timeout=30000
            )

            for keyword in KEYWORDS:
                if MAX_RESULTS is not None and len(all_tenders) >= int(MAX_RESULTS):
                    break

                print(f"\nSearching GeM for: {keyword}")
                try:
                    search_keyword(page, keyword)
                except (PlaywrightTimeoutError, RuntimeError) as exc:
                    print(f"Search failed for {keyword!r}: {exc}")
                    stop_reasons[keyword] = f"search_failed: {exc}"
                    continue

                keyword_pages = 0
                keyword_ids = set()
                stop_reason = "unknown"

                while True:
                    cards = extract_tenders(page)
                    if not cards:
                        stop_reason = "no_tender_cards_found"
                        break

                    pages_visited += 1
                    keyword_pages += 1
                    new_count = 0

                    for tender in cards:
                        bid_id = tender.get("bid_id")
                        if not bid_id:
                            continue

                        # Merge keywords for a bid when it appears in multiple searches.
                        if bid_id not in all_tenders:
                            tender["matched_keywords"] = [keyword]
                            all_tenders[bid_id] = tender
                            new_count += 1
                        elif keyword not in all_tenders[bid_id].get("matched_keywords", []):
                            all_tenders[bid_id].setdefault("matched_keywords", []).append(keyword)

                        keyword_ids.add(bid_id)

                    print(
                        f"  Page {keyword_pages}: {len(cards)} cards, "
                        f"{new_count} globally new bid IDs"
                    )

                    if MAX_RESULTS is not None and len(all_tenders) >= int(MAX_RESULTS):
                        stop_reason = "maximum_results_reached"
                        break

                    if MAX_PAGES is not None and keyword_pages >= int(MAX_PAGES):
                        stop_reason = "maximum_pages_reached"
                        break

                    next_button = get_next_button(page)
                    if next_button is None:
                        stop_reason = "next_button_missing_or_disabled"
                        break

                    previous_ids = [t.get("bid_id") for t in cards]
                    time.sleep(PAGE_DELAY_SECONDS)

                    try:
                        with page.expect_response(
                            lambda r: (
                                "/all-bids-data" in r.url
                                and r.request.method == "POST"
                            ),
                            timeout=30000,
                        ) as response_info:
                            next_button.click()

                        next_response = response_info.value
                        if not next_response.ok:
                            stop_reason = f"pagination_http_{next_response.status}"
                            break

                        page.locator("#bidCard .card a.bid_no_hover").first.wait_for(
                            timeout=20000
                        )
                        page.wait_for_timeout(400)
                    except PlaywrightTimeoutError:
                        stop_reason = "pagination_request_timeout"
                        break

                    next_cards = extract_tenders(page)
                    next_ids = [t.get("bid_id") for t in next_cards]
                    if not next_ids or next_ids == previous_ids:
                        stop_reason = "page_did_not_change"
                        break

                stop_reasons[keyword] = stop_reason
                searches_completed.append({
                    "keyword": keyword,
                    "pages_visited": keyword_pages,
                    "unique_bid_ids_for_keyword": len(keyword_ids),
                    "stop_reason": stop_reason,
                })
                print(
                    f"  Finished {keyword!r}: {len(keyword_ids)} unique bids; "
                    f"stop reason: {stop_reason}"
                )

        finally:
            browser.close()

    tenders = list(all_tenders.values())
    if MAX_RESULTS is not None:
        tenders = tenders[:int(MAX_RESULTS)]

    report = {
        "source": LISTING_URL,
        "search_endpoint": f"{BASE_URL}/all-bids-data",
        "search_mode": "GeM native Contains search (fullText)",
        "scraped_at": datetime.now(timezone.utc).isoformat(),
        "keywords": KEYWORDS,
        "max_pages": MAX_PAGES,
        "max_results": MAX_RESULTS,
        "page_delay_seconds": PAGE_DELAY_SECONDS,
        "pages_visited_total": pages_visited,
        "unique_tenders_collected": len(all_tenders),
        "records_matching_keywords": len(all_tenders),
        "records_saved": len(tenders),
        "searches": searches_completed,
        "stop_reasons": stop_reasons,
        "note": (
            "Results were collected using GeM's own Contains search. "
            "Only successfully visited search pages are included; GeM listings "
            "may change over time."
        ),
        "tenders": tenders,
    }

    OUTPUT_FILE.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print("\n---------- CRAWL SUMMARY ----------")
    print("Keywords searched:", len(searches_completed), "of", len(KEYWORDS))
    print("Pages visited:", pages_visited)
    print("Unique tenders collected:", len(all_tenders))
    print("Records saved:", len(tenders))
    print("JSON saved to:", OUTPUT_FILE.resolve())


if __name__ == "__main__":
    main()
