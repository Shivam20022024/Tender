
import json

from pathlib import Path
from datetime import datetime

from crawler.tender_information_extractor import (
    GailTenderInformationExtractor
)


INPUT_DIR = Path("output/extracted_text")

OUTPUT_FILE = Path(
    "output/tender_intelligence_candidates.json"
)

FAILURE_FILE = Path(
    "output/tender_information_failures.json"
)


def main():

    if not INPUT_DIR.exists():
        raise FileNotFoundError(
            "Extracted text directory not found: "
            + str(INPUT_DIR)
        )

    extractor = GailTenderInformationExtractor(
        input_dir=str(INPUT_DIR)
    )

    print("Starting tender information extraction...")

    result = extractor.process_all()

    output_data = {
        "crawler": "GAIL Tender Intelligence",
        "extraction_timestamp": (
            datetime.now().astimezone().isoformat()
        ),
        "total_documents": result["total_documents"],
        "successful": result["successful"],
        "failed": result["failed"],
        "documents": result["records"]
    }

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            output_data,
            file,
            indent=4,
            ensure_ascii=False
        )

    with open(
        FAILURE_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            result["failures"],
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\n========== INFORMATION EXTRACTION SUMMARY ==========")

    print("Documents processed:", result["total_documents"])
    print("Successful:", result["successful"])
    print("Failed:", result["failed"])

    print("=====================================================")

    print("\nIntelligence output:", OUTPUT_FILE.resolve())
    print("Failure report:", FAILURE_FILE.resolve())


if __name__ == "__main__":
    main()
