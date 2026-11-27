#!/usr/bin/env python3
"""Conservative, chunked Bihar eProcurement crawler.

This keeps the existing portal endpoints and extraction logic, but adds:
- a minimum delay plus random jitter between every HTTP request;
- small processing chunks (5 tenders by default) with an atomic checkpoint after each chunk;
- an optional --limit for a small, controlled test run;
- bounded retries for transient network/server errors;
- immediate stop on HTTP 403/429 rather than continuing to hit the portal;
- optional resume from a matching partial output file.

Note: the current listing endpoint still returns its listing response in one call.
Chunks here apply to tender-preview extraction until the portal's real listing
pagination/search payload has been confirmed from browser network inspection.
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

try:
    import truststore
    truststore.inject_into_ssl()
    SYSTEM_CERT_STORE_ENABLED = True
except ImportError:
    SYSTEM_CERT_STORE_ENABLED = False

BASE_URL = "https://eproc2.bihar.gov.in/EPSV2Web/"
LISTING_PAGE = urljoin(BASE_URL, "openarea/tenderListingPage.action")
API = urljoin(BASE_URL, "rest/")
OUTPUT_FILE = Path(__file__).resolve().parent / "bihar_tender_results.json"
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
    endpoints = {
        "latest": "openarea/getTenderList",
        "cancelled": "openarea/getCancelTenderList",
        "corrigendum": "openarea/getCorrigendumTenders",
        "upcoming": "openarea/getUpcommingTenders",
        "past": "openarea/getPastTenders",
    }
    client, _token = create_session(min_delay, jitter, retries)
    raw = get_api_json(client, endpoints[category], payload={})
    listing_records = extract_list_records(raw)
    matched: list[tuple[dict[str, Any], list[str]]] = []
    for item in listing_records:
        found = matches_keywords(item, keywords)
        if not keywords or found:
            matched.append((item, found))

    total_matched = len(matched)
    if limit is not None:
        matched = matched[:limit]

    results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    completed_ids: set[str] = set()
    if resume and output.exists():
        try:
            old = json.loads(output.read_text(encoding="utf-8"))
            if old.get("category") == category and old.get("keywords") == keywords:
                results = old.get("tenders", [])
                failures = old.get("preview_failures", [])
                completed_ids = {str(x.get("internal_tender_id")) for x in results if x.get("internal_tender_id") is not None}
                print(f"Resuming: {len(results)} tender records already checkpointed.")
            else:
                print("Existing output does not match this category/keyword search; starting fresh.")
        except (OSError, ValueError, AttributeError):
            print("Existing output could not be read as a checkpoint; starting fresh.")

    remaining = [pair for pair in matched if str(pair[0].get("currenttenderid")) not in completed_ids]
    print(f"Portal listing records: {len(listing_records)}")
    print(f"Keyword-matched tenders: {len(matched)}")
    print(f"Remaining preview records: {len(remaining)}")
    print(f"Processing in chunks of {chunk_size}; minimum delay {min_delay:.1f}s + up to {jitter:.1f}s jitter.")

    report: dict[str, Any] = {
        "source": "BIHAR", "source_name": SOURCE_NAME, "source_url": LISTING_PAGE,
        "checked_at": datetime.now(timezone.utc).isoformat(), "category": category,
        "keywords": keywords, "listing_tenders_found": len(listing_records),
        "tenders_matched": total_matched,
        "tenders_selected_for_processing": len(matched),
        "processing_limit": limit, "detail_pages_processed": 0,
        "preview_failures": failures, "tenders": results,
        "current_run_bid_ids": [item["bid_id"] for item in results],
        "processing": {"chunk_size": chunk_size, "completed": len(results), "remaining": len(remaining), "complete": False},
    }
    write_checkpoint(report, output)

    for chunk_start in range(0, len(remaining), chunk_size):
        chunk = remaining[chunk_start:chunk_start + chunk_size]
        chunk_number = chunk_start // chunk_size + 1
        total_chunks = (len(remaining) + chunk_size - 1) // chunk_size
        print(f"\n--- Chunk {chunk_number}/{total_chunks}: {len(chunk)} tenders ---")
        for index, (item, found) in enumerate(chunk, start=1):
            internal_id = item.get("currenttenderid")
            tender_id = item.get("currentOrgTenderId")
            title = clean_text(item.get("currentdescription")) or "(no description)"
            print(f"[{len(results) + 1}/{len(matched)}] Tender {tender_id} | {title[:100]}")
            preview = None
            if internal_id is not None:
                try:
                    preview = get_api_json(
                        client, "quotation/previewTenderByTenderId",
                        params={"tenderId": internal_id}, payload=None,
                    )
                    if not isinstance(preview, dict):
                        preview = None
                        failures.append({"tender_id": tender_id, "error": "Preview response was not a JSON object"})
                except RuntimeError as exc:
                    # Rate-limit/forbidden responses stop the run; save the work already completed.
                    report["preview_failures"] = failures
                    report["tenders"] = results
                    report["current_run_bid_ids"] = [x["bid_id"] for x in results]
                    report["processing"].update({"completed": len(results), "remaining": len(remaining) - len(results), "complete": False})
                    write_checkpoint(report, output)
                    raise
                except requests.RequestException as exc:
                    failures.append({"tender_id": tender_id, "error": str(exc)})
                    print(f"  Preview network warning: {exc}")
            else:
                failures.append({"tender_id": tender_id, "error": "Missing currenttenderid in listing record"})

            record = build_tender_record(item, preview, found)
            results.append(record)
            print(f"  Preview: {'yes' if preview else 'no'}; attachment fields: {len(record['attachments'])}")

        report["checked_at"] = datetime.now(timezone.utc).isoformat()
        report["preview_failures"] = failures
        report["tenders"] = results
        report["detail_pages_processed"] = sum(1 for item in results if item.get("preview_data") is not None)
        report["current_run_bid_ids"] = [item["bid_id"] for item in results]
        report["processing"].update({
            "completed": len(results),
            "remaining": max(0, len(matched) - len(results)),
            "last_completed_chunk": chunk_number,
            "complete": False,
        })
        write_checkpoint(report, output)
        print(f"Checkpoint saved after chunk {chunk_number}/{total_chunks}: {output}")

    report["checked_at"] = datetime.now(timezone.utc).isoformat()
    report["preview_failures"] = failures
    report["tenders"] = results
    report["detail_pages_processed"] = sum(1 for item in results if item.get("preview_data") is not None)
    report["current_run_bid_ids"] = [item["bid_id"] for item in results]
    report["processing"].update({"completed": len(results), "remaining": 0, "complete": True})
    write_checkpoint(report, output)
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Conservative chunked Bihar eProcurement crawler")
    parser.add_argument("--keyword", "-k", action="append", default=[], help="Keyword; repeat for multiple keywords")
    parser.add_argument("--all", action="store_true", help="Explicitly allow processing all tenders without a keyword")
    parser.add_argument("--category", choices=["latest", "cancelled", "corrigendum", "upcoming", "past"], default="latest")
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
    if not keywords and not args.all:
        print(
            "ERROR: No keyword supplied. Add --keyword <word>, or use --all "
            "only if you intentionally want to process every tender.",
            file=sys.stderr,
        )
        return 2
    if keywords and args.all:
        print("ERROR: Use either --keyword or --all, not both.", file=sys.stderr)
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
