#!/usr/bin/env python3
"""Bihar stage 1 runner: collect listings for every keyword in TenderCrawl's scheduler_config.json.

Calls bihar_listing_scraper.crawl_listings (unchanged) once per keyword, with a pause between keywords, and merges
the results into bihar_tender_listings.json (one entry per tender, with every keyword that matched it).
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import bihar_run_common as common

HERE = common.HERE
sys.path.insert(0, str(HERE))
import bihar_listing_scraper as scraper  # noqa: E402

OUTPUT = HERE / "bihar_tender_listings.json"
STAGE = "listing"


def main() -> int:
    settings = common.load_settings()
    keywords = common.load_keywords()
    if not keywords:
        print("No keywords configured. Add keywords on the Schedule & keywords page (scheduler_config.json).", file=sys.stderr)
        return 1
    if not common.enforce_gap(STAGE, settings):
        return 1

    merged: dict[str, dict] = {}
    found = filtered = 0
    failures: list[str] = []
    no_matches: list[str] = []
    first = True
    for keyword in keywords:
        if not first:
            common.pause(float(settings["keyword_gap_seconds"]), f"before the next keyword ('{keyword}')")
        first = False
        temp = HERE / ".bihar_listing_keyword.tmp.json"
        print(f"\n=== Keyword: {keyword} ===", flush=True)
        try:
            report = scraper.crawl_listings(
                keyword, float(settings["request_delay_seconds"]), float(settings["request_jitter_seconds"]),
                temp, int(settings["max_tenders_per_keyword"]) if settings["max_tenders_per_keyword"] else None,
            )
        except RuntimeError as exc:
            message = str(exc)
            if "returned no tender rows" in message:  # the portal has nothing for this keyword: a result, not an error
                print(f"Keyword '{keyword}': the Bihar portal has no tenders matching it right now.", flush=True)
                no_matches.append(keyword)
                continue
            print(f"Keyword '{keyword}': {message}", file=sys.stderr, flush=True)
            failures.append(keyword)
            if "403" in message or "429" in message or "Stopping immediately" in message:
                print("The portal asked us to slow down. Stopping the whole run; try again later.", file=sys.stderr, flush=True)
                break
            continue
        finally:
            try:
                temp.unlink()
            except OSError:
                pass
        found = max(found, int(report.get("listing_tenders_found") or 0))
        filtered += int(report.get("portal_filtered_tenders_found") or 0)
        for tender in report.get("tenders") or []:
            key = str(tender.get("tender_id") or tender.get("internal_tender_id") or tender.get("bid_id"))
            if key in merged:
                known = merged[key].setdefault("matched_keywords", [])
                known.extend(k for k in tender.get("matched_keywords") or [] if k not in known)
            else:
                merged[key] = tender

    common.remember_run(STAGE)  # the gap between runs counts from the end of this one
    if not merged and failures:
        print("No Bihar tenders were collected because of the errors above; the existing listing file was left unchanged.", file=sys.stderr)
        return 1
    if not merged:
        common.keep_previous(OUTPUT)
        print("No Bihar tender matches any configured keyword. Saved an empty listing (the previous one is kept as bihar_tender_listings.previous.json).", flush=True)
    tenders = list(merged.values())
    report = {
        "source": "BIHAR", "source_name": scraper.SOURCE_NAME, "source_url": scraper.LISTING_PAGE,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "category": "latest", "keywords": keywords,
        "keyword_filter_method": "Bihar portal native UI input + client-side More control (one run per configured keyword)",
        "listing_tenders_found": found, "portal_filtered_tenders_found": filtered,
        "tenders_selected": len(tenders), "processing_limit": int(settings["max_tenders_per_keyword"]) if settings["max_tenders_per_keyword"] else None,
        "unmatched_ui_tender_ids": [], "keywords_without_results": no_matches, "keywords_failed": failures,
        "tenders": tenders,
        "processing": {"stage": "listing_collection", "complete": not failures},
    }
    scraper.write_checkpoint(report, OUTPUT)
    print(f"\nBihar listing collection completed: {len(tenders)} tenders for {len(keywords)} keyword(s).")
    print(f"JSON saved: {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
