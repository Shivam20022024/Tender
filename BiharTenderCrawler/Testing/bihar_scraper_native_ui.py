#!/usr/bin/env python3
"""Conservative Bihar eProcurement crawler using the portal's native keyword UI.

It opens Latest Tenders once, captures the portal's getTenderList response,
types the keyword into the portal's own search box, and clicks the client-side
More control to collect all matching visible tender IDs. It then fetches View
previews sequentially using the existing rate-limited HTTP client.

No attachment files are downloaded. Preview/template data and attachment
metadata are retained. HTTP 403/429 stops the run immediately.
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
OUTPUT_FILE = Path(__file__).resolve().parent / "bihar_native_keyword_results.json"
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


def extract_template_fields(preview: dict[str, Any]) -> dict[str, Any]:
    extracted: dict[str, Any] = {}
    templates = preview.get("templates") or []
    if not isinstance(templates, list):
        return extracted
    for template in templates:
        if not isinstance(template, dict):
            continue
        template_name = clean_text(
            template.get("subProcessName") or template.get("longName")
            or template.get("shortName") or template.get("description")
        ) or "Other"
        fields: dict[str, Any] = {}
        for field in template.get("templateFieldList") or []:
            if not isinstance(field, dict) or field.get("isVisible") == "N":
                continue
            label = clean_text(field.get("longName") or field.get("shortName") or field.get("code"))
            value = field.get("value")
            if label and value not in (None, ""):
                fields[label] = value
        if fields:
            extracted[template_name] = fields
    return extracted


def extract_attachments(preview: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def walk(node: Any, trail: str = "") -> None:
        if isinstance(node, dict):
            keys = {str(k).casefold() for k in node}
            is_file_field = str(node.get("controlTypeId", "")) == "108"
            has_file_metadata = any(k in keys for k in ("document_name", "documentname", "file_name", "filename"))
            if is_file_field or has_file_metadata:
                cleaned = safe_json(node)
                marker = json.dumps(cleaned, sort_keys=True, ensure_ascii=False, default=str)
                if marker not in seen:
                    seen.add(marker)
                    found.append({"section": trail or None, "metadata": cleaned})
            for key, value in node.items():
                if str(key).casefold() not in SENSITIVE_KEYS:
                    walk(value, f"{trail}/{key}" if trail else str(key))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{trail}[{index}]")

    walk(preview.get("templates") or [], "templates")
    walk(preview.get("tenderPreviewMap") or {}, "tenderPreviewMap")
    return found


def build_tender_record(listing: dict[str, Any], preview: dict[str, Any] | None, keywords: list[str]) -> dict[str, Any]:
    preview = preview or {}
    description = clean_text(listing.get("currentdescription") or preview.get("description") or preview.get("nit"))
    tender_id = listing.get("currentOrgTenderId")
    internal_id = listing.get("currenttenderid")
    tender_ref = clean_text(listing.get("currenttenderrefno") or preview.get("tenderrefno"))
    return {
        "source": "BIHAR", "source_name": SOURCE_NAME,
        "bid_id": f"BIHAR:{tender_id}" if tender_id is not None else f"BIHAR-INTERNAL:{internal_id}",
        "tender_id": tender_id, "internal_tender_id": internal_id,
        "parent_tender_id": preview.get("parentid"), "reference_no": tender_ref,
        "subject": description,
        "description": clean_text(preview.get("description") or preview.get("nit") or description),
        "department_id": listing.get("currentdeptid") or preview.get("deptid"),
        "organisation_id": listing.get("currentorgid") or preview.get("orgid"),
        "tender_type_id": listing.get("currenttendertypeid") or preview.get("tendertypeid"),
        "tender_category_id": listing.get("currenttendercatid") or preview.get("tendercatid"),
        "procurement_category_id": listing.get("currentproccatid") or preview.get("proccatid"),
        "estimated_value_inr": preview.get("pacamt"),
        "estimated_value_visibility": preview.get("pacVisibilityFlag"),
        "currency": preview.get("tendercurrency") or listing.get("currenttendercurrency") or "INR",
        "bid_parts": listing.get("currentBidPartNo") or preview.get("bidPartNo"),
        "published_at": timestamp_to_iso(listing.get("currentTenderPublishDate") or preview.get("publishdate")),
        "bid_start_at": timestamp_to_iso(listing.get("currentbidStartDate")),
        "submission_deadline": timestamp_to_iso(listing.get("currentbidEndDate")),
        "bid_open_at": timestamp_to_iso(listing.get("currentbidOpenDate")),
        "document_submission_deadline": timestamp_to_iso(listing.get("currentDocSubmissionEndDate")),
        "status": listing.get("currentstatus") or preview.get("status"),
        "cancelled_at": timestamp_to_iso(listing.get("currentTenderCancelDate")),
        "cancel_reason": clean_text(listing.get("currentTenderCancelReason")),
        "detail_url": LISTING_PAGE + f"#tender-{tender_id}" if tender_id is not None else LISTING_PAGE,
        "matched_keywords": keywords, "attachments": extract_attachments(preview),
        "template_fields": extract_template_fields(preview),
        "preview_data": safe_json(preview) if preview else None,
    }


def matches_keywords(record: dict[str, Any], keywords: list[str]) -> list[str]:
    if not keywords:
        return []
    searchable = " ".join(
        str(record.get(key) or "")
        for key in ("currentdescription", "currenttenderrefno", "currentqueryString")
    ).casefold()
    return [keyword for keyword in keywords if keyword.casefold() in searchable]



def collect_portal_filtered_tenders(
    keyword: str,
    min_delay: float,
    jitter: float,
) -> tuple[list[dict[str, Any]], list[str], requests.Session, str]:
    """Use the portal UI filter and More control; no local keyword matching."""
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

        # Transfer the browser's session cookies to requests for preview calls.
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

    if not matched_rows:
        raise RuntimeError(
            f"The portal UI returned no tender rows for keyword '{keyword}'. "
            "No preview requests were made."
        )
    if not token:
        raise RuntimeError(
            "Could not obtain the temporary Authorization token from the portal page. "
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

    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    session.headers["Authorization"] = token
    for cookie in cookies:
        session.cookies.set(
            cookie.get("name"), cookie.get("value"),
            domain=cookie.get("domain"), path=cookie.get("path", "/")
        )

    if unmatched_ids:
        print(
            f"Warning: {len(unmatched_ids)} UI tender IDs were not found in "
            "the captured listing response; they will be omitted.",
            flush=True,
        )
    return matched, unmatched_ids, session, token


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


def crawl(
    keywords: list[str], category: str, min_delay: float, jitter: float,
    chunk_size: int, retries: int, output: Path, resume: bool,
    limit: int | None,
) -> dict[str, Any]:
    if category != "latest":
        raise RuntimeError(
            "Native Playwright keyword filtering is currently verified only for "
            "Latest Tenders. Use --category latest for this test."
        )
    if len(keywords) != 1:
        raise RuntimeError(
            "For this first UI-filter test, supply exactly one --keyword."
        )

    keyword = keywords[0]
    matched, unmatched_ids, session, _token = collect_portal_filtered_tenders(
        keyword, min_delay, jitter
    )
    total_matched = len(matched)
    if limit is not None:
        matched = matched[:limit]

    # The browser already made the page's normal listing request. Start the
    # HTTP pacing clock now so the first preview is also delayed.
    client = RateLimitedClient(session, min_delay, jitter, retries)
    client.last_request_at = time.monotonic()

    results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    completed_ids: set[str] = set()
    if resume and output.exists():
        try:
            old = json.loads(output.read_text(encoding="utf-8"))
            if old.get("category") == category and old.get("keywords") == keywords:
                results = old.get("tenders", [])
                failures = old.get("preview_failures", [])
                completed_ids = {
                    str(x.get("internal_tender_id"))
                    for x in results
                    if x.get("internal_tender_id") is not None
                }
                print(f"Resuming: {len(results)} tender records already checkpointed.")
            else:
                print("Existing output does not match this category/keyword search; starting fresh.")
        except (OSError, ValueError, AttributeError):
            print("Existing output could not be read as a checkpoint; starting fresh.")

    remaining = [
        pair for pair in matched
        if str(pair[0].get("currenttenderid")) not in completed_ids
    ]
    print(f"Portal-filtered tender IDs matched: {total_matched}")
    print(f"Preview records selected: {len(matched)}")
    print(f"Remaining previews: {len(remaining)}")
    print(
        f"Preview pacing: minimum {min_delay:.1f}s + up to "
        f"{jitter:.1f}s random jitter; chunks of {chunk_size}."
    )

    report: dict[str, Any] = {
        "source": "BIHAR", "source_name": SOURCE_NAME, "source_url": LISTING_PAGE,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "category": category, "keywords": keywords,
        "keyword_filter_method": "Bihar portal native UI input + client-side More control",
        "listing_tenders_found": None,
        "portal_filtered_tenders_found": total_matched,
        "unmatched_ui_tender_ids": unmatched_ids,
        "tenders_matched": total_matched,
        "tenders_selected_for_processing": len(matched),
        "processing_limit": limit, "detail_pages_processed": 0,
        "preview_failures": failures, "tenders": results,
        "current_run_bid_ids": [item["bid_id"] for item in results],
        "processing": {
            "chunk_size": chunk_size, "completed": len(results),
            "remaining": len(remaining), "complete": False,
        },
    }
    write_checkpoint(report, output)

    for chunk_start in range(0, len(remaining), chunk_size):
        chunk = remaining[chunk_start:chunk_start + chunk_size]
        chunk_number = chunk_start // chunk_size + 1
        total_chunks = (len(remaining) + chunk_size - 1) // chunk_size
        print(f"\n--- Preview chunk {chunk_number}/{total_chunks}: {len(chunk)} tenders ---")
        for item, found in chunk:
            internal_id = item.get("currenttenderid")
            tender_id = item.get("currentOrgTenderId")
            title = clean_text(item.get("currentdescription")) or "(no description)"
            print(
                f"[{len(results) + 1}/{len(matched)}] "
                f"Tender {tender_id} | {title[:100]}",
                flush=True,
            )
            preview = None
            if internal_id is not None:
                try:
                    preview = get_api_json(
                        client, "quotation/previewTenderByTenderId",
                        params={"tenderId": internal_id}, payload=None,
                    )
                    if not isinstance(preview, dict):
                        preview = None
                        failures.append({
                            "tender_id": tender_id,
                            "error": "Preview response was not a JSON object",
                        })
                except RuntimeError:
                    report["preview_failures"] = failures
                    report["tenders"] = results
                    report["current_run_bid_ids"] = [x["bid_id"] for x in results]
                    report["processing"]["completed"] = len(results)
                    report["processing"]["remaining"] = len(remaining) - len(results)
                    write_checkpoint(report, output)
                    raise
                except requests.RequestException as exc:
                    failures.append({"tender_id": tender_id, "error": str(exc)})
                    print(f"  Preview network warning: {exc}", flush=True)
            else:
                failures.append({
                    "tender_id": tender_id,
                    "error": "Missing currenttenderid in listing record",
                })

            record = build_tender_record(item, preview, found)
            results.append(record)
            print(
                f"  Preview: {'yes' if preview else 'no'}; "
                f"attachment metadata entries: {len(record['attachments'])}",
                flush=True,
            )

        report["checked_at"] = datetime.now(timezone.utc).isoformat()
        report["preview_failures"] = failures
        report["tenders"] = results
        report["detail_pages_processed"] = sum(
            1 for item in results if item.get("preview_data") is not None
        )
        report["current_run_bid_ids"] = [item["bid_id"] for item in results]
        report["processing"].update({
            "completed": len(results),
            "remaining": max(0, len(matched) - len(results)),
            "last_completed_chunk": chunk_number,
            "complete": False,
        })
        write_checkpoint(report, output)
        print(f"Checkpoint saved after preview chunk {chunk_number}: {output}")

    report["checked_at"] = datetime.now(timezone.utc).isoformat()
    report["preview_failures"] = failures
    report["tenders"] = results
    report["detail_pages_processed"] = sum(
        1 for item in results if item.get("preview_data") is not None
    )
    report["current_run_bid_ids"] = [item["bid_id"] for item in results]
    report["processing"].update({
        "completed": len(results), "remaining": 0, "complete": True
    })
    write_checkpoint(report, output)
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Conservative Bihar crawler using native portal keyword filtering")
    parser.add_argument("--keyword", "-k", action="append", default=[], help="Keyword; repeat for multiple keywords")
    parser.add_argument("--all", action="store_true", help="Not supported in this UI-filter test; use a keyword")
    parser.add_argument("--category", choices=["latest"], default="latest", help="Only Latest Tenders has been verified for native UI filtering")
    parser.add_argument("--min-delay", type=float, default=3.0, help="Minimum seconds between HTTP requests (default: 3)")
    parser.add_argument("--jitter", type=float, default=1.5, help="Additional random delay in seconds (default: 1.5)")
    parser.add_argument("--chunk-size", type=int, default=5, help="Tender previews per checkpoint chunk (default: 5)")
    parser.add_argument("--limit", type=int, default=None, help="Maximum matching tenders to preview in this run; use 5 for a cautious test")
    parser.add_argument("--retries", type=int, default=2, help="Retries for transient errors (default: 2)")
    parser.add_argument("--resume", action="store_true", help="Resume from a matching partial output file")
    parser.add_argument("--output", default=str(OUTPUT_FILE))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.chunk_size < 1:
        print("ERROR: --chunk-size must be at least 1", file=sys.stderr)
        return 2
    if args.min_delay < 1.0:
        print("ERROR: --min-delay must be at least 1 second for this conservative crawler", file=sys.stderr)
        return 2
    if args.jitter < 0:
        print("ERROR: --jitter cannot be negative", file=sys.stderr)
        return 2
    if args.limit is not None and args.limit < 1:
        print("ERROR: --limit must be at least 1", file=sys.stderr)
        return 2
    keywords = [clean_text(value) for value in args.keyword if clean_text(value)]
    if args.all or len(keywords) != 1:
        print(
            "ERROR: This version requires exactly one --keyword and does not "
            "allow an unfiltered --all run.",
            file=sys.stderr,
        )
        return 2
    output = Path(args.output).expanduser().resolve()
    try:
        report = crawl(
            keywords, args.category, args.min_delay, args.jitter,
            args.chunk_size, args.retries, output, args.resume, args.limit,
        )
        print("\nBihar crawl completed.")
        print(f"Listing tenders: {report['listing_tenders_found']}")
        print(f"Matched tenders: {report['tenders_matched']}")
        print(f"Detail previews processed: {report['detail_pages_processed']}")
        print(f"Preview failures: {len(report['preview_failures'])}")
        print(f"Report saved: {output}")
        return 0
    except RuntimeError as exc:
        print(f"CRAWLER STOPPED SAFELY: {exc}", file=sys.stderr)
        print(f"Any completed work is checkpointed at: {output}", file=sys.stderr)
        return 1
    except requests.RequestException as exc:
        print(f"NETWORK ERROR: {exc}", file=sys.stderr)
        print(f"Any completed work is checkpointed at: {output}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"CRAWLER FAILED: {exc}", file=sys.stderr)
        print(f"Any completed work is checkpointed at: {output}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
