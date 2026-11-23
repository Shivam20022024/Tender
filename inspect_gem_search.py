from playwright.sync_api import sync_playwright

URL = "https://bidplus.gem.gov.in/all-bids"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()

    try:
        response = page.goto(
            URL,
            wait_until="domcontentloaded",
            timeout=30000,
        )
        print("HTTP status:", response.status if response else "No response")
        page.wait_for_timeout(2000)

        print("\n--- INPUT FIELDS ---")
        for item in page.locator("input").evaluate_all("""
            els => els.map(e => ({
                type: e.type,
                id: e.id,
                name: e.name,
                placeholder: e.placeholder,
                ariaLabel: e.getAttribute('aria-label')
            }))
        """):
            print(item)

        print("\n--- BUTTONS ---")
        for item in page.locator("button, input[type=submit]").evaluate_all("""
            els => els.map(e => ({
                tag: e.tagName,
                text: (e.innerText || e.value || '').trim(),
                id: e.id,
                type: e.type
            }))
        """):
            print(item)

        print("\n--- SEARCH-RELATED ELEMENTS ---")
        for item in page.locator(
            "[placeholder], [aria-label], [title]"
        ).evaluate_all("""
            els => els.map(e => ({
                tag: e.tagName,
                text: (e.innerText || '').trim().slice(0, 80),
                placeholder: e.getAttribute('placeholder'),
                ariaLabel: e.getAttribute('aria-label'),
                title: e.getAttribute('title')
            }))
        """):
            print(item)

    finally:
        browser.close()
