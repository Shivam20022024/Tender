"""Timing and cost harness for the matching step (compare the current method with the OpenAI method).

Usage (run with the app Python, from anywhere):
    python scripts/compare_matching_engines.py --all [--engine legacy] [--out DIR] [--as-of 2026-11-23T04:00]
    python scripts/compare_matching_engines.py --root runtime/integration/app --source gail

For a root (the folder that holds company_profile.json and the result files) and a source (gem | gail) it loads the same
inputs main() uses, then runs score_tender for every tender and records, per tender: wall time, time per stage, stage,
verdict (the decide() rule: any "Potentially does not meet" row -> rejected), row count, and whether the tender survives
Stage-0 (and, for GAIL, the keyword gate). PDF extraction and download time are excluded (reported separately).
It also estimates the text, calls and tokens an OpenAI run would use for the survivors (chars / 4; chunking as designed).
Nothing in the project is written: the JSON report goes to a temp folder outside the repo.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

import eligibility_matcher as em  # noqa: E402

CHUNK_TOKENS = 12_000          # openai_chunk_tokens default
MAX_CHUNKS = 25                # openai_max_chunks_per_tender default
CHARS_PER_TOKEN = 4.0          # rough estimate; no tokenizer dependency
MAP_PROMPT_TOKENS = 1_500      # system prompt for one extraction call
REDUCE_FIXED_TOKENS = 4_000    # system prompt + redacted profile + bid parameters + exemption summary
MAP_OUTPUT_TOKENS = 1_500      # conditions extracted from one chunk
REDUCE_OUTPUT_TOKENS = 2_500   # comparison rows + summary

STAGE_FUNCTIONS = {            # function name in eligibility_matcher -> stage label
    "_deadline_row": "stage0", "exemption_context": "stage0", "early_exemption_reasons": "stage0",
    "prequalification_rows": "stage1", "exemption_assessment_for": "stage1",
    "_stage2": "stage2", "deep_analysis": "stage2",
    "_result_row": "result_build",
}
TIMERS: dict[str, float] = {}


def install_timers() -> None:
    for name, label in STAGE_FUNCTIONS.items():
        original = getattr(em, name)

        def wrapper(*args, __original=original, __label=label, **kwargs):
            start = time.perf_counter()
            try:
                return __original(*args, **kwargs)
            finally:
                TIMERS[__label] = TIMERS.get(__label, 0.0) + time.perf_counter() - start
        setattr(em, name, wrapper)


def set_clock(as_of: str | None) -> None:
    """Pin the matcher's clock (ISO time) so closed-bid results match the time the data was crawled."""
    if not as_of:
        return
    from datetime import datetime
    fixed = datetime.fromisoformat(as_of)

    class _Pinned(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001
            return fixed
    em.datetime = _Pinned


def point_matcher_at(root: Path) -> None:
    em.ROOT = root
    em.PROFILE_FILE = root / "company_profile.json"
    em.TENDERS_FILE = root / "tender_results.json"
    em.PDF_RESULTS_FILE = root / "pdf_results.json"
    em.PDF_DIR = root / "downloaded_pdfs"
    em.MATCHING_POLICY_FILE = root / "matching_policy.json"


def verdict_of(rows: list[dict]) -> str:
    return "rejected" if any(r.get("status") == em.FAIL_STATUS for r in rows) else "selected"


def estimate_openai(texts: list[str]) -> dict:
    """Calls and tokens for one tender: bid text, corrigenda text and GAIL extra texts are chunked separately."""
    tokens = [len(t) / CHARS_PER_TOKEN for t in texts if t]
    total = sum(tokens)
    if total <= CHUNK_TOKENS:
        return {"chars": sum(len(t) for t in texts), "text_tokens": round(total), "map_chunks": 0, "calls": 1, "truncated": False,
                "input_tokens": round(total + REDUCE_FIXED_TOKENS), "output_tokens": REDUCE_OUTPUT_TOKENS}
    chunks = sum(max(1, math.ceil(t / CHUNK_TOKENS)) for t in tokens)
    truncated = chunks > MAX_CHUNKS
    used = min(chunks, MAX_CHUNKS)
    read_tokens = total if not truncated else used * CHUNK_TOKENS
    return {"chars": sum(len(t) for t in texts), "text_tokens": round(total), "map_chunks": used, "calls": used + 1, "truncated": truncated,
            "input_tokens": round(read_tokens + used * MAP_PROMPT_TOKENS + REDUCE_FIXED_TOKENS + used * MAP_OUTPUT_TOKENS),
            "output_tokens": used * MAP_OUTPUT_TOKENS + REDUCE_OUTPUT_TOKENS}


def map_pdfs_by_bid_number(tenders: list, pdf_texts: dict, pdf_statuses: dict) -> int:
    """Fallback for tenders whose saved PDF path does not exist on this machine (for example Windows paths in pdf_results.json):
    find the PDF in downloaded_pdfs by the bid number in its file name (GEM_2026_B_<number>_...). Harness only: both engines get the
    same text and the matcher is unchanged. Returns how many tenders were filled."""
    by_number: dict[str, list[Path]] = {}
    for pdf in sorted(em.PDF_DIR.glob("*.pdf")) if em.PDF_DIR.exists() else []:
        found = re.search(r"B_(\d+)_", pdf.name)
        if found:
            by_number.setdefault(found.group(1), []).append(pdf)
    filled = 0
    for tender in tenders:
        bid = str(tender.get("bid_id") or "").strip()
        number = re.search(r"(\d{5,})\s*$", bid.split()[0]) if bid else None
        if not bid or pdf_texts.get(bid) or not number or number.group(1) not in by_number:
            continue
        parts = [em.extract_pdf_text(pdf) for pdf in by_number[number.group(1)]]
        text = "\n".join(part[0] for part in parts).strip()
        if text:
            pdf_texts[bid] = text
            pdf_statuses[bid] = {"status": parts[0][1], "filename": by_number[number.group(1)][0].name, "pages": sum(part[2] or 0 for part in parts), "text_characters": len(text)}
            filled += 1
    return filled


def gem_inputs(profile: dict):
    start = time.perf_counter()
    tenders = em.tender_records(em.load_json(em.TENDERS_FILE, {}))
    t0 = time.perf_counter()
    pdf_texts, pdf_statuses = em.load_pdf_texts()           # PDF extraction: reported, not timed per tender
    map_pdfs_by_bid_number(tenders, pdf_texts, pdf_statuses)
    extraction_seconds = time.perf_counter() - t0
    corrigenda = em.load_corrigendum_texts()
    items = []
    for tender in tenders:
        bid = str(tender.get("bid_id") or "").strip()
        entries = corrigenda.get(bid, [])
        corrigendum_text = "\n".join(e.get("text") or "" for e in entries).strip()
        items.append({"tender": tender, "pdf_text": pdf_texts.get(bid, ""), "pdf_status": pdf_statuses.get(bid, {}), "corrigendum_text": corrigendum_text,
                      "bid_parameters": em.build_bid_parameters(pdf_texts.get(bid, ""), entries), "entries": entries, "extra_texts": None, "pre_rows": None})
    return items, {"input_prep_seconds": round(time.perf_counter() - start - extraction_seconds, 3), "pdf_extraction_seconds_excluded": round(extraction_seconds, 3)}


def gail_inputs(root: Path):
    import gail_matcher as gm
    gm.CONFIG_FILE = PROJECT / "gail_config.json"
    gm.SCHEDULER_CONFIG = root / "scheduler_config.json"
    gail_root = gm.gail_root()
    if gail_root is None:
        raise SystemExit("GAIL output not found (set TENDERCRAWL_GAIL_ROOT or gail_config.json).")
    start = time.perf_counter()
    data = gm.GailData(gail_root)
    items = []
    for rec in data.tenders:
        inputs = gm.build_inputs(data, rec)
        items.append({"tender": inputs["tender"], "pdf_text": inputs["pdf_text"], "pdf_status": inputs["pdf_status"], "corrigendum_text": inputs["corrigendum_text"],
                      "bid_parameters": inputs["bid_parameters"], "entries": inputs["corrigendum_entries"], "extra_texts": gm.gail_extra_texts(data, inputs),
                      "rec": rec, "inputs": inputs, "data": data})
    return items, {"input_prep_seconds": round(time.perf_counter() - start, 3), "pdf_extraction_seconds_excluded": 0.0, "gm": gm}


def run(root: Path, source: str, engine: str, bids: set | None = None, out: Path | None = None) -> dict:
    """Run score_tender for every tender (or only ``bids``) with the chosen engine. The GAIL keyword gate always runs first,
    exactly as in the real pipeline: a tender that fails it stays NON_POTENTIAL and no OpenAI call is made."""
    if engine not in ("legacy", "openai"):
        raise SystemExit(f"Unknown engine '{engine}'. Use legacy or openai.")
    point_matcher_at(root)
    # the engine is chosen through a temporary copy of the root's policy file (outside the repo); the real policy file is never written
    policy = em.load_json(root / "matching_policy.json", {})
    policy = dict(policy) if isinstance(policy, dict) else {}
    policy["matching_engine"] = engine
    policy_file = (out or Path(tempfile.gettempdir())) / f"policy_{engine}_{root.name}.json"
    policy_file.parent.mkdir(parents=True, exist_ok=True)
    policy_file.write_text(json.dumps(policy), encoding="utf-8")
    em.MATCHING_POLICY_FILE = policy_file
    profile = em.load_json(em.PROFILE_FILE, {})
    terms = em.profile_terms(em.profile_corpus(profile))
    load_start = time.perf_counter()
    em._exemption_model()                                     # one-time MiniLM load, reported separately
    model_load_seconds = time.perf_counter() - load_start
    if source == "gem":
        items, prep = gem_inputs(profile)
        gm = None
    else:
        items, prep = gail_inputs(root)
        gm = prep.pop("gm")
    if bids is not None:
        items = [item for item in items if str(item["tender"].get("bid_id")) in bids]
    keywords = gm.load_keywords() if gm else []
    gate_threshold = float(em.load_matching_policy().get("gail_keyword_semantic_threshold", 0.50)) if gm else 0.0
    gate_model = em._exemption_model() if (gm and keywords) else None

    records = []
    wall_start = time.perf_counter()
    for item in items:
        TIMERS.clear()
        start = time.perf_counter()
        pre_rows = None
        gate_failed = False
        if gm:
            gate = gm.keyword_gate(keywords, gm.service_fields(item["data"], item["rec"], item["inputs"]), gate_threshold, gate_model)
            pre_rows = [gm.keyword_row(gate)]
            gate_failed = pre_rows[0]["status"] == em.FAIL_STATUS
        row = em.score_tender(item["tender"], item["pdf_text"], item["pdf_status"], profile, terms, item["corrigendum_text"], item["bid_parameters"],
                              item["entries"], extra_texts=item["extra_texts"], pre_rows=pre_rows)
        seconds = time.perf_counter() - start
        stage = row["prequalification"]["stage"]
        engine_info = row.get("matching_engine") or {}
        survivor = stage not in (em.STAGE_CLOSED, em.STAGE_REJECTED_EARLY) and not gate_failed
        if engine == "openai":  # a tender "survives" for OpenAI when a call was made (or answered from the cache)
            survivor = bool(engine_info.get("calls") or engine_info.get("cached"))
        texts = [item["pdf_text"], item["corrigendum_text"]] + [x.get("text", "") for x in (item["extra_texts"] or [])]
        model_rows = [r for r in row["potential_requirements"] if r.get("source")]   # rows written by the OpenAI engine carry a source
        records.append({
            "bid_id": str(row.get("bid_id")), "stage": stage, "reason": row["prequalification"]["reason"], "verdict": verdict_of(row["potential_requirements"]),
            "rows": len(row["potential_requirements"]), "item": str(row.get("item_description") or "")[:120], "score": row.get("suitability_score"),
            "engine_stats": {k: engine_info.get(k) for k in ("calls", "input_tokens", "output_tokens", "seconds", "cached", "truncated", "errors", "skipped")} if engine_info else None,
            "model_rows": len(model_rows), "model_rows_quote_downgraded": sum(1 for r in model_rows if str(r.get("reason") or "").startswith("Quote not found")),
            "detail": [{k: r.get(k) for k in ("category", "status", "quote", "reason", "page", "source", "clause")} for r in row["potential_requirements"]][:60],
            "gate_failed": gate_failed, "survivor": survivor, "total_seconds": round(seconds, 4),
            "stage0_seconds": round(TIMERS.get("stage0", 0.0), 4), "stage1_seconds": round(TIMERS.get("stage1", 0.0), 4),
            "stage2_seconds": round(TIMERS.get("stage2", 0.0), 4), "result_build_seconds": round(TIMERS.get("result_build", 0.0), 4),
            "openai_estimate": estimate_openai(texts) if survivor else None,
        })
    wall = time.perf_counter() - wall_start

    def pct(values: list[float], q: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        return round(ordered[min(len(ordered) - 1, max(0, math.ceil(q / 100 * len(ordered)) - 1))], 4)

    times = [r["total_seconds"] for r in records]
    surv = [r for r in records if r["survivor"]]
    est = [r["openai_estimate"] for r in surv]
    summary = {
        "engine": engine, "source": source, "root": str(root), "company": profile.get("company_name"), "tenders": len(records),
        "wall_seconds": round(wall, 3), "per_tender_p50": pct(times, 50), "per_tender_p95": pct(times, 95), "per_tender_mean": round(sum(times) / len(times), 4) if times else 0,
        "stage_seconds_total": {k: round(sum(r[f"{k}_seconds"] for r in records), 3) for k in ("stage0", "stage1", "stage2", "result_build")},
        "model_load_seconds_excluded": round(model_load_seconds, 3), **prep,
        "stage_counts": {s: sum(1 for r in records if r["stage"] == s) for s in em.STAGES},
        "verdict_counts": {v: sum(1 for r in records if r["verdict"] == v) for v in ("selected", "rejected")},
        "survivors": len(surv), "gail_keyword_gate_failed": sum(1 for r in records if r["gate_failed"]),
        "survivor_stage_counts": {s: sum(1 for r in surv if r["stage"] == s) for s in em.STAGES},
        "survivor_matching_seconds_p50": pct([r["stage1_seconds"] + r["stage2_seconds"] for r in surv], 50),
        "survivor_matching_seconds_p95": pct([r["stage1_seconds"] + r["stage2_seconds"] for r in surv], 95),
        "survivor_matching_seconds_total": round(sum(r["stage1_seconds"] + r["stage2_seconds"] for r in surv), 3),
        "openai_actual": {
            "tenders_matched": sum(1 for r in records if r["engine_stats"] and not r["engine_stats"].get("skipped") and (r["engine_stats"].get("calls") or r["engine_stats"].get("cached"))),
            "calls": sum(int((r["engine_stats"] or {}).get("calls") or 0) for r in records), "input_tokens": sum(int((r["engine_stats"] or {}).get("input_tokens") or 0) for r in records),
            "output_tokens": sum(int((r["engine_stats"] or {}).get("output_tokens") or 0) for r in records), "cached": sum(1 for r in records if (r["engine_stats"] or {}).get("cached")),
            "errors": sum(len((r["engine_stats"] or {}).get("errors") or []) for r in records), "truncated": sum(1 for r in records if (r["engine_stats"] or {}).get("truncated")),
            "model_rows": sum(r["model_rows"] for r in records), "model_rows_quote_downgraded": sum(r["model_rows_quote_downgraded"] for r in records),
            "matching_seconds": round(sum(float((r["engine_stats"] or {}).get("seconds") or 0) for r in records), 3),
        } if engine == "openai" else None,
        "openai_estimate": {
            "calls": sum(e["calls"] for e in est), "input_tokens": sum(e["input_tokens"] for e in est), "output_tokens": sum(e["output_tokens"] for e in est),
            "text_chars": sum(e["chars"] for e in est), "truncated_tenders": sum(1 for e in est if e["truncated"]),
            "tenders_needing_map_step": sum(1 for e in est if e["map_chunks"]), "max_calls_one_tender": max((e["calls"] for e in est), default=0),
            "assumptions": {"chars_per_token": CHARS_PER_TOKEN, "chunk_tokens": CHUNK_TOKENS, "max_chunks": MAX_CHUNKS, "map_prompt_tokens": MAP_PROMPT_TOKENS,
                            "reduce_fixed_tokens": REDUCE_FIXED_TOKENS, "map_output_tokens": MAP_OUTPUT_TOKENS, "reduce_output_tokens": REDUCE_OUTPUT_TOKENS},
        },
    }
    return {"summary": summary, "tenders": records}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", help="folder with company_profile.json (default: the project root)")
    parser.add_argument("--source", choices=("gem", "gail"))
    parser.add_argument("--engine", default="legacy")
    parser.add_argument("--all", action="store_true", help="GeM and GAIL for the project root and runtime/integration/app")
    parser.add_argument("--out", help="report folder (default: a temp folder outside the repo)")
    parser.add_argument("--bids-file", help="JSON list of bid ids: run only these tenders")
    parser.add_argument("--as-of", help="pin the matcher's clock (ISO time) so closed-bid results match the time the data was crawled")
    args = parser.parse_args()
    set_clock(args.as_of)
    out = Path(args.out) if args.out else Path(tempfile.gettempdir()) / "tendercrawl_engine_compare"
    out.mkdir(parents=True, exist_ok=True)
    if PROJECT in out.resolve().parents or out.resolve() == PROJECT:
        raise SystemExit("Refusing to write the report inside the project; choose a folder outside it.")
    jobs = ([(PROJECT, "gem"), (PROJECT, "gail"), (PROJECT / "runtime/integration/app", "gem"), (PROJECT / "runtime/integration/app", "gail")]
            if args.all else [(Path(args.root).resolve() if args.root else PROJECT, args.source or "gem")])
    install_timers()
    for root, source in jobs:
        bids = set(json.loads(Path(args.bids_file).read_text(encoding="utf-8"))) if args.bids_file else None
        report = run(root, source, args.engine, bids=bids, out=out)
        name = f"{args.engine}_{root.name if root != PROJECT else 'root'}_{source}{'_asof' if args.as_of else ''}.json"
        (out / name).write_text(json.dumps(report, indent=2), encoding="utf-8")
        s = report["summary"]
        print(f"{s['company']} | {source} | {args.engine}: {s['tenders']} tenders, {s['wall_seconds']}s total, p50 {s['per_tender_p50']}s, p95 {s['per_tender_p95']}s -> {out / name}")


if __name__ == "__main__":
    main()
