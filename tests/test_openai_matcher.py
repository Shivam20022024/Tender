"""Checks for openai_matcher.py with a mocked OpenAI client (plain script, no paid calls, no network).

    python tests/test_openai_matcher.py
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import openai_matcher as om  # noqa: E402

FAILS = []
om._sleep = lambda seconds: None                      # no real backoff waits
TMP = tempfile.mkdtemp(prefix="openai_matcher_test_")
om.CACHE_DIR = Path(TMP) / "cache"


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class RateLimitError(Exception):
    status_code = 429


class FakeClient:
    """Records every call; `handler(kwargs)` returns the parsed object or raises."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self.responses = SimpleNamespace(parse=self._parse)

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        parsed = self.handler(kwargs)
        return SimpleNamespace(output_parsed=parsed, status="completed", model=kwargs["model"], usage=SimpleNamespace(input_tokens=100, output_tokens=20))


def use(client):
    om._make_client = lambda: client
    return client


def row(**kw):
    base = dict(category="minimum_experience", clause="3 years of experience", quote="The bidder must have 3 years of experience", page=4, source="bid_text",
                status="Potentially meets", reason="years_experience is 5", criterion_tier="mandatory")
    base.update(kw)
    return om.Row(**base)


def output(*rows, fit=72.0):
    return om.MatchOutput(rows=list(rows), fit_score=fit, matched_capabilities=["software"], summary="short")


PDF = "Page 3 of 9\nThe bidder must have 3 years of experience in similar services.\nEMD of Rs 5 lakh is required.\nPage 4 of 9\n"
PROFILE = {"company_name": "Acme Tech LLP", "registration_number": "REG-12345", "contact_email": "boss@acme.example", "description": "Software development",
           "tax_registrations": "GSTIN 27ABCDE1234F1Z5 PAN ABCDE1234F phone +91 9876543210", "years_experience": 5, "annual_turnover_inr": 20000000,
           "business_sectors": ["IT services"], "completed_projects": "Client: Ministry of X"}


def run(client, pdf=PDF, corr="", profile=None, policy=None, params=None, status=None, detection=None, extra=None, tender=None):
    use(client)
    return om.match_tender(tender=tender or {"bid_id": "B1", "item_description": "Software support"}, pdf_text=pdf, corrigendum_text=corr, corrigendum_entries=None,
                           bid_parameters=params, profile=profile or PROFILE, company_status=status or {"mse": False, "startup": False},
                           exemption_detection=detection, policy=policy or {}, extra_texts=extra)


def fresh_cache():
    import shutil
    shutil.rmtree(om.CACHE_DIR, ignore_errors=True)


# --- row mapping
fresh_cache()
client = FakeClient(lambda kw: output(row()))
result = run(client)
r = result["rows"][0]
check("row mapping: existing keys plus quote / page / source / tier", set(r) == {"category", "clause", "status", "reason", "quote", "page", "source", "criterion_tier"}, str(r))
check("row mapping: status and category kept", r["status"] == "Potentially meets" and r["category"] == "minimum_experience" and r["page"] == 4)
check("result shape: fit score, capabilities, snippets, summary, engine",
      result["fit_score"] == 72.0 and result["matched_capabilities"] == ["software"] and result["evidence_snippets"] and result["summary"] == "short"
      and result["engine"]["name"] == "openai" and result["engine"]["calls"] == 1 and result["engine"]["input_tokens"] == 100 and result["engine"]["output_tokens"] == 20
      and result["engine"]["cached"] is False and result["engine"]["truncated"] is False and result["engine"]["errors"] == [], str(result["engine"]))
call = client.calls[0]
check("call uses responses.parse with store=False, the default model and a pydantic text_format",
      call["store"] is False and call["model"] == om.DEFAULT_MODEL and call["text_format"] is om.MatchOutput)

# --- model selection
fresh_cache()
client = FakeClient(lambda kw: output(row()))
run(client, policy={"openai_model": "model-from-policy"})
check("model comes from the policy key", client.calls[0]["model"] == "model-from-policy")
os.environ["TENDERCRAWL_MATCH_MODEL"] = "model-from-env"
fresh_cache()
client = FakeClient(lambda kw: output(row()))
run(client, policy={"openai_model": "model-from-policy"})
check("TENDERCRAWL_MATCH_MODEL wins over the policy key", client.calls[0]["model"] == "model-from-env")
del os.environ["TENDERCRAWL_MATCH_MODEL"]

# --- quote check
fresh_cache()
result = run(FakeClient(lambda kw: output(row(quote="This sentence is not in the tender at all, it was invented"))))
r = result["rows"][0]
check("a fake quote is downgraded to Needs verification with a prefix", r["status"] == "Needs verification" and r["reason"].startswith("Quote not found in the document."), str(r))
fresh_cache()
result = run(FakeClient(lambda kw: output(row(quote="The bidder must have 3 years of experiance in similar services"))))   # one OCR-like typo
check("a quote with a small typo (ratio >= 0.90) is accepted", result["rows"][0]["status"] == "Potentially meets", str(result["rows"][0]))
fresh_cache()
result = run(FakeClient(lambda kw: output(row(quote=""))))
check("an empty quote is downgraded", result["rows"][0]["status"] == "Needs verification")
fresh_cache()
result = run(FakeClient(lambda kw: output(row(source="bid_sheet", quote="years_past_experience"))), params={"years_past_experience": {"value": 3, "source": "bid_document", "label": "years_past_experience"}})
check("a quote may come from the bid parameters", result["rows"][0]["status"] == "Potentially meets", str(result["rows"][0]))

# --- enum fallback (rows built without validation, as a corrupted answer or cache could be)
bad = om.Row.model_construct(category="made_up_category", clause="x", quote="EMD of Rs 5 lakh is required", page="seven", source="nowhere", status="Maybe", reason="r", criterion_tier="huge")
fresh_cache()
result = run(FakeClient(lambda kw: om.MatchOutput.model_construct(rows=[bad], fit_score=250, matched_capabilities=[], summary="s" * 900)))
r = result["rows"][0]
check("invalid category -> other_condition, invalid status -> Needs verification, invalid tier -> default, bad page -> None",
      r["category"] == "other_condition" and r["status"] == "Needs verification" and r["criterion_tier"] == "potential" and r["page"] is None and r["source"] == "bid_text", str(r))
check("fit score is clamped to 0-100 and the summary to 400 characters", result["fit_score"] == 100.0 and len(result["summary"]) == 400)

# --- retry and failure
fresh_cache()
attempts = {"n": 0}


def flaky(kw):
    attempts["n"] += 1
    if attempts["n"] < 3:
        raise RateLimitError("slow down")
    return output(row())


client = FakeClient(flaky)
result = run(client)
check("a 429 is retried and the third attempt succeeds", len(client.calls) == 3 and result["rows"][0]["status"] == "Potentially meets" and result["engine"]["errors"] == [], str(result["engine"]))
fresh_cache()


def always_429(kw):
    raise RateLimitError("sk-abcdefghijklmnop1234 rate limited")


client = FakeClient(always_429)
result = run(client)
check("after 3 retries it gives up: one Needs verification row, the error is recorded, nothing is raised",
      len(client.calls) == 4 and len(result["rows"]) == 1 and result["rows"][0]["category"] == "other_condition" and result["rows"][0]["status"] == "Needs verification"
      and result["rows"][0]["reason"] == "OpenAI matching failed: RateLimitError" and len(result["engine"]["errors"]) == 1, str(result))
check("a key-looking string in an error message is scrubbed", "sk-abcdefghijklmnop1234" not in json.dumps(result) and "[key]" in result["engine"]["errors"][0])
fresh_cache()
client = FakeClient(lambda kw: (_ for _ in ()).throw(ValueError("bad request")))
result = run(client)
check("a non-retryable error is not retried", len(client.calls) == 1 and result["rows"][0]["reason"] == "OpenAI matching failed: ValueError")
fresh_cache()
client = FakeClient(lambda kw: None)
result = run(client)
check("an unparsable answer becomes a failure row", result["rows"][0]["status"] == "Needs verification" and "failed" in result["rows"][0]["reason"])

# --- missing key: no crash, no key in the output
fresh_cache()
import importlib  # noqa: E402
importlib.reload(om)
om._sleep = lambda seconds: None
om.CACHE_DIR = Path(TMP) / "cache"
os.environ.pop("OPENAI_API_KEY", None)
os.environ["COMPANY_ENV_FILE"] = os.path.join(TMP, "does-not-exist.env")
result = om.match_tender(tender={"bid_id": "B1"}, pdf_text=PDF, corrigendum_text="", corrigendum_entries=None, bid_parameters=None, profile=PROFILE, company_status={}, exemption_detection=None, policy={})
check("no API key: one Needs verification row, MissingApiKey recorded, no crash", result["rows"][0]["reason"] == "OpenAI matching failed: MissingApiKey" and not om.has_api_key())
env_file = os.path.join(TMP, "test.env")
open(env_file, "w").write("OPENAI_API_KEY=sk-from-env-file-123456789\n")
os.environ["COMPANY_ENV_FILE"] = env_file
check("the key is read from the env file", om.load_api_key() == "sk-from-env-file-123456789")
os.environ["COMPANY_ENV_FILE"] = os.path.join(TMP, "does-not-exist.env")
os.environ["OPENAI_API_KEY"] = "sk-from-environment-123456"
check("the key falls back to the OPENAI_API_KEY environment variable", om.load_api_key() == "sk-from-environment-123456")
del os.environ["OPENAI_API_KEY"]
os.environ.pop("COMPANY_ENV_FILE", None)

# --- cache
fresh_cache()
client = FakeClient(lambda kw: output(row()))
first = run(client)
second_client = FakeClient(lambda kw: (_ for _ in ()).throw(AssertionError("must not be called")))
second = run(second_client)
check("an identical second run makes no call and reports cached", not second_client.calls and second["engine"]["cached"] is True and second["engine"]["calls"] == 0
      and second["rows"] == first["rows"], str(second["engine"]))
files = list(om.CACHE_DIR.glob("*.json"))
check("the cache holds the parsed answer and usage, never a key", len(files) == 1 and "sk-" not in files[0].read_text(encoding="utf-8") and "match_output" in files[0].read_text(encoding="utf-8"))
client = FakeClient(lambda kw: output(row()))
run(client, profile={**PROFILE, "years_experience": 9})
check("a changed input is a cache miss", len(client.calls) == 1)
fresh_cache()
run(FakeClient(lambda kw: (_ for _ in ()).throw(ValueError("x"))))
check("a failure is not cached", not list(om.CACHE_DIR.glob("*.json")))

# --- chunking: map -> reduce
LONG = "".join(f"--- PAGE {n} ---\n" + f"Page {n} clause text. " * 12 + "\n" for n in range(1, 13))   # about 3,000 characters, 12 pages
small = {"openai_chunk_tokens": 200}                                                              # 800 characters per chunk


def map_reduce(kw):
    if kw["text_format"] is om.Extraction:
        part = json.loads(kw["input"][1]["content"])
        return om.Extraction(conditions=[om.Condition(topic="eligibility", text="a condition", quote="Page 2 clause text.", page=2, source=part["source"])])
    return output(row(quote="Page 2 clause text."))


fresh_cache()
client = FakeClient(map_reduce)
result = run(client, pdf=LONG, policy=small)
maps = [c for c in client.calls if c["text_format"] is om.Extraction]
reduce_calls = [c for c in client.calls if c["text_format"] is om.MatchOutput]
check("long text: one extraction call per chunk, then one reduce call", len(maps) >= 3 and len(reduce_calls) == 1 and len(client.calls) == len(maps) + 1, f"{len(maps)} map calls")
check("each chunk is about the configured size and keeps its page markers", all(len(json.loads(c["input"][1]["content"])["text"]) <= 900 and "--- PAGE" in json.loads(c["input"][1]["content"])["text"] for c in maps))
check("the chunks together contain every page", all(f"Page {n} clause text." in "".join(json.loads(c["input"][1]["content"])["text"] for c in maps) for n in range(1, 13)))
payload = json.loads(reduce_calls[0]["input"][1]["content"])
check("the reduce call receives the extracted conditions, not the raw text", "extracted_conditions" in payload and "document" not in payload and len(payload["extracted_conditions"]) == len(maps))
check("tokens and calls are summed over all calls", result["engine"]["calls"] == len(client.calls) and result["engine"]["input_tokens"] == 100 * len(client.calls))
fresh_cache()
client = FakeClient(map_reduce)
run(client, pdf=PDF)
check("short text: no map step, a single reduce call with the whole text", len(client.calls) == 1 and client.calls[0]["text_format"] is om.MatchOutput and "document" in json.loads(client.calls[0]["input"][1]["content"]))

# --- truncation
fresh_cache()
client = FakeClient(map_reduce)
result = run(client, pdf=LONG, policy={"openai_chunk_tokens": 200, "openai_max_chunks_per_tender": 2})
trunc = [r for r in result["rows"] if r["reason"].startswith("Not all of the document was read")]
maps = [c for c in client.calls if c["text_format"] is om.Extraction]
check("over the chunk cap: only the allowed chunks are read, truncated is true, and a Needs verification row names the skipped pages",
      len(maps) == 2 and result["engine"]["truncated"] is True and len(trunc) == 1 and trunc[0]["status"] == "Needs verification" and "pages" in trunc[0]["reason"], str(trunc))
fresh_cache()
client = FakeClient(map_reduce)
result = run(client, pdf=LONG, corr="Corrigendum text that overrides. " * 20, policy={"openai_chunk_tokens": 200, "openai_max_chunks_per_tender": 2})
sources = [json.loads(c["input"][1]["content"])["source"] for c in client.calls if c["text_format"] is om.Extraction]
check("when chunks are dropped, the corrigendum is still read", "corrigendum" in sources, str(sources))
fresh_cache()


def partial_failure(kw):
    if kw["text_format"] is om.Extraction and "Page 1 clause" in kw["input"][1]["content"]:
        raise ValueError("chunk failed")
    return map_reduce(kw)


client = FakeClient(partial_failure)
result = run(client, pdf=LONG, policy=small)
check("a failed chunk leaves a note, the rest still matches, and the answer is not cached",
      any("could not be read" in r["reason"] for r in result["rows"]) and result["rows"][0]["category"] == "minimum_experience" and not list(om.CACHE_DIR.glob("*.json")))

# --- redaction
fresh_cache()
profile = {**PROFILE, "company_profile_v1": {"company": {
    "identity": {"legal_name": "Acme Tech LLP", "registration_number": "LLP-REG-999", "pan": "ABCDE1234F", "gstin": "27ABCDE1234F1Z5"},
    "business": {"description": "Software development, contact boss@acme.example", "products_services": ["Support"], "capabilities": ["Cloud"], "operating_regions": ["India"], "roles": []},
    "recognition": {"startup": {"status": "held", "number": "DPIIT-SECRET-77", "category": "x", "valid_until": None, "scope": ""}, "msme": {"status": "unknown", "number": "UDYAM-SECRET-88"}},
    "financials": [{"kind": "turnover", "amount_raw": "5,00,00,000", "usable": True, "evidence": [{"quote": "secret evidence"}], "owner": "Acme"},
                   {"kind": "net_worth", "amount_raw": "9,99,99,999", "usable": False}],
    "credentials": [{"name": "ISO 9001", "type": "certificate", "number": "CERT-SECRET-55", "usable": True}],
    "experience": {"projects": [{"title": "Network project", "client": "Dept", "reference": "PO-SECRET-11", "usable": True}, {"title": "Unverified project", "usable": False}]}}}}
client = FakeClient(lambda kw: output(row()))
run(client, profile=profile)
sent = client.calls[0]["input"][1]["content"] + client.calls[0]["input"][0]["content"]
secrets_list = ["ABCDE1234F", "27ABCDE1234F1Z5", "REG-12345", "LLP-REG-999", "boss@acme.example", "9876543210", "DPIIT-SECRET-77", "UDYAM-SECRET-88", "CERT-SECRET-55", "PO-SECRET-11", "secret evidence"]
leaked = [s for s in secrets_list if s in sent]
check("redaction removes PAN, GSTIN, registration numbers, email, phone and recognition / credential numbers from the payload", not leaked, str(leaked))
body = json.loads(client.calls[0]["input"][1]["content"])["company_profile"]
check("the GSTIN-present flag is kept", body["gstin_present"] is True)
check("only usable financials, credentials and projects are sent", "5,00,00,000" in sent and "9,99,99,999" not in sent and "ISO 9001" in sent and "Network project" in sent and "Unverified project" not in sent)
check("the flat matching fields and numbers are kept", body["years_experience"] == 5 and body["annual_turnover_inr"] == 20000000 and body["description"] == "Software development")
check("no key and no env value reaches the payload", "sk-" not in sent)
check("a profile without any GSTIN has the flag false", om.build_profile_payload({"description": "x"})["gstin_present"] is False)

# --- what else is sent
fresh_cache()
detection = {"startup": {"turnover": {"type": "none", "denied": True, "evidence": [{"sentence": "No relaxation for startups.", "source": "bid document"}]}, "experience": {"type": "complete"}},
             "mse": {"turnover": {"type": "partial", "relaxed_turnover_inr": 100000}, "experience": {"type": "none"}}, "criteria_present": {"turnover": True, "experience": True}}
client = FakeClient(lambda kw: output(row()))
run(client, status={"mse": True, "startup": False}, detection=detection, params={"years_past_experience": {"value": 3, "source": "bid_document", "label": "Years"}},
    policy={"startup_reject_without_exemption": True, "mse_reject_without_exemption": False})
sent = json.loads(client.calls[0]["input"][1]["content"])
check("company status, Stage-0 detection and bid parameters are sent (the policy flags no longer are)",
      sent["company_status"]["mse"] is True and "policy" not in sent
      and sent["stage0_exemption_detection"]["startup"]["turnover"]["denied"] is True and sent["stage0_exemption_detection"]["mse"]["turnover"]["relaxed_turnover_inr"] == 100000
      and sent["bid_parameters"]["years_past_experience"]["value"] == 3, str(sent.keys()))
check("the system prompt carries the strict-rejection and Startup / MSE rules", "never rejects" in client.calls[0]["input"][0]["content"] and "startup_reject_without_exemption" not in client.calls[0]["input"][0]["content"])

# --- rejection guards and the Startup / MSE relaxation judgement
STARTUP_TEXT = "No relaxation of prior experience for DPIIT startups is allowed in this tender."
MSE_TEXT = "MSE relaxation of experience: Micro and Small Enterprises are exempted from prior experience."


def rel(category, status, quote, clause=None, **kw):
    clause = clause or ("Startup relaxation of years of experience" if category == "startup_relaxation" else "MSE relaxation of years of experience")
    return row(category=category, status=status, quote=quote, clause=clause, **kw)


def relax(rows, status, pdf=STARTUP_TEXT + " " + MSE_TEXT, policy=None, detection=None, params=None):
    fresh_cache()
    return run(FakeClient(lambda kw: output(*rows)), pdf=pdf, status=status, policy=policy or {}, detection=detection, params=params)["rows"]


check("a relaxation row for a status the company does not hold is dropped (not a Startup)", relax([rel("startup_relaxation", "Potentially does not meet", STARTUP_TEXT)], {"startup": False, "mse": False}) == [])
check("a missing Startup relaxation never rejects, whatever the old policy flag says (the full criterion is judged on its own row)",
      [r["status"] for r in relax([rel("startup_relaxation", "Potentially does not meet", STARTUP_TEXT)], {"startup": True}, policy={"startup_reject_without_exemption": True})] == ["Needs verification"])
check("the Startup policy switched off gives the same result",
      [r["status"] for r in relax([rel("startup_relaxation", "Potentially does not meet", STARTUP_TEXT)], {"startup": True}, policy={"startup_reject_without_exemption": False})] == ["Needs verification"])
check("a missing MSE relaxation never rejects",
      [r["status"] for r in relax([rel("mse_relaxation", "Potentially does not meet", MSE_TEXT)], {"mse": True})] == ["Needs verification"])
check("the MSE policy flag has no effect any more",
      [r["status"] for r in relax([rel("mse_relaxation", "Potentially does not meet", MSE_TEXT)], {"mse": True}, policy={"mse_reject_without_exemption": True})] == ["Needs verification"])
check("the detector's {'is': ...} company status form works too",
      [r["status"] for r in relax([rel("startup_relaxation", "Potentially meets", STARTUP_TEXT)], {"startup": {"is": True}})] == ["Potentially meets"])
check("a 'relaxation applies' claim on a Startup row with an MSE-only quote is downgraded",
      [r["status"] for r in relax([rel("startup_relaxation", "Potentially meets", MSE_TEXT)], {"startup": True})] == ["Needs verification"])
check("a 'relaxation applies' claim on an MSE row with a Startup-only quote is downgraded",
      [r["status"] for r in relax([rel("mse_relaxation", "Potentially meets", STARTUP_TEXT)], {"mse": True})] == ["Needs verification"])
check("a Startup rejection quoting only MSE wording is downgraded",
      [r["status"] for r in relax([rel("startup_relaxation", "Potentially does not meet", MSE_TEXT)], {"startup": True})] == ["Needs verification"])
check("a Startup rejection that quotes the criterion itself never rejects (the criterion has its own row)",
      [r["status"] for r in relax([rel("startup_relaxation", "Potentially does not meet", "The bidder must have 3 years of experience")], {"startup": True}, pdf=PDF)] == ["Needs verification"])
two = relax([rel("startup_relaxation", "Potentially meets", STARTUP_TEXT), rel("mse_relaxation", "Potentially meets", MSE_TEXT)], {"startup": True, "mse": False})
check("with both statuses in the text, only the held status keeps its row", [r["category"] for r in two] == ["startup_relaxation"], str(two))
dup = relax([rel("startup_relaxation", "Potentially meets", STARTUP_TEXT), rel("startup_relaxation", "Needs verification", STARTUP_TEXT)], {"startup": True})
check("two rows for the same status and criterion keep only the first", len(dup) == 1 and dup[0]["status"] == "Potentially meets", str(dup))
both = relax([rel("startup_relaxation", "Needs verification", STARTUP_TEXT), rel("startup_relaxation", "Needs verification", "Startup relaxation of turnover applies", clause="Startup relaxation of turnover")],
             {"startup": True}, pdf=STARTUP_TEXT + " Startup relaxation of turnover applies")
check("experience and turnover are separate criteria and keep separate rows", len(both) == 2, str(both))
DET = {"startup": {"turnover": {"type": "complete", "denied": False}, "experience": {"type": "none", "denied": True}},
       "mse": {"turnover": {"type": "none", "denied": False}, "experience": {"type": "none", "denied": False}}, "criteria_present": {"turnover": True, "experience": True}}
check("a relaxation of a criterion the tender does not have is dropped (criteria_present false)",
      relax([rel("startup_relaxation", "Potentially meets", "Startup relaxation of turnover applies", clause="Startup relaxation of turnover")], {"startup": True},
            pdf="Startup relaxation of turnover applies", detection={**DET, "criteria_present": {"turnover": False, "experience": True}}) == [])
check("a FAIL that conflicts with a complete relaxation found by the early check becomes Needs verification",
      [r["status"] for r in relax([rel("startup_relaxation", "Potentially does not meet", "Startup relaxation of turnover applies", clause="Startup relaxation of turnover")], {"startup": True},
                                  pdf="Startup relaxation of turnover applies", detection=DET)] == ["Needs verification"])
check("a PASS that conflicts with a denial found by the early check becomes Needs verification",
      [r["status"] for r in relax([rel("startup_relaxation", "Potentially meets", STARTUP_TEXT)], {"startup": True}, detection=DET)] == ["Needs verification"])
check("a relaxation FAIL that agrees with a denial found by the early check no longer rejects (the full criterion is compared in Stage-0b)",
      [r["status"] for r in relax([rel("startup_relaxation", "Potentially does not meet", STARTUP_TEXT)], {"startup": True}, detection=DET)] == ["Needs verification"])
check("a PASS that agrees with a complete relaxation stays",
      [r["status"] for r in relax([rel("startup_relaxation", "Potentially meets", "Startup relaxation of turnover applies", clause="Startup relaxation of turnover")], {"startup": True},
                                  pdf="Startup relaxation of turnover applies", detection=DET)] == ["Potentially meets"])
turn = row(category="minimum_turnover", status="Potentially does not meet", quote="Bidder turnover of Rs 1 crore is required", clause="Minimum turnover")
check("a turnover FAIL is downgraded when a complete relaxation applies to a status the company holds",
      [r["status"] for r in relax([turn], {"startup": True}, pdf="Bidder turnover of Rs 1 crore is required", detection=DET)] == ["Needs verification"])
check("a turnover FAIL stays when the company holds no status with a complete relaxation",
      [r["status"] for r in relax([turn], {"startup": False, "mse": True}, pdf="Bidder turnover of Rs 1 crore is required", detection=DET)] == ["Potentially does not meet"])
check("a turnover FAIL stays when there is no early-check detection",
      [r["status"] for r in relax([turn], {"startup": True}, pdf="Bidder turnover of Rs 1 crore is required", detection=None)] == ["Potentially does not meet"])
exp = row(category="minimum_experience", status="Potentially does not meet", quote="The bidder must have 3 years of experience", clause="Minimum experience")
check("an experience FAIL stays when only turnover is relaxed (the sheet relaxes turnover only)",
      [r["status"] for r in relax([exp], {"startup": True, "mse": True}, pdf=PDF, detection=DET)] == ["Potentially does not meet"])

# property: the relaxation guards never improve a row (never create a pass, never create a rejection)
import itertools, random  # noqa: E402
rank = {"Potentially meets": 0, "Needs verification": 1, "Potentially does not meet": 2}
rng = random.Random(7)
violations = 0
combos = 0
for _ in range(400):
    cat = rng.choice(["startup_relaxation", "mse_relaxation", "minimum_turnover", "minimum_experience", "scope_match"])
    st_in = rng.choice(list(rank))
    clause = rng.choice(["Startup relaxation of turnover", "MSE relaxation of years of experience", "relaxation", "Minimum turnover"])
    quote = rng.choice([STARTUP_TEXT, MSE_TEXT, "The bidder must have 3 years of experience"])
    company = {"startup": rng.random() < 0.5, "mse": rng.random() < 0.5}
    det = {w: {sc: {"type": rng.choice(["complete", "partial", "none", "unknown"]), "denied": rng.random() < 0.5} for sc in ("turnover", "experience")} for w in ("startup", "mse")}
    det["criteria_present"] = {"turnover": rng.random() < 0.7, "experience": rng.random() < 0.7}
    raw = [dict(category=cat, clause=clause, quote=quote, page=None, source="bid_text", status=st_in, reason="r", criterion_tier="mandatory")]
    out, _counts = om.check_rows(raw, STARTUP_TEXT + " " + MSE_TEXT + " The bidder must have 3 years of experience", company, {"startup_reject_without_exemption": True, "mse_reject_without_exemption": True}, det)
    for r in out:
        combos += 1
        if (r["status"] == "Potentially meets" and st_in != "Potentially meets") or (r["status"] == "Potentially does not meet" and st_in != "Potentially does not meet"):
            violations += 1   # a guard may only move a row towards Needs verification, never create a pass or a rejection
check("property: over 400 random rows the guards never create a new pass or a new rejection", violations == 0 and combos > 0, f"{violations} violations in {combos} rows")
check("the system prompt carries the refined relaxation rules",
      all(t in om.MATCH_PROMPT for t in ("ONLY for a status the company holds", "exactly ONE row", "OEM turnover", "THAT status", "must not be \"Potentially does not meet\"")))

fresh_cache()
result = run(FakeClient(lambda kw: output(row(category="manufacturer_only", status="Potentially does not meet", quote="EMD of Rs 5 lakh is required"))), pdf=PDF.replace("EMD of Rs 5 lakh is required", "The bidder must be the manufacturer, if the item is proprietary"),
              profile=PROFILE)
check("conditional restriction wording is downgraded", result["rows"][0]["status"] == "Needs verification" or "Quote not found" in result["rows"][0]["reason"])
fresh_cache()
text = "Only those suppliers who are intimated through EIL e-mail will be eligible to bid."
result = run(FakeClient(lambda kw: output(row(category="restricted_participation", status="Potentially does not meet", quote=text, criterion_tier="early_rejection"))), pdf=text)
check("an explicit invitation-only restriction can reject", result["rows"][0]["status"] == "Potentially does not meet" and result["rows"][0]["criterion_tier"] == "early_rejection")
fresh_cache()
result = run(FakeClient(lambda kw: output(row(status="Potentially meets", criterion_tier="early_rejection"))))
check("a met criterion is never an early-rejection tier", result["rows"][0]["criterion_tier"] == "mandatory")

# --- criteria already checked by the early rules are not repeated by the model
fresh_cache()
client = FakeClient(lambda kw: output(row(category="minimum_experience"), row(category="earnest_money_deposit", quote="EMD of Rs 5 lakh is required", status="Needs verification"),
                                      row(category="mandatory_compliance", clause="Zero deviation", quote="EMD of Rs 5 lakh is required")))
use(client)
result = om.match_tender(tender={"bid_id": "B1"}, pdf_text=PDF, corrigendum_text="", corrigendum_entries=None, bid_parameters=None, profile=PROFILE, company_status={}, exemption_detection=None,
                         policy={}, already_checked=[{"category": "gem_minimum_experience", "status": "Potentially meets", "clause": "3 years"}, {"category": "gem_emd", "status": "Potentially meets", "clause": "EMD"}])
check("rows for criteria an exact rule judged are not repeated; only a model failure against an exact pass is kept (a real disagreement)",
      [r["category"] for r in result["rows"]] == ["mandatory_compliance"], str([r["category"] for r in result["rows"]]))
sent = json.loads(client.calls[0]["input"][1]["content"])
check("already_checked is sent to the model as context and the prompt tells it not to repeat them",
      [c["category"] for c in sent["already_checked"]] == ["gem_minimum_experience", "gem_emd"] and "already_checked" in client.calls[0]["input"][0]["content"] and "Do NOT output rows" in client.calls[0]["input"][0]["content"])
check("the early categories map to the model categories", om.checked_model_categories([{"category": "startup_exemption_experience"}, {"category": "mse_exemption_check"}, {"category": "gem_similar_services"}, {"category": "gem_epbg"}])
      == frozenset({"startup_relaxation", "mse_relaxation", "prior_similar_work", "performance_security"}))
fresh_cache()
client = FakeClient(lambda kw: output(row()))
run(client)
check("without already_checked nothing is dropped and no key is sent", "already_checked" not in json.loads(client.calls[0]["input"][1]["content"]))

# --- scope: a tender from the company's own sector is never rejected on scope
IT_SECTOR = {**PROFILE, "business_sectors": ["IT services"], "description": "IT services and system integration"}


def scope_fail(item, profile):
    fresh_cache()
    q = item
    return run(FakeClient(lambda kw: output(row(category="scope_match", status="Potentially does not meet", quote=q, clause="Scope", criterion_tier="early_rejection"))),
               pdf=item, profile=profile)["rows"]


for item in ("Office Productivity Suite Software (Q2)", "Cloud Video Conferencing and Collaboration Software", "Data Catalog and Governance Software (V2)", "ETAP Software",
             "Antivirus Software and Operating System licences", "Website and Cloud Database Hosting Services"):
    rows = scope_fail(item, IT_SECTOR)
    check(f"scope: '{item[:40]}' is not rejected for an IT company", [r["status"] for r in rows] == ["Needs verification"] and "within" not in "" and "belongs to a sector" in rows[0]["reason"], str(rows))
for item in ("Warehousing Service - Per MT - Monthly Basis - Food grain storage; Godown with services; Hardware & Software by the service provider",
             "AMC of Integrated Security and Surveillance System - Theft Prevention; Non-Comprehensive; Hardware, Software, Wireless System",
             "HIRING OF CONTRACT FOR SECURITY CARETAKING AND LOSS PREVENTION SERVICES ALONG WITH PIPELINE NETWORK OR INSTALLATIONS",
             "Warehousing Service - Per MT - Monthly Basis - Food grain storage", "PISTON SEAL KIT and BACKUP RING SEAL SET", "Contract for in-situ repair of valves and valve gear boxes", "Hiring of security caretaking and loss prevention services"):
    check(f"scope: '{item[:40]}' (unrelated sector) can still be rejected", [r["status"] for r in scope_fail(item, IT_SECTOR)] == ["Potentially does not meet"])
check("scope: a profile with no listed sector is judged by the model alone", [r["status"] for r in scope_fail("Office Productivity Suite Software", {"description": "x"})] == ["Potentially does not meet"])
check("scope: the sector comes from the profile, so another sector works the same way",
      [r["status"] for r in scope_fail("Supply and laying of electrical cabling and transformer", {"business_sectors": ["Electrical contracting"]})] == ["Needs verification"]
      and [r["status"] for r in scope_fail("Supply and laying of electrical cabling and transformer", {"business_sectors": ["IT services"]})] == ["Potentially does not meet"])
check("scope: the prompt says software products, licences and IT hardware are in scope for an IT company", all(t in om.MATCH_PROMPT for t in ("every software product or licence", "IT hardware", "unrelated sector")))

# --- Phase 4 follow-up fixes: missing data, never-reject rows, preference text, alternatives, quote forms
def fail_row(category, quote, profile, pdf=None, **kw):
    fresh_cache()
    return run(FakeClient(lambda k: output(row(category=category, status="Potentially does not meet", quote=quote, clause=kw.get("clause", "Requirement"), **{x: y for x, y in kw.items() if x != "clause"}))),
               pdf=pdf or quote, profile=profile)["rows"]


def status_of(rows):
    return [r["status"] for r in rows]


NO_DATA = {"company_name": "Acme", "description": "Software development", "business_sectors": ["IT services"]}
EXP = "The bidder must have minimum three years of experience."
check("missing data: experience FAIL with no years in the profile stands (a missing experience counts as 0)", status_of(fail_row("minimum_experience", EXP, NO_DATA)) == ["Potentially does not meet"])
check("missing data: experience FAIL with a contradicting value (1 year) stays", status_of(fail_row("minimum_experience", EXP, {**NO_DATA, "years_experience": 1})) == ["Potentially does not meet"])
TURN = "Minimum average annual turnover of Rs 1 crore is required."
check("missing data: turnover FAIL with no turnover in the profile stands (a missing turnover counts as 0)", status_of(fail_row("minimum_turnover", TURN, NO_DATA)) == ["Potentially does not meet"])
check("missing data: turnover FAIL with a lower turnover stays", status_of(fail_row("minimum_turnover", TURN, {**NO_DATA, "annual_turnover_inr": 500000})) == ["Potentially does not meet"])
ISO = "The bidder must hold ISO 9001 certification."
check("missing data: certificate FAIL with no certificate data is Needs verification", status_of(fail_row("certification_or_registration", ISO, NO_DATA)) == ["Needs verification"])
check("missing data: certificate FAIL when the profile lists other certificates stays", status_of(fail_row("certification_or_registration", ISO, {**NO_DATA, "certifications": "ISO 27001"})) == ["Potentially does not meet"])
SIM = "The bidder must have completed similar work worth Rs 1.61 crore."
check("missing data: 'Not any' completed projects is an explicit none, so similar-work FAIL stays", status_of(fail_row("prior_similar_work", SIM, {**NO_DATA, "completed_projects": "Not any"})) == ["Potentially does not meet"])
check("missing data: 'Completion history not established; requires verification' is unknown, so Needs verification",
      status_of(fail_row("prior_similar_work", SIM, {**NO_DATA, "completed_projects": "Completion history not established; requires verification."})) == ["Needs verification"])
check("missing data: an empty completed_projects is unknown", status_of(fail_row("prior_similar_work", SIM, {**NO_DATA, "completed_projects": ""})) == ["Needs verification"])
check("missing data: EMD FAIL with no financial capacity is Needs verification", status_of(fail_row("earnest_money_deposit", "EMD of Rs 5 lakh is required", NO_DATA)) == ["Needs verification"])
check("missing data: EMD FAIL with a lower capacity stays", status_of(fail_row("earnest_money_deposit", "EMD of Rs 5 lakh is required", {**NO_DATA, "financial_capacity": 100000})) == ["Potentially does not meet"])

for cat, quote in (("policy_applicability", "MSE Purchase Preference Yes"), ("mandatory_compliance", "Your Tax Invoice shall invariably bear the GST registration No. (GSTIN) and HSN code."),
                   ("experience_client_type", "KINDLY PROVIDE EXPERIENCES (ONLY CRAC COPY, JOB COMPLETION CERTIFICATE)"), ("bec_bcc_requirement", "BEC clause applies")):
    check(f"never-reject: a {cat} row cannot reject", status_of(fail_row(cat, quote, {**NO_DATA, "years_experience": 1})) == ["Needs verification"])

BOILER = "Traders are excluded from the purview of Public Procurement Policy for Micro and Small Enterprises and hence resellers offering products are not eligible for purchase preference."
check("preference text: MSE-preference boilerplate is never manufacturer_only", status_of(fail_row("manufacturer_only", BOILER, NO_DATA)) == ["Needs verification"])
check("alternatives: 'manufacturer / authorized dealer / trader' is not manufacturer_only",
      status_of(fail_row("manufacturer_only", "The Bidder should be a Manufacturer / Authorized Distributor / Authorized Dealer / Trader of quoted items", NO_DATA)) == ["Needs verification"])
check("a genuine 'only manufacturers' restriction can still reject", status_of(fail_row("manufacturer_only", "The Bidder must be manufacturer of the proposed pumps as per API 610.", NO_DATA)) == ["Potentially does not meet"])
OEM_ISO = "ISO 9001: The bidder or the OEM of the offered products must have ISO 9001 certification."
check("alternatives: 'the bidder or the OEM must have ISO 9001' is not unconditional", status_of(fail_row("certification_or_registration", OEM_ISO, {**NO_DATA, "certifications": "ISO 27001"})) == ["Needs verification"])
check("alternatives: 'the bidder must hold ISO 9001' (no alternative) can reject", status_of(fail_row("certification_or_registration", ISO, {**NO_DATA, "certifications": "ISO 27001"})) == ["Potentially does not meet"])

INVITE = ("4. Only those suppliers who are intimated of publication of the enquiry through EIL e-mail will \nbe eligible to submit their bids. Bids received from any other supplier shall not be \n"
          "considered for evaluation and shall be rejected. \n")
H = om._normalise(INVITE + " Startup provisions NOT APPLICABLE. EMD Detail Required No. Other text follows here.")
check("quote: an ellipsis-joined quote is accepted when every fragment is found",
      om.quote_found("Only those suppliers who are intimated of publication of the enquiry through EIL e-mail will be eligible ... Bids received from any other supplier shall not be considered", H))
check("quote: an ellipsis-joined quote with an invented fragment is rejected",
      not om.quote_found("Only those suppliers who are intimated of publication of the enquiry through EIL e-mail will be eligible ... Bidders must also hold a valid pilot licence number", H))
check("quote: loose matching accepts a bid-sheet cell whose words sit together and rejects one that does not",
      om.quote_found_loose("EMD Required No", om._normalise("EMD Detail Required No")) and not om.quote_found_loose("ePBG Required Yes", om._normalise("EMD Detail Required No")))
check("quote: loose matching finds a cell whose words sit together", om.quote_found_loose("Startup provisions NOT APPLICABLE", H) and not om.quote_found_loose("Integrity pact NOT APPLICABLE", H))
fresh_cache()
r = run(FakeClient(lambda k: output(row(category="policy_applicability", status="Potentially meets", quote="Startup provisions NOT APPLICABLE", clause="Startup provisions", criterion_tier="benefit"))),
        pdf=INVITE + " Startup provisions: NOT APPLICABLE. Rest of the page.")["rows"]
check("quote: a meets row whose quote differs only by punctuation keeps its status", status_of(r) == ["Potentially meets"], str(r))
fresh_cache()
r = fail_row("minimum_experience", "Bidder must have experience ... of three years", {**NO_DATA, "years_experience": 1}, pdf="Something else entirely")
check("quote: a FAIL row with a fragment that is not in the document is still downgraded", status_of(r) == ["Needs verification"] and r[0]["reason"].startswith("Quote not found"))
check("prompt carries the new rules", all(t in om.MATCH_PROMPT for t in ("Missing profile data is \"Needs verification\", NOT a failure", "never reject", "the bidder or the OEM", "restrict the preference, not participation", "ONE contiguous verbatim quote")))
# property: the new guards never create a pass or a rejection
violations = 0
for _ in range(400):
    cat = rng.choice(list(om.CATEGORIES)); st_in = rng.choice(list(rank))
    quote = rng.choice([OEM_ISO, BOILER, EXP, ISO, "The bidder must be the manufacturer."])
    prof = rng.choice([NO_DATA, {**NO_DATA, "years_experience": 1, "certifications": "x", "annual_turnover_inr": 5, "financial_capacity": 5, "completed_projects": "Not any"}])
    raw = [dict(category=cat, clause="c", quote=quote, page=None, source="bid_text", status=st_in, reason="r", criterion_tier="mandatory")]
    out, _c = om.check_rows(raw, OEM_ISO + BOILER + EXP + ISO + "The bidder must be the manufacturer.", {"startup": True, "mse": True}, {}, None, frozenset(), (), prof)
    for r in out:
        if (r["status"] == "Potentially meets" and st_in != "Potentially meets") or (r["status"] == "Potentially does not meet" and st_in != "Potentially does not meet"):
            violations += 1
check("property: over 400 random rows the follow-up guards never create a new pass or a new rejection", violations == 0, str(violations))

# --- GAIL sources
fresh_cache()
client = FakeClient(lambda kw: output(row()))
run(client, params={"gail_tender_category": {"value": "Goods", "source": "gail_details", "label": "Tender Category"}}, extra=[{"text": "intelligence evidence about EMD", "source": "gail_intelligence x", "is_corrigendum": False, "date": None}])
sent = json.loads(client.calls[0]["input"][1]["content"])
check("GAIL: the bid text is labelled gail_document and the extra texts are sent", sent["document"]["bid_text_source"] == "gail_document" and "intelligence evidence about EMD" in sent["document"]["other_text"])

# --- concurrency and order
fresh_cache()


def slow(kw):
    time.sleep(0.05)
    item = json.loads(kw["input"][1]["content"])["tender_listing"]["bid_id"]
    return output(row(clause=item))


use(FakeClient(slow))
jobs = [dict(tender={"bid_id": f"T{i}"}, pdf_text=PDF + f" tender {i}", corrigendum_text="", corrigendum_entries=None, bid_parameters=None, profile=PROFILE,
             company_status={}, exemption_detection=None, policy={"openai_max_concurrency": 4}) for i in range(8)]
started = time.perf_counter()
results = om.match_many(jobs, {"openai_max_concurrency": 4})
elapsed = time.perf_counter() - started
check("match_many keeps the input order", [r["rows"][0]["clause"] for r in results] == [f"T{i}" for i in range(8)])
check("match_many runs tenders in parallel", elapsed < 8 * 0.05 * 0.8, f"{elapsed:.2f}s")

# --- chunk helpers
chunks = om.chunk_text("a" * 2500, 1000)
check("a long text without line breaks is split without losing characters", "".join(c["text"] for c in chunks) == "a" * 2500 and all(len(c["text"]) <= 1000 for c in chunks))
check("page ranges are reported for chunks", om.chunk_text("--- PAGE 3 ---\nx\n--- PAGE 4 ---\ny\n", 1000)[0]["pages"] == (3, 4))
check("a fuzzy quote with a changed amount is rejected (5 lakh vs 50 lakh)", not om.quote_found("EMD of Rs 50 lakh is required", om._normalise(PDF)) and om.quote_found("EMD of Rs 5 lakh is required", om._normalise(PDF)))
check("a fuzzy quote with a changed year count is rejected (3 vs 5 years)", not om.quote_found("The bidder must have 5 years of experience in similar services", om._normalise(PDF)))
check("quote matching ignores whitespace and page markers", om.quote_found("a  b\n c", om._normalise("x a b\n--- PAGE 4 ---\n c y")))

# --- early checks before OpenAI, through score_tender on the fixtures (only when they are present)
FIX = os.path.join(ROOT, "tests", "fixtures")
if os.path.exists(os.path.join(FIX, "GeM-Bidding-10085035.pdf")):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import check_criteria_fixtures as h  # noqa: E402
    h.PROFILES.update({"Novalantis": Path(ROOT) / "tests" / "fixtures" / "novalantis_profile.json", "Apex": Path(ROOT) / "tests" / "fixtures" / "apex_qualified_profile.json"})  # Apex with turnover and years, so that a tender survives Stage-0b (a profile without them counts as 0 and is rejected early)  # fixed copies: the tests must not depend on the live profile
    import eligibility_matcher as em  # noqa: E402
    policy_file = Path(TMP) / "policy.json"
    pol = json.loads(Path(ROOT, "matching_policy.json").read_text(encoding="utf-8-sig"))
    pol["matching_engine"] = "openai"
    policy_file.write_text(json.dumps(pol))
    em.MATCHING_POLICY_FILE = policy_file
    om.has_api_key = lambda: True
    h.pin_clock("2026-11-18T09:00")
    cache = {}
    fresh_cache()
    client = use(FakeClient(lambda kw: output(row(category="scope_match", clause="Scope", quote="Security", status="Potentially meets", criterion_tier="potential"))))
    r = h.run_case("Novalantis", "GeM 10085035", cache)
    check("early checks: a Startup/MSE company that fails the sheet experience criterion is rejected before OpenAI (no call)",
          r["prequalification"]["stage"] == "REJECTED_EARLY" and not client.calls and "matching_engine" not in r
          and any(x["category"] == "stage0b_experience" and x["status"] == "Potentially does not meet" for x in r["potential_requirements"]), f"{r['prequalification']} calls={len(client.calls)}")
    check("early checks: the stage reason names the failed criterion", "Years of experience" in r["prequalification"]["reason"] and "required 3 year(s)" in r["prequalification"]["reason"])
    client = use(FakeClient(lambda kw: output(row(category="scope_match", clause="Scope", quote="Integrated Security", status="Potentially meets", criterion_tier="potential"))))
    r = h.run_case("Apex", "GeM 10085035", cache)
    cats = [x["category"] for x in r["potential_requirements"]]
    check("early checks: a tender that passes them goes to OpenAI once, and the early rows stay in the result",
          len(client.calls) == 1 and "gem_minimum_experience" in cats and "scope_match" in cats and r["prequalification"]["stage"] == "POTENTIAL", f"{r['prequalification']['stage']} calls={len(client.calls)}")
    sent = json.loads(client.calls[0]["input"][1]["content"])
    check("early checks: the model is told which criteria were already checked", any(c["category"] == "gem_minimum_experience" for c in sent.get("already_checked", [])))
    check("early checks: the model's rows for those criteria are not added a second time", cats.count("gem_minimum_experience") == 1)

print("\n%d failure(s)" % len(FAILS) if FAILS else "\nall checks passed")
sys.exit(1 if FAILS else 0)
