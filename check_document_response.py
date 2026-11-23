
import json
import requests
from pathlib import Path

INPUT_FILE = Path("tenders.json")

data = json.loads(INPUT_FILE.read_text(encoding="utf-8"))
tenders = data.get("tenders", [])

if not tenders:
    raise SystemExit("No tenders found in tenders.json")

tender = tenders[0]
url = tender.get("bid_url")

if not url:
    raise SystemExit("The first tender has no bid_url")

print("Tender:", tender.get("bid_id"))
print("URL:", url)

try:
    response = requests.get(
        url,
        headers={"User-Agent": "TenderResearchBot/1.0"},
        timeout=20,
        stream=True,
        allow_redirects=True,
    )

    print("HTTP status:", response.status_code)
    print("Final URL:", response.url)
    print("Content-Type:", response.headers.get("Content-Type"))
    print("Content-Disposition:", response.headers.get("Content-Disposition"))
    print("Content-Length:", response.headers.get("Content-Length"))

    # Read only a tiny prefix to identify the file format.
    prefix = next(response.iter_content(chunk_size=16), b"")
    print("First bytes:", repr(prefix))

    if prefix.startswith(b"%PDF-"):
        print("Format check: PDF signature detected")
    else:
        print("Format check: not identified as a PDF from the first bytes")

    response.close()

except requests.RequestException as error:
    print("Request failed:", error)
