
from crawler.detail_parser import (
    parse_detail,
    DetailParseError
)


sample_html = """
<html>
<body>

<table class="tablereport">

    <tr>
        <td>Tender Reference No :</td>
        <td>GEM/2026/B/8003812</td>
    </tr>

    <tr>
        <td>Tender Type :</td>
        <td>Service Contract</td>
    </tr>

    <tr>
        <td>Product Category :</td>
        <td>Miscellaneous</td>
    </tr>

    <tr>
        <td>Tender Receiving Location :</td>
        <td>VADODARA</td>
    </tr>

    <tr>
        <td>Tender Category :</td>
        <td>Services</td>
    </tr>

    <tr>
        <td>Inviting Officer :</td>
        <td>K KARTHEEK</td>
    </tr>

    <tr>
        <td>Tender Document :</td>
        <td>
            <a href="writereaddata/Tender/tender.pdf">
                TENDER
            </a>

            <a href="writereaddata/Tender/boq.pdf">
                BOQ
            </a>
        </td>
    </tr>

</table>


<table>

    <tr>
        <th>Corrigendum No.</th>
        <th>Corrigendum Date</th>
        <th>Subject</th>
        <th>Corrigendum Document</th>
    </tr>

    <tr>
        <td>1</td>
        <td>November 5, 2026</td>
        <td>Extension of submission date</td>
        <td>
            <a href="writereaddata/Tender/corrigendum.pdf">
                Corrigendum
            </a>
        </td>
    </tr>

</table>

</body>
</html>
"""


result = parse_detail(sample_html)


# Validate tender fields.
assert result["fields"]["Tender Reference No"] == (
    "GEM/2026/B/8003812"
)

assert result["fields"]["Tender Type"] == "Service Contract"

assert result["fields"]["Tender Receiving Location"] == "VADODARA"


# Validate tender documents.
assert len(result["documents"]) == 2

assert result["documents"][0]["label"] == "TENDER"

assert result["documents"][1]["label"] == "BOQ"


# Validate corrigenda.
assert len(result["corrigenda"]) == 1

assert result["corrigenda"][0]["seq"] == 1

assert len(result["corrigenda"][0]["documents"]) == 1


print("TENDER FIELDS:")
print(result["fields"])

print("\nTENDER DOCUMENTS:")
print(result["documents"])

print("\nCORRIGENDA:")
print(result["corrigenda"])

print("\nAll detail parser tests passed!")
