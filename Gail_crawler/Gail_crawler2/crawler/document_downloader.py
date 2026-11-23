
import re
import time
import hashlib
import mimetypes

from pathlib import Path
from urllib.parse import urljoin, urlparse, unquote

from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from crawler.client import GailClient


class GailDocumentDownloader:

    def __init__(self, output_dir="output/documents", delay=1.0):

        self.client = GailClient()
        self.output_dir = Path(output_dir)
        self.delay = delay

        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Use fewer retries for document downloads.
        retry_strategy = Retry(
            total=1,
            connect=1,
            read=0,
            status=0,
            backoff_factor=0,
            allowed_methods=frozenset(["GET"])
        )

        adapter = HTTPAdapter(max_retries=retry_strategy)

        self.client.session.mount("https://", adapter)
        self.client.session.mount("http://", adapter)

        self.downloaded_urls = set()

        self.successful = []
        self.failed = []
        self.skipped = []

    def clean_filename(self, value):

        value = str(value or "document")

        value = re.sub(
            r'[\\/*?:"<>|]',
            "_",
            value
        )

        value = re.sub(r"\s+", "_", value.strip())

        return value[:80] or "document"

    def get_extension(self, response, url):

        content_disposition = response.headers.get(
            "Content-Disposition", ""
        )

        filename_match = re.search(
            r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';]+)',
            content_disposition,
            flags=re.IGNORECASE
        )

        if filename_match:

            filename = unquote(
                filename_match.group(1).strip()
            )

            extension = Path(filename).suffix

            if extension:
                return extension.lower()

        url_path = urlparse(url).path
        extension = Path(url_path).suffix

        if extension:
            return extension.lower()

        content_type = (
            response.headers.get("Content-Type", "")
            .split(";")[0]
            .strip()
            .lower()
        )

        extension = mimetypes.guess_extension(content_type)

        return extension or ".pdf"

    def download_one(self, tender_id, label, href, category="tender"):

        if not href:
            raise ValueError("Document URL is missing.")

        url = urljoin(self.client.base_url, href)

        url_hash = hashlib.sha256(
            url.encode("utf-8")
        ).hexdigest()[:10]

        if url in self.downloaded_urls:

            self.skipped.append({
                "tender_id": str(tender_id),
                "url": url,
                "reason": "Duplicate URL in current run"
            })

            return None

        category_folder = (
            self.output_dir / str(tender_id) / category
        )

        category_folder.mkdir(
            parents=True,
            exist_ok=True
        )

        # Check whether this URL was downloaded in an earlier run.
        existing_files = list(
            category_folder.glob("*_" + url_hash + ".*")
        )

        for existing_file in existing_files:

            if existing_file.is_file() and existing_file.stat().st_size > 0:

                self.downloaded_urls.add(url)

                self.skipped.append({
                    "tender_id": str(tender_id),
                    "url": url,
                    "file_path": str(existing_file),
                    "reason": "Already downloaded"
                })

                return None

        print("      Downloading:", label, flush=True)

        response = self.client.session.get(
            url,
            timeout=(10, 30),
            stream=True
        )

        try:

            response.raise_for_status()

            content_type = (
                response.headers.get("Content-Type", "")
                .lower()
            )

            if "text/html" in content_type:

                raise ValueError(
                    "Server returned HTML instead of a document."
                )

            extension = self.get_extension(response, url)

            safe_label = self.clean_filename(label)

            filename = (
                safe_label
                + "_"
                + url_hash
                + extension
            )

            destination = category_folder / filename

            temporary_file = Path(
                str(destination) + ".part"
            )

            total_bytes = 0

            try:

                with open(temporary_file, "wb") as file:

                    for chunk in response.iter_content(
                        chunk_size=64 * 1024
                    ):

                        if chunk:

                            file.write(chunk)
                            total_bytes += len(chunk)

                if total_bytes == 0:

                    raise ValueError(
                        "Downloaded document is empty."
                    )

                # Rename only after the complete download succeeds.
                temporary_file.replace(destination)

            except Exception:

                if temporary_file.exists():
                    temporary_file.unlink()

                raise

            self.downloaded_urls.add(url)

            record = {
                "tender_id": str(tender_id),
                "label": label,
                "url": url,
                "file_path": str(destination),
                "file_size_bytes": total_bytes,
                "content_type": content_type,
                "category": category,
                "status": "success"
            }

            self.successful.append(record)

            print(
                "      Download complete:",
                round(total_bytes / 1024, 2),
                "KB",
                flush=True
            )

            return record

        finally:

            response.close()

    def process_tender(self, tender):

        tender_id = tender.get("tender_id")

        if not tender_id:

            raise ValueError(
                "Tender record is missing tender_id."
            )

        documents = tender.get("documents", [])

        corrigendum_documents = []

        for corrigendum in tender.get("corrigenda", []):

            for document in corrigendum.get("documents", []):

                corrigendum_documents.append({
                    "label": (
                        "corrigendum_"
                        + str(corrigendum.get("seq", "unknown"))
                        + "_"
                        + str(document.get("label") or "document")
                    ),
                    "href": document.get("href"),
                    "category": "corrigenda"
                })

        all_documents = []

        for document in documents:

            all_documents.append({
                "label": document.get("label"),
                "href": document.get("href"),
                "category": "tender"
            })

        all_documents.extend(corrigendum_documents)

        total = len(all_documents)
        downloaded_count = 0

        print("   Total documents:", total, flush=True)

        for index, document in enumerate(all_documents, start=1):

            print(
                "\n   Document",
                index,
                "of",
                total,
                "|",
                document["category"],
                flush=True
            )

            try:

                result = self.download_one(
                    tender_id=tender_id,
                    label=document["label"],
                    href=document["href"],
                    category=document["category"]
                )

                if result:
                    downloaded_count += 1

            except Exception as error:

                self.failed.append({
                    "tender_id": str(tender_id),
                    "label": document["label"],
                    "href": document["href"],
                    "category": document["category"],
                    "error": str(error)
                })

                print(
                    "      Download failed:",
                    str(error),
                    flush=True
                )

        return downloaded_count

    def crawl(self, tenders, max_tenders=None):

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
                    "\n===================================="
                )

                print(
                    "Processing tender",
                    index,
                    "of",
                    total,
                    "| ID:",
                    tender_id,
                    flush=True
                )

                try:

                    count = self.process_tender(tender)

                    print(
                        "\nNew downloads for tender:",
                        count,
                        flush=True
                    )

                except Exception as error:

                    self.failed.append({
                        "tender_id": str(tender_id),
                        "error": str(error),
                        "category": "tender_processing"
                    })

                    print(
                        "Tender processing error:",
                        str(error),
                        flush=True
                    )

                if index < total:
                    time.sleep(self.delay)

        finally:

            self.client.close()

        print("\n========== DOWNLOAD SUMMARY ==========")
        print("Tenders processed:", total)
        print("Successful downloads:", len(self.successful))
        print("Failed downloads:", len(self.failed))
        print("Skipped downloads:", len(self.skipped))
        print("======================================")

        return {
            "tenders_processed": total,
            "successful_downloads": len(self.successful),
            "failed_downloads": len(self.failed),
            "skipped_downloads": len(self.skipped),
            "successful": self.successful,
            "failed": self.failed,
            "skipped": self.skipped
        }
