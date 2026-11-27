#!/usr/bin/env python3
"""Conservative first-pass corrigendum check for five Bihar tenders.

This is a separate diagnostic script. It does not modify the native-UI crawler,
download attachments, or fetch corrigendum previews. It makes one portal page
navigation to establish a session and one getCorrigendumTenders API request.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

# Use the macOS/system certificate store when available. SSL verification
# remains enabled; this does not disable certificate checks.
try:
    import truststore
    truststore.inject_into_ssl()
    SYSTEM_CERT_STORE_ENABLED = True
except ImportError:
    SYSTEM_CERT_STORE_ENABLED = False

BASE_URL = "https://eproc2.bihar.gov.in/EPSV2Web/"
LISTING_PAGE = urljoin(BASE_URL, "openarea/tenderListingPage.action")
CORRIGENDUM_ENDPOINT = urljoin(BASE_URL, "rest/openarea/getCorrigendumTenders")

HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Auth-Token": "X-Requested-With",
    "Origin": "https://eproc2.bihar.gov.in",
    "Referer": LISTING_PAGE,
    "X-Requested-With": "XMLHttpRequest",
}
SENSITIVE_KEYS = {
    "authorization", "token", "jwt", "password", "sessionid", "cookie",
    "set-cookie", "proxy-authorization", "dsccertstring", "dscpublickey",
    "signhash", "datahash",
}
PAYLOAD = {
    "orgId": "538",
    "deptId": "",
    "dateParam": "",
    "startDate": None,
    "endDate": None,
    "closeDateFrom": "",
    "closeDateTo": "",
    "procatId": "",
    "typeId": "",
    "textFilter": None,
}
PARENT_KEYS = (
    "parentid", "parentId", "parentTenderId", "parent_tender_id",
    "currentparentid", "currentParentId", "orgtenderid", "currentOrgTenderId",
    "tenderid", "tenderId", "currenttenderid",
)


def redact(value):
    if isinstance(value, dict):
        return {
            k: redact(v) for k, v in value.items()
            if str(k).casefold() not in SENSITIVE_KEYS
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return re.sub(r"(?i)Bearer\s+[A-Za-z0-9._~+/=-]+", "Bearer <REDACTED>", value)
    return value


def extract_records(raw):
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict):
        for key in ("data", "result", "tenderList", "tenderlist", "records", "content"):
            value = raw.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
    raise RuntimeError(
        "Unrecognised corrigendum response structure. "
        f"Top-level type={type(raw).__name__}; "
        f"keys={list(raw)[:30] if isinstance(raw, dict) else 'n/a'}"
    )


def get_session():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()
        blocked = []

        def watch(response):
            if response.status in (403, 429):
                blocked.append(response.status)

        page.on("response", watch)
        print("Opening Bihar portal once to establish a session...", flush=True)
        response = page.goto(LISTING_PAGE, wait_until="domcontentloaded", timeout=60000)
        if response is not None and response.status in (403, 429):
            browser.close()
            raise RuntimeError(f"Portal returned HTTP {response.status}; stopping.")
        if blocked:
            status = blocked[0]
            browser.close()
            raise RuntimeError(f"Portal returned HTTP {status}; stopping immediately.")

        try:
            page.locator("input[ng-model='tenderFilter']").last.wait_for(
                state="visible", timeout=30000
            )
        except PlaywrightTimeoutError as exc:
            browser.close()
            raise RuntimeError(
                "Tender listing did not initialize; no API request was made."
            ) from exc

        html = page.content()
        token_match = re.search(
            r'<input\b(?=[^>]*\bid=["\']Authorization["\'])'
            r'(?=[^>]*\bvalue=["\'](Bearer\s+[^"\']+))[^>]*>',
            html,
            flags=re.IGNORECASE,
        )
        token = token_match.group(1).strip() if token_match else ""
        cookies = context.cookies()
        browser.close()

    if not token:
        raise RuntimeError("Could not obtain portal session token; no API request was made.")

    session = requests.Session()
    session.headers.update(HEADERS)
    session.headers["Authorization"] = token
    for cookie in cookies:
        session.cookies.set(
            cookie.get("name"), cookie.get("value"),
            domain=cookie.get("domain"), path=cookie.get("path", "/")
        )
    return session


def main():
    parser = argparse.ArgumentParser(
        description="Check corrigendum associations for the five previewed Bihar tenders"
    )
    parser.add_argument("--input", default="bihar_construction_test.json")
    parser.add_argument("--output", default="bihar_corrigendum_test.json")
    parser.add_argument("--min-delay", type=float, default=3.0)
    parser.add_argument("--jitter", type=float, default=1.5)
    args = parser.parse_args()

    if args.min_delay < 1 or args.jitter < 0:
        print("ERROR: use --min-delay >= 1 and --jitter >= 0", file=sys.stderr)
        return 2

    input_path = Path(args.input).expanduser().resolve()
    output_path = Path(args.output).expanduser().resolve()
    if not input_path.exists():
        print(f"ERROR: input file not found: {input_path}", file=sys.stderr)
        return 2

    source = json.loads(input_path.read_text(encoding="utf-8"))
    tenders = source.get("tenders", [])
    if len(tenders) != 5:
        print(
            f"ERROR: expected exactly 5 input tenders, found {len(tenders)}. "
            "Use the five-tender test JSON; do not expand this test yet.",
            file=sys.stderr,
        )
        return 2

    targets = []
    for tender in tenders:
        targets.append({
            "tender_id": str(tender.get("tender_id") or ""),
            "internal_tender_id": str(tender.get("internal_tender_id") or ""),
            "reference_no": str(tender.get("reference_no") or "").strip().casefold(),
            "subject": str(tender.get("subject") or "").strip().casefold(),
        })

    print("Target tenders:", ", ".join(x["tender_id"] for x in targets), flush=True)
    print("Corrigendum lookup: one API request; no attachment downloads.", flush=True)

    session = get_session()
    delay = args.min_delay + random.uniform(0, args.jitter)
    print(f"Waiting {delay:.1f}s before the single corrigendum request...", flush=True)
    time.sleep(delay)

    try:
        response = session.post(
            CORRIGENDUM_ENDPOINT,
            json=PAYLOAD,
            timeout=45,
        )
    except requests.exceptions.SSLError as exc:
        if not SYSTEM_CERT_STORE_ENABLED:
            print(
                "SSL ERROR: certificate verification failed. Install truststore "
                "inside this .venv with: python -m pip install truststore\n"
                "Then run this script again. SSL verification remains enabled; "
                "no retry was attempted.",
                file=sys.stderr,
            )
        else:
            print(
                "SSL ERROR: certificate verification still failed while using "
                "the system certificate store. Check the portal certificate chain, "
                "network proxy, or HTTPS inspection software. No retry was attempted.",
                file=sys.stderr,
            )
        return 1
    except requests.RequestException as exc:
        print(f"NETWORK ERROR: {exc}; no retry attempted.", file=sys.stderr)
        return 1

    if response.status_code in (403, 429):
        print(
            f"PORTAL BLOCK/THROTTLE: HTTP {response.status_code}. "
            "Stopped immediately; do not retry or bypass.",
            file=sys.stderr,
        )
        return 1
    response.raise_for_status()

    try:
        raw = response.json()
    except ValueError:
        print(
            "ERROR: corrigendum endpoint did not return JSON. "
            f"Response preview: {response.text[:400]!r}",
            file=sys.stderr,
        )
        return 1

    records = extract_records(raw)
    print(f"Corrigendum listing records returned: {len(records)}", flush=True)

    # First-pass association is deliberately conservative: exact ID matches
    # against likely parent/original-tender fields, plus exact reference match.
    results = []
    for target in targets:
        id_matches = []
        ref_matches = []
        for record in records:
            for key in PARENT_KEYS:
                value = record.get(key)
                if value is not None and str(value) in {
                    target["tender_id"], target["internal_tender_id"]
                }:
                    id_matches.append({"matched_field": key, "record": redact(record)})
                    break
            if target["reference_no"]:
                ref = str(
                    record.get("currenttenderrefno")
                    or record.get("tenderrefno")
                    or record.get("reference_no")
                    or ""
                ).strip().casefold()
                if ref and ref == target["reference_no"]:
                    ref_matches.append(redact(record))

        # Deduplicate records by JSON representation.
        unique = {}
        for item in id_matches:
            unique[json.dumps(item["record"], sort_keys=True, default=str)] = item
        unique_ref = {
            json.dumps(item, sort_keys=True, default=str): item for item in ref_matches
        }
        results.append({
            "tender_id": target["tender_id"],
            "internal_tender_id": target["internal_tender_id"],
            "reference_no": target["reference_no"],
            "association_status": (
                "candidate_match_found"
                if unique or unique_ref else "no_exact_match_in_corrigendum_listing"
            ),
            "id_field_matches": list(unique.values()),
            "reference_matches": list(unique_ref.values()),
        })

    report = {
        "source": "BIHAR",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "input_file": str(input_path),
        "corrigendum_endpoint": CORRIGENDUM_ENDPOINT,
        "request_count_for_corrigendum_lookup": 1,
        "request_payload": PAYLOAD,
        "corrigendum_listing_record_count": len(records),
        "response_top_level_keys": list(raw.keys()) if isinstance(raw, dict) else None,
        "sample_record_keys": list(records[0].keys()) if records else [],
        "targets_checked": len(targets),
        "results": results,
        "raw_corrigendum_records": redact(records),
        "note": (
            "Candidate association only. Confirm field semantics before treating "
            "a match as a verified parent-corrigendum relationship. No corrigendum "
            "preview or attachment was downloaded."
        ),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp = output_path.with_suffix(output_path.suffix + ".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(output_path)

    print("\nCorrigendum association candidates:")
    for item in results:
        print(
            f"  Tender {item['tender_id']}: {item['association_status']} "
            f"(ID matches={len(item['id_field_matches'])}, "
            f"reference matches={len(item['reference_matches'])})"
        )
    print(f"\nSaved diagnostic report: {output_path}")
    print(
        "No corrigendum detail previews or files were requested. "
        "Review this report before adding any further requests."
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, requests.RequestException) as exc:
        print(f"STOPPED SAFELY: {exc}", file=sys.stderr)
        raise SystemExit(1)
