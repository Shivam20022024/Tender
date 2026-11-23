from playwright.sync_api import sync_playwright

URL = "https://bidplus.gem.gov.in/all-bids"
KEYWORD = "software"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()

    try:
        response = page.goto(
            URL,
            wait_until="domcontentloaded",
            timeout=30000,
        )
        if response is None or response.status != 200:
            raise RuntimeError("GeM listing did not load successfully.")

        page.locator("#searchBid").wait_for(timeout=15000)
        page.locator("#bidCard .card a.bid_no_hover").first.wait_for(
            timeout=15000
        )

        before = page.locator("#bidCard .card").count()
        print("Cards before search:", before)

        # Keep the site's default Contains mode.
        page.locator("#searchBid").fill(KEYWORD)
        page.locator("#searchBidRA").click()

        # Allow the portal's search request to update the results.
        page.wait_for_timeout(3000)

        cards = page.locator("#bidCard .card")
        print("Cards after search:", cards.count())

        print("\nVisible bid cards after search:")
        for i in range(min(cards.count(), 10)):
            card = cards.nth(i)
            print(
                i + 1,
                card.inner_text(timeout=3000).strip().replace("\n", " ")[:400]
            )

        print("\nSearch field value:", page.locator("#searchBid").input_value())
        print("Page URL:", page.url)

    finally:
        browser.close()
