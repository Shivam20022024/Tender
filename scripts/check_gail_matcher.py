"""Acceptance checks for gail_matcher.py. Run from the repo root with the TenderCrawl venv:
    .venv/bin/python scripts/check_gail_matcher.py [--mock | --live]
Read-only: it never writes any file.
Engine: by default the legacy (rule-based) engine is used and the direct score_tender() results are compared with the stored report, so the script never
calls OpenAI. --mock runs the OpenAI engine with a deterministic fake client (no network, no cost) and checks row shape and statuses only. --live runs the
real OpenAI engine (shape and statuses only): it first prints the estimated calls, tokens and cost and asks for "yes".
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

sys.path.insert(0, str(ROOT / "tests"))

import eligibility_matcher as em  # noqa: E402
import fake_openai_client as fake  # noqa: E402
import gail_matcher as gm  # noqa: E402

GAIL_ONLY = {"source", "gail_tender_id", "gail_reference_no", "gail_documents", "gail_corrigenda", "gail_evidence", "also_on_gem", "keyword_match"}


def verdict(row):
    return "Rejected" if any(r.get("status") == "Potentially does not meet" for r in row.get("potential_requirements", [])) else "Selected"


def show(title, row):
    print("\n--- %s: %s (%s)" % (title, row["bid_id"], row["gail_tender_id"]))
    print("  score %s | %s | %s | corrigendum entries: %d | also_on_gem: %s" % (row["suitability_score"], row["match_level"], verdict(row), len(row["corrigendum"]["entries"]), row["also_on_gem"]))
    params = row["bid_parameters"]
    print("  bid_parameters: %d keys; sources: %s" % (len(params), dict(Counter(p["source"] for p in params.values()))))
    for key in ("bid_end_datetime", "bidder_min_avg_turnover", "years_past_experience", "emd_amount", "gail_tender_type"):
        if key in params:
            p = params[key]
            print("    %s = %s | %s%s" % (key, p["value"], p["source"], " | was %s" % p["original_value"] if "original_value" in p else ""))
    for r in row["potential_requirements"]:
        if r["category"].startswith("gem_"):
            print("  [%s] %s | %s" % (r["status"], r["category"], r["clause"][:90]))
    print("  other requirement rows:", dict(Counter(r["category"] for r in row["potential_requirements"] if not r["category"].startswith("gem_"))))
    print("  gail_evidence categories:", {k: len(v) for k, v in row["gail_evidence"].items()}, "| docs:", len(row["gail_documents"]))


def shape_problems(row: dict) -> list:
    """Row shape and statuses only (used when the engine is not the one that produced the stored report)."""
    out = []
    for r in row["potential_requirements"]:
        if not {"category", "clause", "status", "reason", "criterion_tier"} <= set(r):
            out.append("row without all keys: %s" % r.get("category"))
        if r.get("status") not in ("Potentially meets", "Potentially does not meet", "Needs verification"):
            out.append("invalid status %r in %s" % (r.get("status"), r.get("category")))
    return out


def main() -> int:
    mode = "live" if "--live" in sys.argv else "mock" if "--mock" in sys.argv else "legacy"
    print("(engine: %s%s)" % (mode, "; no OpenAI call is made" if mode != "live" else "; real OpenAI calls after your confirmation"))
    report = json.loads((ROOT / "gail_eligibility_results.json").read_text(encoding="utf-8"))
    rows = report["results"]
    print("tenders evaluated:", report["tenders_evaluated"], "| with text:", report["pdfs_with_extractable_text"],
          "| with bid_parameters:", report["tenders_with_bid_parameters"], "| with corrigenda:", report["tenders_with_corrigendum"])
    counts = Counter(verdict(r) for r in rows)
    print("Selected/Rejected:", dict(counts))
    reasons = Counter(r["category"] for row in rows if verdict(row) == "Rejected" for r in row["potential_requirements"] if r["status"] == "Potentially does not meet")
    print("rejecting rows by category:", dict(reasons))
    sheet = lambda r: any(p["source"] == "bid_document" for p in r["bid_parameters"].values())  # noqa: E731
    gem_fmt = next((r for r in rows if sheet(r)), None)
    gail_fmt = next((r for r in rows if not sheet(r) and not str(r["gail_reference_no"] or "").startswith("GEM/")), None)
    corr = next((r for r in rows if r["corrigendum"]["available"] and sheet(r)), None) or next((r for r in rows if r["corrigendum"]["available"]), None)
    print("GeM-format sheets parsed:", sum(sheet(r) for r in rows), "| also on GeM:", sum(r["also_on_gem"] for r in rows))
    for title, row in (("GeM-format GAIL tender", gem_fmt), ("GAIL-format tender", gail_fmt), ("tender with corrigenda", corr)):
        if row:
            show(title, row)

    # same matcher, same logic: call score_tender directly and compare
    profile = em.load_json(em.PROFILE_FILE, {})
    terms = em.profile_terms(em.profile_corpus(profile))
    data = gm.GailData(gm.gail_root())
    bad = 0
    if mode == "legacy":
        fake.pin_engine(em, "legacy")
    else:
        import importlib
        import openai_matcher as om
        fake.pin_engine(em, "openai")
        state = fake.install_mock(om)
        if mode == "live":
            for rec in data.tenders:                         # a mock pass only to count what a real run would send
                inputs = gm.build_inputs(data, rec)
                stored = next(r for r in rows if r["gail_tender_id"] == inputs["tender_id"])
                pre = [r for r in stored["potential_requirements"][:1] if r.get("category") == gm.KEYWORD_ROW]
                em.score_tender(inputs["tender"], inputs["pdf_text"], inputs["pdf_status"], profile, terms, corrigendum_text=inputs["corrigendum_text"],
                                bid_parameters=inputs["bid_parameters"], corrigendum_entries=inputs["corrigendum_entries"], extra_texts=gm.gail_extra_texts(data, inputs), pre_rows=pre)
            if not fake.confirm_live(fake.estimate(state)):
                return 1
            importlib.reload(om)                             # the real client again
    for rec in data.tenders:
        inputs = gm.build_inputs(data, rec)
        stored = next(r for r in rows if r["gail_tender_id"] == inputs["tender_id"])
        # the adapter passes its keyword-gate row and GAIL texts into score_tender; reuse the stored keyword row
        pre = [r for r in stored["potential_requirements"][:1] if r.get("category") == gm.KEYWORD_ROW]
        direct = em.score_tender(inputs["tender"], inputs["pdf_text"], inputs["pdf_status"], profile, terms,
                                 corrigendum_text=inputs["corrigendum_text"], bid_parameters=inputs["bid_parameters"],
                                 corrigendum_entries=inputs["corrigendum_entries"], extra_texts=gm.gail_extra_texts(data, inputs), pre_rows=pre)
        if mode != "legacy":
            problems = shape_problems(direct)
            bad += len(problems)
            for problem in problems[:3]:
                print("shape problem:", inputs["tender_id"], problem)
            continue
        if {k: v for k, v in stored.items() if k not in GAIL_ONLY} != direct:
            bad += 1
        # the score never depends on corrigendum text or parameters (compared only when Stage-2 ran for both)
        plain = em.score_tender(inputs["tender"], inputs["pdf_text"], inputs["pdf_status"], profile, terms)
        if not (stored.get("prequalification", {}).get("stage2_ran", True) and plain["prequalification"]["stage2_ran"]):
            continue
        for key in ("suitability_score", "score_components", "match_level", "matched_capabilities", "evidence_snippets"):
            if plain[key] != stored[key]:
                bad += 1
                print("score field differs:", inputs["tender_id"], key)
    print("\n%s: %d mismatch(es) over %d tenders" % ("adapter vs direct score_tender()" if mode == "legacy" else "row shape and statuses", bad, len(data.tenders)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
