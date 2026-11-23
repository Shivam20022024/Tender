"""Real saved-assessment UI comparisons and responsive measurements; never starts a job."""
from pathlib import Path
from urllib.parse import urlparse
import argparse
import asyncio
import json
import re
import unicodedata
import fitz
from playwright.async_api import async_playwright, expect

parser = argparse.ArgumentParser()
parser.add_argument("--url", default="http://127.0.0.1:8798")
parser.add_argument("--iteration", required=True, type=Path)
args = parser.parse_args()
out = args.iteration.resolve()
(out / "ui").mkdir(exist_ok=True)
cases = json.loads((out / "all-row-coverage.json").read_text())["representativeCases"]


def norm(value):
    value = unicodedata.normalize("NFKC", str(value)).replace("\u200b", "").replace("\uf050", "[source U+F050]")
    return re.sub(r"\s+", "", value).lower()


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 1000})
        forbidden, errors, comparisons, layouts, smoke = [], [], [], [], []
        async def guard(route):
            parsed = urlparse(route.request.url)
            if parsed.hostname == "fonts.googleapis.com":
                await route.fulfill(content_type="text/css", body="/* Baseline remote UI stylesheet fulfilled locally for verification. */")
            elif parsed.hostname not in {"127.0.0.1", "localhost"} or route.request.method != "GET":
                forbidden.append(route.request.method + " " + route.request.url)
                await route.abort()
            else:
                await route.continue_()
        await context.route("**/*", guard)
        page = await context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        reports = {}
        for portal in ["gem", "gail"]:
            response = await context.request.get(args.url + ("/api/eligibility" if portal == "gem" else "/api/gail/eligibility"))
            assert response.ok
            reports[portal] = await response.json()
        for portal, route in [("gem", "/eligibility"), ("gail", "/gail/eligibility")]:
            await page.goto(args.url + route)
            for width in [1366, 1440, 1920, 768, 390]:
                await page.set_viewport_size({"width": width, "height": 1000})
                table = page.locator("table.assessment-table")
                await expect(table.locator("tbody tr").first).to_be_visible(timeout=90000)
                await table.evaluate("table => table.parentElement.scrollLeft = 0")
                metrics = await table.evaluate("""table => {
                  const scroll = table.parentElement, bounds = table.getBoundingClientRect();
                  return {tableWidth: bounds.width, scrollWidth: scroll.scrollWidth, clientWidth: scroll.clientWidth,
                    pageWidth: document.documentElement.scrollWidth, viewport: innerWidth,
                    reportWidth: table.querySelector('[data-report-key]').getBoundingClientRect().width,
                    firstColumnWidth: table.querySelector('tbody td').getBoundingClientRect().width,
                    cellFonts: [...table.querySelectorAll('tbody td')].slice(0,10).map(td => getComputedStyle(td).fontSize)};
                }""")
                if width >= 1366:
                    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 2, (portal, width, metrics)
                    assert metrics["firstColumnWidth"] >= 170, metrics
                assert metrics["pageWidth"] <= width + 2, metrics
                await table.locator('[data-report-key]').first.scroll_into_view_if_needed()
                await expect(table.locator('[data-report-key]').first).to_be_in_viewport()
                await table.screenshot(path=str(out / "ui" / f"{portal}-table-{width}.png"))
                await page.screenshot(path=str(out / "ui" / f"{portal}-viewport-{width}.png"))
                layouts.append({"portal": portal, "width": width, **metrics, "status": "PASS"})
                (out / "layout-results.json").write_text(json.dumps(layouts, indent=2))
        await page.set_viewport_size({"width": 1440, "height": 1000})
        stage_labels = {"POTENTIAL": "Potential", "NON_POTENTIAL": "Not potential", "REJECTED_EARLY": "Rejected early", "CLOSED": "Closed"}
        previous_portal = None
        for case in cases:
            portal, ident = case["portal"], case["id"]
            key = portal + ":" + ident
            if portal != previous_portal:
                await page.goto(args.url + ("/eligibility" if portal == "gem" else "/gail/eligibility"))
                previous_portal = portal
            await expect(page.locator("table.assessment-table")).to_be_visible(timeout=90000)
            if case["stage"]:
                await page.get_by_role("group", name="Filter by prequalification stage").get_by_role("button", name=re.compile("^" + re.escape(stage_labels[case["stage"]]) + r" \(")).click()
            button = page.locator('table button[data-report-key=' + json.dumps(key) + ']')
            for _ in range(100):
                if await button.count(): break
                await page.get_by_role("button", name="Next page", exact=True).click()
            await expect(button).to_be_visible()
            assert (await button.inner_text()).strip() == "", "PDF action is not icon-only"
            assert await button.get_attribute("aria-label") == "Download PDF report for " + ident
            await button.hover()
            await expect(page.get_by_role("tooltip")).to_have_text("Download PDF")
            await button.focus()
            await expect(page.get_by_role("tooltip")).to_be_visible()
            await page.screenshot(path=str(out / "ui" / f"tooltip-{portal}-{case['stage'] or 'older'}.png"))
            row_element = button.locator("xpath=ancestor::tr")
            await row_element.click(position={"x": 70, "y": 24})
            drawer = page.get_by_role("dialog")
            await expect(drawer).to_be_visible()
            drawer_text = await drawer.inner_text()
            assert norm(case["visibleId"]) in norm(drawer_text)
            assert case["verdict"].lower() in drawer_text.lower()
            source = next(row for row in reports[portal]["results"] if str(row.get("gail_tender_id") or row.get("bid_id")) == ident)
            findings = source.get("potential_requirements") or []
            for finding in findings:
                for field in ["clause", "reason", "status"]:
                    if finding.get(field):
                        assert norm(finding[field]) in norm(drawer_text), (key, "drawer", field, finding[field][:70])
            await drawer.screenshot(path=str(out / "ui" / f"drawer-{portal}-{case['stage'] or 'older'}.png"))
            (out / "ui" / f"drawer-{portal}-{case['stage'] or 'older'}.txt").write_text(drawer_text, encoding="utf-8")
            await drawer.get_by_role("button", name="Close", exact=True).click()
            before_url, before_pages = page.url, len(context.pages)
            async with page.expect_download(timeout=90000) as pending:
                await button.press("Enter")
            download = await pending.value
            dest = out / "ui" / f"actual-{portal}-{case['stage'] or 'older'}.pdf"
            await download.save_as(dest)
            assert page.url == before_url and len(context.pages) == before_pages
            await expect(page.get_by_role("dialog")).to_have_count(0)
            assert download.suggested_filename.startswith("TenderCrawl_" + ("GeM" if portal == "gem" else "GAIL") + "_")
            with fitz.open(dest) as document:
                text = "\n".join(page_.get_text() for page_ in document)
                flat = norm(text)
                assert norm(case["visibleId"]) in flat and norm(key) in flat
                assert norm(case["verdict"]) in flat
                if source.get("prequalification", {}).get("stage2_ran") is False:
                    assert "notevaluated" in flat
                else:
                    assert str(case["score"]) in text
                assert len(re.findall(r"\bR\d{3}\b", text)) == len(findings)
                for finding in findings:
                    for field in ["clause", "reason", "status"]:
                        if finding.get(field): assert norm(finding[field]) in flat, (key, "PDF", field, finding[field][:70])
                assert "notdocument-verified" in flat or "notrecorded" in flat, "Classification caveat missing"
                for n in sorted({0, len(document)//2, len(document)-1}):
                    document[n].get_pixmap(matrix=fitz.Matrix(1.2,1.2)).save(out / "ui" / f"actual-{portal}-{case['stage'] or 'older'}-page-{n+1}.png")
            omitted = [name for name in ["deep_analysis"] if source.get(name)]
            comparisons.append({**case, "download": dest.name, "pages": len(fitz.open(dest)), "all_requirement_statuses_clauses_reasons_match": True, "same_page_direct_download": True, "drawer_only_sections": omitted, "status": "PASS"})
            (out / "five-comparisons.json").write_text(json.dumps(comparisons, indent=2))
        for route, marker in [("/", "Tender"), ("/tenders", "Tender"), ("/gail/tenders", "GAIL"), ("/profile", "Company"), ("/schedule", "Schedule"), ("/logs", "log")]:
            await page.goto(args.url + route)
            await expect(page.locator("main")).to_contain_text(re.compile(marker, re.I), timeout=30000)
            assert not await page.locator("main").get_by_text("Not Found", exact=True).count()
            smoke.append({"route": route, "render_and_data_access": "PASS", "writes_performed": False})
        assert not forbidden, forbidden
        assert not errors, errors
        (out / "ui-verification.json").write_text(json.dumps({"layouts": layouts, "comparisons": comparisons, "smoke": smoke, "forbidden_requests": forbidden, "page_errors": errors}, indent=2))
        print(f"PASS: {len(layouts)} responsive layouts, {len(comparisons)} actual saved drawer/PDF comparisons, {len(smoke)} navigation checks", flush=True)
        await browser.close()


asyncio.run(main())
