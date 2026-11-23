#!/usr/bin/env python3
"""TCIL live-tender scraper for TenderCrawl.

Reads the complete client-rendered listing table from tender_all.php, filters
rows locally using TenderCrawl keywords, visits matching detail pages, and
records tender-document and corrigendum PDF links.

This is intentionally source-isolated: it writes tcil_tender_results.json and
does not modify GeM's tender_results.json or any existing GeM scripts.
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
from urllib.parse import urljoin, urlparse, parse_qs

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError as exc:  # pragma: no cover - clear setup message
    missing = getattr(exc, "name", "a required package")
    raise SystemExit(
        f"Missing dependency: {missing}. Install with: "
        ".\\.venv\\Scripts\\python.exe -m pip install requests beautifulsoup4"
    ) from exc

ROOT = Path(__file__).resolve().parent
BASE_URL = "https://www.tcil.net.in/"
LISTING_URL = urljoin(BASE_URL, "tender_all.php")
OUTPUT_FILE = ROOT / "tcil_tender_results.json"
CONFIG_FILE = ROOT / "scheduler_config.json"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


def clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def load_keywords(cli_keywords: list[str] | None) -> list[str]:
    if cli_keywords:
        values = cli_keywords
    else:
        values = []
        if CONFIG_FILE.exists():
            try:
                config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                if isinstance(config, dict):
                    values = config.get("keywords", [])
            except (OSError, json.JSONDecodeError) as exc:
                print(f"Warning: could not read scheduler_config.json: {exc}")
    if isinstance(values, str):
        values = [values]
    return list(dict.fromkeys(clean(x) for x in values if clean(x)))


def unwrap_chrome_view_source(document: str) -> str:
    """Recover page source from a saved Chrome 'view-source:' HTML wrapper."""
    wrapper = BeautifulSoup(document, "html.parser")
    code_lines = wrapper.select("td.line-content")
    if not code_lines:
        return document
    # Chrome escapes the original source into text nodes. Joining the rendered
    # line text recreates the page markup for BeautifulSoup to parse again.
    return "\n".join(line.get_text() for line in code_lines)


def parse_listing(html_text: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    table = soup.select_one("table#example")
    if table is None:
        raise RuntimeError(
            "Could not find table#example in TCIL listing HTML. "
            "The website may have changed its page structure."
        )

    records: list[dict[str, Any]] = []
    for row in table.select("tbody tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) < 8:
            continue
        links = row.select('a[href*="tender_details.php"]')
        if not links:
            continue
        detail_url = urljoin(LISTING_URL, links[0].get("href", "").strip())
        query = parse_qs(urlparse(detail_url).query)
        tid = clean((query.get("tid") or [""])[0])
        if not tid:
            continue

        values = [clean(cell.get_text(" ", strip=True)) for cell in cells]
        records.append({
            "source": "TCIL",
            "source_name": "Telecommunications Consultants India Limited",
            # Prefix the internal ID so it cannot collide with a GeM bid ID.
            "bid_id": f"TCIL:{tid}",
            "tcil_tid": tid,
            "notice_no": values[2] if len(values) > 2 else "",
            "published_date": values[1] if len(values) > 1 else "",
            "subject": values[3] if len(values) > 3 else "",
            "item_description": values[3] if len(values) > 3 else "",
            "submission_date": values[4] if len(values) > 4 else "",
            "tender_type": values[5] if len(values) > 5 else "",
            "tender_category": values[6] if len(values) > 6 else "",
            "business_unit": values[7] if len(values) > 7 else "",
            "estimated_value_inr_crore": values[8] if len(values) > 8 else "",
            "detail_url": detail_url,
            "bid_url": detail_url,
            "matched_keywords": [],
            "document_urls": [],
            "corrigendum_urls": [],
            "documents": [],
            "corrigenda": [],
        })
    return records


def filter_keywords(records: list[dict[str, Any]], keywords: list[str]) -> list[dict[str, Any]]:
    if not keywords:
        return records
    selected = []
    for record in records:
        haystack = " ".join(str(record.get(key, "")) for key in (
            "notice_no", "subject", "published_date", "submission_date",
            "tender_type", "tender_category", "business_unit", "estimated_value_inr_crore",
        )).casefold()
        matched = [keyword for keyword in keywords if keyword.casefold() in haystack]
        if matched:
            record["matched_keywords"] = matched
            selected.append(record)
    return selected


def extract_detail(soup: BeautifulSoup, record: dict[str, Any]) -> None:
    """Extract detail-page metadata and all linked tender/corrigendum files.

    TCIL uses compact table rows containing label/value pairs. Read values
    from the same table row as each label; searching for the next <td> in the
    whole document can accidentally pick up a value from a later section.
    """
    text = clean(soup.get_text(" ", strip=True))
    record["detail_text"] = text[:12000]

    label_map = {
        "subject": ("Subject",),
        "notice_no": ("Notice No", "Notice No."),
        "business_unit": ("Business Unit",),
        "estimated_value_inr_crore": (
            "Estimated Value (In Rs Cr)",
            "Estimated Value (In Rs. Cr)",
        ),
        "published_date": ("Publication Date", "Published Date"),
        "submission_date": ("Submission Date",),
    }

    def normalized_label(value: str) -> str:
        return re.sub(r"\s*:\s*$", "", clean(value)).casefold()

    for row in soup.find_all("tr"):
        cells = row.find_all(["td", "th"], recursive=False)
        if len(cells) < 2:
            continue
        cell_texts = [clean(cell.get_text(" ", strip=True)) for cell in cells]
        for index, cell_value in enumerate(cell_texts[:-1]):
            current_label = normalized_label(cell_value)
            for field, labels in label_map.items():
                if current_label not in {label.casefold() for label in labels}:
                    continue
                value = cell_texts[index + 1]
                # Ignore empty values and generic loading placeholders.
                if value and value.casefold() not in {"loading", "close", "-"}:
                    record[field] = value
                break

    document_links: list[dict[str, str]] = []
    corrigendum_links: list[dict[str, str]] = []
    for anchor in soup.select("a[href]"):
        href = clean(anchor.get("href"))
        if not href or href.startswith(("javascript:", "mailto:", "#")):
            continue
        absolute = urljoin(record["detail_url"], href)
        parsed_path = urlparse(absolute).path.casefold()
        label = clean(anchor.get_text(" ", strip=True)) or Path(parsed_path).name
        # The detail page also links to general TCIL policy PDFs in its header
        # and footer. Only files in the tender document directory belong to
        # this tender's document/corrigendum lists.
        if "/tender/pdf/" not in parsed_path:
            continue
        looks_like_file = parsed_path.endswith((".pdf", ".doc", ".docx", ".zip", ".xls", ".xlsx"))
        if not looks_like_file:
            continue
        item = {"name": label, "url": absolute}
        # Restrict section detection to the nearest table row so a link cannot
        # inherit the text of an unrelated section elsewhere on the page.
        context = clean(anchor.find_parent("tr").get_text(" ", strip=True) if anchor.find_parent("tr") else "")
        if "corrigendum" in context.casefold() or "corrigendum" in label.casefold() or "/corr_" in parsed_path:
            corrigendum_links.append(item)
        else:
            document_links.append(item)

    def unique(items: list[dict[str, str]]) -> list[dict[str, str]]:
        seen: set[str] = set()
        output = []
        for item in items:
            if item["url"] not in seen:
                seen.add(item["url"])
                output.append(item)
        return output

    record["documents"] = unique(document_links)
    record["corrigenda"] = unique(corrigendum_links)
    record["document_urls"] = [item["url"] for item in record["documents"]]
    record["corrigendum_urls"] = [item["url"] for item in record["corrigenda"]]
    if record["document_urls"]:
        # Use the actual tender notice PDF, not a generic corporate policy PDF.
        notice_docs = [
            item for item in record["documents"]
            if "/tender/" in urlparse(item["url"]).path.casefold()
        ]
        record["bid_url"] = (notice_docs or record["documents"])[0]["url"]


def fetch_detail(session: requests.Session, record: dict[str, Any]) -> None:
    response = session.get(record["detail_url"], timeout=(15, 45))
    response.raise_for_status()
    extract_detail(BeautifulSoup(response.text, "html.parser"), record)


def save_report(records: list[dict[str, Any]], keywords: list[str], total_listing: int) -> None:
    report = {
        "source": "TCIL",
        "source_name": "Telecommunications Consultants India Limited",
        "source_url": LISTING_URL,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "keywords": keywords,
        "listing_tenders_found": total_listing,
        "tenders_matched": len(records),
        "tenders": records,
        "current_run_bid_ids": [record["bid_id"] for record in records],
    }
    temporary = OUTPUT_FILE.with_suffix(OUTPUT_FILE.suffix + ".tmp")
    temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(OUTPUT_FILE)


def main() -> int:
    parser = argparse.ArgumentParser(description="Scrape TCIL live tenders into TenderCrawl.")
    parser.add_argument("--keyword", action="append", dest="keywords", help="Keyword to match; repeat for multiple keywords.")
    parser.add_argument("--all", action="store_true", help="Process every tender in the listing, ignoring keywords.")
    parser.add_argument("--max-details", type=int, default=100, help="Maximum matching detail pages to visit (default: 100).")
    parser.add_argument("--delay", type=float, default=0.8, help="Delay between detail-page requests in seconds (default: 0.8).")
    parser.add_argument("--html-file", type=Path, help="Parse a saved listing HTML file instead of fetching the live page.")
    args = parser.parse_args()

    if args.max_details < 1:
        parser.error("--max-details must be at least 1")
    keywords = [] if args.all else load_keywords(args.keywords)
    print("TCIL source:", LISTING_URL)
    print("Keywords:", ", ".join(keywords) if keywords else "ALL (no keyword filter)")

    session = requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Referer": LISTING_URL,
    })

    try:
        if args.html_file:
            document = args.html_file.read_text(encoding="utf-8", errors="replace")
            listing_html = unwrap_chrome_view_source(document)
        else:
            response = session.get(LISTING_URL, timeout=(15, 45))
            response.raise_for_status()
            listing_html = response.text

        all_records = parse_listing(listing_html)
        if not all_records:
            raise RuntimeError("The TCIL listing loaded, but no tender rows were parsed.")
        selected = filter_keywords(all_records, keywords)[:args.max_details]
        print(f"Listing rows parsed: {len(all_records)}")
        print(f"Tenders matching keywords: {len(selected)}")

        successful_details = 0
        for index, record in enumerate(selected, start=1):
            print(f"[{index}/{len(selected)}] {record['notice_no']} | {record['subject'][:100]}")
            try:
                fetch_detail(session, record)
                successful_details += 1
                print(f"    Documents: {len(record['documents'])}; corrigenda: {len(record['corrigenda'])}")
            except requests.RequestException as exc:
                record["detail_error"] = str(exc)
                print(f"    Detail page failed: {exc}")
            except Exception as exc:
                record["detail_error"] = str(exc)
                print(f"    Could not parse detail page: {exc}")
            if index < len(selected) and args.delay > 0:
                time.sleep(args.delay)

        save_report(selected, keywords, len(all_records))
        print("\nTCIL crawl completed.")
        print("Listing tenders:", len(all_records))
        print("Matched tenders:", len(selected))
        print("Detail pages processed:", successful_details)
        print("Tender documents found:", sum(len(x.get("documents", [])) for x in selected))
        print("Corrigenda found:", sum(len(x.get("corrigenda", [])) for x in selected))
        print("Report saved:", OUTPUT_FILE.resolve())
        return 0
    except (requests.RequestException, OSError, RuntimeError) as exc:
        print(f"TCIL crawler failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
