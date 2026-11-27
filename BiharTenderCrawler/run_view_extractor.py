#!/usr/bin/env python3
"""Bihar stage 2 runner: extract the View data of the tenders collected by run_listing_crawler.py.

Calls bihar_view_extractor.extract_views (unchanged) with delays taken from bihar_config.json, after a pause so the
listing stage's requests and this stage's requests never run back to back.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

import requests

import bihar_run_common as common

HERE = common.HERE
sys.path.insert(0, str(HERE))
import bihar_view_extractor as extractor  # noqa: E402

LISTINGS = HERE / "bihar_tender_listings.json"
OUTPUT = HERE / "bihar_tender_view_results.json"
STAGE = "view"


def main() -> int:
    settings = common.load_settings()
    if not LISTINGS.is_file():
        print("No Bihar listing file found. Run the Bihar listing step first.", file=sys.stderr)
        return 1
    if not common.enforce_gap(STAGE, settings):
        return 1
    listing = common.read_json(LISTINGS, {})
    if not (isinstance(listing, dict) and listing.get("tenders")):
        # Nothing was found for the keywords: record an empty result (no portal requests), keeping the previous one aside.
        common.keep_previous(OUTPUT)
        extractor.write_checkpoint({
            "source": "BIHAR", "source_name": extractor.SOURCE_NAME, "source_url": extractor.LISTING_PAGE,
            "checked_at": datetime.now(timezone.utc).isoformat(), "input_listing_file": str(LISTINGS),
            "category": "latest", "keywords": listing.get("keywords", []) if isinstance(listing, dict) else [],
            "view_records_expected": 0, "view_records_processed": 0, "view_failures": [], "tenders": [],
            "processing": {"stage": "view_extraction", "completed": 0, "remaining": 0, "complete": True},
        }, OUTPUT)
        print("The listing has no tenders; saved an empty View result (the previous one is kept as bihar_tender_view_results.previous.json).")
        return 0
    common.pause(float(settings["stage_gap_seconds"]), "before opening the portal for View extraction")
    try:
        report = extractor.extract_views(
            LISTINGS, OUTPUT, float(settings["request_delay_seconds"]), float(settings["request_jitter_seconds"]),
            chunk_size=5, retries=2, limit=None, resume=False,
        )
    except RuntimeError as exc:
        print(f"CRAWLER STOPPED SAFELY: {exc}", file=sys.stderr)
        print(f"Completed View work is checkpointed at: {OUTPUT}", file=sys.stderr)
        return 1
    except (requests.RequestException, OSError, ValueError) as exc:
        print(f"VIEW EXTRACTION FAILED: {exc}", file=sys.stderr)
        return 1
    common.remember_run(STAGE)
    print(f"\nBihar View extraction completed: {len(report['tenders'])} records, {len(report['view_failures'])} failures.")
    print(f"JSON saved: {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
