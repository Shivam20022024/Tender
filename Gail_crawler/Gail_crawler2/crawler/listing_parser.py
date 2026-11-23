
import re
import html as html_lib


def clean_text(value):
    """
    Remove HTML tags, decode HTML entities,
    and normalize whitespace.
    """

    if not value:
        return None

    value = re.sub(r"<[^>]+>", " ", value)
    value = html_lib.unescape(value)
    value = value.replace("\xa0", " ")
    value = re.sub(r"\s+", " ", value)

    return value.strip() or None


def parse_listing(page_html):
    """
    Extract tender records from a GAIL listing page.

    Uses regex because GAIL sometimes generates malformed
    HTML with form elements between table cells.
    """

    chunks = re.split(
        r'<tr[^>]*class="Maincontent"[^>]*>',
        page_html,
        flags=re.IGNORECASE
    )

    rows = []

    date_pattern = re.compile(
        r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?"
        r"\s+(?:January|February|March|April|May|June|July|August|"
        r"September|October|November|December)\s+"
        r"\d{1,2},\s+\d{4}",
        re.IGNORECASE
    )

    for chunk in chunks[1:]:

        # Isolate the current table row.
        chunk = re.split(
            r"</tr\s*>",
            chunk,
            maxsplit=1,
            flags=re.IGNORECASE
        )[0]

        # Extract serial number.
        sr_match = re.match(
            r"\s*<td[^>]*>\s*(\d+)\.\s*</td>",
            chunk,
            flags=re.IGNORECASE
        )

        if not sr_match:
            continue

        # Extract internal tender ID and listing index.
        id_match = re.search(
            r'name="tender_no(\d+)"\s+value="(\d+)"',
            chunk,
            flags=re.IGNORECASE
        )

        # Extract tender subject.
        subject_match = re.search(
            r'<a[^>]*class="textbox2link"[^>]*>(.*?)</a>',
            chunk,
            flags=re.IGNORECASE | re.DOTALL
        )

        # Extract all relevant table cells.
        cells = re.findall(
            r'<td[^>]*class="textbox2"[^>]*>(.*?)</td>',
            chunk,
            flags=re.IGNORECASE | re.DOTALL
        )

        # Find closing date using its text pattern.
        closing_date = None

        for cell in cells:
            cell_text = clean_text(cell)

            if cell_text and date_pattern.search(cell_text):
                closing_date = cell_text
                break

        # Extract cells appearing after the subject link.
        if subject_match:
            tail = chunk[subject_match.end():]

            tail_cells = re.findall(
                r'<td[^>]*class="textbox2"[^>]*>(.*?)</td>',
                tail,
                flags=re.IGNORECASE | re.DOTALL
            )
        else:
            tail_cells = []

        cleaned_tail = [
            clean_text(cell)
            for cell in tail_cells
        ]

        # Build structured tender record.
        tender = {
            "sr": int(sr_match.group(1)),

            "closing_raw": closing_date,

            "subject": (
                clean_text(subject_match.group(1))
                if subject_match
                else None
            ),

            "corrigendum_flag": (
                "Corrigendum Available" in chunk
            ),

            "ref_no": (
                cleaned_tail[0]
                if cleaned_tail
                else None
            ),

            "tender_id": (
                id_match.group(2)
                if id_match
                else None
            ),

            "idx": (
                id_match.group(1)
                if id_match
                else None
            ),

            "extra_cells": cleaned_tail[1:]
        }

        rows.append(tender)

    # Extract pagination information.
    cleaned_page = clean_text(page_html) or ""

    page_match = re.search(
        r"Page\s+(\d+)\s+of\s+(\d+)",
        cleaned_page,
        flags=re.IGNORECASE
    )

    pages = (
        (int(page_match.group(1)), int(page_match.group(2)))
        if page_match
        else None
    )

    return {
        "pages": pages,
        "rows": rows,
        "no_record": "No record found" in cleaned_page
    }
