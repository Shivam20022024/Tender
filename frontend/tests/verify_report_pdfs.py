"""Read generated verification PDFs; render previews outside the application source tree."""
from pathlib import Path
import argparse
import json
import re
import fitz

parser = argparse.ArgumentParser()
parser.add_argument("directory", type=Path)
args = parser.parse_args()
root = args.directory.resolve()
previews = root.parent / "verified-previews"
previews.mkdir(exist_ok=True)
expected = json.loads((root / "expectations.json").read_text(encoding="utf-8"))
results = []
for case in expected:
    doc = fitz.open(root / case["file"])
    texts = [page.get_text() for page in doc]
    text = "\n".join(texts)
    compact = re.sub(r"\s+", " ", text).replace("\u200b", "")
    joined = re.sub(r"\s+", "", text).replace("\u200b", "")
    assert len(doc) > 0, case["file"]
    assert all(len(t.strip()) > 90 for t in texts), (case["file"], "empty page")
    assert re.sub(r"\s+", "", case["identity"]) in joined, (case["file"], "wrong identity")
    assert re.sub(r"\s+", "", case["stableKey"]) in joined, (case["file"], "wrong portal key")
    labels = re.findall(r"\bR\d{3}\b", text)
    assert len(labels) == case["findings"], (case["file"], "finding count", len(labels), case["findings"])
    if labels:
        assert labels[0] == "R001" and labels[-1] == f'R{case["findings"]:03d}', (case["file"], "missing first/last finding")
    for marker in case["markers"]:
        assert marker in compact, (case["file"], "missing marker", marker)
    if case["skipped"]:
        assert "Not evaluated" in compact and "0.0 / 100" not in compact, (case["file"], "skipped score")
    if case["classificationMissing"]:
        assert "Company classification: Not available in this assessment" in compact, (case["file"], "classification")
    assert "Company-profile version was not recorded" in compact, case["file"]
    assert "OTHER_TENDER_LEAK" not in text and "[object Object]" not in text, case["file"]
    assert "\ufffd" not in text, (case["file"], "replacement character")
    overflow = []
    for number, page in enumerate(doc):
        assert f"Page {number + 1} of {len(doc)}" in texts[number], (case["file"], "page numbering", number)
        # Detect clipping across any generated page, separately from human visual inspection.
        body_spans = []
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    x0, y0, x1, y1 = span["bbox"]
                    if 50 <= y0 and y1 < page.rect.height - 65 and span["text"].strip():
                        body_spans.append(span)
                    if x0 < 48 or x1 > page.rect.width - 47 or y0 < 15 or y1 > page.rect.height - 10:
                        overflow.append({"page": number + 1, "bbox": [round(x, 1) for x in span["bbox"]]})
        assert body_spans, (case["file"], "blank body page", number + 1)
        if body_spans:
            last = max(body_spans, key=lambda span: span["bbox"][3])
            assert not ("Bold" in last["font"] and last["size"] >= 9.9), (case["file"], "orphaned heading", number + 1, last["text"])
    assert not overflow, (case["file"], "out-of-bounds text", overflow[:3])
    is_stress = case["file"].startswith("stress-")
    selected = set(range(len(doc))) if is_stress else {0, len(doc) // 2, len(doc) - 1}
    folder = previews / Path(case["file"]).stem
    folder.mkdir(exist_ok=True)
    for index in sorted(selected):
        doc[index].get_pixmap(matrix=fitz.Matrix(1.35, 1.35), alpha=False).save(str(folder / f"page-{index + 1:03d}.png"))
    results.append({"file": case["file"], "pages": len(doc), "findings": len(labels), "content": "PASS", "bounds": "PASS", "rendered_pages": [i + 1 for i in sorted(selected)]})
    print(f'{case["file"]}: PASS, {len(doc)} pages, {len(labels)} findings')
    doc.close()
(root.parent / "pdf-content-results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
