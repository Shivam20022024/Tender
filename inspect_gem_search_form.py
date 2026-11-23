from playwright.sync_api import sync_playwright

URL = "https://bidplus.gem.gov.in/all-bids"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()

    try:
        page.goto(URL, wait_until="domcontentloaded", timeout=30000)
        page.locator("#searchBid").wait_for(timeout=15000)

        print("\n--- SEARCH FIELD AND PARENT ---")
        print(page.locator("#searchBid").evaluate("""
            e => {
                let result = [];
                let node = e;
                for (let i = 0; node && i < 5; i++, node = node.parentElement) {
                    result.push(node.outerHTML.slice(0, 2500));
                }
                return result.join("\\n\\n--- PARENT ---\\n");
            }
        """))

        print("\n--- FORMS ---")
        print(page.locator("form").evaluate_all("""
            els => els.map(e => ({
                action: e.action,
                method: e.method,
                html: e.outerHTML.slice(0, 3000)
            }))
        """))

        print("\n--- BUTTON DETAILS ---")
        print(page.locator("button").evaluate_all("""
            els => els.map(e => ({
                text: (e.innerText || '').trim(),
                type: e.type,
                id: e.id,
                ariaExpanded: e.getAttribute('aria-expanded'),
                html: e.outerHTML.slice(0, 1000)
            }))
        """))

    finally:
        browser.close()
