
import time
import logging

from crawler.client import GailClient
from crawler.listing_parser import parse_listing


class GailListingCrawler:

    def __init__(self, delay=2.2):

        self.client = GailClient()
        self.delay = delay

        self.logger = logging.getLogger(__name__)

    def fetch_page(self, filter_value, page_number):

        """
        Fetch one listing page from GAIL.

        val=4 represents All Active Tenders.
        gotopage is 1-based.
        """

        payload = {
            "val": str(filter_value),
            "inb": "1",
            "gotopage": str(page_number)
        }

        response = self.client.post(
            "tender_report.asp",
            data=payload
        )

        return response.text

    @staticmethod
    def deduplicate(records):

        """
        Remove duplicate tender records.

        Primary key:
            GAIL internal tender ID

        Fallback:
            Reference number + subject + closing date
        """

        unique_records = {}
        records_without_id = []

        for tender in records:

            tender_id = tender.get("tender_id")

            if tender_id:

                key = str(tender_id)

                if key not in unique_records:
                    unique_records[key] = tender

            else:

                fallback_key = (
                    tender.get("ref_no"),
                    tender.get("subject"),
                    tender.get("closing_raw")
                )

                if fallback_key not in records_without_id:
                    records_without_id.append(fallback_key)

                    tender["deduplication_warning"] = (
                        "Tender has no internal GAIL ID"
                    )

                    unique_records[
                        "missing_id_" + str(len(records_without_id))
                    ] = tender

        return list(unique_records.values())

    def crawl(
        self,
        filter_value=4,
        max_pages=None
    ):

        """
        Crawl GAIL tender listings.

        filter_value:
            4 = All Active Tenders
            1 = Today
            2 = Next Week
            3 = Next Fortnight

        max_pages:
            None = Crawl all available pages.
            Integer = Crawl only the specified number of pages.
        """

        all_records = []

        page_count = None
        pages_crawled = 0

        try:

            # First page
            print("\nFetching GAIL listing page 1...")

            first_html = self.fetch_page(
                filter_value,
                1
            )

            first_result = parse_listing(first_html)

            if first_result["no_record"]:
                print("GAIL returned no tender records.")

                return {
                    "filter_value": filter_value,
                    "total_pages": 0,
                    "pages_crawled": 1,
                    "total_records": 0,
                    "unique_records": 0,
                    "records": []
                }

            if not first_result["pages"]:
                raise RuntimeError(
                    "Could not identify pagination information "
                    "from the first listing page. "
                    "Refusing to report an incomplete crawl."
                )

            current_page, page_count = first_result["pages"]

            if current_page != 1:
                raise RuntimeError(
                    "Expected page 1 but received page "
                    + str(current_page)
                )

            print("Total pages available:", page_count)

            all_records.extend(first_result["rows"])

            pages_crawled = 1

            print(
                "Page 1:",
                len(first_result["rows"]),
                "tenders"
            )

            # Determine how many pages to crawl.
            pages_to_crawl = page_count

            if max_pages is not None:

                if max_pages < 1:
                    raise ValueError(
                        "max_pages must be at least 1"
                    )

                pages_to_crawl = min(
                    max_pages,
                    page_count
                )

            # Remaining pages
            for page_number in range(2, pages_to_crawl + 1):

                time.sleep(self.delay)

                print(
                    "\nFetching GAIL listing page",
                    page_number,
                    "..."
                )

                page_html = self.fetch_page(
                    filter_value,
                    page_number
                )

                result = parse_listing(page_html)

                if result["no_record"]:
                    raise RuntimeError(
                        "Unexpected empty response on page "
                        + str(page_number)
                    )

                if not result["pages"]:
                    raise RuntimeError(
                        "Pagination information missing on page "
                        + str(page_number)
                    )

                received_page, received_total = result["pages"]

                if received_page != page_number:
                    raise RuntimeError(
                        "Requested page "
                        + str(page_number)
                        + " but received page "
                        + str(received_page)
                    )

                if received_total != page_count:
                    self.logger.warning(
                        "Page count changed during crawl: "
                        "%s -> %s",
                        page_count,
                        received_total
                    )

                page_records = result["rows"]

                all_records.extend(page_records)

                pages_crawled += 1

                print(
                    "Page",
                    page_number,
                    ":",
                    len(page_records),
                    "tenders"
                )

            # Deduplication
            unique_records = self.deduplicate(all_records)

            # Attach source information.
            for tender in unique_records:

                tender["source_filter"] = filter_value

            print("\n========== CRAWL SUMMARY ==========")

            print("Filter value:", filter_value)

            print("Pages available:", page_count)

            print("Pages crawled:", pages_crawled)

            print("Records collected:", len(all_records))

            print("Unique tenders:", len(unique_records))

            print(
                "Duplicates removed:",
                len(all_records) - len(unique_records)
            )

            print("===================================\n")

            return {
                "filter_value": filter_value,
                "total_pages": page_count,
                "pages_crawled": pages_crawled,
                "total_records": len(all_records),
                "unique_records": len(unique_records),
                "records": unique_records
            }

        finally:

            self.client.close()
