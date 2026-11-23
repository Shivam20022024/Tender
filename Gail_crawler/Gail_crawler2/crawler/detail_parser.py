
import re
from bs4 import BeautifulSoup


class DetailParseError(Exception):
    """Raised when a GAIL tender detail page cannot be parsed."""
    pass


def clean_text(value):
    """
    Normalize text extracted from HTML.
    """

    if value is None:
        return None

    value = value.replace("\xa0", " ")
    value = re.sub(r"\s+", " ", value)

    return value.strip() or None


def extract_documents(container):
    """
    Extract document labels and their relative URLs.
    """

    documents = []

    for anchor in container.find_all("a", href=True):

        label = clean_text(
            anchor.get_text(" ", strip=True)
        )

        href = anchor.get("href")

        if href:
            documents.append({
                "label": label or "Untitled document",
                "href": href.strip()
            })

    return documents


def parse_detail(page_html):
    """
    Parse a GAIL tender detail page.

    Returns:
        {
            "fields": {},
            "documents": [],
            "corrigenda": []
        }
    """

    soup = BeautifulSoup(page_html, "lxml")

    # -----------------------------------
    # 1. Find the main tender detail table
    # -----------------------------------

    detail_table = None

    for table in soup.find_all("table"):

        classes = table.get("class") or []

        table_text = table.get_text(" ", strip=True)

        if (
            "tablereport" in classes
            and "Tender Reference No" in table_text
        ):
            detail_table = table
            break

    if detail_table is None:

        raise DetailParseError(
            "GAIL tender detail table was not found."
        )

    # -----------------------------------
    # 2. Extract tender fields/documents
    # -----------------------------------

    fields = {}
    documents = []

    for row in detail_table.find_all("tr"):

        cells = row.find_all(
            ["td", "th"],
            recursive=False
        )

        if len(cells) != 2:
            continue

        label = clean_text(
            cells[0].get_text(" ", strip=True)
        )

        if not label:
            continue

        label = label.rstrip(":").strip()

        value_cell = cells[1]

        if label.lower() == "tender document":

            documents.extend(
                extract_documents(value_cell)
            )

        else:

            value = clean_text(
                value_cell.get_text(" ", strip=True)
            )

            fields[label] = value

    # -----------------------------------
    # 3. Validate essential tender field
    # -----------------------------------

    if "Tender Reference No" not in fields:

        raise DetailParseError(
            "Tender Reference No is missing from the detail page."
        )

    # -----------------------------------
    # 4. Extract corrigendum information
    # -----------------------------------

    corrigenda = []

    for table in soup.find_all("table"):

        table_text = table.get_text(" ", strip=True)

        if (
            "Corrigendum Date" not in table_text
            or "Corrigendum Document" not in table_text
        ):
            continue

        # Avoid accidentally processing nested tables.
        if table.find("table") is not None:
            continue

        for row in table.find_all("tr"):

            cells = row.find_all(
                ["td", "th"],
                recursive=False
            )

            if len(cells) != 4:
                continue

            sequence_text = clean_text(
                cells[0].get_text(" ", strip=True)
            )

            if not sequence_text or not sequence_text.isdigit():
                continue

            corrigendum = {
                "seq": int(sequence_text),

                "date_raw": clean_text(
                    cells[1].get_text(" ", strip=True)
                ),

                "subject": clean_text(
                    cells[2].get_text(" ", strip=True)
                ),

                "documents": extract_documents(cells[3])
            }

            corrigenda.append(corrigendum)

        # The relevant corrigendum table has been processed.
        break

    # -----------------------------------
    # 5. Return structured information
    # -----------------------------------

    return {
        "fields": fields,
        "documents": documents,
        "corrigenda": corrigenda
    }
