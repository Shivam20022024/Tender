#!/usr/bin/env python3
"""Conservative Bihar eProcurement crawler using the portal's native keyword UI.

It opens Latest Tenders once, captures the portal's getTenderList response,
types the keyword into the portal's own search box, and clicks the client-side
More control to collect all matching visible tender IDs. It then fetches View
previews sequentially using the existing rate-limited HTTP client.

No PDF or corrigendum files are downloaded. The View response is the source
of tender details; all visible template fields and raw preview data are retained.
Startup/MSE turnover and experience exemptions default to denied when absent.
HTTP 403/429 stops the run immediately.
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
OUTPUT_FILE = Path(__file__).resolve().parent / "bihar_tender_view_results.json"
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


def _template_section_name(template: dict[str, Any]) -> str:
    return clean_text(
        template.get("subProcessName") or template.get("longName")
        or template.get("shortName") or template.get("description")
    ) or "Other"


def extract_template_sections(preview: dict[str, Any]) -> list[dict[str, Any]]:
    """Preserve every View template instance, including repeated sections and blank fields."""
    sections: list[dict[str, Any]] = []
    for template in preview.get("templates") or []:
        if not isinstance(template, dict):
            continue
        fields = []
        for field in template.get("templateFieldList") or []:
            if not isinstance(field, dict) or field.get("isVisible") == "N":
                continue
            fields.append({
                "label": clean_text(field.get("longName") or field.get("shortName") or field.get("code")),
                "short_name": clean_text(field.get("shortName")),
                "code": clean_text(field.get("code")),
                "value": safe_json(field.get("value")),
                "control_type_id": field.get("controlTypeId"),
            })
        sections.append({
            "name": _template_section_name(template),
            "template_id": template.get("templateId"),
            "sub_process_id": template.get("subProcessId"),
            "fields": fields,
        })
    return sections


def extract_template_fields(preview: dict[str, Any]) -> dict[str, Any]:
    """Readable field map; duplicate template names receive #2, #3, etc. (never overwritten)."""
    extracted: dict[str, Any] = {}
    counts: dict[str, int] = {}
    for section in extract_template_sections(preview):
        name = section["name"]
        counts[name] = counts.get(name, 0) + 1
        key = name if counts[name] == 1 else f"{name} #{counts[name]}"
        fields = {}
        for field in section["fields"]:
            if field["label"]:
                fields[field["label"]] = field["value"]
        extracted[key] = fields
    return extracted


def _field_records(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"section": section["name"], **field}
        for section in sections for field in section["fields"]
        if field.get("label")
    ]


def _as_view_datetime(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        number = int(str(value).strip())
        if number > 10_000_000_000:
            return datetime.fromtimestamp(number / 1000, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        pass
    return clean_text(value)


def _field_value_map(section: dict[str, Any]) -> dict[str, Any]:
    return {str(f.get("label") or "").casefold(): f.get("value") for f in section.get("fields", [])}


def _payment_details(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payments = []
    for section in sections:
        if section["name"].casefold() != "payment":
            continue
        values = _field_value_map(section)
        payments.append({
            "payment_type": values.get("payment type"),
            "amount": values.get("amount"),
            "currency": values.get("payment currency"),
            "payment_mode": values.get("payment mode"),
            "exemption_allowed_disallowed": values.get("exemption allowed/disallowed"),
            "exemption_reason": values.get("exemption reason"),
            "raw_fields": values,
        })
    return payments


def _startup_mse_exemptions(sections: list[dict[str, Any]]) -> dict[str, Any]:
    """Extract beneficiary-specific tender relaxations; absent scope fields default to denied."""
    records = _field_records(sections)
    corpus = []
    for record in records:
        label = clean_text(record.get("label")) or ""
        value = clean_text(record.get("value")) or ""
        if value:
            corpus.append({"label": label, "value": value, "section": record.get("section"),
                           "text": f"{label}: {value}"})

    beneficiary_patterns = {
        "startup": re.compile(r"\b(?:start[\s-]?ups?|DPIIT)\b", re.I),
        "mse": re.compile(r"\b(?:MSEs?|MSMEs?|Udyam|NSIC)\b|micro\s+(?:and\s+)?small\s+enterprises?", re.I),
    }
    scope_patterns = {
        "turnover": re.compile(r"turn[\s-]?over|financial\s+criteria", re.I),
        "experience": re.compile(r"experience|similar\s+(?:work|job|service)", re.I),
    }
    deny = re.compile(r"\b(?:no|not\s+allowed|not\s+applicable|denied|disallowed|false|nil|none)\b", re.I)
    grant = re.compile(r"\b(?:yes|allowed|applicable|granted|exempt(?:ed|ion)?|relax(?:ed|ation)?)\b", re.I)
    partial = re.compile(r"\b(?:partial(?:ly)?|reduced|relaxed\s+to)\b|\d+(?:\.\d+)?\s*%", re.I)

    output: dict[str, Any] = {}
    for beneficiary, ben_rx in beneficiary_patterns.items():
        output[beneficiary] = {}
        for scope in ("turnover", "experience"):
            matches = []
            for item in corpus:
                combined = f"{item['label']} {item['value']}"
                if not ben_rx.search(combined) or not scope_patterns[scope].search(combined):
                    continue
                text = item["text"]
                value = str(item["value"] or "").strip()
                if deny.search(value) or deny.search(text):
                    status = "Denied"
                elif partial.search(text):
                    status = "Partially Granted"
                elif grant.search(value) or grant.search(text):
                    status = "Granted"
                else:
                    status = "Denied"
                matches.append({
                    "status": status,
                    "source_section": item["section"],
                    "field_label": item["label"],
                    "raw_value": item["value"],
                    "evidence": text,
                    "basis": "explicit_view_field",
                })
            if matches:
                # An explicit denial wins if duplicate/contradictory fields exist.
                statuses = {m["status"] for m in matches}
                final_status = ("Denied" if "Denied" in statuses else
                                "Partially Granted" if "Partially Granted" in statuses else "Granted")
                output[beneficiary][scope] = {
                    "status": final_status, "basis": "explicit_view_field",
                    "evidence": matches,
                }
            else:
                output[beneficiary][scope] = {
                    "status": "Denied", "basis": "default_denied_missing_field",
                    "evidence": [],
                    "note": "No beneficiary- and scope-specific exemption field was found in the View response; treated as denied as instructed.",
                }
    return output


def _organisation_names(hierarchy: Any, issuing_authority: Any) -> tuple[str | None, str | None]:
    """Resolve readable organisation/department names without inventing values."""
    levels: list[str] = []
    if isinstance(hierarchy, dict):
        def order_key(key: Any) -> tuple[int, Any]:
            text = str(key)
            return (0, int(text)) if text.isdigit() else (1, text.casefold())
        levels = [clean_text(hierarchy[k]) for k in sorted(hierarchy, key=order_key)]
    elif isinstance(hierarchy, list):
        levels = [clean_text(x) for x in hierarchy]
    levels = [x for x in levels if x]

    authority_org = None
    if isinstance(issuing_authority, dict):
        authority_org = clean_text(issuing_authority.get("organizationName"))

    # Bihar's hierarchy is ordered from Government -> Department -> subordinate units.
    organisation_name = levels[0] if levels else None
    department_name = (levels[1] if len(levels) > 1 else None) or authority_org
    return organisation_name, department_name


def _work_location_fields(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return explicit location-labelled View fields only."""
    location_rx = re.compile(
        r"\b(?:work\s+location|location\s+of\s+work|site\s+location|site\s+address|"
        r"work\s+site|district|block|village|municipality|place\s+of\s+work)\b", re.I
    )
    return [dict(item) for item in fields
            if location_rx.search(str(item.get("label") or "")) and item.get("value") not in (None, "")]


def _infer_work_location(text: Any, source_label: str) -> list[dict[str, str]]:
    """Conservatively capture place phrases signalled by explicit wording in title/description.

    These are hints only, not portal-labelled work-location fields. Keep the original
    phrase and source so downstream matching can decide whether to use them.
    """
    text = clean_text(text)
    if not text:
        return []
    patterns = [
        ("at", re.compile(
            r"\bat\s+(.+?)(?=\s+for\s+(?:the\s+)?year\b|\s+for\s+FY\b|[.;]|$)", re.I
        )),
        ("under_nagar_panchayat", re.compile(
            r"\bunder\s+(?:the\s+)?Nagar\s+Panchayat\s+(.+?)(?=\s+for\b|[.;]|$)", re.I
        )),
        ("district", re.compile(
            r"\bDist(?:rict)?\s*[-.:]?\s*([A-Za-z][A-Za-z .'-]{1,40})", re.I
        )),
        ("place_after_court", re.compile(
            r"\bCivil\s+Court\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,2})\b"
        )),
        ("place_after_comma", re.compile(
            r",\s*([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,2})\s*(?=for\s+(?:the\s+)?year\b|$)", re.I
        )),
    ]
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for cue, pattern in patterns:
        for match in pattern.finditer(text):
            phrase = re.sub(r"\s+", " ", match.group(1)).strip(" ,;.-")
            phrase = re.sub(r"\s*,\s*", ", ", phrase)
            phrase = re.sub(r"\s+for\s+the\s+year.*$", "", phrase, flags=re.I).strip(" ,;.-")
            if not phrase or len(phrase) > 100:
                continue
            # Avoid returning generic construction/site wording as a location.
            if re.search(r"\b(?:construction|proposed|toilet|complex|campus|civil court)\b", phrase, re.I):
                # Retain a trailing named place after a comma where one is present.
                parts = [part.strip() for part in phrase.split(",") if part.strip()]
                if len(parts) > 1:
                    phrase = ", ".join(parts[-2:])
                else:
                    continue
            marker = phrase.casefold()
            if marker not in seen:
                seen.add(marker)
                results.append({"value": phrase, "source": source_label, "cue": cue})
    return results


def extract_view_details(preview: dict[str, Any], listing: dict[str, Any]) -> dict[str, Any]:
    sections = extract_template_sections(preview)
    fields = _field_records(sections)
    section_by_name: dict[str, list[dict[str, Any]]] = {}
    for section in sections:
        section_by_name.setdefault(section["name"].casefold(), []).append(section)

    def values_for(section_name: str) -> list[dict[str, Any]]:
        return [dict(x) for x in fields if (x.get("section") or "").casefold() == section_name.casefold()]

    date_fields = {}
    for item in fields:
        label = (item.get("label") or "").casefold()
        if "date" in label or "deadline" in label:
            date_fields[item["label"]] = _as_view_datetime(item.get("value"))

    hierarchy = ((preview.get("tenderPreviewMap") or {}).get("creatorDetail") or {}).get("OrgHirarchy") or {}
    if isinstance(hierarchy, dict):
        hierarchy = [hierarchy[k] for k in sorted(hierarchy, key=lambda x: (not str(x).isdigit(), int(x) if str(x).isdigit() else str(x)))]

    work_items = []
    for section in sections:
        if section["name"].casefold() == "boq":
            work_items.append(_field_value_map(section))

    issuing_authority = preview.get("tenderIssuingAuthority")
    organisation_name, department_name = _organisation_names(hierarchy, issuing_authority)
    explicit_location_fields = _work_location_fields(fields)
    title_text = clean_text(listing.get("currentdescription") or preview.get("description"))
    description_text = clean_text(preview.get("nit") or preview.get("description"))
    inferred_raw = _infer_work_location(title_text, "tender_title")
    inferred_raw.extend(_infer_work_location(description_text, "view_description"))
    # Merge duplicate place phrases while retaining every text source/cue as evidence.
    inferred_by_value: dict[str, dict[str, Any]] = {}
    for item in inferred_raw:
        key = item["value"].casefold()
        if key not in inferred_by_value:
            inferred_by_value[key] = {"value": item["value"], "sources": [], "cues": []}
        if item["source"] not in inferred_by_value[key]["sources"]:
            inferred_by_value[key]["sources"].append(item["source"])
        if item["cue"] not in inferred_by_value[key]["cues"]:
            inferred_by_value[key]["cues"].append(item["cue"])
    inferred_locations = list(inferred_by_value.values())
    inferred_locations = [
        item for item in inferred_locations
        if not any(
            item["value"].casefold() != other["value"].casefold()
            and item["value"].casefold() in other["value"].casefold()
            for other in inferred_locations
        )
    ]
    location_status = ("explicit_view_field" if explicit_location_fields else
                       "title_or_description_inference" if inferred_locations else "not_available")

    return {
        "tender_identification": {
            "tender_id": listing.get("currentOrgTenderId") or preview.get("tenderid"),
            "internal_tender_id": listing.get("currenttenderid"),
            "reference_no": clean_text(listing.get("currenttenderrefno") or preview.get("tenderrefno")),
            "title": clean_text(listing.get("currentdescription") or preview.get("description")),
        },
        "organisation": {
            "department_id": listing.get("currentdeptid") or preview.get("deptid"),
            "department_name": clean_text(listing.get("currentdeptname") or listing.get("currentDepartmentName")) or department_name,
            "organisation_id": listing.get("currentorgid") or preview.get("orgid"),
            "organisation_name": clean_text(listing.get("currentorgname") or listing.get("currentOrgName")) or organisation_name,
            "hierarchy": hierarchy,
            "dealing_officer": ((preview.get("tenderPreviewMap") or {}).get("creatorDetail") or {}).get("DealingOfficer"),
            "tender_issuing_authority": safe_json(issuing_authority),
            "tender_approving_authority": safe_json(preview.get("tenderApprovingAuthority")),
        },
        "work_details": {
            "description": clean_text(preview.get("description") or preview.get("nit") or listing.get("currentdescription")),
            "nit_or_scope_text": clean_text(preview.get("nit")),
            "work_location": explicit_location_fields[0].get("value") if explicit_location_fields else None,
            "work_location_evidence": explicit_location_fields,
            "work_location_status": location_status,
            "work_location_inferred": inferred_locations,
            "work_location_inference_note": (
                "Inferred from wording in the tender title/description; not an explicit View location field."
                if inferred_locations and not explicit_location_fields else None
            ),
            "general_particulars": values_for("GENERAL PARTICULARS"),
            "terms_and_conditions": values_for("Terms and Conditions"),
            "boq_work_items": work_items,
            "procurement_category": (preview.get("tenderPreviewMap") or {}).get("procCat"),
            "tender_type": (preview.get("tenderPreviewMap") or {}).get("tenderType"),
        },
        "financial_details": {
            "estimated_value_inr": preview.get("pacamt"),
            "estimated_value_visibility": preview.get("pacVisibilityFlag"),
            "payments": _payment_details(sections),
            "boq_estimated_costs": [
                {"work_name": item.get("name of the work"),
                 "estimated_cost": item.get("estimated cost (inclusive of all taxes & other charges)"),
                 "rate": item.get("rate"), "quantity": item.get("quantity")}
                for item in work_items
            ],
        },
        "important_dates": {
            "published_at": timestamp_to_iso(listing.get("currentTenderPublishDate") or preview.get("publishdate")),
            "bid_submission_start": timestamp_to_iso(listing.get("currentbidStartDate")),
            "bid_submission_deadline": timestamp_to_iso(listing.get("currentbidEndDate")),
            "bid_opening_date": timestamp_to_iso(listing.get("currentbidOpenDate")),
            "physical_document_submission_deadline": timestamp_to_iso(listing.get("currentDocSubmissionEndDate")),
            "view_template_dates": date_fields,
        },
        "eligibility_and_qualification": {
            "required_attachments_from_bidder": values_for("Required Attachment from Bidder"),
            "terms_and_conditions": values_for("Terms and Conditions"),
        },
        "attachments_listed_in_view": values_for("Attachments"),
        "startup_mse_exemptions": _startup_mse_exemptions(sections),
        "template_sections": sections,
    }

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
    sections = extract_template_sections(preview)
    view_details = extract_view_details(preview, listing) if preview else None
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
        "matched_keywords": keywords,
        "attachments": extract_attachments(preview),
        "template_fields": extract_template_fields(preview),
        "template_sections": sections,
        "view_details": view_details,
        "raw_view_response": safe_json(preview) if preview else None,
        "preview_data": safe_json(preview) if preview else None,  # backward-compatible alias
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
    return matched, unmatched_ids, session, token, len(listing_records)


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



def extract_views(input_path: Path, output: Path, min_delay: float, jitter: float,
                  chunk_size: int, retries: int, limit: int | None, resume: bool) -> dict[str, Any]:
    if not input_path.is_file():
        raise FileNotFoundError(f"Listing JSON not found: {input_path}")
    listing_report = json.loads(input_path.read_text(encoding="utf-8"))
    if not isinstance(listing_report, dict) or not isinstance(listing_report.get("tenders"), list):
        raise ValueError("Input JSON must be a Stage-1 listing report containing a 'tenders' array.")
    listings = [row for row in listing_report["tenders"] if isinstance(row, dict)]
    if limit is not None:
        listings = listings[:limit]

    results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    completed_ids: set[str] = set()
    if resume and output.exists():
        try:
            old = json.loads(output.read_text(encoding="utf-8"))
            if old.get("input_listing_file") == str(input_path) and old.get("keywords") == listing_report.get("keywords"):
                results = old.get("tenders", [])
                failures = old.get("view_failures", [])
                completed_ids = {str(x.get("internal_tender_id")) for x in results if x.get("internal_tender_id") is not None}
                print(f"Resuming View extraction: {len(results)} records already checkpointed.")
        except (OSError, ValueError, AttributeError):
            print("Existing View output could not be used as a checkpoint; starting fresh.")

    remaining = [row for row in listings if str(row.get("internal_tender_id")) not in completed_ids]
    report: dict[str, Any] = {
        "source": "BIHAR", "source_name": SOURCE_NAME, "source_url": LISTING_PAGE,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "input_listing_file": str(input_path), "category": listing_report.get("category"),
        "keywords": listing_report.get("keywords", []),
        "view_records_expected": len(listings), "view_records_processed": len(results),
        "view_failures": failures, "tenders": results,
        "processing": {"stage": "view_extraction", "chunk_size": chunk_size,
                       "completed": len(results), "remaining": len(remaining), "complete": False},
    }
    write_checkpoint(report, output)
    if not remaining:
        report["processing"].update({"remaining": 0, "complete": True})
        write_checkpoint(report, output)
        return report

    # Create a fresh authenticated session for this separate stage. This performs
    # one normal listing-page navigation, then sequential View preview requests.
    client, _token = create_session(min_delay, jitter, retries)
    client.last_request_at = time.monotonic()

    for chunk_start in range(0, len(remaining), chunk_size):
        chunk = remaining[chunk_start:chunk_start + chunk_size]
        chunk_number = chunk_start // chunk_size + 1
        total_chunks = (len(remaining) + chunk_size - 1) // chunk_size
        print(f"\n--- View extraction chunk {chunk_number}/{total_chunks}: {len(chunk)} tenders ---")
        for row in chunk:
            listing = row.get("listing_data")
            if not isinstance(listing, dict):
                failures.append({"tender_id": row.get("tender_id"), "error": "Missing listing_data in Stage-1 JSON"})
                continue
            internal_id = row.get("internal_tender_id") or listing.get("currenttenderid")
            tender_id = row.get("tender_id") or listing.get("currentOrgTenderId")
            print(f"[{len(results) + 1}/{len(listings)}] View tender {tender_id} | {(row.get('title') or '')[:90]}", flush=True)
            preview = None
            try:
                preview = get_api_json(client, "quotation/previewTenderByTenderId",
                                       params={"tenderId": internal_id}, payload=None)
                if not isinstance(preview, dict):
                    raise ValueError("View preview response was not a JSON object")
            except RuntimeError:
                report["view_failures"] = failures
                report["tenders"] = results
                report["processing"].update({"completed": len(results), "remaining": len(remaining) - len(results)})
                write_checkpoint(report, output)
                raise
            except (requests.RequestException, ValueError) as exc:
                failures.append({"tender_id": tender_id, "internal_tender_id": internal_id, "error": str(exc)})
                print(f"  View extraction warning: {exc}", flush=True)
                continue

            record = build_tender_record(listing, preview, row.get("matched_keywords") or listing_report.get("keywords", []))
            record["listing_stage_metadata"] = {k: v for k, v in row.items() if k != "listing_data"}
            results.append(record)
            print(f"  View extracted; {len(record.get('template_sections') or [])} sections; {len(record.get('attachments') or [])} attachment metadata entries", flush=True)

        report["checked_at"] = datetime.now(timezone.utc).isoformat()
        report["view_failures"] = failures
        report["tenders"] = results
        report["view_records_processed"] = len(results)
        report["processing"].update({"completed": len(results), "remaining": max(0, len(listings) - len(results)),
                                     "last_completed_chunk": chunk_number, "complete": False})
        write_checkpoint(report, output)
        print(f"View checkpoint saved: {output}")

    report["processing"].update({"completed": len(results), "remaining": max(0, len(listings) - len(results)),
                                 "complete": len(results) + len(failures) >= len(listings)})
    report["checked_at"] = datetime.now(timezone.utc).isoformat()
    report["view_failures"] = failures
    report["tenders"] = results
    report["view_records_processed"] = len(results)
    write_checkpoint(report, output)
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stage 2: extract Bihar tender View data from Stage-1 listing JSON")
    parser.add_argument("--input", required=True, help="Stage-1 bihar_listing_scraper.py JSON output")
    parser.add_argument("--output", default=str(Path(__file__).resolve().parent / "bihar_tender_view_results.json"))
    parser.add_argument("--min-delay", type=float, default=3.0)
    parser.add_argument("--jitter", type=float, default=1.5)
    parser.add_argument("--chunk-size", type=int, default=5)
    parser.add_argument("--limit", type=int, default=None, help="Optional maximum View records to extract")
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--resume", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.min_delay < 1.0 or args.jitter < 0 or args.chunk_size < 1 or (args.limit is not None and args.limit < 1):
        print("ERROR: min-delay >=1, jitter >=0, chunk-size >=1 and limit (if set) >=1 required", file=sys.stderr)
        return 2
    input_path = Path(args.input).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    try:
        report = extract_views(input_path, output, args.min_delay, args.jitter,
                               args.chunk_size, args.retries, args.limit, args.resume)
        print("\nBihar View extraction completed.")
        print(f"View records extracted: {len(report['tenders'])}")
        print(f"View failures: {len(report['view_failures'])}")
        print(f"JSON saved: {output}")
        return 0
    except RuntimeError as exc:
        print(f"CRAWLER STOPPED SAFELY: {exc}", file=sys.stderr)
        print(f"Completed View work is checkpointed at: {output}", file=sys.stderr)
        return 1
    except (requests.RequestException, OSError, ValueError) as exc:
        print(f"VIEW EXTRACTION FAILED: {exc}", file=sys.stderr)
        print(f"Completed View work is checkpointed at: {output}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
