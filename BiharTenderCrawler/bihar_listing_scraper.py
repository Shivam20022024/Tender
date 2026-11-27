#!/usr/bin/env python3
"""Stage 1: collect Bihar tenders using the portal's native keyword filter.

This stage ONLY captures matching tender listing records. It does not open View
previews or download documents. Output is a separate JSON file consumed by
bihar_view_extractor.py.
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
from typing import Any
from urllib.parse import urljoin

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

try:
    import truststore
    truststore.inject_into_ssl()
    SYSTEM_CERT_STORE_ENABLED = True
except ImportError:
    SYSTEM_CERT_STORE_ENABLED = False

BASE_URL = "https://eproc2.bihar.gov.in/EPSV2Web/"
LISTING_PAGE = urljoin(BASE_URL, "openarea/tenderListingPage.action")
API = urljoin(BASE_URL, "rest/")
OUTPUT_FILE = Path(__file__).resolve().parent / "bihar_tender_listings.json"
SOURCE_NAME = "Bihar eProcurement"

DEFAULT_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Auth-Token": "X-Requested-With",
    "Origin": "https://eproc2.bihar.gov.in",
    "Referer": LISTING_PAGE,
    "X-Requested-With": "XMLHttpRequest",
}

SENSITIVE_KEYS = {
    "dsccertstring", "dscpublickey", "signhash", "datahash",
    "authorization", "token", "jwt", "password", "sessionid",
    "cookie", "set-cookie", "proxy-authorization",
}


class RateLimitedClient:
    """Apply a delay to all outbound requests made through this client."""
    def __init__(self, session: requests.Session, min_delay: float, jitter: float, retries: int):
        self.session = session
        self.min_delay = max(0.0, min_delay)
        self.jitter = max(0.0, jitter)
        self.retries = max(0, retries)
        self.last_request_at = 0.0

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        attempt = 0
        while True:
            since_last = time.monotonic() - self.last_request_at
            wait_for = max(0.0, self.min_delay - since_last)
            if self.last_request_at:
                wait_for += random.uniform(0.0, self.jitter)
            if wait_for > 0:
                time.sleep(wait_for)

            self.last_request_at = time.monotonic()
            try:
                response = self.session.request(method, url, **kwargs)
            except (requests.Timeout, requests.ConnectionError) as exc:
                if attempt >= self.retries:
                    raise
                pause = min(60.0, 5.0 * (2 ** attempt))
                print(f"  Temporary connection issue: {exc}. Waiting {pause:.0f}s before retry.")
                time.sleep(pause)
                attempt += 1
                continue

            if response.status_code in (403, 429):
                retry_after = response.headers.get("Retry-After")
                detail = f"HTTP {response.status_code} from portal"
                if retry_after:
                    detail += f" (Retry-After: {retry_after})"
                raise RuntimeError(
                    detail + ". Stopping immediately to avoid further requests. "
                    "Wait before trying again; do not rotate IPs or bypass the restriction."
                )

            if response.status_code in (500, 502, 503, 504) and attempt < self.retries:
                pause = min(60.0, 5.0 * (2 ** attempt))
                print(f"  Portal returned HTTP {response.status_code}. Waiting {pause:.0f}s before retry.")
                time.sleep(pause)
                attempt += 1
                continue

            response.raise_for_status()
            return response


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    value = re.sub(r"\s+", " ", str(value)).strip()
    return value or None


def safe_json(value: Any) -> Any:
    """Remove authentication, signing and certificate material recursively."""
    if isinstance(value, dict):
        return {
            key: safe_json(val)
            for key, val in value.items()
            if str(key).casefold() not in SENSITIVE_KEYS
        }
    if isinstance(value, list):
        return [safe_json(item) for item in value]
    if isinstance(value, str):
        return re.sub(r"(?i)Bearer\s+[A-Za-z0-9._~+/=-]+", "Bearer <REDACTED>", value)
    return value


def timestamp_to_iso(value: Any) -> str | None:
    try:
        number = int(value)
        if number <= 0:
            return None
        return datetime.fromtimestamp(number / 1000, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def get_api_json(
    client: RateLimitedClient,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    payload: Any = None,
    timeout: int = 45,
) -> Any:
    response = client.request(
        "POST", urljoin(API, path.lstrip("/")), params=params, json=payload,
        headers=DEFAULT_HEADERS, timeout=timeout,
    )
    try:
        return response.json()
    except ValueError as exc:
        preview = response.text[:500].replace("\n", " ")
        raise RuntimeError(f"Expected JSON from {response.url}, received: {preview}") from exc


def create_session(min_delay: float, jitter: float, retries: int) -> tuple[RateLimitedClient, str]:
    session = requests.Session()
    client = RateLimitedClient(session, min_delay, jitter, retries)
    try:
        response = client.request("GET", LISTING_PAGE, headers={"Accept": "text/html"}, timeout=45)
    except requests.exceptions.SSLError as exc:
        if not SYSTEM_CERT_STORE_ENABLED:
            raise RuntimeError(
                "TLS certificate verification failed. Install truststore with "
                "'python -m pip install truststore'. SSL verification remains enabled."
            ) from exc
        raise RuntimeError(
            "TLS certificate verification still fails using the system certificate store. "
            "Check the portal certificate chain, proxy, antivirus HTTPS inspection, or network."
        ) from exc

    match = re.search(
        r'<input\b(?=[^>]*\bid=["\']Authorization["\'])(?=[^>]*\bvalue=["\'](Bearer\s+[^"\']+))[^>]*>',
        response.text,
        flags=re.IGNORECASE,
    )
    token = match.group(1).strip() if match else ""
    if not token:
        raise RuntimeError(
            "Could not obtain the temporary Authorization token from the public listing page. "
            "The portal may have changed its session flow."
        )
    session.headers.update(DEFAULT_HEADERS)
    session.headers["Authorization"] = token
    return client, token


def collect_portal_filtered_tenders(
    keyword: str,
    min_delay: float,
    jitter: float,
) -> tuple[list[tuple[dict[str, Any], list[str]]], list[str], int]:
    """Use the portal UI filter and More control; no preview/API session needed."""
    captured: dict[str, Any] = {}
    blocked_statuses: list[int] = []

    def pause(label: str) -> None:
        delay = min_delay + random.uniform(0.0, jitter)
        print(f"Waiting {delay:.1f}s {label}...", flush=True)
        time.sleep(delay)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()

        def on_response(response: Any) -> None:
            url = response.url
            if response.status in (403, 429):
                blocked_statuses.append(response.status)
            if "getTenderList" in url and response.status == 200 and "listing" not in captured:
                try:
                    captured["listing"] = response.json()
                except Exception:
                    pass

        page.on("response", on_response)

        print("Opening Bihar tender portal (one page navigation)...", flush=True)
        response = page.goto(LISTING_PAGE, wait_until="domcontentloaded", timeout=60000)
        if response is not None and response.status in (403, 429):
            browser.close()
            raise RuntimeError(
                f"Portal returned HTTP {response.status} on page navigation. "
                "Stopping; do not retry repeatedly or bypass the restriction."
            )
        if blocked_statuses:
            status = blocked_statuses[0]
            browser.close()
            raise RuntimeError(
                f"Portal returned HTTP {status} during page initialization. "
                "Stopping immediately to avoid further requests."
            )

        print("Waiting for the listing and portal scripts to initialize...", flush=True)
        try:
            page.locator("input[ng-model='tenderFilter']").last.wait_for(
                state="visible", timeout=30000
            )
        except PlaywrightTimeoutError as exc:
            browser.close()
            raise RuntimeError(
                "The portal keyword input did not become visible. "
                "The page structure may have changed."
            ) from exc

        # Wait briefly for getTenderList; this is the one listing response
        # generated by the portal's normal page load.
        deadline = time.monotonic() + 20
        while "listing" not in captured and time.monotonic() < deadline:
            if blocked_statuses:
                status = blocked_statuses[0]
                browser.close()
                raise RuntimeError(
                    f"Portal returned HTTP {status}. Stopping immediately."
                )
            page.wait_for_timeout(500)

        if "listing" not in captured:
            browser.close()
            raise RuntimeError(
                "Could not capture the portal's getTenderList JSON response. "
                "No preview requests were made."
            )

        listing_records = extract_list_records(captured["listing"])
        print(f"Captured getTenderList records: {len(listing_records)}", flush=True)

        # The portal has two matching inputs in its DOM; the active one is last.
        keyword_box = page.locator("input[ng-model='tenderFilter']").last
        print(f"Applying keyword through portal UI: {keyword}", flush=True)
        keyword_box.fill(keyword)
        page.wait_for_timeout(1200)

        def read_visible_rows() -> dict[str, dict[str, str]]:
            table = page.locator("table:visible").filter(has_text="Tender/RFQ ID").first
            rows: dict[str, dict[str, str]] = {}
            row_locators = table.locator("tbody tr")
            for index in range(row_locators.count()):
                cells = row_locators.nth(index).locator("td")
                if cells.count() < 6:
                    continue
                values = [clean_text(cells.nth(i).inner_text()) or "" for i in range(cells.count())]
                tender_id = values[1] if len(values) > 1 else ""
                if not tender_id.isdigit():
                    continue
                rows[tender_id] = {
                    "tender_id": tender_id,
                    "description": values[2] if len(values) > 2 else "",
                    "reference_no": values[3] if len(values) > 3 else "",
                    "department": values[4] if len(values) > 4 else "",
                    "end_date": values[5] if len(values) > 5 else "",
                }
            return rows

        matched_rows = read_visible_rows()
        print(f"Initial matching rows collected: {len(matched_rows)}", flush=True)

        more_clicks = 0
        while True:
            if blocked_statuses:
                status = blocked_statuses[0]
                browser.close()
                raise RuntimeError(
                    f"Portal returned HTTP {status}. Stopping immediately."
                )

            more = page.get_by_text("More...", exact=True).last
            try:
                if more.count() == 0 or not more.is_visible():
                    break
            except PlaywrightTimeoutError:
                break

            pause(f"before client-side More click {more_clicks + 1}")
            before = len(matched_rows)
            try:
                more.click(timeout=10000)
            except PlaywrightTimeoutError:
                break
            page.wait_for_timeout(800)
            matched_rows.update(read_visible_rows())
            more_clicks += 1
            added = len(matched_rows) - before
            print(
                f"More click {more_clicks}: +{added} new IDs; "
                f"{len(matched_rows)} unique matching tenders",
                flush=True,
            )
            if added == 0:
                print("No additional tender IDs appeared; ending More loop.", flush=True)
                break

        browser.close()

    if not matched_rows:
        raise RuntimeError(
            f"The portal UI returned no tender rows for keyword '{keyword}'. "
            "No preview requests were made."
        )
    by_tender_id: dict[str, dict[str, Any]] = {}
    for item in listing_records:
        tender_id = str(item.get("currentOrgTenderId") or "")
        if tender_id:
            by_tender_id[tender_id] = item

    matched: list[tuple[dict[str, Any], list[str]]] = []
    unmatched_ids: list[str] = []
    for tender_id, ui_data in matched_rows.items():
        item = by_tender_id.get(tender_id)
        if item is None:
            unmatched_ids.append(tender_id)
            continue
        # The portal UI has already applied the keyword. Do not reimplement
        # or second-guess its matching fields/logic here.
        matched.append((item, [keyword]))

    if unmatched_ids:
        print(
            f"Warning: {len(unmatched_ids)} UI tender IDs were not found in "
            "the captured listing response; they will be omitted.",
            flush=True,
        )
    return matched, unmatched_ids, len(listing_records)


def extract_list_records(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        records = raw
    elif isinstance(raw, dict):
        records = next(
            (raw.get(k) for k in ("data", "result", "tenderList", "tenderlist", "records", "content")
             if isinstance(raw.get(k), list)), None
        )
        if records is None:
            raise RuntimeError("Unrecognised listing response shape: " + ", ".join(map(str, raw.keys())))
    else:
        raise RuntimeError(f"Unexpected listing response type: {type(raw).__name__}")
    return [item for item in records if isinstance(item, dict)]


def write_checkpoint(report: dict[str, Any], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix(output.suffix + ".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(output)



def crawl_listings(keyword: str, min_delay: float, jitter: float, output: Path, limit: int | None) -> dict[str, Any]:
    matched, unmatched_ids, listing_count = collect_portal_filtered_tenders(
        keyword, min_delay, jitter
    )
    total_matched = len(matched)
    selected = matched[:limit] if limit is not None else matched
    tenders = []
    for item, matched_keywords in selected:
        tender_id = item.get("currentOrgTenderId")
        internal_id = item.get("currenttenderid")
        tenders.append({
            "bid_id": f"BIHAR:{tender_id}" if tender_id is not None else f"BIHAR-INTERNAL:{internal_id}",
            "tender_id": tender_id,
            "internal_tender_id": internal_id,
            "reference_no": clean_text(item.get("currenttenderrefno")),
            "title": clean_text(item.get("currentdescription")),
            "department": clean_text(item.get("currentdeptname") or item.get("currentDepartmentName")),
            "published_at": timestamp_to_iso(item.get("currentTenderPublishDate")),
            "submission_deadline": timestamp_to_iso(item.get("currentbidEndDate")),
            "matched_keywords": matched_keywords,
            "listing_data": safe_json(item),
        })
    report = {
        "source": "BIHAR", "source_name": SOURCE_NAME, "source_url": LISTING_PAGE,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "category": "latest", "keywords": [keyword],
        "keyword_filter_method": "Bihar portal native UI input + client-side More control",
        "listing_tenders_found": listing_count,
        "portal_filtered_tenders_found": total_matched,
        "tenders_selected": len(tenders), "processing_limit": limit,
        "unmatched_ui_tender_ids": unmatched_ids,
        "tenders": tenders,
        "processing": {"stage": "listing_collection", "complete": True},
    }
    write_checkpoint(report, output)
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stage 1: Bihar native-UI keyword tender listing crawler")
    parser.add_argument("--keyword", "-k", required=True, help="One keyword to apply in the portal's native filter")
    parser.add_argument("--category", choices=["latest"], default="latest")
    parser.add_argument("--min-delay", type=float, default=3.0)
    parser.add_argument("--jitter", type=float, default=1.5)
    parser.add_argument("--limit", type=int, default=None, help="Optional maximum listing records to save")
    parser.add_argument("--output", default=str(OUTPUT_FILE))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.min_delay < 1.0 or args.jitter < 0 or (args.limit is not None and args.limit < 1):
        print("ERROR: min-delay must be >=1, jitter >=0, and limit (if set) >=1", file=sys.stderr)
        return 2
    output = Path(args.output).expanduser().resolve()
    try:
        report = crawl_listings(clean_text(args.keyword) or args.keyword, args.min_delay, args.jitter, output, args.limit)
        print("\nBihar listing collection completed.")
        print(f"Portal tenders in initial listing response: {report['listing_tenders_found']}")
        print(f"Keyword-matched tenders: {report['portal_filtered_tenders_found']}")
        print(f"Listing records saved: {report['tenders_selected']}")
        print(f"JSON saved: {output}")
        print("Next: run bihar_view_extractor.py with this JSON as --input.")
        return 0
    except RuntimeError as exc:
        print(f"CRAWLER STOPPED SAFELY: {exc}", file=sys.stderr)
        return 1
    except requests.RequestException as exc:
        print(f"NETWORK ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
