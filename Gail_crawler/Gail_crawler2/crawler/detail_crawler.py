
import time

from crawler.client import GailClient
from crawler.detail_parser import parse_detail, DetailParseError


class GailDetailCrawler:

    def __init__(self, delay=2.2):

        self.client = GailClient()
        self.delay = delay

    def fetch_detail(self, tender_id):

        """
        Fetch one tender's detail page.

        Verified endpoint:
            tender_report_details.asp

        Query parameters:
            val_bk=4
            rpt_type=1

        POST body:
            tender_no0=<internal tender ID>
            count_val=0
        """

        params = {
            "val_bk": "4",
            "rpt_type": "1"
        }

        payload = {
            "tender_no0": str(tender_id),
            "count_val": "0"
        }

        response = self.client.post(
            "tender_report_details.asp",
            data=payload,
            params=params
        )

        if "Your Session has expired" in response.text:
            raise RuntimeError(
                "GAIL session expired while fetching tender details."
            )

        return response.text

    def crawl_tender(self, listing_record):

        """
        Fetch and parse one tender's details.
        """

        tender_id = listing_record.get("tender_id")

        if not tender_id:

            raise ValueError(
                "Tender record does not contain an internal GAIL ID."
            )

        page_html = self.fetch_detail(tender_id)

        parsed = parse_detail(page_html)

        # Combine listing information and detail information.
        enriched_record = {
            "tender_id": str(tender_id),

            "listing": listing_record,

            "details": parsed["fields"],

            "documents": parsed["documents"],

            "corrigenda": parsed["corrigenda"],

            "detail_status": "success"
        }

        return enriched_record

    def crawl(self, tenders, max_tenders=None):

        """
        Process a collection of listing records.

        max_tenders=None means process every tender.
        """

        successful_records = []
        failed_records = []

        if max_tenders is not None:

            if max_tenders < 1:
                raise ValueError(
                    "max_tenders must be at least 1."
                )

            tenders = tenders[:max_tenders]

        total = len(tenders)

        try:

            for index, tender in enumerate(tenders, start=1):

                tender_id = tender.get("tender_id")

                print(
                    "\nProcessing tender",
                    index,
                    "of",
                    total,
                    "| ID:",
                    tender_id
                )

                try:

                    enriched_record = self.crawl_tender(tender)

                    successful_records.append(enriched_record)

                    print("Detail extraction successful.")

                    print(
                        "Documents:",
                        len(enriched_record["documents"])
                    )

                    print(
                        "Corrigenda:",
                        len(enriched_record["corrigenda"])
                    )

                except Exception as error:

                    failed_records.append({
                        "tender_id": tender_id,
                        "listing": tender,
                        "error": str(error),
                        "detail_status": "failed"
                    })

                    print(
                        "Detail extraction failed:",
                        str(error)
                    )

                # Respect the configured request delay.
                if index < total:
                    time.sleep(self.delay)

        finally:

            self.client.close()

        print("\n========== DETAIL CRAWL SUMMARY ==========")

        print("Tenders submitted:", total)

        print("Successfully processed:", len(successful_records))

        print("Failed:", len(failed_records))

        print("==========================================\n")

        return {
            "total_processed": total,
            "successful": len(successful_records),
            "failed": len(failed_records),
            "records": successful_records,
            "failures": failed_records
        }
