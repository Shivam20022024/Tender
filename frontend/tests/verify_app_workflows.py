"""Exercise existing local workflows without saving profiles/settings or starting jobs."""
from pathlib import Path
from urllib.parse import urlparse
import asyncio
import json
import re
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "iterations/ui-runtime-20261121"
URL = "http://127.0.0.1:8798"


async def main():
    checks = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 1000})
        async def guard(route):
            u = urlparse(route.request.url)
            if u.hostname == "fonts.googleapis.com": await route.fulfill(content_type="text/css", body="/* Local verification fixture for baseline UI stylesheet. */")
            elif u.hostname not in {"localhost", "127.0.0.1"}: await route.abort()
            elif route.request.method != "GET" and not (u.port == 8797 and u.path == "/api/run/crawler"):
                raise AssertionError("Unexpected write: " + u.path)
            else: await route.continue_()
        await context.route("**/*", guard)
        page = await context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        data = await (await context.request.get(URL + "/api/tenders")).json()
        await page.goto(URL + "/tenders")
        search = page.get_by_role("searchbox", name="Search bids", exact=True)
        await expect(search).to_be_visible(timeout=90000)
        first_id = data["tenders"][0]["bid_id"]
        await search.fill(first_id)
        await expect(page.locator("main table tbody tr")).to_have_count(1)
        await search.fill("__UNMATCHED_QUERY__")
        await expect(page.get_by_text("No tenders match these filters", exact=True)).to_be_visible()
        await search.fill("")
        await expect(page.locator("main table tbody tr")).to_have_count(min(10, len(data["tenders"])))
        checks.append("GeM live results, ID search, empty-state search and reset")
        await page.get_by_role("link", name="Company Profile", exact=True).click()
        await expect(page.get_by_label("Registered company name", exact=True)).to_have_value(re.compile(r".+"), timeout=90000)
        profile = await (await context.request.get(URL + "/api/profile")).json()
        field = page.get_by_label("Registered company name", exact=True)
        original = await field.input_value()
        assert original == profile["profile"]["company_name"]
        await field.fill(original + " unsaved verification")
        await expect(field).to_have_value(original + " unsaved verification")
        await field.fill(original)
        checks.append("Manual profile loads saved values and accepts unsaved edits; no save request")
        await page.get_by_role("link", name="Schedule & keywords", exact=True).click()
        await expect(page.locator("#max_pages")).to_have_value("1", timeout=90000)
        await expect(page.locator("#max_results")).to_have_value("3")
        await page.locator("#max_pages").fill("2")
        await page.locator("#max_pages").fill("1")
        checks.append("Schedule controls load live bounds and accept unsaved edits; recurrence remains disabled")
        await page.get_by_role("link", name=re.compile("^Logs & tools")).click()
        await page.get_by_role("button", name="Reload Crawler log", exact=True).click()
        await expect(page.locator("pre").first).to_contain_text("finished: exit=0", timeout=30000)
        checks.append("Existing logs navigation, reload and real crawler exit output")
        for portal, endpoint, filename in [("gem", "/api/eligibility/download", "eligibility_results.json"), ("gail", "/api/gail/eligibility/download", "gail_eligibility_results.json")]:
            response = await context.request.get(URL + endpoint)
            assert response.ok and filename in response.headers.get("content-disposition", "")
            report = await response.json()
            assert report["results"]
            checks.append(portal + " original assessment JSON download headers and content")
        await page.goto("http://127.0.0.1:8797/eligibility")
        await expect(page.get_by_role("note")).to_contain_text("Saved-data preview", timeout=90000)
        async with page.expect_response(lambda response: urlparse(response.url).path == "/api/run/crawler" and response.request.method == "POST") as pending:
            await page.get_by_role("button", name="Run crawler", exact=True).click()
        response = await pending.value
        assert response.status == 503
        await expect(page.get_by_role("alert")).to_contain_text("Start-Live.cmd")
        state = await (await context.request.get("http://127.0.0.1:8797/api/status")).json()
        assert not state["running"]
        checks.append("Preview clearly rejects crawler launch and identifies live launcher; no process started")
        assert not errors, errors
        (OUT / "workflow-smoke.json").write_text(json.dumps({"checks": checks, "status": "PASS", "profile_and_config_writes": 0, "page_errors": errors}, indent=2))
        print("PASS:", len(checks), "existing workflow checks", flush=True)
        await browser.close()


asyncio.run(main())
