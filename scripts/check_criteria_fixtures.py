"""Fixture harness for the criteria-coverage work: scores the two reference tenders against both profiles.

Usage:  python scripts/check_criteria_fixtures.py [--all] [--live-clock] [--as-of YYYY-MM-DDTHH:MM] [--mock | --live]
(--all also runs the extra GeM / GAIL test documents.)
Engine: by default the legacy (rule-based) engine is used, so the script never calls OpenAI. --mock runs the OpenAI engine with a deterministic
fake client (no network, no cost). --live runs the real OpenAI engine: it first prints the estimated calls, tokens and cost and asks for "yes".
Prints, per case, the stage, the stage reason and every requirement row (tier included once it exists).

The GeM fixture's bid closes on 23-11-2026 13:00, so with the real clock it is CLOSED once that moment has passed.
By default the harness therefore pins the matcher's clock to AS_OF (before that deadline) so the results are
reproducible; --live-clock uses the real clock. The matcher source is not modified: only the module's
``datetime`` name is swapped inside this process.
"""
from __future__ import annotations

import json
import sys
import textwrap
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

sys.path.insert(0, str(ROOT / "tests"))

import eligibility_matcher as em  # noqa: E402
import fake_openai_client as fake  # noqa: E402
import gem_bid_parser  # noqa: E402

AS_OF = "2026-11-18T09:00"
FIXTURES = ROOT / "tests" / "fixtures"
PROFILES = {
    "Novalantis": ROOT / "company_profile.json",
    "Apex": ROOT / "runtime" / "integration" / "app" / "company_profile.json",
}
TENDERS = {
    "GeM 10085035": {"pdfs": ["GeM-Bidding-10085035.pdf"], "gem": True,
                     "tender": {"bid_id": "GEM/2026/B/10085035", "item_description": "AMC of Integrated Security & Surveillance System, Nagpur"}},
    "GAIL": {"pdfs": ["gail_bid.pdf"], "gem": False,
             "tender": {"bid_id": "GAIL-GAS-DETECTION", "item_description": "Gas Detection Systems"}},
    # extra fixtures: GeM bid documents (clock pinned before each bid end) and GAIL tender documents from the GAIL crawler output
    "GeM 10092482": {"pdfs": ["GeM-Bidding-10092482.pdf"], "gem": True, "as_of": "2026-11-15T09:00",
                     "tender": {"bid_id": "GEM/2026/B/10092482", "item_description": "Generative AI / AI video generation platform"}},
    "GeM 10102841": {"pdfs": ["GeM-Bidding-10102841.pdf"], "gem": True, "as_of": "2026-11-05T09:00",
                     "tender": {"bid_id": "GEM/2026/B/10102841", "item_description": "Antivirus and operating system software"}},
    "GeM 9914179": {"pdfs": ["GeM-Bidding-9914179.pdf"], "gem": True, "as_of": "2026-10-01T09:00",
                    "tender": {"bid_id": "GEM/2026/B/9914179", "item_description": "Camera and video recorder for CCTV system"}},
    "GAIL pipeline locator": {"pdfs": ["gail_pipeline_locator_8217515_gembid.pdf", "gail_pipeline_locator_8217515_tender.pdf"], "gem": False,
                              "tender": {"bid_id": "GEM/2026/B/8217515", "item_description": "Procurement of pipeline locator for GAIL Hazira and GAIL Silvassa"}},
    "GAIL CCTV AMC": {"pdfs": ["gail_cctv_amc_8226996.pdf"], "gem": False,
                      "tender": {"bid_id": "GEM/2026/B/8226996", "item_description": "Annual maintenance contract for maintenance of CCTV system for Uttar Pradesh and Bihar region"}},
    "GAIL rack (limited tender)": {"pdfs": ["gail_rack_limited_297067.pdf"], "gem": False,
                                   "tender": {"bid_id": "2026_GAIL_297067_1", "item_description": "Supply and installation of heavy duty industrial storage rack"}},
}
CORE_CASES = ("GeM 10085035", "GAIL")  # the two reference tenders of the brief; the others are extra test documents
PINNED = [True]


def run_case(profile_name: str, tender_name: str, cache: dict) -> dict:
    spec = TENDERS[tender_name]
    if PINNED[0]:
        pin_clock(spec.get("as_of") or AS_OF)
    if tender_name not in cache:
        extracted = [em.extract_pdf_text(FIXTURES / name) for name in spec["pdfs"]]
        text = "\n".join(part[0] for part in extracted)
        params = gem_bid_parser.parse_bid_text(text) if spec["gem"] else {}
        cache[tender_name] = (text, {"status": extracted[0][1], "filename": ", ".join(spec["pdfs"]), "pages": sum(part[2] or 0 for part in extracted)}, params)
    text, pdf_status, params = cache[tender_name]
    profile = json.loads(PROFILES[profile_name].read_text(encoding="utf-8"))
    terms = em.profile_terms(em.profile_corpus(profile))
    return em.score_tender(spec["tender"], text, pdf_status, profile, terms, "", params, [])


def pin_clock(as_of: str) -> None:
    fixed = datetime.fromisoformat(as_of)

    class _PinnedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001
            return fixed

    em.datetime = _PinnedDateTime


def check_shape(row: dict) -> list:
    """Row shape and statuses only: every requirement row has the five keys, a valid status and a tier."""
    problems = []
    for r in row["potential_requirements"]:
        if not {"category", "clause", "status", "reason", "criterion_tier"} <= set(r):
            problems.append(f"row without all keys: {r.get('category')}")
        if r.get("status") not in ("Potentially meets", "Potentially does not meet", "Needs verification"):
            problems.append(f"invalid status {r.get('status')!r} in {r.get('category')}")
    return problems


def main() -> int:
    args = sys.argv[1:]
    mode = "live" if "--live" in args else "mock" if "--mock" in args else "legacy"
    names = list(TENDERS) if "--all" in args else list(CORE_CASES)
    as_of = args[args.index("--as-of") + 1] if "--as-of" in args else AS_OF
    PINNED[0] = "--live-clock" not in args
    if PINNED[0]:
        print(f"(clock pinned to {as_of} for the reference tenders and per-tender dates for the extra ones; use --live-clock for the real clock)")
    cache: dict = {}
    print(f"(engine: {mode}" + ("; no OpenAI call is made" if mode != "live" else "; real OpenAI calls after your confirmation") + ")")
    if mode == "legacy":
        fake.pin_engine(em, "legacy")
    else:
        import importlib
        import openai_matcher as om
        fake.pin_engine(em, "openai")
        state = fake.install_mock(om)
        if mode == "live":
            for tender_name in names:                       # a mock pass only to count what a real run would send
                for profile_name in PROFILES:
                    run_case(profile_name, tender_name, {})
            if not fake.confirm_live(fake.estimate(state)):
                return 1
            importlib.reload(om)                             # the real client again
            cache = {}
    problems: list = []
    for tender_name in names:
        for profile_name in PROFILES:
            row = run_case(profile_name, tender_name, cache)
            problems += check_shape(row)
            pq = row["prequalification"]
            print("=" * 100)
            print(f"{profile_name} x {tender_name}: stage={pq['stage']}  status={row['status']}")
            print(f"  reason: {pq['reason']}")
            for r in row["potential_requirements"]:
                tier = r.get("criterion_tier")
                print(f"  - [{r['status']}] {r['category']}" + (f"  tier={tier}" if tier else ""))
                print("      clause: " + textwrap.shorten(str(r["clause"]), 170))
                print("      reason: " + textwrap.shorten(str(r["reason"]), 170))
    print("\nrow shape and statuses: " + ("all rows valid" if not problems else f"{len(problems)} problem(s): {problems[:3]}"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
