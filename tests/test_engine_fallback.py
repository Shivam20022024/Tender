"""Checks for the OpenAI-first matching flow with the legacy approach as the fallback (plain script; mocked client, no paid call, no network).

    python tests/test_engine_fallback.py

The flow under test: the API is checked first; if it works, score_tender matches survivors with OpenAI; if it cannot be used (no key, package
missing, the API check fails) or the call fails for one tender, the legacy (rule-based) approach matches it instead and everything after runs as before.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import eligibility_matcher as em  # noqa: E402
import fake_openai_client as fake  # noqa: E402
import openai_matcher as om  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


if not os.path.exists(os.path.join(ROOT, "tests", "fixtures", "GeM-Bidding-10085035.pdf")):
    print("skip: tests/fixtures missing")
    sys.exit(0)

import check_criteria_fixtures as h  # noqa: E402
h.PROFILES.update({"Novalantis": Path(ROOT) / "tests" / "fixtures" / "novalantis_profile.json", "Apex": Path(ROOT) / "tests" / "fixtures" / "apex_qualified_profile.json"})  # Apex with turnover and years, so that a tender survives Stage-0b (a profile without them counts as 0 and is rejected early)  # fixed copies: the tests must not depend on the live profile

h.pin_clock("2026-11-18T09:00")
fake.pin_engine(em, "openai")                      # the default engine
original = {name: getattr(om, name) for name in ("has_api_key", "_make_client", "match_tender", "CACHE_DIR", "_sleep", "api_probe")}


def reset(key=True, fail_for=(), probe_error=None):
    """A fresh mock state for one check; ``key`` False simulates a missing key, ``probe_error`` a failing API check."""
    for name, value in original.items():
        setattr(om, name, value)
    state = fake.install_mock(om, fail_for=fail_for)
    om.has_api_key = lambda: key
    if probe_error:
        make = om._make_client

        def broken():
            client = make()
            client.models = types.SimpleNamespace(retrieve=lambda model: (_ for _ in ()).throw(probe_error))
            return client
        om._make_client = broken
    em._ENGINE_STATE["fallback"] = None
    em._ENGINE_STATE["announced"] = set()
    return state


def run(profile="Apex", tender="GeM 10085035"):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        row = h.run_case(profile, tender, {})
    return row, out.getvalue()


# 1. API works: OpenAI first
state = reset()
row, said = run()
engine = row["matching_engine"]
check("API ready: the tender is matched by OpenAI", engine["name"] == "openai" and engine["calls"] == 1 and "fallback" not in engine and state["calls"] == 1, str(engine))
check("API ready: no fallback notice", "NOTICE" not in said)
check("API ready: rows come from the model (they carry a source) next to the early-check rows",
      any(r.get("source") for r in row["potential_requirements"]) and any(r["category"] == "gem_minimum_experience" for r in row["potential_requirements"]))

# 2. No key: the legacy approach takes over, with a visible notice and a note on the row
state = reset(key=False)
row, said = run()
engine = row["matching_engine"]
cats = {r["category"] for r in row["potential_requirements"]}
check("no key: the legacy approach matched the tender and the row says why", engine["name"] == "legacy" and "no OpenAI API key" in engine["fallback"] and state["calls"] == 0, str(engine))
check("no key: the rows are the rule-based ones (no model rows)", not any(r.get("source") for r in row["potential_requirements"]) and "minimum_experience" in cats)
check("no key: a notice names the reason and the fix", "NOTICE" in said and "OPENAI_API_KEY" in said)
check("no key: the stage is decided by the usual classification", row["prequalification"]["stage"] in ("POTENTIAL", "NON_POTENTIAL") and "stage1" in row)
check("no key: the similarity score ran as before (Stage-2 for a potential tender)", row["prequalification"]["stage"] != "POTENTIAL" or row["score_components"].get("engine") != "openai")
row2, said2 = run("Apex", "GeM 10085035")
check("no key: the notice is printed once per run, not for every tender", "NOTICE" not in said2)

# 3. The API check fails (bad key, network, unknown model): fall back before any matching call
state = reset(probe_error=PermissionError("401 invalid api key sk-abcdefghijklmnop1234"))
row, said = run()
engine = row["matching_engine"]
check("API check fails: legacy fallback with the reason, and no matching call was made", engine["name"] == "legacy" and "API check failed" in engine["fallback"] and state["calls"] == 0, str(engine))
check("API check fails: a key-looking string in the error is scrubbed", "sk-abcdefghijklmnop1234" not in json.dumps(row) and "sk-abcdefghijklmnop1234" not in said)

# 4. The API works but the call fails for one tender: that tender falls back, the others use OpenAI
state = reset(fail_for=("10085035",))
row, said = run()
other, _ = run("Apex", "GeM 10102841")
engine = row["matching_engine"]
check("a failing call: that tender is matched by the legacy approach with the failure noted", engine["name"] == "legacy" and "OpenAI matching failed for this tender" in engine["fallback"], str(engine))
check("a failing call: the rows are the rule-based ones, not a failure row", not any("OpenAI matching failed" in str(r.get("reason")) for r in row["potential_requirements"]))
check("a failing call: the next tender is still matched by OpenAI", other["matching_engine"]["name"] == "openai", str(other.get("matching_engine")))

# 5. matching_engine 'legacy' forces the old approach and never touches the API
state = reset()
fake.pin_engine(em, "legacy")
om.api_probe = lambda force=False: (_ for _ in ()).throw(AssertionError("the API must not be checked when the engine is legacy"))
row, said = run()
check("engine legacy: legacy rows, no fallback note, no notice, no API check", "matching_engine" not in row and "NOTICE" not in said and state["calls"] == 0)
fake.pin_engine(em, "openai")

# 6. The API check is one cheap lookup, remembered
state = reset()
calls = {"n": 0}
make = om._make_client


def counting():
    client = make()
    inner = client.models.retrieve
    client.models = types.SimpleNamespace(retrieve=lambda model: (calls.__setitem__("n", calls["n"] + 1), inner(model))[1])
    return client


om._make_client = counting
ok1 = om.api_probe(force=True)
ok2 = om.api_probe()
check("API check: a model lookup (no tokens), remembered for later tenders", ok1 == (True, "") and ok2 == (True, "") and calls["n"] == 1 and state["calls"] == 0)
reset(key=False)
check("API check: no key is reported without any network call", om.api_probe(force=True) == (False, "no OpenAI API key was found"))

# 7. Report-level notes
state = reset(key=False)
fallback_row, _ = run()
state = reset()
openai_row, _ = run("Apex", "GeM 10102841")
summary = em.prequalification_summary([fallback_row, openai_row])
check("report: the fallback is counted with its reason", summary["matching_engine_fallback"]["tenders"] == 1 and "no OpenAI API key" in list(summary["matching_engine_fallback"]["reasons"])[0], str(summary.get("matching_engine_fallback")))
check("report: the OpenAI summary counts only OpenAI-matched tenders", summary["matching_engine_summary"]["tenders_matched"] == 1)
check("report: a report without fallback has no fallback key", "matching_engine_fallback" not in em.prequalification_summary([openai_row]))

# 8. A whole run without a key writes results with the legacy approach and says so
reset(key=False)
out_file = Path(tempfile.mkdtemp(prefix="fallback_run_")) / "eligibility_results.json"
em.OUTPUT_FILE = out_file
buffer = io.StringIO()
with contextlib.redirect_stdout(buffer):
    em.main()
report = json.loads(out_file.read_text(encoding="utf-8"))
check("a run without a key completes with the legacy approach", report["tenders_evaluated"] > 0 and "Rule" not in "" and "rule-based" in report["method"] and "OpenAI matching:" not in report["method"], report["method"][:80])
check("a run without a key: the report names the fallback and the console says so",
      report.get("matching_engine_fallback", {}).get("tenders", 0) >= 1 and "NOTICE" in buffer.getvalue() and "fallback" in buffer.getvalue(), buffer.getvalue()[-200:])
check("a run without a key: no OpenAI summary is written", "matching_engine_summary" not in report)

print("\n%d failure(s)" % len(FAILS) if FAILS else "\nall checks passed")
sys.exit(1 if FAILS else 0)
