"""Actual Chromium UI/export checks with local, synthetic API responses; no jobs or external requests."""
from pathlib import Path
from urllib.parse import urlparse
import argparse
import asyncio
import copy
import json
import re
import fitz
from playwright.async_api import async_playwright, expect

parser = argparse.ArgumentParser()
parser.add_argument("--url", default="http://127.0.0.1:5183")
parser.add_argument("--verification", required=True, type=Path)
args = parser.parse_args()
output = args.verification.resolve()
fixtures = json.loads((output / "pdfs/ui-fixtures.json").read_text(encoding="utf-8"))
ui = output / "ui"
ui.mkdir(exist_ok=True)
class Results(list):
    def append(self, result):
        super().append(result)
        (output / "ui-partial-results.json").write_text(json.dumps(self, indent=2), encoding="utf-8")
        print(result["status"], result["test"], flush=True)

results = Results()

def report_response(inputs):
    report = {**inputs[0]["assessment"], "tenders_evaluated": len(inputs), "pdfs_with_extractable_text": len(inputs), "results": [item["row"] for item in inputs]}
    return {"exists": True, "profileReady": True, "tendersExist": True, "report": report, "results": report["results"], "warnings": []}

async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        context = await browser.new_context(accept_downloads=True, viewport={"width": 1800, "height": 1100})
        errors, external, forbidden, downloads, baseline_font_requests = [], [], [], [], []
        state = {"gem": copy.deepcopy(fixtures["gem"]), "gail": copy.deepcopy(fixtures["gail"]), "font_fault": False, "font_delay": False, "phase": "normal", "api_reads": []}

        def raw_gem():
            return [{key: item["row"].get(key) for key in ["bid_id", "item_description", "department", "start_date", "end_date", "bid_url"]} for item in state["gem"][:2]] + [{"bid_id": "GEM/TEST/UNASSESSED_RAW", "item_description": "Unassessed raw tender", "matched_keywords": []}]

        def raw_gail():
            return [{"tender_id": item["row"]["gail_tender_id"], "reference_no": item["row"]["bid_id"], "subject": item["row"].get("item_description"), "documents": [], "corrigendum_count": 0, "also_on_gem": False} for item in state["gail"]] + [{"tender_id": "88888", "reference_no": "GAIL/RAW/UNASSESSED", "subject": "Unassessed GAIL tender", "documents": [], "corrigendum_count": 0, "also_on_gem": False}]

        async def route_request(route):
            request = route.request
            parsed = urlparse(request.url)
            # index.html already declares Google UI fonts in the supplied baseline.
            # Fulfil that existing stylesheet locally; the report renderer has no remote fonts.
            if parsed.hostname == "fonts.googleapis.com" and parsed.path == "/css2":
                baseline_font_requests.append(request.url)
                await route.fulfill(status=200, content_type="text/css", body="/* Existing UI font request fulfilled by local test fixture. */")
                return
            if parsed.hostname not in {"127.0.0.1", "localhost"}:
                external.append(request.url)
                await route.abort()
                return
            if request.method != "GET":
                forbidden.append(request.method + " " + parsed.path)
                await route.abort()
                return
            if parsed.path.endswith(".ttf"):
                if state["font_fault"]:
                    await route.fulfill(status=503, body="Intentional font failure for retry test")
                    return
                if state["font_delay"]:
                    await asyncio.sleep(0.6)
            if not parsed.path.startswith("/api/"):
                await route.continue_()
                return
            state["api_reads"].append(parsed.path)
            if parsed.path == "/api/status": data = {"running": {}, "pythonFound": True, "schedulerRunning": False}
            elif parsed.path == "/api/overview":
                data = {"tenders": raw_gem(), "tenderMeta": {}, "pdfs": [], "pdfCount": 0, "pdfFiles": {}, "config": {}, "lastUpdate": None, "eligibility": {"exists": True, **report_response(state["gem"])["report"]}, "profileSummary": {"company_name": "Example Procurement Services LLP"}, "running": {}, "warnings": []}
            elif parsed.path == "/api/eligibility": data = report_response(state["gem"])
            elif parsed.path == "/api/tenders": data = {"exists": True, "tenders": raw_gem(), "meta": {}, "pdfFiles": {}, "warnings": []}
            elif parsed.path == "/api/gail/tenders": data = {"exists": True, "tenders": raw_gail(), "warnings": [], "run_timestamp": None}
            elif parsed.path.startswith("/api/gail/logs/"): data = {"text": "", "file": "local-fixture", "warnings": []}
            elif parsed.path == "/api/gail/eligibility": data = report_response(state["gail"])
            elif parsed.path == "/api/gail/status":
                data = {"configured": True, "gailRoot": "synthetic-local-fixture", "pythonFound": False, "scriptsFound": {}, "running": {}, "outputs": {}, "matcherReport": {"exists": True, "generated_at": fixtures["gail"][0]["assessment"]["generated_at"]}}
            elif parsed.path in {"/api/eligibility/download", "/api/gail/eligibility/download"}:
                which = "gail" if "/gail/" in parsed.path else "gem"
                await route.fulfill(status=200, content_type="application/json", headers={"Content-Disposition": 'attachment; filename="eligibility_results.json"'}, body=json.dumps(report_response(state[which])["report"]))
                return
            else:
                forbidden.append("unexpected API " + parsed.path)
                await route.fulfill(status=404, body="Unexpected test request")
                return
            await route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

        await context.route("**/*", route_request)
        page = await context.new_page()
        page.on("pageerror", lambda error: errors.append({"phase": state["phase"], "message": str(error)}))
        page.on("console", lambda message: errors.append({"phase": state["phase"], "message": message.text}) if message.type == "error" else None)
        page.on("download", lambda download: downloads.append(download.suggested_filename))

        async def save_pdf(button, name, identity, key, keyboard=None):
            before = len(downloads)
            async with page.expect_download(timeout=60000) as pending:
                if keyboard:
                    await button.focus()
                    await button.press(keyboard)
                else:
                    await button.click()
            download = await pending.value
            dest = ui / (name + ".pdf")
            await download.save_as(dest)
            await expect(page.get_by_role("dialog")).to_have_count(0)
            assert len(downloads) == before + 1
            assert re.fullmatch(r"TenderCrawl_(GeM|GAIL)_[A-Za-z0-9._-]+\.pdf", download.suggested_filename)
            with fitz.open(dest) as doc:
                text = re.sub(r"\s+", " ", "\n".join(p.get_text() for p in doc)).replace("\u200b", "")
                assert identity in text and key in text, (name, "wrong identity")
                assert "OTHER_TENDER_LEAK" not in text
            return dest

        await page.goto(args.url + "/eligibility")
        buttons = page.locator("button[data-report-key]")
        await expect(buttons).to_have_count(10)
        await expect(page.get_by_role("button", name="Diagnostic report", exact=True)).to_have_count(1)
        assert await page.locator('a[href="/api/eligibility/download"]').count() == 1
        # The expensive runtime and font files must not be loaded while merely browsing assessments.
        await page.screenshot(path=str(ui / "gem-actions.png"), full_page=True)
        state["font_delay"] = True
        button = page.locator('[data-report-key="gem:GEM/TEST/POTENTIAL"]')
        async with page.expect_download(timeout=60000) as pending:
            await button.click()
            await expect(button).to_be_disabled()
            await expect(button).to_contain_text("Generating")
        download = await pending.value
        await download.save_as(ui / "gem-ui-potential.pdf")
        state["font_delay"] = False
        await expect(page.get_by_role("dialog")).to_have_count(0)
        for stage in ["NON_POTENTIAL", "REJECTED_EARLY", "CLOSED"]:
            await save_pdf(page.locator(f'[data-report-key="gem:GEM/TEST/{stage}"]'), "gem-ui-" + stage.lower(), "GEM/TEST/" + stage, "gem:GEM/TEST/" + stage)
        results.append({"test": "all four GeM stages export and do not open drawers", "status": "PASS"})
        unicode_pdf = await save_pdf(page.locator('[data-report-key="gem:GEM/TEST/UNICODE"]'), "browser-unicode", "GEM/TEST/UNICODE", "gem:GEM/TEST/UNICODE")
        with fitz.open(unicode_pdf) as doc:
            text = "\n".join(p.get_text() for p in doc)
            assert "\u20b9" in text and sum("\u0900" <= c <= "\u097f" for c in text) > 30
            assert "U+F050" in text
        results.append({"test": "browser Blob generation with Devanagari, rupee, symbols and explicit private glyph notation", "status": "PASS"})

        await save_pdf(button, "keyboard-enter", "GEM/TEST/POTENTIAL", "gem:GEM/TEST/POTENTIAL", "Enter")
        await save_pdf(button, "keyboard-space", "GEM/TEST/POTENTIAL", "gem:GEM/TEST/POTENTIAL", "Space")
        results.append({"test": "button Enter/Space propagation", "status": "PASS"})

        before = len(downloads)
        async with page.expect_download(timeout=60000) as pending:
            await button.evaluate("button => { button.click(); button.click(); }")
        await (await pending.value).save_as(ui / "rapid-click.pdf")
        await expect(button).to_be_enabled()
        assert len(downloads) == before + 1
        results.append({"test": "rapid duplicate-click prevention", "status": "PASS"})

        # Click the row itself, preserving the existing evidence drawer.
        await page.get_by_text("GEM/TEST/POTENTIAL", exact=True).first.click()
        await expect(page.get_by_role("dialog")).to_have_count(1)
        await expect(page.get_by_role("dialog")).to_contain_text("Matching explanation")
        await page.keyboard.press("Escape")
        await expect(page.get_by_role("dialog")).to_have_count(0)
        await page.get_by_role("button", name="Diagnostic report", exact=True).click()
        async with page.expect_download(timeout=60000) as pending:
            await page.get_by_role("dialog").locator('[data-report-key="gem:GEM/TEST/NON_POTENTIAL"]').click()
        await (await pending.value).save_as(ui / "gem-diagnostic-individual.pdf")
        await expect(page.get_by_role("dialog")).to_have_count(1)
        async with page.expect_download() as pending:
            await page.get_by_role("button", name="Download report (.txt)", exact=True).click()
        assert (await pending.value).suggested_filename.endswith(".txt")
        await page.keyboard.press("Escape")
        async with page.expect_download() as pending:
            await page.locator('a[href="/api/eligibility/download"]').click()
        assert (await pending.value).suggested_filename.endswith(".json")
        results.append({"test": "GeM detail drawer and existing diagnostic TXT/JSON preserved", "status": "PASS"})

        await page.get_by_role("button", name=re.compile(r"^Closed \(")).click()
        await expect(buttons).to_have_count(1)
        await expect(buttons).to_have_attribute("data-report-key", "gem:GEM/TEST/CLOSED")
        await page.get_by_role("button", name=re.compile(r"^All stages \(")).click()
        await expect(buttons).to_have_count(10)
        await page.get_by_role("button", name="Score", exact=True).click()
        await expect(buttons).to_have_count(10)
        await page.get_by_role("button", name="Next page", exact=True).click()
        await expect(buttons).to_have_count(2)
        await page.get_by_role("button", name="Previous page", exact=True).click()
        await expect(buttons).to_have_count(10)
        results.append({"test": "stage filter, score sort and pagination", "status": "PASS"})

        await page.get_by_role("link", name="GAIL eligibility", exact=True).click()
        await expect(buttons).to_have_count(2)
        await save_pdf(page.locator('[data-report-key="gail:46915"]'), "gail-ui-older", "GEM/TEST/SHARED_REFERENCE", "gail:46915")
        await page.screenshot(path=str(ui / "gail-actions.png"), full_page=True)
        await page.get_by_text("GEM/TEST/SHARED_REFERENCE", exact=True).first.click()
        await expect(page.get_by_role("dialog")).to_contain_text("GAIL documents, corrigenda & evidence")
        await page.keyboard.press("Escape")
        await page.get_by_role("button", name="Diagnostic report", exact=True).click()
        await page.get_by_role("dialog").locator("summary").filter(has_text="GEM/TEST/SHARED_REFERENCE").click()
        async with page.expect_download(timeout=60000) as pending:
            await page.get_by_role("dialog").locator('[data-report-key="gail:46915"]').click()
        await (await pending.value).save_as(ui / "gail-diagnostic-individual.pdf")
        await expect(page.get_by_role("dialog")).to_have_count(1)
        async with page.expect_download() as pending:
            await page.get_by_role("button", name="Download report (.txt)", exact=True).click()
        assert (await pending.value).suggested_filename.endswith(".txt")
        await page.keyboard.press("Escape")
        async with page.expect_download() as pending:
            await page.locator('a[href="/api/gail/eligibility/download"]').click()
        assert (await pending.value).suggested_filename.endswith(".json")
        await page.get_by_role("button", name="Keyword: matched (1)", exact=True).click()
        await expect(buttons).to_have_count(1)
        await expect(buttons).to_have_attribute("data-report-key", "gail:46915")
        results.append({"test": "GAIL export, correct internal ID, drawer, diagnostic TXT/JSON and keyword filter", "status": "PASS"})

        # Additional list surfaces reuse the same component; unassessed discovery records get no action.
        await page.get_by_role("link", name="Tender listings", exact=False).click()
        await expect(buttons).to_have_count(2)
        await expect(page.get_by_role("row").filter(has_text="GEM/TEST/UNASSESSED_RAW").locator("[data-report-key]")).to_have_count(0)
        await save_pdf(page.locator('[data-report-key="gem:GEM/TEST/NON_POTENTIAL"]'), "gem-discovery-assessed", "GEM/TEST/NON_POTENTIAL", "gem:GEM/TEST/NON_POTENTIAL")
        await page.get_by_role("link", name="Overview", exact=True).click()
        await expect(page.locator("table button[data-report-key]")).to_have_count(2)
        await expect(page.locator(".assistant-card button[data-report-key]")).to_have_count(1)
        await expect(page.get_by_role("row").filter(has_text="GEM/TEST/UNASSESSED_RAW").locator("[data-report-key]")).to_have_count(0)
        await save_pdf(page.locator(".assistant-card button[data-report-key]"), "overview-top-match", "GEM/TEST/POTENTIAL", "gem:GEM/TEST/POTENTIAL")
        await page.screenshot(path=str(ui / "overview-actions.png"), full_page=True)
        await page.get_by_role("link", name="GAIL tenders", exact=True).click()
        await expect(buttons).to_have_count(2)
        await expect(page.get_by_role("row").filter(has_text="GAIL/RAW/UNASSESSED").locator("[data-report-key]")).to_have_count(0)
        await save_pdf(page.locator('[data-report-key="gail:46915"]'), "gail-discovery-assessed", "GEM/TEST/SHARED_REFERENCE", "gail:46915")
        await page.get_by_role("cell", name="GEM/TEST/SHARED_REFERENCE", exact=True).click()
        await expect(page.get_by_role("dialog")).to_contain_text("Tender details")
        await page.keyboard.press("Escape")
        results.append({"test": "Overview, top match, GeM/GAIL discovery and diagnostic individual actions; unassessed rows excluded", "status": "PASS"})
        await page.get_by_role("link", name="GAIL eligibility", exact=True).click()

        # A fresh page has an empty font cache. Fail only local fonts, then retry successfully.
        state["phase"] = "intentional-font-failure"
        state["font_fault"] = True
        await page.reload()
        failing = page.locator('[data-report-key="gail:46915"]')
        await failing.click()
        await expect(page.get_by_role("alert")).to_contain_text("PDF report could not be generated")
        await expect(failing).to_be_enabled()
        await page.screenshot(path=str(ui / "retry-message.png"), full_page=True)
        state["font_fault"] = False
        state["phase"] = "normal"
        await save_pdf(failing, "gail-retry", "GEM/TEST/SHARED_REFERENCE", "gail:46915")
        results.append({"test": "actionable local-font failure and successful retry", "status": "PASS"})

        # Wait until queries are stale, hold fonts during generation, then trigger a real query refresh.
        await page.goto(args.url + "/eligibility")
        await expect(page.locator('[data-report-key="gem:GEM/TEST/POTENTIAL"]')).to_have_count(1)
        await page.wait_for_timeout(5100)
        hold = asyncio.Event()
        async def hold_font(route):
            await hold.wait()
            await route.continue_()
        await page.route("**/*.ttf", hold_font)
        original = page.locator('[data-report-key="gem:GEM/TEST/POTENTIAL"]')
        async with page.expect_download(timeout=60000) as pending:
            await original.click()
            await expect(original).to_be_disabled()
            state["gem"][0]["row"]["bid_id"] = "GEM/TEST/REFRESHED_OTHER"
            state["gem"][0]["row"]["potential_requirements"][0]["reason"] = "OTHER_TENDER_LEAK"
            await page.evaluate("window.dispatchEvent(new Event('visibilitychange'))")
            await expect(page.locator('[data-report-key="gem:GEM/TEST/REFRESHED_OTHER"]')).to_have_count(1)
            hold.set()
        downloaded = await pending.value
        await downloaded.save_as(ui / "snapshot-during-refresh.pdf")
        with fitz.open(ui / "snapshot-during-refresh.pdf") as doc:
            text = "\n".join(p.get_text() for p in doc)
            assert "GEM/TEST/POTENTIAL" in text and "OTHER_TENDER_LEAK" not in text and "REFRESHED_OTHER" not in text
        await page.unroute("**/*.ttf", hold_font)
        results.append({"test": "snapshot identity survives React Query refresh during font loading", "status": "PASS"})

        assert not external, external
        assert not forbidden, forbidden
        unexpected_errors = [item for item in errors if item["phase"] != "intentional-font-failure"]
        assert not unexpected_errors, unexpected_errors
        results.append({"test": "no unexpected browser errors, external requests, or business/job API calls", "status": "PASS"})
        (output / "ui-results.json").write_text(json.dumps({"results": results, "console_errors": errors, "external_requests": external, "preexisting_ui_font_requests_fulfilled_locally": baseline_font_requests, "forbidden_requests": forbidden, "downloads": downloads, "fixture_api_reads": state["api_reads"]}, indent=2), encoding="utf-8")
        await browser.close()
        for result in results: print(result["status"], result["test"])

asyncio.run(main())
