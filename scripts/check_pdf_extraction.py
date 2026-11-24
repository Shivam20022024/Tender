"""Check that PDF text extraction (text layer + Tesseract OCR) works, for any PDFs. Read-only; nothing is written.

Usage (app Python):
    python scripts/check_pdf_extraction.py [--label GeM] [--max-ocr 3] PATH [PATH ...]
PATH is a PDF file or a folder (searched recursively for *.pdf). Run it once per source (for example the GeM downloads and
the GAIL documents) to get one verdict per source.

It reports:
  * the OCR engine: Tesseract binary, languages, pytesseract and PyMuPDF versions, and a live OCR round trip;
  * per PDF and in total: pages, pages with a text layer, pages with NO text (need OCR), pages whose text layer is
    GARBLED (a text layer exists but is unreadable, typically a broken font encoding, so the matcher never OCRs it);
  * an OCR test on sample pages: empty pages, garbled pages, and control pages (OCR vs the text layer);
  * what eligibility_matcher.extract_pdf_text does with each PDF (its OCR cap is 10 pages, and only empty pages are OCR'd).
Verdict: POSITIVE when the engine works and no page is left unreadable; NEGATIVE with the reasons otherwise.
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
from io import BytesIO
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

import fitz  # noqa: E402

try:
    import pytesseract  # noqa: E402
    from PIL import Image  # noqa: E402
except Exception:  # reported as an engine failure below
    pytesseract = None
    Image = None

MIN_TEXT_CHARS = 25          # a page with fewer characters than this counts as "no text layer"
GARBLED_THRESHOLD = 0.35
MATCHER_OCR_PAGE_CAP = 10    # eligibility_matcher.extract_pdf_text stops OCR after this many pages


def garbled_score(text: str) -> float | None:
    """Share of long words that cannot be natural-language words (no vowels, long consonant runs) plus odd symbols.
    None when the page has too few words to judge."""
    words = re.findall(r"[A-Za-z]{5,}", text)
    if len(words) < 20:
        return None
    bad = 0
    for word in words:
        lower = word.lower()
        vowels = sum(ch in "aeiouy" for ch in lower) / len(lower)
        if vowels < 0.10 or re.search(r"[^aeiouy]{6,}", lower):
            bad += 1
    odd = len(re.findall(r"[¶³µ√…¬§¨©ª«®°±²´·¸¹º»¼½¾¿×÷–—‹›]", text))
    return round(bad / len(words) + min(0.5, odd / max(1, len(text)) * 20), 3)


def ocr_page(page) -> str:
    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
    return pytesseract.image_to_string(Image.open(BytesIO(pix.tobytes("png"))), config="--psm 3").strip()


def engine_report() -> tuple[bool, list[str]]:
    lines, ok = [], True
    if pytesseract is None:
        return False, ["pytesseract / Pillow not importable"]
    try:
        version = pytesseract.get_tesseract_version()
        langs = pytesseract.get_languages(config="")
        lines.append(f"Tesseract {version}; languages: {', '.join(langs)}; PyMuPDF {fitz.VersionBind}")
    except Exception as exc:
        return False, [f"Tesseract binary not usable: {type(exc).__name__}: {str(exc)[:120]}"]
    # live round trip: render a known sentence to an image and read it back
    try:
        doc = fitz.open()
        page = doc.new_page(width=420, height=120)
        page.insert_text((20, 60), "Annual turnover of Rs 5 crore is required", fontsize=16)
        recovered = ocr_page(page)
        doc.close()
        good = "turnover" in recovered.lower() and "crore" in recovered.lower()
        lines.append(f"OCR round trip: {'ok' if good else 'FAILED'} (read back: {recovered[:60]!r})")
        ok = ok and good
    except Exception as exc:
        lines.append(f"OCR round trip FAILED: {type(exc).__name__}: {str(exc)[:100]}")
        ok = False
    return ok, lines


def word_similarity(a: str, b: str) -> float:
    wa, wb = re.findall(r"[a-z0-9]+", a.lower()), re.findall(r"[a-z0-9]+", b.lower())
    return difflib.SequenceMatcher(None, wa, wb, autojunk=False).ratio() if wa and wb else 0.0


def find_pdfs(paths: list[str]) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        p = Path(raw)
        found += [p] if p.is_file() else sorted(p.rglob("*.pdf"))
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--label", default="PDFs")
    parser.add_argument("--max-ocr", type=int, default=3, help="OCR test pages per category (empty / garbled / control)")
    args = parser.parse_args()

    engine_ok, engine_lines = engine_report()
    print(f"== OCR engine: {'OK' if engine_ok else 'NOT WORKING'}")
    for line in engine_lines:
        print("   " + line)

    pdfs = find_pdfs(args.paths)
    print(f"\n== {args.label}: {len(pdfs)} PDF(s)")
    totals = {"pdfs": 0, "unreadable_pdfs": 0, "pages": 0, "text_pages": 0, "empty_pages": 0, "blank_pages": 0, "garbled_pages": 0, "garbled_pdfs": 0, "pdfs_over_ocr_cap": 0}
    samples = {"empty": [], "garbled": [], "control": []}
    problems: list[str] = []
    worst: list[tuple[float, str]] = []
    for pdf in pdfs:
        try:
            doc = fitz.open(pdf)
        except Exception as exc:
            totals["unreadable_pdfs"] += 1
            problems.append(f"cannot open {pdf.name}: {type(exc).__name__}")
            continue
        totals["pdfs"] += 1
        empty = garbled = 0  # empty = no text layer but the page has images (needs OCR); footer-only pages are counted as blank
        for index, page in enumerate(doc):
            text = page.get_text("text") or ""
            totals["pages"] += 1
            if len(text.strip()) < MIN_TEXT_CHARS:
                if not page.get_images():  # no text and no image: a blank page or just a page-number footer, nothing to read
                    totals["blank_pages"] += 1
                    continue
                empty += 1
                if len(samples["empty"]) < args.max_ocr:
                    samples["empty"].append((pdf, index, ""))
                continue
            totals["text_pages"] += 1
            score = garbled_score(text)
            if score is not None and score >= GARBLED_THRESHOLD:
                garbled += 1
                if len(samples["garbled"]) < args.max_ocr:
                    samples["garbled"].append((pdf, index, text))
            elif score is not None and len(samples["control"]) < args.max_ocr and index % 7 == 3:
                samples["control"].append((pdf, index, text))
        n_pages = len(doc)
        doc.close()
        totals["empty_pages"] += empty
        totals["garbled_pages"] += garbled
        totals["garbled_pdfs"] += 1 if garbled else 0
        totals["pdfs_over_ocr_cap"] += 1 if empty > MATCHER_OCR_PAGE_CAP else 0
        if empty or garbled:
            worst.append((empty + garbled, f"{pdf.name}: {n_pages} pages, {empty} image-only, {garbled} garbled"))
    for _, line in sorted(worst, reverse=True)[:8]:
        print("   " + line)
    print(f"   pages {totals['pages']}: text layer OK {totals['text_pages'] - totals['garbled_pages']}, image-only (need OCR) {totals['empty_pages']}, blank/footer-only {totals['blank_pages']}, garbled text {totals['garbled_pages']} "
          f"(in {totals['garbled_pdfs']} PDF(s)); PDFs over the matcher's {MATCHER_OCR_PAGE_CAP}-page OCR cap: {totals['pdfs_over_ocr_cap']}")

    ocr_results: dict[str, list[str]] = {"empty": [], "garbled": [], "control": []}
    if engine_ok:
        print("\n== OCR test on sample pages")
        for kind, items in samples.items():
            for pdf, index, text in items:
                try:
                    doc = fitz.open(pdf)
                    recovered = ocr_page(doc[index])
                    doc.close()
                except Exception as exc:
                    ocr_results[kind].append(f"{pdf.name} p.{index + 1}: OCR error {type(exc).__name__}")
                    continue
                if kind == "control":
                    sim = word_similarity(text, recovered)
                    ocr_results[kind].append(f"{pdf.name} p.{index + 1}: OCR matches the text layer {sim:.0%}")
                else:
                    score = garbled_score(recovered)
                    clean = bool(recovered) and (score is None or score < GARBLED_THRESHOLD)
                    ocr_results[kind].append(f"{pdf.name} p.{index + 1}: OCR read {len(recovered)} chars, {'readable' if clean else 'NOT readable'}: {re.sub(chr(10), ' ', recovered[:90])!r}")
                    if not clean:
                        problems.append(f"OCR could not read a {kind} page of {pdf.name}")
        for kind, lines in ocr_results.items():
            for line in lines:
                print(f"   [{kind}] {line}")

    # what the matcher itself does with a few of the affected PDFs
    try:
        import eligibility_matcher as em
        affected = [pdf for _, line in sorted(worst, reverse=True)[:3] for pdf in pdfs if pdf.name == line.split(":")[0]]
        if affected:
            print("\n== eligibility_matcher.extract_pdf_text on the most affected PDFs")
            for pdf in affected:
                text, status, pages = em.extract_pdf_text(pdf)
                print(f"   {pdf.name}: status={status}, pages={pages}, chars={len(text)}")
    except Exception as exc:
        print(f"   (matcher check skipped: {type(exc).__name__})")

    reasons = list(problems)
    if not engine_ok:
        reasons.append("the OCR engine does not work")
    if totals["empty_pages"] and not engine_ok:
        reasons.append(f"{totals['empty_pages']} page(s) have no text layer and OCR is unavailable")
    elif totals["empty_pages"]:
        print(f"   note: {totals['empty_pages']} image-only page(s) are read by OCR (engine works)")
    if totals["pdfs_over_ocr_cap"]:
        reasons.append(f"{totals['pdfs_over_ocr_cap']} PDF(s) have more empty pages than the matcher's {MATCHER_OCR_PAGE_CAP}-page OCR cap")
    if totals["garbled_pages"]:
        reasons.append(f"{totals['garbled_pages']} page(s) have an unreadable (garbled) text layer that the matcher does not OCR")
    verdict = "POSITIVE" if not reasons else "NEGATIVE"
    print(f"\n== VERDICT for {args.label}: {verdict}")
    for reason in reasons:
        print("   - " + reason)
    sys.exit(0 if verdict == "POSITIVE" else 1)


if __name__ == "__main__":
    main()
