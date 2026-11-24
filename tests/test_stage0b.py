"""Checks for Stage-0b: Startup and MSE are separate, per-criterion comparison with the full or relaxed requirement,
the turnover-zero rule and the cases that must NOT reject (plain script; no network, no paid call).

    python tests/test_stage0b.py
"""
import contextlib
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import eligibility_matcher as em  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


NONE = {"type": "none", "denied": False, "relaxed_turnover_inr": None, "relaxed_experience_years": None}
DENIED = {**NONE, "denied": True}


def offer(kind, turnover=None, years=None):
    return {"type": kind, "denied": False, "relaxed_turnover_inr": turnover, "relaxed_experience_years": years}


def detection(startup=None, mse=None, present=(True, True)):
    return {"startup": {"turnover": startup or NONE, "experience": startup or NONE}, "mse": {"turnover": mse or NONE, "experience": mse or NONE},
            "criteria_present": {"turnover": present[0], "experience": present[1]}}


def company(startup=False, mse=False):
    return {"startup": {"is": startup, "basis": "document-verified" if startup else None, "evidence": ["document-verified"] if startup else []},
            "mse": {"is": mse, "basis": "self-declared in profile" if mse else None, "evidence": ["self-declared in profile"] if mse else []}}


PARAMS = {"bidder_min_avg_turnover": {"value": 7500000.0}, "years_past_experience": {"value": 3}}


def run(det, comp, turnover=None, years=None, mode="Experienced Company", params=PARAMS):
    profile = {"annual_turnover_inr": turnover, "years_experience": years, "onboarding_mode": mode}
    return em.early_requirement_comparison(det, comp, params, profile)


def status(result, scope):
    return next((r["status"] for r in result["rows"] if r["category"] == "stage0b_" + scope), None)


FAIL, PASS, NV = em.FAIL_STATUS, em.PASS_STATUS, "Needs verification"

# Startup exemption, complete -> waived for a Startup
r = run(detection(startup=offer("complete")), company(startup=True), turnover=None, years=None)
check("Startup complete x Startup: both criteria waived, no rejection", status(r, "turnover") == PASS and status(r, "experience") == PASS and not r["reasons"], str(r["reasons"]))
# Startup exemption, partial -> relaxed value
r = run(detection(startup=offer("partial", 2000000, 1)), company(startup=True), turnover=2500000, years=1)
check("Startup partial x Startup: profile meets the relaxed value", status(r, "turnover") == PASS and status(r, "experience") == PASS and not r["reasons"], str(r["rows"]))
r = run(detection(startup=offer("partial", 2000000, 1)), company(startup=True), turnover=1000000, years=1)
check("Startup partial x Startup: below the relaxed value -> reject with the relaxed value in the reason", status(r, "turnover") == FAIL and "relaxed requirement ₹20,00,000" in r["reasons"][0], str(r["reasons"]))
# MSE exemption, complete / partial
r = run(detection(mse=offer("complete")), company(mse=True), turnover=0, years=None)
check("MSE complete x MSE: waived", status(r, "turnover") == PASS and status(r, "experience") == PASS and not r["reasons"])
r = run(detection(mse=offer("partial", 3000000, 2)), company(mse=True), turnover=2000000, years=3)
check("MSE partial x MSE: below the relaxed turnover -> reject", status(r, "turnover") == FAIL and status(r, "experience") == PASS, str(r["reasons"]))
# the two cross cases
r = run(detection(startup=offer("complete")), company(mse=True), turnover=None, years=1)
check("cross: Startup-only exemption, MSE-only company -> the full requirement is compared and fails", status(r, "turnover") == FAIL and status(r, "experience") == FAIL and "no Startup/MSE relaxation applies" in r["reasons"][0], str(r["reasons"]))
r = run(detection(mse=offer("complete")), company(startup=True), turnover=None, years=1)
check("cross: MSE-only exemption, Startup-only company -> the full requirement is compared and fails", status(r, "turnover") == FAIL and status(r, "experience") == FAIL, str(r["reasons"]))
r = run(detection(startup=offer("complete")), company(mse=True), turnover=9000000, years=5)
check("cross: the full requirement is met without the exemption -> continues", status(r, "turnover") == PASS and not r["reasons"])
# both offered, company both: the more favourable one; each beneficiary recorded separately
r = run(detection(startup=offer("partial", 2000000, 2), mse=offer("partial", 1000000, 1)), company(startup=True, mse=True), turnover=1200000, years=1)
check("both offered x both: the more favourable relaxation (MSE, lower value) is used", status(r, "turnover") == PASS and r["info"]["turnover"]["applied"] == ["MSE"] and r["info"]["turnover"]["effective_required_value"] == 1000000, str(r["info"]["turnover"]))
check("both offered: each beneficiary has its own finding", set(r["info"]["turnover"]["beneficiaries"]) == {"startup", "mse"} and r["info"]["turnover"]["beneficiaries"]["startup"]["required_value"] == 2000000)
r = run(detection(startup=offer("complete"), mse=offer("partial", 1000000, 1)), company(startup=True, mse=True), turnover=0, years=0)
check("both offered x both: a complete waiver wins over a partial one", status(r, "turnover") == PASS and r["info"]["turnover"]["applied"] == ["Startup"])
# no exemption / explicit denial -> the full requirement, whoever the company is
for label, comp in (("Experienced", company()), ("Startup", company(startup=True)), ("MSE", company(mse=True))):
    r = run(detection(startup=DENIED, mse=DENIED), comp, turnover=1000000, years=5)
    check(f"denied x {label}: compared with the full requirement; fails on turnover", status(r, "turnover") == FAIL and status(r, "experience") == PASS and len(r["reasons"]) == 1, str(r["reasons"]))
    r = run(detection(startup=DENIED, mse=DENIED), comp, turnover=9000000, years=5)
    check(f"denied x {label}: an explicit denial alone does not reject when the profile meets the full requirement", not r["reasons"])
# tender without the criterion
r = run(detection(present=(False, False)), company(), turnover=0, years=0)
check("no such criterion: nothing to check", not r["rows"] and not r["reasons"])
r = run(detection(present=(True, False)), company(), turnover=0, years=0)
check("only turnover is a criterion: only turnover is compared", status(r, "turnover") == FAIL and status(r, "experience") is None)
r = run(detection(), company(), turnover=0, years=None, params={})
check("no required values in the bid: nothing to compare", not r["rows"])
# the turnover-zero rule
r = run(detection(startup=DENIED), company(), turnover=None, years=5)
check("turnover missing -> treated as ₹0 and the reason says so", status(r, "turnover") == FAIL and "treated as ₹0 because turnover is not in the company profile" in r["reasons"][0] and r["info"]["turnover"]["compared_value"] == 0.0, str(r["reasons"]))
check("the reason names the company type", "company: Experienced Company; neither Startup nor MSE" in r["reasons"][0])
# a missing experience counts as 0 years, like a missing turnover counts as ₹0
r = run(detection(), company(), turnover=9000000, years=None)
check("experience missing -> treated as 0 years and rejected, with the reason", status(r, "experience") == FAIL and "treated as 0 years because experience is not in the company profile" in r["reasons"][0] and r["info"]["experience"]["compared_value"] == 0.0, str(r["reasons"]))
r = run(detection(startup=offer("complete")), company(startup=True), turnover=None, years=None)
check("experience missing but waived for a Startup -> passes", status(r, "experience") == PASS and not r["reasons"])
r = run(detection(startup=offer("partial", 2000000, 0)), company(startup=True), turnover=3000000, years=None)
check("experience missing against a relaxed value of 0 years -> passes", status(r, "experience") == PASS and not r["reasons"], str(r["rows"]))
r = run(detection(startup=offer("partial", 2000000, None)), company(startup=True), turnover=3000000, years=None)
check("partial relaxation with an unreadable relaxed experience value -> Needs verification (never rejects)", status(r, "experience") == NV and not r["reasons"])
r = run(detection(startup=offer("unknown")), company(startup=True), turnover=1000000, years=5)
check("unclear exemption wording never rejects", status(r, "turnover") == NV and not r["reasons"])
# Medium MSE is not an MSE
st = em._company_status({"startup_status": {"is": False}, "mse_status": {"is": False, "note": "Medium enterprise recorded; it does not count as MSE."}})
check("Medium MSE: the company status is not MSE", st["mse"] is False and st["startup"] is False)
r = run(detection(mse=offer("complete")), company(mse=False), turnover=0, years=1)
check("Medium MSE: the MSE exemption does not apply, the full requirement is compared", status(r, "turnover") == FAIL and status(r, "experience") == FAIL)

# company status comes from startup_status / mse_status and keeps its basis
st = em._company_status({"startup_status": {"is": True, "basis": "onboarding mode", "note": "Upload DPIIT proof with the bid."}, "mse_status": {"is": False}})
check("status: Startup from the onboarding mode, with its basis; MSE separate", st["startup"] is True and st["mse"] is False and "onboarding mode" in st["startup_source"] and st["startup_basis"] == "onboarding mode")
st = em._company_status({"description": "A DPIIT recognised startup"})
check("status: a profile without the status blocks still uses the text detection", st["startup"] is True and "startup_basis" not in st)

# the blanket Startup/MSE rejection is gone: a denial alone never makes a failing row
det = detection(startup=DENIED, mse=DENIED)
det["startup"]["turnover"] = det["startup"]["experience"] = DENIED
rows, out = em.apply_startup_exemption_check([], det, company(startup=True), {"annual_turnover_inr": 100, "years_experience": 1}, {"startup_reject_without_exemption": True})
check("Startup + no relaxation: no failing row (policy flag has no effect)", all(r["status"] != FAIL for r in rows), str([r["status"] for r in rows]))
rows, out = em.apply_mse_exemption_check([], det, company(mse=True), {}, {"mse_reject_without_exemption": True})
check("MSE + no relaxation: no failing row (policy flag has no effect)", all(r["status"] != FAIL for r in rows))
check("early_exemption_reasons reads the comparison only", em.early_exemption_reasons({"early": {"reasons": ["x"]}}) == ["x"] and em.early_exemption_reasons({"startup": 1}) == [])

# structured rows: turnover-zero
rows = em.structured_checks({"bidder_min_avg_turnover": {"value": 7500000.0, "source": "bid_document"}}, {})
turn = next(r for r in rows if r["category"] == "gem_minimum_turnover")
check("structured turnover row: missing turnover counts as ₹0 and fails", turn["status"] == FAIL and "treated as ₹0 because turnover is not in the company profile" in turn["reason"], turn["reason"])
req = em.assess_profile_requirements([{"category": "minimum_turnover", "clause": "Average annual turnover of Rs. 50 lakh", "status": "Needs verification", "reason": ""}], {})[0][0]
check("regex turnover row: missing turnover counts as ₹0 and fails", req["status"] == FAIL and "treated as ₹0" in req["reason"], req["reason"])
rows = em.structured_checks({"years_past_experience": {"value": 3}}, {})
check("structured experience row: missing years count as 0 and fail", next(r for r in rows if r["category"] == "gem_minimum_experience")["status"] == FAIL)

# the reference tender (kept out of the repo's fixtures: runs only when its PDF is present)
pdf = os.path.join(ROOT, "downloaded_pdfs", "GEM_2026_B_8225032_GeM-Bidding-10109395.pdf")
if os.path.exists(pdf):
    import fake_openai_client as fake
    import gem_bid_parser
    import openai_matcher as om
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import check_criteria_fixtures as h
    h.pin_clock("2026-11-20T09:00")
    fake.pin_engine(em, "openai")
    state = fake.install_mock(om)
    text, pdf_status, pages = em.extract_pdf_text(pdf)
    params = gem_bid_parser.parse_bid_text(text)
    profile = {"company_name": "X", "description": "IT services", "business_sectors": ["IT services"],
               "company_profile_v1": {"mode": "Experienced Company", "preferences": {"max_emd_inr": 500000}, "company": None}}
    import company_profile as cp
    profile["company_profile_v1"]["company"] = cp.normalize_company({"identity": {"legal_name": "X"}, "business": {"description": "IT services"}})
    row = em.score_tender({"bid_id": "GEM/2026/B/8225032", "item_description": "cameras"}, text, {"status": pdf_status, "filename": pdf, "pages": pages}, profile, em.profile_terms(em.profile_corpus(profile)), "", params, [])
    check("reference tender x a company with no turnover: REJECTED_EARLY with the reason, no OpenAI call", row["prequalification"]["stage"] == "REJECTED_EARLY" and "treated as ₹0" in row["prequalification"]["reason"] and state["calls"] == 0, str(row["prequalification"]))
    reasons = row["prequalification"]["reason"].split("; Years")  # the two Stage-0b reasons
    check("an early rejection is listed once per reason: no repeated 'Minimum turnover / experience not met' labels next to the full reasons",
          not any(x in ("Minimum turnover not met", "Minimum experience not met") for x in row["why_non_potential"]) and len(row["gap_analysis"]["by_tier"]["early_rejection"]) == 2 and sum("required" in x for x in row["why_non_potential"]) == 2,
          str(row["why_non_potential"]) + str(row["gap_analysis"]["by_tier"]["early_rejection"]))
    ea = row["exemption_assessment"]
    check("exemption_assessment carries applies / required_value / compared_value / basis",
          ea["startup"]["applies"] is False and ea["mse"]["applies"] is False and ea["startup"]["turnover"]["required_value"] == 7500000 and ea["startup"]["turnover"]["compared_value"] == 0.0 and "early_comparison" in ea, json.dumps(ea)[:300])
else:
    print("skip: reference tender PDF not present")

r = run(detection(), company(), turnover=None, years=None)
r = em.early_requirement_comparison(detection(), company(), PARAMS, {"annual_turnover_inr": None, "years_experience": None, "turnover_unusable_note": "3 turnover record(s) are in the profile but none is usable (Source marks this financial information as assumed)", "years_experience_note": "years of experience were entered but not accepted (The source labels this count as assumed or unverified)"})
check("the reasons say why a value is 0 when records exist but are unusable", "3 turnover record(s) are in the profile but none is usable" in r["reasons"][0] and "were entered but not accepted" in r["reasons"][1], str(r["reasons"]))

print("\n%d failure(s)" % len(FAILS) if FAILS else "\nall checks passed")
sys.exit(1 if FAILS else 0)
