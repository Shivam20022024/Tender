#!/usr/bin/env python3
"""Bihar eProcurement crawler for TenderCrawl.

Fetches public tender listings, filters them by keyword, and retrieves structured
preview metadata. It does not download attachments and does not modify GeM/TCIL data.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests

# Use the operating system certificate store when truststore is installed.
# This helps on Windows/macOS where the portal certificate chain may be trusted
# by the browser/OS but not by the bundled certifi CA list used by requests.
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

# Values that are authentication/signature material, not tender information.
SENSITIVE_KEYS = {
    "dscCertString", "dscPublicKey", "signHash", "dataHash",
    "authorization", "token", "jwt", "password", "sessionid",
}


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    value = re.sub(r"\s+", " ", str(value)).strip()
    return value or None


def safe_json(value: Any) -> Any:
    """Remove credentials/certificate blobs from nested API response data."""
    if isinstance(value, dict):
        return {
            key: safe_json(val)
            for key, val in value.items()
            if key.casefold() not in SENSITIVE_KEYS
        }
    if isinstance(value, list):
        return [safe_json(item) for item in value]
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
    session: requests.Session,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    payload: Any = None,
    timeout: int = 45,
) -> Any:
    response = session.post(
        urljoin(API, path.lstrip("/")),
        params=params,
        json=payload,
        headers=DEFAULT_HEADERS,
        timeout=timeout,
    )
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as exc:
        preview = response.text[:500].replace("\n", " ")
        raise RuntimeError(
            f"Expected JSON from {response.url}, received: {preview}"
        ) from exc


def create_session() -> tuple[requests.Session, str]:
    session = requests.Session()
    try:
        response = session.get(
            LISTING_PAGE,
            headers={"Accept": "text/html"},
            timeout=45,
        )
        response.raise_for_status()
    except requests.exceptions.SSLError as exc:
        if not SYSTEM_CERT_STORE_ENABLED:
            raise RuntimeError(
                "TLS certificate verification failed. Install the system trust-store "
                "adapter with: python -m pip install -U truststore certifi, then retry. "
                "The crawler intentionally does not disable SSL verification."
            ) from exc
        raise RuntimeError(
            "TLS certificate verification still fails using the operating-system "
            "certificate store. Check Windows date/time, antivirus HTTPS inspection, "
            "proxy certificates, or the portal's certificate chain."
        ) from exc

    # The portal embeds a short-lived public-system JWT in a hidden form field.
    # Read it dynamically for this session; never store a captured token/cookie.
    match = re.search(
        r'<input\b(?=[^>]*\bid=["\']Authorization["\'])(?=[^>]*\bvalue=["\'](Bearer\s+[^"\']+))[^>]*>',
        response.text,
        flags=re.IGNORECASE,
    )
    token = match.group(1).strip() if match else ""

    if not token:
        raise RuntimeError(
            "Could not obtain the portal's temporary Authorization token from "
            "the public listing page. The portal may have changed its login/session flow."
        )

    session.headers.update(DEFAULT_HEADERS)
    session.headers["Authorization"] = token
    return session, token


def fetch_listing(session: requests.Session) -> list[dict[str, Any]]:
    # The Angular controller initializes this filter as an empty object and
    # posts it to getTenderList. The endpoint returns the listing records.
    data = get_api_json(session, "openarea/getTenderList", payload={})
    if isinstance(data, list):
        records = data
    elif isinstance(data, dict):
        records = None
        for key in ("data", "result", "tenderList", "tenderlist", "records", "content"):
            candidate = data.get(key)
            if isinstance(candidate, list):
                records = candidate
                break
        if records is None:
            raise RuntimeError(
                "Unrecognised listing response shape. Top-level keys: "
                + ", ".join(map(str, data.keys()))
            )
    else:
        raise RuntimeError(f"Unexpected listing response type: {type(data).__name__}")
    return [item for item in records if isinstance(item, dict)]


def extract_template_fields(preview: dict[str, Any]) -> dict[str, Any]:
    """Convert preview templates into readable field-name/value dictionaries."""
    extracted: dict[str, Any] = {}
    templates = preview.get("templates") or []
    if not isinstance(templates, list):
        return extracted

    for template in templates:
        if not isinstance(template, dict):
            continue
        template_name = clean_text(
            template.get("subProcessName")
            or template.get("longName")
            or template.get("shortName")
            or template.get("description")
        ) or "Other"
        fields: dict[str, Any] = {}
        for field in template.get("templateFieldList") or []:
            if not isinstance(field, dict):
                continue
            if field.get("isVisible") == "N":
                continue
            label = clean_text(field.get("longName") or field.get("shortName") or field.get("code"))
            value = field.get("value")
            if label and value not in (None, ""):
                fields[label] = value
        if fields:
            extracted[template_name] = fields
    return extracted


def extract_attachments(preview: dict[str, Any]) -> list[dict[str, Any]]:
    """Collect attachment-like fields without fabricating download URLs."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def walk(node: Any, trail: str = "") -> None:
        if isinstance(node, dict):
            keys = {str(k).casefold() for k in node}
            # File fields in this portal use controlTypeId 108 and/or document names.
            is_file_field = str(node.get("controlTypeId", "")) == "108"
            has_file_metadata = any(k in keys for k in ("document_name", "documentname", "file_name", "filename"))
            if is_file_field or has_file_metadata:
                cleaned = safe_json(node)
                marker = json.dumps(cleaned, sort_keys=True, ensure_ascii=False, default=str)
                if marker not in seen:
                    seen.add(marker)
                    found.append({"section": trail or None, "metadata": cleaned})
            for key, value in node.items():
                if key.casefold() in SENSITIVE_KEYS:
                    continue
                walk(value, f"{trail}/{key}" if trail else str(key))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{trail}[{index}]")

    walk(preview.get("templates") or [], "templates")
    walk(preview.get("tenderPreviewMap") or {}, "tenderPreviewMap")
    return found


def build_tender_record(
    listing: dict[str, Any], preview: dict[str, Any] | None, keywords: list[str]
) -> dict[str, Any]:
    preview = preview or {}
    description = clean_text(
        listing.get("currentdescription")
        or preview.get("description")
        or preview.get("nit")
    )
    tender_id = listing.get("currentOrgTenderId")
    internal_id = listing.get("currenttenderid")
    tender_ref = clean_text(listing.get("currenttenderrefno") or preview.get("tenderrefno"))

    return {
        "source": "BIHAR",
        "source_name": SOURCE_NAME,
        "bid_id": f"BIHAR:{tender_id}" if tender_id is not None else f"BIHAR-INTERNAL:{internal_id}",
        "tender_id": tender_id,
        "internal_tender_id": internal_id,
        "parent_tender_id": preview.get("parentid"),
        "reference_no": tender_ref,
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
        "published_at": timestamp_to_iso(
            listing.get("currentTenderPublishDate") or preview.get("publishdate")
        ),
        "bid_start_at": timestamp_to_iso(
            listing.get("currentbidStartDate")
        ),
        "submission_deadline": timestamp_to_iso(
            listing.get("currentbidEndDate")
        ),
        "bid_open_at": timestamp_to_iso(
            listing.get("currentbidOpenDate")
        ),
        "document_submission_deadline": timestamp_to_iso(
            listing.get("currentDocSubmissionEndDate")
        ),
        "status": listing.get("currentstatus") or preview.get("status"),
        "cancelled_at": timestamp_to_iso(listing.get("currentTenderCancelDate")),
        "cancel_reason": clean_text(listing.get("currentTenderCancelReason")),
        "detail_url": LISTING_PAGE + f"#tender-{tender_id}" if tender_id is not None else LISTING_PAGE,
        "matched_keywords": keywords,
        "attachments": extract_attachments(preview),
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


def crawl(keywords: list[str], category: str = "latest", delay: float = 0.25) -> dict[str, Any]:
    session, _token = create_session()
    endpoints = {
        "latest": "openarea/getTenderList",
        "cancelled": "openarea/getCancelTenderList",
        "corrigendum": "openarea/getCorrigendumTenders",
        "upcoming": "openarea/getUpcommingTenders",
        "past": "openarea/getPastTenders",
    }
    endpoint = endpoints[category]
    # fetch_listing uses the latest endpoint; other categories use their own route.
    raw = get_api_json(session, endpoint, payload={})
    if isinstance(raw, list):
        listing_records = raw
    elif isinstance(raw, dict):
        listing_records = next(
            (raw.get(k) for k in ("data", "result", "tenderList", "tenderlist", "records", "content")
             if isinstance(raw.get(k), list)),
            None,
        )
        if listing_records is None:
            raise RuntimeError("Unrecognised listing response shape: " + ", ".join(map(str, raw.keys())))
    else:
        raise RuntimeError(f"Unexpected listing response type: {type(raw).__name__}")

    listing_records = [x for x in listing_records if isinstance(x, dict)]
    matched: list[tuple[dict[str, Any], list[str]]] = []
    for item in listing_records:
        found = matches_keywords(item, keywords)
        if not keywords or found:
            matched.append((item, found))

    print(f"Bihar eProcurement source: {LISTING_PAGE}")
    print(f"Category: {category}")
    print(f"Keywords: {', '.join(keywords) if keywords else '(all tenders)'}")
    print(f"Listing tenders received: {len(listing_records)}")
    print(f"Tenders matching keywords: {len(matched)}")

    results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for index, (item, found) in enumerate(matched, start=1):
        internal_id = item.get("currenttenderid")
        tender_id = item.get("currentOrgTenderId")
        title = clean_text(item.get("currentdescription")) or "(no description)"
        print(f"[{index}/{len(matched)}] Tender {tender_id} | {title[:110]}")

        preview = None
        if internal_id is not None:
            try:
                preview = get_api_json(
                    session,
                    "quotation/previewTenderByTenderId",
                    params={"tenderId": internal_id},
                    payload=None,
                )
                if not isinstance(preview, dict):
                    preview = None
                    failures.append({"tender_id": tender_id, "error": "Preview response was not a JSON object"})
            except Exception as exc:
                failures.append({"tender_id": tender_id, "error": str(exc)})
                print(f"    Preview warning: {exc}")
        else:
            failures.append({"tender_id": tender_id, "error": "Missing currenttenderid in listing record"})

        record = build_tender_record(item, preview, found)
        results.append(record)
        attachment_count = len(record["attachments"])
        print(f"    Preview: {'yes' if preview else 'no'}; attachment fields: {attachment_count}")
        if delay > 0:
            time.sleep(delay)

    report = {
        "source": "BIHAR",
        "source_name": SOURCE_NAME,
        "source_url": LISTING_PAGE,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "category": category,
        "keywords": keywords,
        "listing_tenders_found": len(listing_records),
        "tenders_matched": len(results),
        "detail_pages_processed": sum(1 for item in results if item.get("preview_data") is not None),
        "preview_failures": failures,
        "tenders": results,
        "current_run_bid_ids": [item["bid_id"] for item in results],
    }
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Crawl Bihar eProcurement tenders into bihar_tender_results.json"
    )
    parser.add_argument(
        "--keyword", "-k", action="append", default=[],
        help="Keyword to match against tender description/reference. Repeat for multiple keywords.",
    )
    parser.add_argument(
        "--category", choices=["latest", "cancelled", "corrigendum", "upcoming", "past"],
        default="latest", help="Tender listing category (default: latest).",
    )
    parser.add_argument("--delay", type=float, default=0.25, help="Delay between preview requests in seconds.")
    parser.add_argument("--output", default=str(OUTPUT_FILE), help="Output JSON path.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    keywords = [clean_text(value) for value in args.keyword if clean_text(value)]
    try:
        report = crawl(keywords, category=args.category, delay=max(0.0, args.delay))
        output = Path(args.output).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix(output.suffix + ".tmp")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(output)
        print("\nBihar crawl completed.")
        print(f"Listing tenders: {report['listing_tenders_found']}")
        print(f"Matched tenders: {report['tenders_matched']}")
        print(f"Detail pages processed: {report['detail_pages_processed']}")
        print(f"Preview failures: {len(report['preview_failures'])}")
        print(f"Report saved: {output}")
        return 0
    except requests.RequestException as exc:
        print(f"NETWORK ERROR: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"CRAWLER FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
