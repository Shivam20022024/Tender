
from crawler.listing_parser import parse_listing


sample_html = """
<html>
<body>

<table>

<tr class="Maincontent">
    <td>1.</td>

    <td class="textbox2">
        Thursday, November 5, 2026 12:00:00 PM
    </td>

    <td class="textbox2">
        <a class="textbox2link">
            Annual Rate Contract for Inspection
        </a>
    </td>

    <td class="textbox2">
        GEM/2026/B/8003812
    </td>

    <form>
        <input name="tender_no0" value="46675">
    </form>

</tr>

</table>

Page 1 of 10

</body>
</html>
"""


result = parse_listing(sample_html)


print("PAGES:", result["pages"])
print("NO RECORD:", result["no_record"])
print("TOTAL ROWS:", len(result["rows"]))


assert len(result["rows"]) == 1

tender = result["rows"][0]

assert tender["closing_raw"] == (
    "Thursday, November 5, 2026 12:00:00 PM"
)

assert tender["subject"] == (
    "Annual Rate Contract for Inspection"
)

assert tender["tender_id"] == "46675"

print("\nTENDER:")
print(tender)

print("\nAll parser tests passed!")
