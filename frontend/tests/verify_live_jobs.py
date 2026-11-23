"""Explicit one-page real GeM/GAIL listing smoke tests through the live UI.

Never invokes pipelines, matching, document downloads, extraction or scheduler.
"""
from pathlib import Path
from urllib.parse import urlparse
import asyncio
import argparse
import json
import time
from playwright.async_api import async_playwright, expect, Error as PlaywrightError

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "iterations/ui-runtime-20261121"
LIVE = ROOT / "runtime/live"
URL = "http://127.0.0.1:8798"
parser = argparse.ArgumentParser()
parser.add_argument("--details-only", action="store_true")
args = parser.parse_args()


async def main():
    settings = json.loads((LIVE / "scheduler_config.json").read_text())
    assert settings["enabled"] is False and settings["max_pages"] == 1 and settings["max_results"] <= 3
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width": 1440, "height": 1000})
        async def guard(route):
            u = urlparse(route.request.url)
            if u.hostname == "fonts.googleapis.com":
                await route.fulfill(content_type="text/css", body="/* Baseline UI font request fulfilled locally. */")
            elif u.hostname not in {"localhost", "127.0.0.1"}:
                await route.abort()
            elif route.request.method != "GET" and u.path not in {"/api/run/crawler", "/api/gail/run/gail_listing", "/api/gail/run/gail_details"}:
                raise AssertionError("Unexpected write/job request: " + u.path)
            else:
                await route.continue_()
        await context.route("**/*", guard)
        page = await context.new_page()
        results = json.loads((OUT / "live-job-results.json").read_text()) if args.details_only else []
        jobs = [
            ("gem", "/tenders", "/api/run/crawler", "crawler", "/api/status", "/api/logs/crawler", LIVE / "tender_results.json"),
            ("gail", "/gail/tenders", "/api/gail/run/gail_listing", "gail_listing", "/api/gail/status", "/api/gail/logs/gail_listing", LIVE / "gail/output/gail_active_tenders.json"),
            ("gail-detail", "/gail/tenders", "/api/gail/run/gail_details", "gail_details", "/api/gail/status", "/api/gail/logs/gail_details", LIVE / "gail/output/gail_tender_details.json"),
        ]
        for portal, route, endpoint, job, status_path, log_path, output in (jobs[-1:] if args.details_only else jobs):
            await page.goto(URL + route)
            old_mtime = output.stat().st_mtime if output.exists() else 0
            await expect(page.get_by_role("button", name="Run crawler", exact=True)).to_be_visible(timeout=60000)
            if portal != "gem": await page.get_by_role("button", name="Run a step", exact=True).click()
            async with page.expect_response(lambda r: r.request.method == "POST" and urlparse(r.url).path == endpoint, timeout=30000) as pending:
                if portal == "gem": await page.get_by_role("button", name="Run crawler", exact=True).click()
                else: await page.get_by_role("menuitemradio", name="Fetch tender details" if job == "gail_details" else "Crawl GAIL listing", exact=True).click()
            response = await pending.value
            body = await response.json()
            print(portal, "launch HTTP", response.status, flush=True)
            if response.status != 200:
                results.append({"portal": portal, "launch_status": response.status, "message": body, "real_crawl_success": False})
                continue
            started = body.get("running", {}).get(job)
            assert started and started["pid"], body
            await page.screenshot(path=str(OUT / "ui" / f"live-{portal}-running.png"))
            deadline = time.monotonic() + 240
            last_print = 0
            completion = None
            while time.monotonic() < deadline:
                try:
                    state = await (await context.request.get(URL + status_path, timeout=30000)).json()
                except PlaywrightError:
                    print(portal, "retrying read-only status request", flush=True)
                    await asyncio.sleep(1)
                    continue
                completion = state.get("completed", {}).get(job)
                if completion: break
                if time.monotonic() - last_print > 15:
                    print(portal, "real listing process still running", started["pid"], flush=True); last_print = time.monotonic()
                await asyncio.sleep(2)
            if not completion:
                # Stop only the exact process returned by this smoke launch, and its children.
                import psutil
                proc = psutil.Process(started["pid"])
                assert str(LIVE).lower() in " ".join(proc.cmdline()).lower()
                for child in proc.children(recursive=True): child.terminate()
                proc.terminate()
                completion = {"exitCode": None, "error": "Stopped after the explicit 240-second smoke-test bound"}
            log = await (await context.request.get(URL + log_path)).json()
            (OUT / f"live-{portal}-crawl.log").write_text(log["text"], encoding="utf-8")
            changed = output.exists() and output.stat().st_mtime > old_mtime
            info = json.loads(output.read_text(encoding="utf-8")) if changed else {}
            if portal == "gem":
                metadata = {name: info.get(name) for name in ["scraped_at", "max_pages", "max_results", "pages_visited_total", "records_saved", "stop_reasons"]}
                success = completion.get("exitCode") == 0 and changed and (info.get("records_saved") or 0) > 0
            elif portal == "gail":
                metadata = {name: info.get(name) for name in ["run_timestamp", "pages_crawled", "total_records_collected", "unique_records"]}
                success = completion.get("exitCode") == 0 and changed and (info.get("unique_records") or 0) > 0
            else:
                metadata = {name: info.get(name) for name in ["run_timestamp", "total_tenders_processed", "successful", "failed"]}
                success = completion.get("exitCode") == 0 and changed and len(info.get("tenders", [])) == 1
                visible = await (await context.request.get(URL + "/api/gail/tenders")).json()
                assert [str(t["tender_id"]) for t in visible["tenders"]] == [str(t["tender_id"]) for t in info.get("tenders", [])]
                metadata["visible_through_tenders_api"] = True
            await page.get_by_role("button", name="Refresh data", exact=True).click()
            await page.screenshot(path=str(OUT / "ui" / f"live-{portal}-finished.png"))
            results.append({"portal": portal, "launch_status": response.status, "pid": started["pid"], "completion": completion, "output_changed": changed, "metadata": metadata, "real_crawl_success": success})
            (OUT / "live-job-results.json").write_text(json.dumps(results, indent=2))
            print(portal, "completed", completion, "fresh records:", success, flush=True)
        await browser.close()


asyncio.run(main())
