#!/usr/bin/env python3
"""
Record Bihar eProcurement's browser search requests.

Usage:
    python inspect_bihar_search.py

Keep the browser open, manually perform ONE keyword search on the portal,
then return to this terminal and press Enter. The script saves a redacted
network log to bihar_search_network_log.json.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

START_URL = (
    "https://eproc2.bihar.gov.in/EPSV2Web/"
    "openarea/tenderListingPage.action"
)
OUTPUT = Path(__file__).resolve().parent / "bihar_search_network_log.json"
MAX_BODY_CHARS = 12000

SENSITIVE_HEADER_NAMES = {
    "authorization", "cookie", "set-cookie", "x-auth-token",
    "auth-token", "proxy-authorization",
}
SENSITIVE_KEY_NAMES = {
    "authorization", "token", "jwt", "password", "sessionid",
    "dscCertString", "dscPublicKey", "signHash", "dataHash",
}


def redact_headers(headers: dict[str, str]) -> dict[str, str]:
    return {
        k: ("<REDACTED>" if k.casefold() in SENSITIVE_HEADER_NAMES else v)
        for k, v in headers.items()
    }


def redact_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("<REDACTED>" if k.casefold() in {
                x.casefold() for x in SENSITIVE_KEY_NAMES
            } else redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_value(x) for x in value]
    if isinstance(value, str):
        # Avoid accidentally retaining bearer tokens in arbitrary text.
        return re.sub(
            r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+",
            "Bearer <REDACTED>",
            value,
        )
    return value


def safe_post_data(request) -> Any:
    raw = request.post_data
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return redact_value(parsed)
    except Exception:
        return redact_value(raw[:MAX_BODY_CHARS])


def main() -> None:
    events: list[dict[str, Any]] = []
    pending: dict[int, dict[str, Any]] = {}

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()

        def on_request(request) -> None:
            if request.resource_type not in ("xhr", "fetch"):
                return
            item = {
                "time": datetime.now(timezone.utc).isoformat(),
                "type": "request",
                "method": request.method,
                "url": request.url,
                "resource_type": request.resource_type,
                "headers": redact_headers(request.all_headers()),
                "post_data": safe_post_data(request),
            }
            pending[id(request)] = item
            events.append(item)
            print(f"\n[REQUEST] {request.method} {request.url}")
            if item["post_data"] is not None:
                print("  payload:", json.dumps(item["post_data"], ensure_ascii=False)[:1500])

        def on_response(response) -> None:
            request = response.request
            if request.resource_type not in ("xhr", "fetch"):
                return
            item: dict[str, Any] = {
                "time": datetime.now(timezone.utc).isoformat(),
                "type": "response",
                "url": response.url,
                "status": response.status,
                "content_type": response.headers.get("content-type"),
            }
            try:
                content_type = (response.headers.get("content-type") or "").lower()
                if "json" in content_type:
                    body = response.json()
                    item["body_preview"] = redact_value(body)
                elif "text" in content_type:
                    item["body_preview"] = redact_value(
                        response.text()[:MAX_BODY_CHARS]
                    )
            except Exception as exc:
                item["body_read_error"] = str(exc)
            events.append(item)
            print(f"[RESPONSE] {response.status} {response.url}")

        page.on("request", on_request)
        page.on("response", on_response)

        try:
            print("Opening Bihar eProcurement portal...")
            page.goto(START_URL, wait_until="domcontentloaded", timeout=90000)
            page.wait_for_timeout(2500)
            print("\nBrowser is ready.")
            print("1. In the browser, perform ONE keyword search manually.")
            print("2. Wait until the filtered tender results appear.")
            print("3. Return here and press Enter to save the network log.")
            input("\nPress Enter after the search has completed... ")
        finally:
            OUTPUT.write_text(
                json.dumps(
                    {
                        "source_url": START_URL,
                        "captured_at": datetime.now(timezone.utc).isoformat(),
                        "note": "Authorization/cookie headers and known token fields are redacted.",
                        "events": events,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            print(f"\nSaved {len(events)} network events to: {OUTPUT}")
            context.close()
            browser.close()


if __name__ == "__main__":
    main()
