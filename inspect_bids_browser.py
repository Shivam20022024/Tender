
from playwright.sync_api import sync_playwright

URL = "https://bidplus.gem.gov.in/all-bids"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()

    response = page.goto(URL, wait_until="domcontentloaded", timeout=30000)

    print("HTTP status:", response.status if response else "No response")
    print("Page title:", page.title())

    # Give ordinary page scripts a short opportunity to render.
    page.wait_for_timeout(3000)

    print("\nVisible text (first 4000 characters):")
    print(page.locator("body").inner_text()[:4000])

    print("\nVisible links that mention bid/tender:")
    links = page.locator("a:visible")
    for i in range(min(links.count(), 80)):
        link = links.nth(i)
        text = link.inner_text().strip()
        href = link.get_attribute("href")

        if any(word in text.lower() for word in ["bid", "tender", "corrigendum"]):
            print({"text": text[:150], "href": href})

    browser.close()
