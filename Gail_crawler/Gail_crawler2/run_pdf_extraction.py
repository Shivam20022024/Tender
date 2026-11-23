
import json

from pathlib import Path
from datetime import datetime

from crawler.pdf_extractor import GailPDFExtractor


INPUT_DIR = Path("output/documents")
OUTPUT_DIR = Path("output/extracted_text")

REPORT_FILE = Path("output/pdf_extraction_report.json")

# Process all PDFs.
MAX_PDFS = None


def main():

    if not INPUT_DIR.exists():
        raise FileNotFoundError(
            "Document directory not found: " + str(INPUT_DIR)
        )

    pdf_files = sorted(INPUT_DIR.rglob("*.pdf"))

    if not pdf_files:
        print("No PDF files found.")
        return

    print("Total PDF files available:", len(pdf_files))

    extractor = GailPDFExtractor(
        output_dir=str(OUTPUT_DIR)
    )

    result = extractor.extract_many(
        pdf_files=pdf_files,
        max_pdfs=MAX_PDFS
    )

    report = {
        "crawler": "GAIL PDF Text Extraction and OCR",
        "run_timestamp": datetime.now().astimezone().isoformat(),
        "total_processed": result["total_processed"],
        "successful": result["successful"],
        "failed": result["failed"],
        "records": result["records"],
        "failures": result["failures"]
    }

    with open(REPORT_FILE, "w", encoding="utf-8") as file:
        json.dump(
            report,
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\n========== PDF EXTRACTION SUMMARY ==========")
    print("PDFs processed:", result["total_processed"])
    print("Successful:", result["successful"])
    print("Failed:", result["failed"])

    total_ocr_pages = sum(
        item["ocr_pages"] for item in result["records"]
    )

    total_text_pages = sum(
        item["text_pages"] for item in result["records"]
    )

    print("Pages extracted using text:", total_text_pages)
    print("Pages extracted using OCR:", total_ocr_pages)
    print("============================================")

    print("\nExtracted text folder:", OUTPUT_DIR.resolve())
    print("Extraction report:", REPORT_FILE.resolve())


if __name__ == "__main__":
    main()
