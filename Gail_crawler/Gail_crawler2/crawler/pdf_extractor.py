
import re
import io

from pathlib import Path

import fitz
import pytesseract

from PIL import Image


class GailPDFExtractor:

    def __init__(
        self,
        output_dir="output/extracted_text",
        minimum_text_length=40,
        zoom=2.5
    ):

        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.minimum_text_length = minimum_text_length
        self.zoom = zoom

        self.successful = []
        self.failed = []

    def clean_text(self, text):

        if not text:
            return ""

        text = text.replace("\x00", " ")
        text = text.replace("\xa0", " ")

        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)

        return text.strip()

    def get_tender_information(self, pdf_path):

        """
        Expected structure:
        output/documents/TENDER_ID/category/document.pdf
        """

        relative_path = pdf_path.relative_to(
            Path("output/documents")
        )

        parts = relative_path.parts

        tender_id = parts[0] if len(parts) >= 2 else "unknown"
        category = parts[1] if len(parts) >= 3 else "other"

        return tender_id, category

    def perform_ocr(self, page):

        """
        Convert a PDF page to an image and perform OCR.
        """

        matrix = fitz.Matrix(
            self.zoom,
            self.zoom
        )

        pixmap = page.get_pixmap(
            matrix=matrix,
            alpha=False
        )

        image = Image.open(
            io.BytesIO(pixmap.tobytes("png"))
        )

        extracted_text = pytesseract.image_to_string(
            image,
            lang="eng",
            config="--oem 3 --psm 6"
        )

        return self.clean_text(extracted_text)

    def extract_pdf(self, pdf_path):

        pdf_path = Path(pdf_path)

        if not pdf_path.exists():
            raise FileNotFoundError(str(pdf_path))

        if pdf_path.suffix.lower() != ".pdf":
            raise ValueError("File is not a PDF.")

        tender_id, category = self.get_tender_information(
            pdf_path
        )

        print("\nOpening:", pdf_path.name, flush=True)

        document = fitz.open(str(pdf_path))

        page_results = []
        complete_text = []

        ocr_pages = 0
        text_pages = 0

        try:

            if document.is_encrypted:

                raise ValueError(
                    "PDF is encrypted and requires a password."
                )

            total_pages = len(document)

            if total_pages == 0:
                raise ValueError("PDF contains no pages.")

            for page_number, page in enumerate(
                document,
                start=1
            ):

                print(
                    "   Page",
                    page_number,
                    "of",
                    total_pages,
                    flush=True
                )

                direct_text = self.clean_text(
                    page.get_text("text")
                )

                extraction_method = "text"

                # Use OCR when direct text is insufficient.
                if len(direct_text) < self.minimum_text_length:

                    print(
                        "      Little selectable text found. Running OCR...",
                        flush=True
                    )

                    ocr_text = self.perform_ocr(page)

                    if len(ocr_text) > len(direct_text):

                        final_text = ocr_text
                        extraction_method = "ocr"
                        ocr_pages += 1

                    else:

                        final_text = direct_text
                        text_pages += 1

                else:

                    final_text = direct_text
                    text_pages += 1

                page_results.append({
                    "page_number": page_number,
                    "method": extraction_method,
                    "character_count": len(final_text)
                })

                complete_text.append(
                    "\n\n--- PAGE "
                    + str(page_number)
                    + " ---\n\n"
                    + final_text
                )

            extracted_content = "\n".join(complete_text)

        finally:

            document.close()

        # Preserve the tender ID and category in the output structure.
        destination_folder = (
            self.output_dir / tender_id / category
        )

        destination_folder.mkdir(
            parents=True,
            exist_ok=True
        )

        output_file = (
            destination_folder
            / (pdf_path.stem + ".txt")
        )

        with open(
            output_file,
            "w",
            encoding="utf-8"
        ) as file:

            file.write(extracted_content)

        result = {
            "tender_id": tender_id,
            "source_pdf": str(pdf_path),
            "extracted_text_file": str(output_file),
            "total_pages": len(page_results),
            "text_pages": text_pages,
            "ocr_pages": ocr_pages,
            "total_characters": len(extracted_content),
            "page_details": page_results,
            "status": "success"
        }

        self.successful.append(result)

        print(
            "   Extraction complete | Text pages:",
            text_pages,
            "| OCR pages:",
            ocr_pages,
            flush=True
        )

        return result

    def extract_many(self, pdf_files, max_pdfs=None):

        if max_pdfs is not None:

            if max_pdfs < 1:
                raise ValueError(
                    "max_pdfs must be at least 1."
                )

            pdf_files = pdf_files[:max_pdfs]

        total = len(pdf_files)

        try:

            for index, pdf_path in enumerate(
                pdf_files,
                start=1
            ):

                print(
                    "\n===================================="
                )

                print(
                    "Processing PDF",
                    index,
                    "of",
                    total,
                    flush=True
                )

                try:

                    self.extract_pdf(pdf_path)

                except Exception as error:

                    self.failed.append({
                        "source_pdf": str(pdf_path),
                        "error": str(error),
                        "status": "failed"
                    })

                    print(
                        "PDF extraction failed:",
                        str(error),
                        flush=True
                    )

        finally:

            pass

        return {
            "total_processed": total,
            "successful": len(self.successful),
            "failed": len(self.failed),
            "records": self.successful,
            "failures": self.failed
        }
