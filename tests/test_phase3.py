"""Checks for Phase 3: EMD against the company's maximum acceptable EMD, deterministic rows winning over OpenAI rows on turnover /
experience / EMD / ePBG, and the profile facts in the OpenAI payload (plain script; mocked client, no network, no paid call).

    python tests/test_phase3.py
"""
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import eligibility_matcher as em  # noqa: E402
import fake_openai_client as fake  # noqa: E402
import openai_matcher as om  # noqa: E402

FAILS = []
FAIL, PASS, NV = "Potentially does not meet", "Potentially meets", "Needs verification"


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def emd_row(amount, profile, required=True):
    params = {"emd_required": {"value": required, "source": "bid_document"}}
    if amount is not None:
        params["emd_amount"] = {"value": float(amount), "source": "bid_document"}
    return next((r for r in em.structured_checks(params, profile) if r["category"] == "gem_emd"), None)


# ---- the EMD rule (structured gem_emd row)
apex = {"max_emd_inr": 500000.0}
row = emd_row(760000, apex)
check("EMD ₹7,60,000 over a maximum of ₹5,00,000 -> does not meet, with the amounts in Indian grouping",
      row["status"] == FAIL and row["reason"] == "EMD ₹7,60,000 exceeds the company's maximum acceptable EMD ₹5,00,000.", str(row))
row = emd_row(400000, apex)
check("EMD ₹4,00,000 within the maximum -> meets", row["status"] == PASS and "within" in row["reason"], str(row))
check("EMD equal to the maximum -> meets", emd_row(500000, apex)["status"] == PASS)
check("a maximum of 0 means a zero EMD is the most accepted: any EMD fails", emd_row(1000, {"max_emd_inr": 0.0})["status"] == FAIL)
check("a maximum of 0 and no EMD amount in the bid cannot be compared", emd_row(None, {"max_emd_inr": 0.0})["status"] == NV)
check("no maximum given: the old financial-capacity comparison still runs", emd_row(760000, {"financial_capacity": "INR 1000000"})["status"] == PASS and emd_row(760000, {"financial_capacity": "INR 100000"})["status"] == FAIL)
check("no maximum and no capacity: Needs verification (EMD is not zero-defaulted)", emd_row(760000, {})["status"] == NV)
check("the maximum wins over a larger financial capacity", emd_row(760000, {**apex, "financial_capacity": "INR 90000000"})["status"] == FAIL)
check("no EMD required -> meets, as before", emd_row(None, apex, required=False)["status"] == PASS)
for who in ("startup", "mse"):
    row = emd_row(760000, {**apex, who + "_status": {"is": True, "basis": "self-declared in profile"}})
    check(f"{who.upper()}: the EMD is compared with the maximum too (no EMD exemption): above it -> does not meet", row["status"] == FAIL and "exceeds the company's maximum" in row["reason"], str(row))
    check(f"{who.upper()}: an EMD within the maximum meets", emd_row(400000, {**apex, who + "_status": {"is": True, "basis": "self-declared in profile"}})["status"] == PASS)
row = emd_row(760000, {**apex, "startup_status": {"is": False}, "mse_status": {"is": False, "note": "Medium enterprise recorded; it does not count as MSE."}})
check("a Medium MSE has no EMD exemption: the maximum applies", row["status"] == FAIL)

# ---- the EMD clause path (regex rows) and the ePBG logic
clause = "Earnest Money Deposit (EMD) of Rs. 7,60,000 shall be submitted"
check("EMD clause above the maximum -> does not meet", em._check_deposit(clause, apex, emd=True)[0] == FAIL)
check("EMD clause within the maximum -> meets", em._check_deposit("Earnest Money Deposit (EMD) of Rs. 4,00,000", apex, emd=True)[0] == PASS)
check("EMD clause with an exemption wording is not compared", em._check_deposit("EMD exempted for MSE of Rs. 7,60,000", apex, emd=True) is None)
check("performance security ignores the EMD maximum (capacity logic unchanged)", em._check_deposit("Performance security of Rs. 7,60,000", {**apex, "financial_capacity": "INR 1000000"}) == (PASS, em._check_deposit("Performance security of Rs. 7,60,000", {**apex, "financial_capacity": "INR 1000000"})[1]))
check("performance security with no capacity is not judged", em._check_deposit("Performance security of Rs. 7,60,000", apex) is None)
check("the earnest_money_deposit category uses the maximum, performance_security does not",
      em.EXTRA_CHECKS["earnest_money_deposit"]("EMD of Rs. 7,60,000", apex)[0] == FAIL and em.EXTRA_CHECKS["performance_security"]("Performance security of Rs. 7,60,000", apex) is None)
rows = em.structured_checks({"epbg_percentage": {"value": 3.0}, "estimated_bid_value": {"value": 10000000.0}}, {"financial_capacity": "INR 100000"})
check("the ePBG row is unchanged", next(r for r in rows if r["category"] == "gem_epbg")["status"] == FAIL)

# ---- through score_tender on the reference tender (mock client; no paid call)
pdf = os.path.join(ROOT, "downloaded_pdfs", "GEM_2026_B_8225032_GeM-Bidding-10109395.pdf")
if os.path.exists(pdf):
    import gem_bid_parser
    import check_criteria_fixtures as h
    h.pin_clock("2026-11-20T09:00")
    fake.pin_engine(em, "openai")
    state = fake.install_mock(om)
    text, pdf_status, pages = em.extract_pdf_text(pdf)
    params = gem_bid_parser.parse_bid_text(text)
    base = {"company_name": "Acme", "description": "IT services and system integration", "business_sectors": ["IT services"], "annual_turnover_inr": 100000000.0, "years_experience": 10}

    def run(**extra):
        profile = {**base, **extra}
        return em.score_tender({"bid_id": "GEM/2026/B/8225032", "item_description": "cameras printers kiosks"}, text, {"status": pdf_status, "filename": pdf, "pages": pages},
                               profile, em.profile_terms(em.profile_corpus(profile)), "", params, [])
    state["calls"] = 0
    r = run(max_emd_inr=500000.0)
    emd = next(x for x in r["potential_requirements"] if x["category"] == "gem_emd")
    check("reference tender, maximum ₹5,00,000: the EMD row fails and the stage is NON_POTENTIAL with no OpenAI call",
          r["prequalification"]["stage"] == "NON_POTENTIAL" and emd["status"] == FAIL and "exceeds the company's maximum acceptable EMD" in emd["reason"] and state["calls"] == 0, str(r["prequalification"]))
    r = run(max_emd_inr=800000.0)
    emd = next(x for x in r["potential_requirements"] if x["category"] == "gem_emd")
    check("reference tender, maximum ₹8,00,000: the EMD row meets and the tender goes on to OpenAI", emd["status"] == PASS and r["prequalification"]["stage"] == "POTENTIAL" and state["calls"] == 1, str(r["prequalification"]))
    r = run(max_emd_inr=500000.0, startup_status={"is": True, "basis": "onboarding mode"}, mse_status={"is": False})
    emd = next(x for x in r["potential_requirements"] if x["category"] == "gem_emd")
    check("reference tender, a Startup: the EMD is still compared and fails above the maximum", emd["status"] == FAIL and "exceeds the company's maximum" in emd["reason"], str(emd))
    state["calls"] = 0
    r = run(max_emd_inr=500000.0, annual_turnover_inr=0, years_experience=None)
    check("REJECTED_EARLY still comes first when turnover fails", r["prequalification"]["stage"] == "REJECTED_EARLY")
    info = next((x for x in r["potential_requirements"] if x["category"] == "gem_emd"), None)
    check("a rejected-early tender also shows the EMD comparison, marked informational, without changing the stage",
          info is not None and info["status"] == FAIL and info.get("informational") is True and "maximum acceptable EMD" in info["reason"] and r["prequalification"]["stage"] == "REJECTED_EARLY" and state["calls"] == 0, str(info))
    check("the informational rows do not repeat the Stage-0b turnover / experience comparisons", not any(x["category"] in ("gem_minimum_turnover", "gem_minimum_experience") for x in r["potential_requirements"]))
else:
    print("skip: reference tender PDF not present")


# ---- deterministic rows win over OpenAI rows
def model_row(category, status, quote="The EMD is Rs. 7,60,000 for this bid.", **kw):
    return dict(category=category, clause="clause", quote=quote, page=None, source="bid_text", status=status, reason="the model says so", criterion_tier="mandatory", **kw)


HAY = "The EMD is Rs. 7,60,000 for this bid. The bidder must have 3 years of experience."
decisive = om.decisive_statuses([{"category": "gem_emd", "status": FAIL}, {"category": "gem_minimum_turnover", "status": PASS}, {"category": "gem_minimum_experience", "status": NV},
                                 {"category": "gem_epbg", "status": PASS}, {"category": "gem_location", "status": FAIL}, {"category": "stage0b_turnover", "status": FAIL}])
check("decisive statuses: only exact numeric rows that decided count (a failing row beats a passing one)", decisive == {"earnest_money_deposit": FAIL, "minimum_turnover": FAIL, "performance_security": PASS}, str(decisive))
rows, counts = om.check_rows([model_row("earnest_money_deposit", PASS)], HAY, {}, {}, None, frozenset({"earnest_money_deposit"}), (), None, {"earnest_money_deposit": FAIL})
check("an OpenAI 'meets' row cannot override a deterministic fail: it is not added, and the override is counted",
      rows == [] and counts["precedence_downgrades"] == 1, str(rows))
rows, _ = om.check_rows([model_row("earnest_money_deposit", PASS), model_row("earnest_money_deposit", FAIL)], HAY, {}, {}, None, frozenset({"earnest_money_deposit"}), (), None, {"earnest_money_deposit": FAIL})
check("no duplication: a model row that only repeats the exact failure is not added either", rows == [], str(rows))
rows, _ = om.check_rows([model_row("earnest_money_deposit", PASS)], HAY, {}, {}, None, frozenset({"earnest_money_deposit"}), (), None, {"earnest_money_deposit": PASS})
check("no duplication: a model 'meets' next to an exact 'meets' is not added", rows == [], str(rows))
rows, _ = om.check_rows([model_row("earnest_money_deposit", NV)], HAY, {}, {}, None, frozenset({"earnest_money_deposit"}), (), None, {"earnest_money_deposit": PASS})
check("no duplication: a model 'Needs verification' on a decided criterion is not added", rows == [])
rows, _ = om.check_rows([model_row("earnest_money_deposit", FAIL)], HAY, {}, {}, None, frozenset({"earnest_money_deposit"}), (), None, {"earnest_money_deposit": PASS})
check("a model failure against an exact 'meets' is a real disagreement: it is kept (any failing row rejects)", [r["status"] for r in rows] == [FAIL])
rows, _ = om.check_rows([model_row("earnest_money_deposit", PASS)], HAY, {}, {}, None, frozenset({"earnest_money_deposit"}), (), None, {})
check("a criterion the exact rules left undecided is still dropped (as today)", rows == [])
rows, _ = om.check_rows([model_row("minimum_turnover", PASS, quote="The bidder must have 3 years of experience")], HAY, {}, {}, None, frozenset(), (), None, {"minimum_turnover": FAIL})
check("the precedence applies to turnover as well", rows == [])
rows, _ = om.check_rows([model_row("minimum_turnover", PASS, quote="The bidder must have 3 years of experience")], HAY, {}, {}, None, frozenset(), (), None, {})
check("with no exact rule on the criterion (text-only tender) the model's row is kept", [r["status"] for r in rows] == [PASS])

# ---- a tender whose EMD is only in the document (no bid sheet): the model judges it against the company's limit, and a rejection stands
EMD_TEXT = "The EMD is Rs. 7,60,000 for this bid."
rows, _ = om.check_rows([model_row("earnest_money_deposit", FAIL, quote=EMD_TEXT)], HAY, {}, {}, None, frozenset(), (), {"company_name": "Acme", "max_emd_inr": 500000}, {})
check("document-only EMD above the company's limit: the model's rejection is kept (not downgraded for 'no profile value')", [r["status"] for r in rows] == [FAIL], str(rows))
rows, _ = om.check_rows([model_row("earnest_money_deposit", FAIL, quote=EMD_TEXT)], HAY, {}, {}, None, frozenset(), (), {"company_name": "Acme", "max_emd_inr": 0}, {})
check("a limit of 0 counts as given", [r["status"] for r in rows] == [FAIL])
rows, _ = om.check_rows([model_row("earnest_money_deposit", FAIL, quote=EMD_TEXT)], HAY, {}, {}, None, frozenset(), (), {"company_name": "Acme"}, {})
check("no EMD limit and no capacity in the profile: nothing to compare, so Needs verification (as before)", [r["status"] for r in rows] == [NV])
payload = om.build_profile_payload({"company_name": "Acme", "max_emd_inr": 500000})
check("the limit is in the payload for the model", payload["max_emd_inr"] == 500000)

# ---- the payload and the cache version
check("the prompt / cache version was bumped", om.PROMPT_VERSION not in ("2026-11-24.5", "2026-11-24.6"), om.PROMPT_VERSION)
payload = om.build_profile_payload({"company_name": "Acme", "description": "IT"})
check("payload: no turnover -> annual_turnover_inr 0 with the note 'not provided — treated as 0'", payload["annual_turnover_inr"] == 0 and payload["turnover_source"] == "not provided — treated as 0", str(payload))
check("payload: no experience -> years_experience 0 with its source", payload["years_experience"] == 0 and payload["years_experience_source"] == "not provided — treated as 0")
check("payload: other missing fields are not zero-defaulted", "net_worth_inr" not in payload and "max_emd_inr" not in payload and "company_status_detail" not in payload)
full = {"company_name": "Acme", "description": "IT", "annual_turnover_inr": 20000000.0, "turnover_financial_years": "2024-25, 2023-24", "net_worth_inr": 8000000.0, "max_emd_inr": 0, "years_experience": 4,
        "years_experience_source": "stated in profile (self-declared)", "onboarding_mode": "MSME",
        "startup_status": {"is": False, "basis": None, "number": "", "category": None}, "mse_status": {"is": True, "basis": "onboarding mode", "number": "", "category": None, "note": "Upload Udyam proof with the bid."},
        "company_profile_v1": {"company": {"business": {}, "recognition": {}, "financials": [], "credentials": [],
                                           "experience": {"projects": [{"title": "Done", "scope": "network", "client": "X", "completion_date": "2025-03-31", "status": "completed", "quantity": "40", "unit": "nos", "usable": True},
                                                                       {"title": "Unproven", "usable": False}]}}}}
payload = om.build_profile_payload(full)
check("payload: turnover, its years, net worth, max EMD (0 kept), years with source",
      payload["annual_turnover_inr"] == 20000000.0 and "2024-25, 2023-24" in payload["turnover_source"] and payload["net_worth_inr"] == 8000000.0 and payload["max_emd_inr"] == 0
      and payload["years_experience"] == 4 and payload["years_experience_source"] == "stated in profile (self-declared)", str(payload))
check("payload: separate Startup / MSE status with the basis, and the mode",
      payload["company_status_detail"]["mse"]["is"] is True and payload["company_status_detail"]["mse"]["basis"] == "onboarding mode" and payload["company_status_detail"]["startup"]["is"] is False
      and payload["company_status_detail"]["onboarding_mode"] == "MSME")
sent_projects = payload["company_profile_v1"]["projects"]
check("payload: only usable projects, with quantity, unit, completion date and scope", [p["title"] for p in sent_projects] == ["Done"] and sent_projects[0]["quantity"] == "40" and sent_projects[0]["unit"] == "nos" and sent_projects[0]["completion_date"] == "2025-03-31" and sent_projects[0]["scope"] == "network")

# the request itself carries the facts and the new prompt version changes the cache key
sent = {}
original = om._make_client


def capturing():
    client = original()
    inner = client.responses.parse

    def parse(**kwargs):
        sent.setdefault("payloads", []).append(json.loads(kwargs["input"][1]["content"]))
        return inner(**kwargs)
    client.responses = types.SimpleNamespace(parse=parse)
    return client


fake.install_mock(om)
original = om._make_client
om._make_client = capturing
result = om.match_tender(tender={"bid_id": "B1", "item_description": "x"}, pdf_text="The bidder must have 3 years of experience. " * 5, corrigendum_text="", corrigendum_entries=None, bid_parameters=None, profile=full,
                         company_status={"startup": False, "mse": True, "mse_basis": "onboarding mode", "mode": "MSME"}, exemption_detection=None, policy={})
body = sent["payloads"][-1]
check("the request carries the facts, the status detail and the basis, and no policy flags",
      body["company_profile"]["annual_turnover_inr"] == 20000000.0 and body["company_profile"]["max_emd_inr"] == 0 and body["company_status"].get("mse_basis") == "onboarding mode" and "policy" not in body, str(body.keys()))
check("a cached answer from the previous prompt version is not reused", result["engine"]["cached"] is False and result["engine"]["calls"] >= 1)
check("the prompt tells the model about the zero rule, the EMD maximum and the status basis", all(t in om.MATCH_PROMPT for t in ("treated as 0", "max_emd_inr", "company_status_detail", "document-verified", "never waives the EMD")))

print("\n%d failure(s)" % len(FAILS) if FAILS else "\nall checks passed")
sys.exit(1 if FAILS else 0)
