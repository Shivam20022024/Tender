#!/usr/bin/env python3
"""Conservative, one-time UI inspection of Bihar eProcurement.

This diagnostic opens the listing page once, inspects visible controls and
sample table structure, and does not type a keyword, submit forms, call tender
preview APIs deliberately, or download documents.
"""
from __future__ import annotations
import sys
import time
from playwright.sync_api import sync_playwright

URL = "https://eproc2.bihar.gov.in/EPSV2Web/openarea/tenderListingPage.action"
NAVIGATION_PAUSE_SECONDS = 3
DOM_SETTLE_SECONDS = 5


def main() -> int:
    restricted = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()

        def watch_response(response):
            if response.status in (403, 429):
                restricted.append((response.status, response.url))

        page.on("response", watch_response)
        try:
            print("This diagnostic performs ONE page navigation only.")
            print(f"Waiting {NAVIGATION_PAUSE_SECONDS}s before opening the portal...")
            time.sleep(NAVIGATION_PAUSE_SECONDS)
            print("Opening Bihar eProcurement listing page...")
            response = page.goto(URL, wait_until="domcontentloaded", timeout=90000)
            if response:
                print(f"Main document HTTP status: {response.status}")
            if restricted:
                print("Access restriction detected (403/429). Stopping inspection.")
                for status, url in restricted:
                    print(f"HTTP {status}: {url}")
                return 2

            print(f"Waiting {DOM_SETTLE_SECONDS}s for the page to settle...")
            page.wait_for_timeout(DOM_SETTLE_SECONDS * 1000)
            if restricted:
                print("Access restriction detected (403/429). Stopping inspection.")
                for status, url in restricted:
                    print(f"HTTP {status}: {url}")
                return 2

            controls = page.locator("input, textarea, select").evaluate_all("""els => els
              .filter(e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length))
              .map((e, i) => ({index:i, tag:e.tagName.toLowerCase(), type:e.getAttribute('type'),
                id:e.id||null, name:e.getAttribute('name'), placeholder:e.getAttribute('placeholder'),
                ariaLabel:e.getAttribute('aria-label'), title:e.getAttribute('title'),
                value:e.value||null, outerHTML:e.outerHTML.slice(0,400)}))""")
            print("\n=== VISIBLE INPUTS / SELECTS ===")
            for item in controls:
                print(item)

            tables = page.locator("table").evaluate_all("""els => els.map((t,i) => ({
              index:i, id:t.id||null, className:typeof t.className==='string'?t.className.slice(0,160):null,
              headers:Array.from(t.querySelectorAll('thead th, thead td')).map(x=>(x.innerText||'').trim()),
              sampleRows:Array.from(t.querySelectorAll('tbody tr')).slice(0,2).map(r=>
                Array.from(r.querySelectorAll('th,td')).map(c=>(c.innerText||'').trim().slice(0,140))),
              rowCount:t.querySelectorAll('tbody tr').length
            }))""")
            print("\n=== TABLES ===")
            for item in tables:
                print(item)

            print("\nInspection complete. No keyword was submitted and no tender previews were requested.")
            return 0
        except Exception as exc:
            print(f"Inspection error: {type(exc).__name__}: {exc}")
            return 1
        finally:
            context.close()
            browser.close()


if __name__ == "__main__":
    sys.exit(main())
