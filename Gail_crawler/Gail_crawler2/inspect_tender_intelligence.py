import json
from collections import Counter
from pathlib import Path


INPUT_FILE = Path(
    "output/tender_intelligence_candidates.json"
)


def main():

    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"File not found: {INPUT_FILE}"
        )

    with open(
        INPUT_FILE,
        "r",
        encoding="utf-8"
    ) as file:
        data = json.load(file)

    documents = data.get("documents", [])

    category_counts = Counter()
    document_category_counts = Counter()
    documents_with_findings = Counter()

    print("\n========== TENDER INTELLIGENCE AUDIT ==========")

    print("Total documents:", len(documents))

    for document in documents:

        document_category = document.get(
            "document_category",
            "unknown"
        )

        document_category_counts[
            document_category
        ] += 1

        information = document.get(
            "extracted_information",
            {}
        )

        total_findings = 0

        for category, findings in information.items():

            count = len(findings)

            category_counts[category] += count
            total_findings += count

        if total_findings > 0:
            documents_with_findings[
                document_category
            ] += 1

    print("\n--- Document Types ---")

    for category, count in document_category_counts.items():
        print(f"{category}: {count}")

    print("\n--- Evidence Found by Category ---")

    for category, count in category_counts.most_common():
        print(f"{category}: {count}")

    print("\n--- Documents Containing Evidence ---")

    for category, count in documents_with_findings.items():
        print(f"{category}: {count}")

    print("\n--- Sample Evidence ---")

    sample_categories = [
        "emd",
        "tender_fee",
        "turnover",
        "experience",
        "eligibility",
        "technical_requirements",
        "scope_of_work",
        "important_dates",
        "corrigendum_changes"
    ]

    for category in sample_categories:

        print(f"\n[{category.upper()}]")

        shown = 0

        for document in documents:

            findings = document.get(
                "extracted_information",
                {}
            ).get(category, [])

            for finding in findings:

                print(
                    "\nTender ID:",
                    document.get("tender_id")
                )

                print(
                    "Document:",
                    document.get("document_name")
                )

                print(
                    "Page:",
                    finding.get("page_number")
                )

                print(
                    "Evidence:",
                    finding.get("evidence")
                )

                shown += 1

                if shown >= 2:
                    break

            if shown >= 2:
                break

        if shown == 0:
            print("No evidence found.")

    print("\n===============================================")


if __name__ == "__main__":
    main()