
import json
import re
from pathlib import Path
from urllib.parse import urljoin

from playwright.sync_api import sync_playwright


# ==========================================================
# CONFIGURATION
# ==========================================================

BID_NUMBER = "GEM/2026/B/7559586"
BID_ID = "9351087"

LISTING_URL = "https://bidplus.gem.gov.in/all-bids"
BASE_URL = "https://bidplus.gem.gov.in"

OUTPUT_DIR = Path("gem_corrigendum_diagnostics")
OUTPUT_DIR.mkdir(exist_ok=True)


# ==========================================================
# SAVE HELPERS
# ==========================================================

def save_json(filename, data):
    path = OUTPUT_DIR / filename

    path.write_text(
        json.dumps(data, indent=4, ensure_ascii=False),
        encoding="utf-8"
    )

    print(f"Saved: {path}")


def save_html(filename, html):
    path = OUTPUT_DIR / filename

    path.write_text(
        html,
        encoding="utf-8"
    )

    print(f"Saved: {path}")


# ==========================================================
# MAIN
# ==========================================================

def main():

    report = {
        "bid_number": BID_NUMBER,
        "bid_id": BID_ID,
        "status": "not_started",
        "other_details": None,
        "corrigendum_html": None,
        "corrigendum_links": [],
        "error": None
    }

    with sync_playwright() as p:

        browser = p.chromium.launch(headless=True)

        context = browser.new_context()

        page = context.new_page()

        try:

            # ------------------------------------------------
            # STEP 1: OPEN PUBLIC LISTING
            # ------------------------------------------------

            print("\nSTEP 1: Opening GeM listing")

            response = page.goto(
                LISTING_URL,
                wait_until="domcontentloaded",
                timeout=60000
            )

            page.wait_for_timeout(3000)

            print("HTTP status:",
                  response.status if response else None)

            print("Page title:", page.title())

            if not response or response.status != 200:
                raise RuntimeError(
                    "GeM public listing could not be loaded."
                )

            save_html(
                "listing_page.html",
                page.content()
            )

            # ------------------------------------------------
            # STEP 2: EXTRACT CSRF TOKEN
            # ------------------------------------------------

            print("\nSTEP 2: Extracting CSRF token")

            html = page.content()

            token_match = re.search(
                r"""csrf_bd_gem_nk['"]\s*:\s*['"]([^'"]+)""",
                html
            )

            if not token_match:
                raise RuntimeError(
                    "CSRF token was not found in listing HTML."
                )

            csrf_token = token_match.group(1)

            print("CSRF token found:", bool(csrf_token))

            # ------------------------------------------------
            # STEP 3: CALL OTHER DETAILS ENDPOINT
            # ------------------------------------------------

            print("\nSTEP 3: Checking bid corrigendum status")

            other_details_url = (
                f"{BASE_URL}/public-bid-other-details/{BID_ID}"
            )

            details_result = page.evaluate(
                """
                async ({url, token}) => {

                    const body = new URLSearchParams();

                    body.append(
                        "csrf_bd_gem_nk",
                        token
                    );

                    const response = await fetch(url, {

                        method: "POST",

                        headers: {
                            "Content-Type":
                                "application/x-www-form-urlencoded; charset=UTF-8",

                            "X-Requested-With":
                                "XMLHttpRequest"
                        },

                        body: body.toString(),

                        credentials: "same-origin"

                    });

                    const text = await response.text();

                    let json = null;

                    try {
                        json = JSON.parse(text);
                    } catch (error) {
                        json = null;
                    }

                    return {

                        status: response.status,

                        final_url: response.url,

                        content_type:
                            response.headers.get("content-type"),

                        raw_response: text,

                        json: json

                    };

                }
                """,
                {
                    "url": other_details_url,
                    "token": csrf_token
                }
            )

            report["other_details"] = details_result

            print("Endpoint status:",
                  details_result["status"])

            print("Response:")

            print(
                json.dumps(
                    details_result["json"],
                    indent=4,
                    ensure_ascii=False
                )
            )

            if details_result["status"] != 200:
                raise RuntimeError(
                    "Other-details endpoint returned "
                    f"HTTP {details_result['status']}"
                )

            details_json = details_result["json"]

            if not isinstance(details_json, dict):
                raise RuntimeError(
                    "Other-details response was not valid JSON."
                )

            if details_json.get("code") != 200:
                raise RuntimeError(
                    "GeM returned an unsuccessful response: "
                    + str(details_json)
                )

            bid_details = details_json.get("response", {})

            has_corrigendum = bool(
                bid_details.get("corrigendum")
            )

            has_representation = bool(
                bid_details.get("representation")
            )

            print("\nCorrigendum available:",
                  has_corrigendum)

            print("Representation available:",
                  has_representation)

            # ------------------------------------------------
            # STEP 4: RETRIEVE CORRIGENDUM HTML
            # ------------------------------------------------

            if not has_corrigendum:

                report["status"] = "no_corrigendum_confirmed"

                print(
                    "\nGeM reports that no corrigendum "
                    "is available for this bid."
                )

            else:

                print(
                    "\nSTEP 4: Retrieving corrigendum details"
                )

                corrigendum_url = (
                    f"{BASE_URL}/bidding/bid/"
                    f"viewCorrigendum/{BID_ID}"
                )

                corrigendum_result = page.evaluate(
                    """
                    async ({url, token}) => {

                        const body = new URLSearchParams();

                        body.append(
                            "csrf_bd_gem_nk",
                            token
                        );

                        const response = await fetch(url, {

                            method: "POST",

                            headers: {
                                "Content-Type":
                                    "application/x-www-form-urlencoded; charset=UTF-8",

                                "X-Requested-With":
                                    "XMLHttpRequest"
                            },

                            body: body.toString(),

                            credentials: "same-origin"

                        });

                        return {

                            status: response.status,

                            final_url: response.url,

                            content_type:
                                response.headers.get("content-type"),

                            html: await response.text()

                        };

                    }
                    """,
                    {
                        "url": corrigendum_url,
                        "token": csrf_token
                    }
                )

                print(
                    "Corrigendum endpoint status:",
                    corrigendum_result["status"]
                )

                corrigendum_html = corrigendum_result["html"]

                report["corrigendum_html"] = {
                    "status": corrigendum_result["status"],
                    "final_url": corrigendum_result["final_url"],
                    "content_type": corrigendum_result["content_type"]
                }

                save_html(
                    "corrigendum_response.html",
                    corrigendum_html
                )

                if corrigendum_result["status"] != 200:
                    raise RuntimeError(
                        "Corrigendum endpoint failed."
                    )

                # --------------------------------------------
                # STEP 5: EXTRACT CORRIGENDUM PDF LINKS
                # --------------------------------------------

                print(
                    "\nSTEP 5: Extracting corrigendum PDF links"
                )

                links = page.evaluate(
                    """
                    html => {

                        const doc = new DOMParser().parseFromString(
                            html,
                            "text/html"
                        );

                        return Array.from(
                            doc.querySelectorAll("a")
                        )
                        .map(a => ({

                            text: a.innerText.trim(),

                            href: a.getAttribute("href"),

                            absolute_url: a.href,

                            title: a.title

                        }))
                        .filter(a =>
                            a.href &&
                            /showcorrigendumpdf/i.test(a.href)
                        );

                    }
                    """,
                    corrigendum_html
                )

                report["corrigendum_links"] = links

                if links:

                    report["status"] = (
                        "corrigenda_discovered"
                    )

                else:

                    report["status"] = (
                        "corrigendum_reported_but_links_not_found"
                    )

                print(
                    "\nCorrigendum PDF links found:",
                    len(links)
                )

                for index, link in enumerate(links, 1):

                    print(f"\nCorrigendum {index}")

                    print("Label:", link["text"])

                    print("URL:", link["absolute_url"])

            # ------------------------------------------------
            # STEP 6: SAVE FINAL REPORT
            # ------------------------------------------------

            print("\nSTEP 6: Saving diagnostic report")

            save_json(
                "diagnostic_report.json",
                report
            )

            print("\nFINAL STATUS:", report["status"])

        except Exception as error:

            report["status"] = "discovery_failed"

            report["error"] = str(error)

            print("\nERROR:", error)

            save_json(
                "diagnostic_report.json",
                report
            )

        finally:

            browser.close()

    print("\nDiagnostic completed.")


if __name__ == "__main__":
    main()
