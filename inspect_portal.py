
import json
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://gem.gov.in/"
ROBOTS_URL = urljoin(BASE_URL, "/robots.txt")

session = requests.Session()
session.headers.update({
    "User-Agent": "TenderResearchBot/1.0"
})

report = {
    "website": BASE_URL,
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "robots": {},
    "page": {},
    "possible_tender_links": [],
    "errors": []
}

# 1. Inspect robots.txt
try:
    r = session.get(ROBOTS_URL, timeout=15)

    report["robots"] = {
        "url": ROBOTS_URL,
        "status_code": r.status_code,
        "content": r.text[:10000] if r.status_code == 200 else None
    }

except requests.RequestException as e:
    report["errors"].append({
        "step": "robots.txt",
        "message": str(e)
    })

# 2. Retrieve the homepage for inspection
try:
    response = session.get(BASE_URL, timeout=20)

    report["page"] = {
        "requested_url": BASE_URL,
        "final_url": response.url,
        "status_code": response.status_code,
        "content_type": response.headers.get("Content-Type"),
        "body_length": len(response.content)
    }

    if response.ok and "html" in response.headers.get(
        "Content-Type", ""
    ).lower():
        soup = BeautifulSoup(response.text, "html.parser")

        report["page"]["title"] = (
            soup.title.get_text(strip=True)
            if soup.title else None
        )

        for a in soup.select("a[href]"):
            label = a.get_text(" ", strip=True)
            href = urljoin(response.url, a["href"])

            if any(word in (label + " " + href).lower()
                   for word in ["tender", "bid", "procurement"]):
                report["possible_tender_links"].append({
                    "text": label,
                    "url": href
                })

except requests.RequestException as e:
    report["errors"].append({
        "step": "homepage",
        "message": str(e)
    })

# 3. Save the diagnostic report
with open("portal_inspection.json", "w", encoding="utf-8") as f:
    json.dump(report, f, indent=2, ensure_ascii=False)

print(json.dumps({
    "robots_status": report["robots"].get("status_code"),
    "page_status": report["page"].get("status_code"),
    "content_type": report["page"].get("content_type"),
    "title": report["page"].get("title"),
    "candidate_links": report["possible_tender_links"],
    "errors": report["errors"]
}, indent=2))

print("\nReport saved to portal_inspection.json")
