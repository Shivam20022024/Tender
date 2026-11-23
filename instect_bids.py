
import requests
from bs4 import BeautifulSoup

URL = "https://bidplus.gem.gov.in/all-bids"

response = requests.get(
    URL,
    headers={"User-Agent": "TenderResearchBot/1.0"},
    timeout=20,
)
print("Status:", response.status_code)
response.raise_for_status()

soup = BeautifulSoup(response.text, "html.parser")

print("\n--- PAGE TITLE ---")
print(soup.title.get_text(" ", strip=True) if soup.title else "No title")

print("\n--- ELEMENTS WITH BID-RELATED ATTRIBUTES ---")
count = 0

for element in soup.find_all(True):
    attrs = " ".join(
        f"{key}={value}"
        for key, value in element.attrs.items()
    )

    if any(word in attrs.lower() for word in ["bid", "tender"]):
        print(
            f"Tag: {element.name} | "
            f"Attributes: {attrs[:250]} | "
            f"Text: {element.get_text(' ', strip=True)[:180]}"
        )
        count += 1

        if count >= 25:
            break

if count == 0:
    print("No bid-related attributes found in the returned HTML.")

print("\n--- JAVASCRIPT FILES ---")
for script in soup.find_all("script", src=True):
    print(script["src"])

print("\n--- FORMS ---")
for form in soup.find_all("form"):
    print({
        "action": form.get("action"),
        "method": form.get("method"),
        "inputs": [
            {
                "name": field.get("name"),
                "type": field.get("type"),
            }
            for field in form.find_all("input")
        ],
    })

print("\n--- FIRST 3000 CHARACTERS OF PAGE TEXT ---")
print(soup.get_text(" ", strip=True)[:3000])
