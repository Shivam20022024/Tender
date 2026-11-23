"""Acceptance checks for gem_bid_parser (Phase 1).

Run from the repo root:  .venv/bin/python tests/test_gem_bid_parser.py
Read-only: it never writes into the repo. PDFs are read from downloaded_pdfs/.
"""
from __future__ import annotations

import glob
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import fitz  # PyMuPDF

import gem_bid_parser as gp

PDF_DIR = os.path.join(ROOT, "downloaded_pdfs")
FAILS = []


def pdf_text(path):
    doc = fitz.open(path)
    try:
        return "\n".join(p.get_text() for p in doc)
    finally:
        doc.close()


def find_pdf(bid_suffix):
    hits = glob.glob(os.path.join(PDF_DIR, "*%s*.pdf" % bid_suffix))
    return hits[0] if hits else None


def check(name, got, want):
    ok = got == want
    print("  [%s] %s: %r%s" % ("ok" if ok else "FAIL", name, got, "" if ok else "  (want %r)" % (want,)))
    if not ok:
        FAILS.append(name)


def v(params, key):
    return (params.get(key) or {}).get("value")


def rel(params, key):
    return (v(params, key) or {}).get("type")


def main():
    print("== GEM_2026_B_7432740 (doc 9209887)")
    p = gp.parse_bid_text(pdf_text(find_pdf("7432740")))
    check("end", v(p, "bid_end_datetime"), "2026-05-04T17:00:00")
    check("ministry_state", v(p, "ministry_state"), "Uttar Pradesh")
    check("department", v(p, "department_name"), "Medical Education Department Uttar Pradesh")
    check("total_quantity", v(p, "total_quantity"), 12000)
    check("turnover", v(p, "bidder_min_avg_turnover"), 1500000)
    check("oem_turnover", v(p, "oem_avg_turnover"), 11700000)
    check("experience", v(p, "years_past_experience"), 3)
    check("mse relaxation", rel(p, "mse_relaxation"), "complete")
    check("startup relaxation", rel(p, "startup_relaxation"), "complete")
    check("past_performance", v(p, "past_performance"), 80)
    check("emd_amount", v(p, "emd_amount"), 58368)
    check("emd_bank", v(p, "emd_advisory_bank"), "State Bank of India")
    check("epbg_percentage", v(p, "epbg_percentage"), 5.0)
    check("epbg_months", v(p, "epbg_duration_months"), 18)
    check("estimated_value", v(p, "estimated_bid_value"), 2918400)
    check("mse_purchase_pref", v(p, "mse_purchase_preference"), "No")
    check("mii_purchase_pref", v(p, "mii_purchase_preference"), "No")

    print("== GEM_2026_B_7339397 (doc 9101745)")
    p = gp.parse_bid_text(pdf_text(find_pdf("7339397")))
    check("contract_period", v(p, "contract_period"), "5 Year(s) 1 Day(s)")
    check("mse granted", (v(p, "mse_relaxation") or {}).get("granted"), False)
    check("startup granted", (v(p, "startup_relaxation") or {}).get("granted"), False)
    check("emd_amount", v(p, "emd_amount"), 10000000)
    check("emd_bank", v(p, "emd_advisory_bank"), "HDFC Bank")
    check("epbg_percentage", v(p, "epbg_percentage"), 5.0)
    check("epbg_months", v(p, "epbg_duration_months"), 98)
    check("estimated_value", v(p, "estimated_bid_value"), 500000000)
    check("mse_pref_margin", v(p, "mse_preference_margin"), 15)
    check("pre_bid", v(p, "pre_bid_datetime"), "2026-04-04T16:00:00")

    print("== corrigendum page")
    html = open(os.path.join(ROOT, "gem_corrigendum_diagnostics", "corrigendum_response.html"), encoding="utf-8").read()
    entries = gp.parse_corrigendum_page(html)
    check("entry count", len(entries), 3)
    ext = sorted(e["bid_extended_to"] for e in entries if e["bid_extended_to"])
    check("extensions", ext, ["2026-09-04T09:00:00", "2026-11-12T09:00:00"])
    pdfs = [e for e in entries if e["pdf_paths"]]
    check("pdf entry id", [e["corrigendum_id"] for e in pdfs], ["4531219"])
    for e in entries:
        print("   ", e)
    merged = gp.merge_parameters({"bid_end_datetime": gp._param("Bid end date/time", "2026-09-01T10:00:00", "01-09-2026 10:00:00", "bid_document")}, entries)
    check("merged end", v(merged, "bid_end_datetime"), "2026-11-12T09:00:00")
    print("    merged bid_end_datetime:", merged["bid_end_datetime"])

    print("== never raises on junk")
    check("empty", gp.parse_bid_text(""), {})
    check("none", gp.parse_bid_text(None), {})
    check("junk html", gp.parse_corrigendum_page("<<<>>>"), [])

    print("== coverage across all PDFs")
    files = sorted(glob.glob(os.path.join(PDF_DIR, "*.pdf")))
    cov = Counter()
    n = 0
    for f in files:
        try:
            params = gp.parse_bid_text(pdf_text(f))
        except Exception as exc:
            print("  unreadable", os.path.basename(f), exc)
            continue
        n += 1
        for k in params:
            cov[k] += 1
    print("  PDFs parsed: %d" % n)
    for k, c in sorted(cov.items(), key=lambda kv: -kv[1]):
        print("  %-36s %4d  %5.1f%%" % (k, c, 100.0 * c / max(n, 1)))
    for core in ("bid_end_datetime", "bid_opening_datetime", "ministry_state", "department_name",
                 "item_category", "emd_required"):
        if cov[core] < 0.97 * n:
            print("  [FAIL] core field low coverage:", core)
            FAILS.append("coverage:" + core)

    print("\nRESULT:", "PASS" if not FAILS else "FAIL %s" % FAILS)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
