
from playwright.sync_api import sync_playwright

URL = "https://bidplus.gem.gov.in/all-bids"
BID_ID = "GEM/2026/B/7901681"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()

    response = page.goto(
        URL,
        wait_until="domcontentloaded",
        timeout=30000,
    )

    if response is None or response.status != 200:
        print("Page request was unsuccessful.")
        browser.close()
        raise SystemExit

    page.locator(f"text={BID_ID}").first.wait_for(timeout=15000)

    result = page.locator(f"text={BID_ID}").first.evaluate("""
        element => {
            const ancestors = [];
            let current = element;

            for (let i = 0; current && i < 6; i++, current = current.parentElement) {
                ancestors.push({
                    tag: current.tagName,
                    id: current.id || null,
                    className: typeof current.className === "string"
                        ? current.className
                        : "",
                    text: (current.innerText || "").trim().slice(0, 700),
                    html: current.outerHTML.slice(0, 1200)
                });
            }

            return ancestors;
        }
    """)

    for index, item in enumerate(result, start=1):
        print(f"\\n--- ANCESTOR {index} ---")
        print("Tag:", item["tag"])
        print("ID:", item["id"])
        print("Class:", item["className"])
        print("Text:", item["text"])
        print("HTML:", item["html"])

    browser.close()
