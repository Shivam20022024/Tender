"""Fetch GeM corrigenda for a list of tenders (one Playwright session, sequential).

fetch_corrigenda(tenders, download_dir, delay_seconds, max_pdf_bytes) -> {bid_id: info}

Never raises: any failure is returned as {"checked": False, "error": "..."} per tender.
Corrigendum PDFs are saved in ``download_dir`` (the caller passes
``downloaded_pdfs/corrigenda``), never in the bid-PDF folder itself.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import gem_bid_parser

BASE_URL = "https://bidplus.gem.gov.in"
LISTING_URL = BASE_URL + "/all-bids"

_POST_JS = """
async ({url, token}) => {
    const body = new URLSearchParams();
    body.append("csrf_bd_gem_nk", token);
    const response = await fetch(url, {
        method: "POST",
        headers: {
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest"
        },
        body: body.toString(),
        credentials: "same-origin"
    });
    return {status: response.status, text: await response.text()};
}
"""


def _not_checked(error: str) -> Dict[str, Any]:
    return {"checked": False, "available": False, "doc_id": None, "entries": [], "error": error}


def _doc_id(bid_url: Optional[str]) -> Optional[str]:
    m = re.search(r"/(\d+)/?(?:[?#].*)?$", bid_url or "")
    return m.group(1) if m else None


def _post(page, url: str, token: str) -> Dict[str, Any]:
    return page.evaluate(_POST_JS, {"url": url, "token": token})


def _download_pdf(context, url: str, dest: Path, max_pdf_bytes: int) -> Dict[str, Any]:
    """Returns {"saved_path", "status", "error"}."""
    try:
        resp = context.request.get(url, timeout=60000)
        if resp.status != 200:
            return {"saved_path": None, "status": "error", "error": "HTTP %s" % resp.status}
        body = resp.body()
        if len(body) > max_pdf_bytes:
            return {"saved_path": None, "status": "skipped_too_large", "error": None}
        if not body.startswith(b"%PDF-"):
            return {"saved_path": None, "status": "skipped_invalid_pdf", "error": None}
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        return {"saved_path": str(dest), "status": "downloaded", "error": None}
    except Exception as exc:
        return {"saved_path": None, "status": "error", "error": str(exc)}


def _fetch_one(page, context, tender: Dict[str, Any], token: str, download_dir: Path,
               max_pdf_bytes: int) -> Dict[str, Any]:
    bid_id = tender.get("bid_id") or "unknown"
    doc_id = _doc_id(tender.get("bid_url"))
    if not doc_id:
        return _not_checked("Could not find a document id in bid_url")

    info: Dict[str, Any] = {"checked": True, "available": False, "doc_id": doc_id,
                            "entries": [], "error": None}

    details = _post(page, "%s/public-bid-other-details/%s" % (BASE_URL, doc_id), token)
    if details.get("status") != 200:
        return _not_checked("other-details returned HTTP %s" % details.get("status"))
    try:
        parsed = json.loads(details.get("text") or "")
    except ValueError:
        return _not_checked("other-details response was not JSON")
    if not isinstance(parsed, dict) or parsed.get("code") != 200:
        return _not_checked("other-details unsuccessful: %s" % str(parsed)[:200])

    if not (parsed.get("response") or {}).get("corrigendum"):
        return info

    view = _post(page, "%s/bidding/bid/viewCorrigendum/%s" % (BASE_URL, doc_id), token)
    if view.get("status") != 200:
        info["checked"] = False
        info["error"] = "viewCorrigendum returned HTTP %s" % view.get("status")
        return info

    safe_bid_id = re.sub(r"[^A-Za-z0-9_-]", "_", bid_id)
    for e in gem_bid_parser.parse_corrigendum_page(view.get("text") or ""):
        base = {
            "corrigendum_id": e["corrigendum_id"],
            "modified_on": e["modified_on"],
            "bid_extended_to": e["bid_extended_to"],
            "bid_opening_date": e["bid_opening_date"],
            "pdf_url": None, "saved_path": None, "status": "other", "error": None,
        }
        if not e["pdf_paths"]:
            if e["bid_extended_to"] or e["bid_opening_date"]:
                base["status"] = "date_extension"
            info["entries"].append(base)
            continue
        for n, path in enumerate(e["pdf_paths"]):
            entry = dict(base)
            entry["pdf_url"] = urljoin(BASE_URL + "/", path)
            suffix = "" if n == 0 else "_%d" % (n + 1)
            dest = download_dir / ("%s_corr_%s%s.pdf" % (safe_bid_id, e["corrigendum_id"], suffix))
            res = _download_pdf(context, entry["pdf_url"], dest, max_pdf_bytes)
            entry.update(res)
            info["entries"].append(entry)

    info["available"] = bool(info["entries"])
    return info


def fetch_corrigenda(tenders: List[Dict[str, Any]], download_dir, delay_seconds: float,
                     max_pdf_bytes: int) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    tenders = [t for t in (tenders or []) if isinstance(t, dict)]
    download_dir = Path(download_dir)

    def fail_all(msg: str) -> Dict[str, Dict[str, Any]]:
        for t in tenders:
            out.setdefault(t.get("bid_id") or "unknown", _not_checked(msg))
        return out

    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        return fail_all("playwright unavailable: %s" % exc)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                context = browser.new_context()
                page = context.new_page()
                resp = page.goto(LISTING_URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(3000)
                if not resp or resp.status != 200:
                    return fail_all("GeM listing returned HTTP %s" % (resp.status if resp else None))
                m = re.search(r"""csrf_bd_gem_nk['"]\s*:\s*['"]([^'"]+)""", page.content())
                if not m:
                    return fail_all("CSRF token not found in listing HTML")
                token = m.group(1)

                total = len(tenders)
                for i, tender in enumerate(tenders):
                    bid_id = tender.get("bid_id") or "unknown"
                    try:
                        info = _fetch_one(page, context, tender, token, download_dir, max_pdf_bytes)
                    except Exception as exc:
                        info = _not_checked(str(exc))
                    out[bid_id] = info
                    n_pdf = sum(1 for e in info.get("entries", []) if e.get("status") == "downloaded")
                    if info.get("checked"):
                        print("Corrigendum %d/%d: %s -> %d entries, %d PDF"
                              % (i + 1, total, bid_id, len(info.get("entries", [])), n_pdf), flush=True)
                    else:
                        print("Corrigendum %d/%d: %s -> not checked (%s)"
                              % (i + 1, total, bid_id, info.get("error")), flush=True)
                    if i < total - 1:
                        time.sleep(delay_seconds)
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as exc:
        return fail_all("browser session failed: %s" % exc)
    return fail_all("not processed")  # fills any tender the loop never reached
