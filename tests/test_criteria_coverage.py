"""Checks for the criteria-coverage rules in eligibility_matcher (plain script, no test framework needed).

    python tests/test_criteria_coverage.py

Quotes marked REAL come from tests/fixtures/GeM-Bidding-10085035.pdf and tests/fixtures/gail_bid.pdf; the rest are small
synthetic sentences for the cases the two fixtures do not contain. The end-to-end checks run only when the fixtures exist.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import eligibility_matcher as em  # noqa: E402

FAILS: list[str] = []
FAIL, PASS, NV = em.FAIL_STATUS, em.PASS_STATUS, "Needs verification"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("ok   " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def ctx(text, profile=None, params=None, tender=None, policy=None, gate=None):
    pol = em.load_matching_policy()
    pol.update(policy or {})
    return {"text": text, "corr_at": len(text) + 1, "params": params or {}, "profile": profile or {}, "tender": tender or {}, "policy": pol, "gate_reasons": gate or []}


def statuses(rows, category=None):
    return [r["status"] for r in rows if category is None or r["category"] == category]


# REAL: GAIL/EIL covering note and Section II
GAIL_INVITE = ("4. Only those suppliers who are intimated of publication of the enquiry through EIL e-mail will \n"
               "be eligible to submit their bids. Bids received from any other supplier shall not be \n"
               "considered for evaluation and shall be rejected. \n \nPage 3 of 332 : C087-000-YD-MR-2640-15-RFQ : Rev. 0\n")
GAIL_POLICY = ("B. \nGovernment of India Policies / Preferences: \n \na) Public Procurement (Preference to Make In India) (PPP-MII) Policy: Not Applicable.  \n"
               "b) MSE (PPP-2012) Purchase Preference: Applicable \nc) DPIIT Policy: Not Applicable \n \nPage 12 of 332 : X\n")
GAIL_BDS = ("Applicability of provisions relating to Startups:  \nAPPLICABLE \n \n \nNOT APPLICABLE \n \n \n \n53 \nApplicability of provisions relating to Order Transmittal System:  \nAPPLICABLE \n \nNOT APPLICABLE \n"
            "Tender Fee  \nNot Applicable. \nCustom Duty \nMerit Rate \nIntegrity pact \nIntegrity Pact is NOT APPLICABLE for the subject tender. \n"
            "16 \nEARNEST MONEY DEPOSIT (EMD)-NOT APPLICABLE \n16.1 \nBid must be accompanied\nPage 74 of 332 : X\n")
# REAL: GeM bid document
GEM_EXPERIENCE = "3. Years of Past Experience required: The bidder must have experience for number of years as indicated above in bid\nproviding similar type of services to any Central / State Govt Organization / PSU. Copies of relevant contracts"
GEM_MSE_BOILERPLATE = ("4. Purchase preference to Micro and Small Enterprises (MSEs): Purchase preference will be given to MSEs having valid Udyam Registration. If the bidder wants to avail purchase preference, the bidder\n"
                       "must be the manufacturer / OEM of the offered product on GeM. In respect of bid for Services, the bidder must be the Service provider.\n"
                       "Medium enterprises are excluded and hence resellers offering products are not eligible for purchase preference. Relevant documentary evidence")

# --- 2.1 restricted participation
rows = em._check_restricted_participation(ctx(GAIL_INVITE))
check("2.1 invitation-only clause, no enlistment -> fails", statuses(rows) == [FAIL] and "EIL" in rows[0]["reason"] and "p.3" in rows[0]["clause"], str(rows))
rows = em._check_restricted_participation(ctx(GAIL_INVITE, {"licenses_approvals": "EIL enlisted vendor (Engineers India Ltd)"}))
check("2.1 enlistment with the named organisation -> needs verification", statuses(rows) == [NV] and "confirm you were invited" in rows[0]["reason"], str(rows))
rows = em._check_restricted_participation(ctx(GAIL_INVITE, {"description": "Not enlisted with EIL. Software development."}))
check("2.1 negated enlistment does not count", statuses(rows) == [FAIL], str(rows))
rows = em._check_restricted_participation(ctx(GAIL_INVITE, {"licenses_approvals": "GAIL empanelled vendor"}))
check("2.1 enlistment with a different organisation does not count", statuses(rows) == [FAIL], str(rows))
check("2.1 policy off -> needs verification", statuses(em._check_restricted_participation(ctx(GAIL_INVITE, policy={"restricted_participation_rejects": False}))) == [NV])
check("2.1 'vendors registered on GeM' is not a restriction", em._check_restricted_participation(ctx("Only sellers registered on GeM can participate. Vendors registered with GeM may bid.")) == [])
check("2.1 'limited tender enquiry' alone is unclear", statuses(em._check_restricted_participation(ctx("This is a limited tender enquiry for the stated items."))) == [NV])
check("2.1 'only registered vendors of <org>' is explicit", statuses(em._check_restricted_participation(ctx("The tender is open to only registered vendors of Bharat Heavy Electricals for this item."))) == [FAIL])

# --- 2.2 scope match (with a stand-in embedding model: 1.0 on the 'gas' axis for gas text, 1.0 on the 'it' axis for IT text)
class FakeModel:
    def encode(self, texts, normalize_embeddings=True):
        import numpy as np
        out = []
        for t in texts:
            t = t.casefold()
            gas, it = (1.0 if "gas" in t else 0.0), (1.0 if "software" in t else 0.0)
            mix = 0.5 if "mixed" in t else 0.0
            v = np.array([gas, it, mix, 0.35])
            out.append(v / np.linalg.norm(v))
        return np.array(out)


def scope_rows(item, profile, policy=None, model=True):
    em._PHRASE_EMBEDDINGS.clear()
    em._EXEMPTION_MODEL[:] = [FakeModel() if model else None, True]
    return em._check_scope_match(ctx("", profile, tender={"item_description": item}, policy=policy))


IT_PROFILE = {"description": "Software engineering", "business_sectors": ["IT services"]}
rows = scope_rows("Software engineering support", IT_PROFILE)
check("2.2 capability phrase appears in the scope -> meets (no model needed)", statuses(rows) == [PASS] and "Software engineering" in rows[0]["reason"], str(rows))
rows = scope_rows("Gas Detection Systems", {"description": "Software development"})
check("2.2 low similarity -> needs verification while scope_mismatch_rejects is off (default)", statuses(rows) == [NV] and "does not match" in rows[0]["reason"] and "similarity" in rows[0]["reason"], str(rows))
rows = scope_rows("Gas Detection Systems", {"description": "Software development"}, {"scope_mismatch_rejects": True})
check("2.2 low similarity with scope_mismatch_rejects -> fails", statuses(rows) == [FAIL], str(rows))
rows = scope_rows("Gas leak monitoring", {"description": "Gas detection services"}, {"scope_match_high": 0.3})
check("2.2 high similarity -> meets", statuses(rows) == [PASS], str(rows))
rows = scope_rows("mixed instruments", {"description": "mixed gas"}, {"scope_match_high": 0.99, "scope_match_low": 0.01})
check("2.2 in-between similarity -> needs verification", statuses(rows) == [NV] and "partly" in rows[0]["reason"], str(rows))
rows = scope_rows("Gas Detection Systems", {"description": "Software development"}, {"scope_mismatch_rejects": True}, model=False)
check("2.2 no model and no phrase hit -> needs verification, never rejects", statuses(rows) == [NV], str(rows))
rows = scope_rows("Software engineering", {"description": "Software engineering", "known_limitations": "Software engineering"})
check("2.2 a known limitation only pushes towards verification", statuses(rows) == [NV] and "limitation" in rows[0]["reason"], str(rows))
check("2.2 single-token phrase must appear whole ('Software Services' vs 'Software' in a hardware list)",
      statuses(scope_rows("Hardware, Software, Wireless", {"description": "Software Services"}, model=False)) == [NV])
em._EXEMPTION_MODEL[:] = [None, False]  # restore the lazy loader

# --- 2.3 manufacturer only
check("2.3 GeM MSE purchase-preference 'OEM' boilerplate is not a restriction", em._check_manufacturer_only(ctx(GEM_MSE_BOILERPLATE)) == [])
check("2.3 GAIL MSE text about traders/dealers is not a restriction", em._check_manufacturer_only(ctx("The benefit of policy are not extended to the traders/dealers/ Distributors/Stockiest/Wholesalers.")) == [])
EXPL = "Only OEMs are eligible to participate in this tender. Resellers are not allowed."
check("2.3 explicit OEM-only, no manufacturing evidence -> fails", statuses(em._check_manufacturer_only(ctx(EXPL, {"business_sectors": ["IT services"], "description": "Software"}))) == [FAIL])
check("2.3 manufacturing evidence -> needs verification", statuses(em._check_manufacturer_only(ctx(EXPL, {"business_sectors": ["Manufacturing"]}))) == [NV])
check("2.3 dealer_status / brands_makes with own manufacture -> needs verification",
      statuses(em._check_manufacturer_only(ctx(EXPL, {"sector_details": {"Equipment supply": {"dealer_status": "Own manufacturer of sensors"}}}))) == [NV])
check("2.3 conditional wording -> needs verification", statuses(em._check_manufacturer_only(ctx("The bidder must be the manufacturer, if the item is a proprietary item."))) == [NV])
check("2.3 policy off -> needs verification", statuses(em._check_manufacturer_only(ctx(EXPL, policy={"manufacturer_only_rejects": False}))) == [NV])
check("2.3 'bids from dealers shall not be considered'", statuses(em._check_manufacturer_only(ctx("Bids from dealers shall not be considered."))) == [FAIL])
check("2.3 OEM authorization wording is not a restriction", em._check_manufacturer_only(ctx("Bidders shall submit OEM authorization certificate for relevant equipment.")) == [])

# --- 2.4 experience client type
check("2.4 no completed projects -> needs verification", statuses(em._check_experience_client_type(ctx(GEM_EXPERIENCE, {"completed_projects": "Not any"}))) == [NV])
check("2.4 private clients only -> needs verification, never hard", statuses(em._check_experience_client_type(ctx(GEM_EXPERIENCE, {"completed_projects": "Project A. Client: Acme Pvt Ltd\nProject B. Client: Zed Traders"}))) == [NV])
rows = em._check_experience_client_type(ctx(GEM_EXPERIENCE, {"completed_projects": "Project A. Client: Ministry of Defence\nProject B. Client: Acme Pvt Ltd"}))
check("2.4 a government client -> meets", statuses(rows) == [PASS] and "Ministry of Defence" in rows[0]["reason"], str(rows))
check("2.4 'work experience documents in any government organisation' is detected", statuses(em._check_experience_client_type(ctx("1. The bidder must produce work experience documents in any government organisation.", {}))) == [NV])
check("2.4 unrelated 'experience' sentence gives no row", em._check_experience_client_type(ctx("The engineer should have 5 years of experience in installation.")) == [])

# --- 2.5 policy applicability
rows = em._check_policy_applicability(ctx(GAIL_POLICY + GAIL_BDS, {"licenses_approvals": "MSME REGISTERED"}))
by = {r["clause"].split(":")[0]: r for r in rows}
check("2.5 MSE preference Applicable + MSE company -> meets (benefit)", by["MSE (PPP-2012) purchase preference"]["status"] == PASS)
check("2.5 PPP-MII Not applicable is informational", by["PPP-MII (Make in India) preference"]["status"] == NV and "Not applicable" in by["PPP-MII (Make in India) preference"]["clause"])
check("2.5 DPIIT policy Not applicable", "Not applicable" in by["DPIIT policy"]["clause"])
check("2.5 EMD heading 'NOT APPLICABLE' -> meets (nothing to pay)", by["EMD / bid security"]["status"] == PASS)
check("2.5 tender fee on the next line -> meets", by["Tender fee"]["status"] == PASS)
check("2.5 Integrity Pact Not applicable", "Not applicable" in by["Integrity Pact"]["clause"])
check("2.5 tick-box table is never decided; names the page", by["Startup provisions"]["status"] == NV and "page 74" in by["Startup provisions"]["reason"], by["Startup provisions"]["reason"])
rows = em._check_policy_applicability(ctx(GAIL_POLICY, {}))
check("2.5 MSE preference Applicable but no MSE registration -> needs verification", {r["clause"].split(":")[0]: r for r in rows}["MSE (PPP-2012) purchase preference"]["status"] == NV)
rows = em._check_policy_applicability(ctx("Provision for Startups: Applicability of provisions relating to Startups: Applicable \nnext", {"licenses_approvals": "STARTUP REGISTERED"}, gate=["Startup exemption unavailable"]))
check("2.5 Startup provisions Applicable vs the early rejection -> extra conflict row",
      [r["category"] for r in rows] == ["policy_applicability", "policy_applicability_conflict"] and statuses(rows) == [PASS, NV], str(rows))
check("2.5 'start-up' meaning commissioning gives no policy row", em._check_policy_applicability(ctx("Start-up and commissioning of the system: Applicable. Start-up spares are required.")) == [])
check("2.5 'applicable' in prose without a policy label gives no row", em._check_policy_applicability(ctx("Taxes as applicable shall be paid. Not Applicable \n")) == [])
check("2.5 bid-sheet MSE preference is not repeated", not any(r["clause"].startswith("MSE (PPP") for r in em._check_policy_applicability(ctx(GAIL_POLICY, params={"mse_purchase_preference": {"value": "Yes"}}))))
check("2.5 tiers: a benefit row is 'benefit', an unclear one 'potential'",
      {em._with_tier(r)["criterion_tier"] for r in em._check_policy_applicability(ctx(GAIL_POLICY + GAIL_BDS, {"licenses_approvals": "MSME"}))} == {"benefit", "potential"})

# --- 2.6 mandatory compliance
GEM_COMPLIANCE = ("Bidder from a country which shares a land border with India will be eligible to bid in this tender only if the bidder is registered. 2. Self declaration of non-inclusion in black list.\n"
                  "Dedicated/toll Free Telephone No. for Service Support : BIDDER/OEM must have Dedicated/toll Free number.\n"
                  "Bidders should update their GST registration details on GeM portal to enable evaluation. Integrity Pact - which can be submitted with qualify bidders.")
rows = em._check_mandatory_compliance(ctx(GEM_COMPLIANCE + " Bidders should keep the validity of bid offer open. contract period is one year", {}, params={"bid_offer_validity": {"value": "90 (Days)"}}))
cats = [r["clause"].split(":")[0] for r in rows]
check("2.6 land border, blacklist, toll-free, GST, integrity pact, validity, contract period are listed",
      all(x in cats for x in ("Land-border country declaration", "Non-blacklisting / banning / holiday self-declaration", "Dedicated / toll-free service-support number",
                              "GST registration updated on GeM", "Integrity Pact", "Bid offer validity")), str(cats))
check("2.6 every item needs verification when the profile does not provide it", set(statuses(rows)) == {NV})
rows = em._check_mandatory_compliance(ctx(GEM_COMPLIANCE, {"tax_registrations": "GSTIN 27ABCDE1234F1Z5"}))
check("2.6 a GSTIN in the profile -> the GST item meets", {r["clause"].split(":")[0]: r["status"] for r in rows}["GST registration updated on GeM"] == PASS)
check("2.6 Integrity Pact stated as not applicable is skipped", not any(r["clause"].startswith("Integrity Pact") for r in em._check_mandatory_compliance(ctx(GAIL_BDS + " (l) Integrity Pact."))))
check("2.6 the clause quotes its page", any("p.74" in r["clause"] for r in em._check_mandatory_compliance(ctx("The bidder shall give a zero deviation offer.\nPage 74 of 332 : X\n"))))
check("2.6 a corrigendum quote is labelled", any("(corrigendum)" in r["clause"] for r in em._check_mandatory_compliance({**ctx("body text\n"), "text": "body text\nOffer validity extended to 120 days", "corr_at": 10})))

# --- regression: alternative-role lists are inclusive, not manufacturer-only (real wording from GAIL tender documents)
for q in ("A.1. The Bidder should be a Manufacturer / Indian Subsidiary of Manufacturer/ Authorized Distributor / Authorized Dealer / Stockiest/ Trader/ Supplier of quoted items.",
          "1. Bidder must be manufacturer of the offered product or an Authorized Dealer/ Distributor/ Trader/ Stockiest/ Supplier/ Reseller/ Sub-dealer of the manufacturer.",
          "A.1 The bidder shall be a Manufacturer/Brand Owner or an Authorized Agency of the respective Manufacturer/Brand Owner for the offered item(s)."):
    check("2.3 alternative roles are allowed -> no manufacturer_only row: " + q[:45], em._check_manufacturer_only(ctx(q)) == [])
for q in ("A.1.1 The Bidder must be a Manufacturer of Natural Gas Regulators and must have supplied Natural Gas Regulators of flow capacity.",
          "1) The Bidder shall be manufacturer of the proposed Centrifugal Pumps as per API 610."):
    check("2.3 genuine manufacturer-only criterion fails: " + q[:45], statuses(em._check_manufacturer_only(ctx(q))) == [FAIL])

# --- shared behaviour
em._COVERAGE_CHECKS.insert(0, ("boom", lambda c: 1 / 0))
rows = em.criteria_coverage_rows("x", "", {}, {}, {})
check("a check that raises yields one 'Needs verification' row, no crash", rows[0]["category"] == "boom_error" and rows[0]["status"] == NV, str(rows[:1]))
em._COVERAGE_CHECKS.pop(0)
policy = em.load_matching_policy()
check("policy defaults", policy["restricted_participation_rejects"] is True and policy["manufacturer_only_rejects"] is True and policy["scope_mismatch_rejects"] is False
      and policy["scope_match_high"] == 0.55 and policy["scope_match_low"] == 0.30, str(policy))

# --- end to end on the fixtures (only when they are present)
FIX = os.path.join(ROOT, "tests", "fixtures")
if os.path.exists(os.path.join(FIX, "gail_bid.pdf")) and os.path.exists(os.path.join(FIX, "GeM-Bidding-10085035.pdf")):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import check_criteria_fixtures as h  # noqa: E402
    h.PROFILES.update({"Novalantis": __import__("pathlib").Path(ROOT) / "tests" / "fixtures" / "novalantis_profile.json", "Apex": __import__("pathlib").Path(ROOT) / "tests" / "fixtures" / "apex_profile.json"})  # fixed copies: the tests must not depend on the live profile
    # these checks are about the rule-based matcher and the strict Startup rule of the early check: pin both so no test can ever reach OpenAI
    # and the expected stages do not depend on the policy currently saved in matching_policy.json
    h.fake.pin_engine(em, "legacy", startup_reject_without_exemption=True)
    em._EXEMPTION_MODEL[:] = [None, False]
    cache: dict = {}
    r = h.run_case("Apex", "GAIL", cache)
    rp = [x for x in r["potential_requirements"] if x["category"] == "restricted_participation"]
    check("fixture: Apex x GAIL -> NON_POTENTIAL via restricted_participation", r["prequalification"]["stage"] == "NON_POTENTIAL" and rp and rp[0]["status"] == FAIL and rp[0]["criterion_tier"] == "early_rejection")
    r = h.run_case("Novalantis", "GAIL", cache)
    check("fixture: Novalantis x GAIL is no longer rejected by the old blanket Startup rule (the document states no numeric turnover or experience to compare)", "Startup exemption unavailable" not in r["prequalification"]["reason"] and not any(x["category"].startswith("stage0b") and x["status"] == FAIL for x in r["potential_requirements"]), str(r["prequalification"]))
    for who in ("Novalantis", "Apex"):
        r = h.run_case(who, "GeM 10085035", cache)
        check(f"fixture: {who} x GeM has no restricted_participation row", not any(x["category"] == "restricted_participation" for x in r["potential_requirements"]))
        check(f"fixture: {who} x GeM shows the mandatory_compliance checklist (unless Stage-0b rejected it first)", r["prequalification"]["stage"] == "REJECTED_EARLY" or sum(x["category"] == "mandatory_compliance" for x in r["potential_requirements"]) >= 6)
        check(f"fixture: {who} x GeM has no manufacturer_only row (MSE boilerplate)", not any(x["category"] == "manufacturer_only" for x in r["potential_requirements"]))
    r = h.run_case("Novalantis", "GeM 10085035", cache)
    check("fixture: Novalantis x GeM is rejected early on experience by the Stage-0b comparison", r["prequalification"]["stage"] == "REJECTED_EARLY" and "required 3 year(s)" in r["prequalification"]["reason"] and any(x["category"] == "stage0b_experience" and x["status"] == FAIL for x in r["potential_requirements"]), str(r["prequalification"]))
    extra = {"GAIL pipeline locator": "no manufacturer_only row (alternative roles listed)", "GAIL rack (limited tender)": "no hard row from 'Limited Tender'"}
    r = h.run_case("Apex", "GAIL pipeline locator", cache)
    check("fixture: pipeline locator 'Manufacturer / Authorized Dealer / Trader' is not manufacturer-only", not any(x["category"] == "manufacturer_only" for x in r["potential_requirements"]))
    r = h.run_case("Apex", "GAIL rack (limited tender)", cache)
    check("fixture: 'Limited Tender' listing field alone never rejects", not any(x["category"] == "restricted_participation" and x["status"] == FAIL for x in r["potential_requirements"]))
    for name in ("GeM 10092482", "GeM 10102841", "GeM 9914179"):
        for who in ("Novalantis", "Apex"):
            r = h.run_case(who, name, cache)
            check(f"fixture: {who} x {name} -> no new hard row", not any(x["status"] == FAIL and x["category"] in ("restricted_participation", "manufacturer_only", "scope_match") for x in r["potential_requirements"]))
else:
    print("skip fixture checks (tests/fixtures missing)")

print("\n%d failure(s)" % len(FAILS) if FAILS else "\nall checks passed")
sys.exit(1 if FAILS else 0)
