"""Acceptance checks for exemption_detector.py (plain script, no test framework needed).

    .venv/bin/python tests/test_exemption_detector.py          # rules + model, prints accuracy tables
    .venv/bin/python tests/test_exemption_detector.py --no-model
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import exemption_detector as ed  # noqa: E402

FAILS = []

# Expected code per (beneficiary, scope): C complete, P partial, U unclear, D explicit denial, N nothing (mention / not an exemption)
# Real sentences from GeM / GAIL documents (Phase 0). Order of codes: startup turnover, startup experience, mse turnover, mse experience.
LABELLED = [
    ("S01 gem/gail boilerplate, startup experience", 'If the bidder is a DPIIT registered Startup, the bidder shall be relaxed from the the eligibility criteria of "Experience Criteria" as defined above subject to their meeting of quality and technical specifications.', "NCNN"),
    ("S02 mse bidder turnover", 'If the bidder is a Micro or Small Enterprise (MSE) as per latest orders issued by Ministry of MSME, the bidder shall be relaxed from the eligibility criteria of "Bidder Turnover" as defined above subject to meeting of quality and technical specifications.', "NNCN"),
    ("S03 startup OEM turnover", 'If the bidder is DPIIT Registered OEM of the offered products, it would be relaxed from the "OEM Average Turnover" criteria also subject to meeting of quality and technical specifications.', "CNNN"),
    ("S04 mse OEM turnover", 'If the bidder itself is MSE OEM of the offered products, it would be relaxed from the "OEM Average Turnover" criteria also subject to meeting of quality and technical specifications.', "NNCN"),
    ("S05 startup applicable", "Relaxation of prior experience and turnover for start-ups is Applicable to this tender.", "CCNN"),
    ("S06 startup not applicable", "The relaxation for startups pertains to prior experience and turnover is not applicable in this tender.", "DDNN"),
    ("S07 startup no relaxation", "NOT APPLICABLE, No relaxation of prior turnover and prior experience for startups is allowed.", "DDNN"),
    ("S08 startup exempted from both", "Eligible start-ups are exempted from prior experience (Clause A.1) and prior turnover criteria (Clause B.1) only.", "CCNN"),
    ("S09 startup exempt experience", "Startup firms shall be exempted from experience criteria mentioned in clause 1.1 of BEC.", "NCNN"),
    ("S10 startup domain-conditional", "Start-ups operating in the domain specified under Clause E are exempt from the experience requirement under Clause A.2, subject to submission of a valid Start-up Certificate.", "NUNN"),
    ("S11 both, BEC not applicable", "c) BEC Relaxation to MSEs & Startup Enterprises: -Not applicable", "DDDD"),
    ("S12 startups 'whether MSE or otherwise'", "(a) Prior turnover and prior experience as mentioned above in Financial and Technical Criteria of BEC shall not be required for all Start-ups [whether Micro & Small Enterprises (MSEs) or otherwise] subject to their meeting quality and technical specifications.", "CCNN"),
    ("S12b same, preceded by NOT APPLICABLE", "NOT APPLICABLE (a) Prior turnover and prior experience as mentioned above in Financial and Technical Criteria of BEC shall not be required for all Start-ups [whether Micro & Small Enterprises (MSEs) or otherwise] subject to their meeting quality and technical specifications.", "DDNN"),
    ("S13 startup domain-conditional 2", "(b) The relaxation of prior experience and prior turnover to Start-ups [whether Micro & Small Enterprises (MSEs) or otherwise] is to be given to those start-ups who have registered to the specific goods/job domains/Industry/Sector.", "UUNN"),
    ("S14 heading + Not Applicable", "RELAXATION OF PRIOR TURNOVER AND EXPERIENCE CRITERIA TO START UP FIRMS Not Applicable 5.", "DDNN"),
    ("S15 manufacturer start-ups", "(v) Relaxation of prior experience for manufacturer start-ups (as defined in Gazette Notification No. D.L-33004/99 DATED 18.02.2016 AND 23.05.2017 OF MINISTRY OF COMMERCE AND INDUSTRY), AS AMENDMED FROM TIME TO TIME - NOT APPLICABLE", "NDNN"),
    ("S16 startup applicable in instant tender", "RELAXATION OF PRIOR TURNOVER AND PRIOR EXPERIENCE FOR STARTUPS IS APPLICABLE IN THE INSTANT TENDER AS FOLLOWS.", "CCNN"),
    ("S17 label style, MSE No + Startup Yes", "MSE Relaxation for Years of Experience and Turnover No Startup Relaxation for Years of Experience and Turnover Yes | Complete", "CCDD"),
    ("S18 heading only (mention)", "A (iii) Relaxation of prior turnover and prior experience for Start-up Enterprise:", "NNNN"),
    ("S19 startup scheme mention", "Bidder to ensure that turnover for any of the financial years has not exceeded beyond limits prescribed in the certificate / Start Up scheme of DPIIT.", "NNNN"),
    ("S20 EMD mse", "Under MSE category, only manufacturers for goods and Service Providers for Services are eligible for exemption from EMD.", "NNNN"),
    ("S21 EMD mse denied", "16.9 MSEs (Micro & Small Enterprises) are not exempted from submission of EMD.", "NNNN"),
    ("S22 EMD startup granted", "Startups are exempted from the payment of EMD.", "NNNN"),
    ("S23 EMD startup denied", "EMD Exemption is not applicable for Startup Bidders.", "NNNN"),
    ("S24 EMD + fee mse", "However, the exemptions from furnishing Bidding Document fee and Bid security/EMD shall continue to be available to such MSE Bidder.", "NNNN"),
    ("S25 purchase preference", "(ii) MSE Purchase Preference is not applicable.", "NNNN"),
    ("S26 declaration for bid security", "16A DECLARATION FOR BID SECURITY MSEs, Start-Ups and CPSEs (to whom exemption is allowed as per extant guidelines in vogue) are required to submit Declaration for Bid Security as per proforma at Form F-2A.", "NNNN"),
    ("S27 mse benefits PPP", "Irrespective of the product category, the benefits of Public Procurement Policy, such as, exemption from payment of EMD, free tender document shall be given to all eligible MSEs.", "NNNN"),
    ("S28 EMD works tender", "EMD shall not be exempted for MSE bidders, being a Works Tender.", "NNNN"),
    ("S29 value precedes heading", "Applicable (iii) Relaxation of prior turnover and prior experience for Start-up Enterprise:", "CCNN"),
    ("S30 startup bidders not applicable", "Experience against Startups Company Relaxation in Prior Experience and Turnover for Startup bidders not Applicable in this Tender.", "DDNN"),
    ("S31 EMD denied + experience mention", "EMD Exemption is not applicable for Startup Bidders and hence Startup bidders with Prior Experience to meet the BEC criteria are requested to submit EMD if not claiming any other EMD exemption.", "NNNN"),
    ("S32 startup partial", "Startups shall be relaxed to 50% of the turnover requirement.", "PNNN"),
    ("S33 mse only grant, general criteria", "MSEs are exempted from the requirement of prior turnover and experience.", "NNCC"),
]

CODE = {"complete": "C", "partial": "P", "unknown": "U", "none": "N"}


def code(res):
    if res["type"] == "none":
        return "D" if res["denied"] else "N"
    return CODE[res["type"]]


def check(name, ok, detail=""):
    print("  [%s] %s%s" % ("ok" if ok else "FAIL", name, ("  " + str(detail)) if (detail and not ok) else ""))
    if not ok:
        FAILS.append(name)


def param(key, label, value, raw, source="bid_document"):
    return {key: {"label": label, "value": value, "raw": raw, "source": source}}


def rel(granted, type_, years=None, turn=None):
    return {"granted": granted, "type": type_, "relaxed_experience_years": years, "relaxed_turnover_inr": turn}


def accuracy(model, label):
    rows = []
    per = {"startup": [0, 0], "mse": [0, 0]}
    for name, text, expected in LABELLED:
        res = ed.detect_exemptions({}, [{"text": text, "source": name, "is_corrigendum": False, "date": None}], model=model)
        got = code(res["startup"]["turnover"]) + code(res["startup"]["experience"]) + code(res["mse"]["turnover"]) + code(res["mse"]["experience"])
        for i, (ben, scope) in enumerate((("startup", "turnover"), ("startup", "experience"), ("mse", "turnover"), ("mse", "experience"))):
            per[ben][1] += 1
            per[ben][0] += got[i] == expected[i]
        rows.append((name, expected, got))
    print("\n== accuracy %s (codes: startup T,E | mse T,E; C complete, P partial, U unclear, D denial, N none)" % label)
    for name, exp, got in rows:
        if exp != got:
            print("  MISS %-48s want %s got %s" % (name, exp, got))
    print("  %-10s %s" % ("beneficiary", "correct / total (scope decisions)"))
    for ben in ("startup", "mse"):
        ok, total = per[ben]
        print("  %-10s %d / %d  (%.0f%%)" % (ben, ok, total, 100.0 * ok / total))
    exact = sum(1 for _, e, g in rows if e == g)
    print("  whole sentences exactly right: %d / %d" % (exact, len(rows)))
    return per


def unit_cases(model):
    print("\n== unit cases")
    # 1. Startup Yes|Complete, MSE No
    p = {}
    p.update(param("startup_relaxation", "Startup relaxation", rel(True, "complete"), "Yes | Complete"))
    p.update(param("mse_relaxation", "MSE relaxation", rel(False, "none"), "No"))
    r = ed.detect_exemptions(p, [], model=model)
    check("startup complete / mse none, kept separate",
          r["startup"]["turnover"]["type"] == r["startup"]["experience"]["type"] == "complete" and r["mse"]["turnover"]["type"] == r["mse"]["experience"]["type"] == "none", r)
    # 2. MSE partial values, Startup No
    p = {}
    p.update(param("mse_relaxation", "MSE relaxation", rel(True, "partial", 1, 3552000), "Yes | Partial | Experience - 1 year (s) | Turn over value - 35.52 (in lakhs)"))
    p.update(param("startup_relaxation", "Startup relaxation", rel(False, "none"), "No"))
    r = ed.detect_exemptions(p, [], model=model)
    check("mse partial (1 year, 3552000) / startup none",
          r["mse"]["experience"]["type"] == "partial" and r["mse"]["experience"]["relaxed_experience_years"] == 1
          and r["mse"]["turnover"]["relaxed_turnover_inr"] == 3552000 and r["startup"]["turnover"]["type"] == "none" and r["startup"]["experience"]["type"] == "none", r["mse"])
    if ed._gp:  # the real parser output for that raw text feeds the detector
        parsed = ed._gp.parse_relaxation("Yes | Partial | Experience - 1 year (s) | Turn over value - 35.52 (in lakhs)")
        r2 = ed.detect_exemptions({"mse_relaxation": {"label": "m", "value": parsed, "raw": "x", "source": "bid_document"}}, [], model=model)
        check("real parse_relaxation output -> 1 year, 3552000", r2["mse"]["experience"]["relaxed_experience_years"] == 1 and r2["mse"]["turnover"]["relaxed_turnover_inr"] == 3552000, r2["mse"])
    # 3. MSE-only sentence does not create startup, and the reverse
    r = ed.detect_exemptions({}, [{"text": "MSEs are exempted from the requirement of prior turnover and experience.", "source": "t"}], model=model)
    check("MSE-only sentence -> no startup exemption", r["startup"]["turnover"]["type"] == "none" and r["startup"]["experience"]["type"] == "none" and r["mse"]["turnover"]["type"] == "complete", r)
    r = ed.detect_exemptions({}, [{"text": "Startups are exempted from the prior experience and turnover criteria.", "source": "t"}], model=model)
    check("Startup-only sentence -> no MSE exemption", r["mse"]["turnover"]["type"] == "none" and r["mse"]["experience"]["type"] == "none" and r["startup"]["experience"]["type"] == "complete", r)
    # 4. structured No + boilerplate note (field authoritative)
    p = {}
    p.update(param("startup_relaxation", "Startup relaxation", rel(False, "none"), "No"))
    note = 'If the bidder is a DPIIT registered Startup, the bidder shall be relaxed from the eligibility criteria of "Experience Criteria" as defined above.'
    r = ed.detect_exemptions(p, [{"text": note, "source": "bid text"}], model=model)
    check("structured No + boilerplate note -> still none", r["startup"]["experience"]["type"] == "none" and r["startup"]["experience"]["denied"], r["startup"]["experience"])
    # 5. corrigendum withdrawing an earlier relaxation
    p = {}
    p.update(param("startup_relaxation", "Startup relaxation", rel(True, "complete"), "Yes | Complete"))
    withdraw = [{"text": "The relaxation of prior experience and turnover for Startups is withdrawn.", "source": "corrigendum 1", "is_corrigendum": True, "date": "2026-05-01"}]
    r = ed.detect_exemptions(p, withdraw, model=model)
    check("corrigendum withdrawing Startup relaxation -> none", r["startup"]["turnover"]["type"] == "none" and r["startup"]["experience"]["type"] == "none", r["startup"])
    # structured corrigendum override (merge_parameters style)
    p = {"startup_relaxation": {"label": "Startup relaxation", "value": rel(False, "none"), "raw": "No", "source": "corrigendum 2026-05-02", "original_value": rel(True, "complete")}}
    r = ed.detect_exemptions(p, [], model=model)
    check("structured corrigendum override -> none", r["startup"]["turnover"]["type"] == "none", r["startup"])
    # 6. EMD exemption sentences
    emd = ["Startups are exempted from the payment of EMD.", "MSEs (Micro & Small Enterprises) are exempted from submission of EMD in accordance with the provisions of PPP-2012 and Clause 40 of ITB.",
           "Exemption from submission of bid security is available to MSEs.", "MSEs are exempted from payment of EMD only."]
    r = ed.detect_exemptions({}, [{"text": " ".join(emd), "source": "t"}], model=model)
    check("EMD exemption sentences -> no exemption", all(r[b][s]["type"] == "none" and not r[b][s]["denied"] for b in ed.BENEFICIARIES for s in ed.SCOPES), r)
    # 7. conflict: grant and denial at the same level, no dates
    r = ed.detect_exemptions({}, [{"text": "Relaxation of prior experience and turnover for start-ups is applicable to this tender.", "source": "a"},
                                  {"text": "The relaxation for startups pertains to prior experience and turnover is not applicable in this tender.", "source": "b"}], model=model)
    check("grant vs denial, same level -> unknown + conflict", r["startup"]["turnover"]["type"] == "unknown" and r["conflicts"], r["startup"]["turnover"])
    # 8. later dated source wins
    r = ed.detect_exemptions({}, [{"text": "Relaxation of prior experience and turnover for start-ups is not applicable to this tender.", "source": "a", "is_corrigendum": True, "date": "2026-01-01"},
                                  {"text": "Relaxation of prior experience and turnover for start-ups is applicable to this tender.", "source": "b", "is_corrigendum": True, "date": "2026-02-01"}], model=model)
    check("later dated corrigendum wins", r["startup"]["turnover"]["type"] == "complete" and not r["conflicts"], r["startup"]["turnover"])
    # 9. company status
    prof = {"licenses_approvals": "MSME REGISTERED,\nSTARTUP REGISTERED"}
    st = ed.detect_company_status(prof)
    check("current-style profile -> startup true, mse true", st["startup"]["is"] and st["mse"]["is"], st)
    check("only STARTUP -> mse false", ed.detect_company_status({"licenses_approvals": "STARTUP REGISTERED"})["mse"]["is"] is False)
    check("only MSME -> startup false", ed.detect_company_status({"licenses_approvals": "MSME REGISTERED"})["startup"]["is"] is False)
    check("negation: not a startup / no MSME registration", not ed.detect_company_status({"description": "We are not a startup. No MSME registration."}) ["startup"]["is"]
          and not ed.detect_company_status({"description": "We are not a startup. No MSME registration."})["mse"]["is"])
    med = ed.detect_company_status({"legal_entity_type": "Medium enterprise", "licenses_approvals": "Udyam Registration - Medium"})
    check("medium enterprise alone -> mse false, with a note", med["mse"]["is"] is False and med["mse"]["notes"], med)
    check("customer context is not a registration", not ed.detect_company_status({"description": "We build software for startups and clients."})["startup"]["is"])
    check("explicit keys honoured", ed.detect_company_status({"is_startup": True})["startup"]["is"] is True and ed.detect_company_status({"licenses_approvals": "MSME", "is_mse": False})["mse"]["is"] is False)
    # 10. criteria_present
    r = ed.detect_exemptions(param("bidder_min_avg_turnover", "t", 700000, "7 Lakh"), [{"text": "Bidder should have 3 years of experience in similar work.", "source": "t"}], model=model)
    check("criteria_present from params + text", r["criteria_present"] == {"turnover": True, "experience": True}, r["criteria_present"])
    r = ed.detect_exemptions({}, [{"text": "The bidder shall submit the price bid online.", "source": "t"}], model=model)
    check("criteria_present false when no requirement", r["criteria_present"] == {"turnover": False, "experience": False}, r["criteria_present"])
    # 11. pure function: no mutation of inputs
    p = param("startup_relaxation", "s", rel(True, "complete"), "Yes | Complete")
    import copy
    before = copy.deepcopy(p)
    ed.detect_exemptions(p, [], model=model)
    check("inputs are not mutated", p == before)


def get_model():
    try:
        import eligibility_matcher as em
        return em._load_semantic_model("sentence-transformers/all-MiniLM-L6-v2")
    except Exception as exc:
        print("model unavailable:", exc)
        return None


def main():
    use_model = "--no-model" not in sys.argv
    model = get_model() if use_model else None
    print("model:", "MiniLM loaded" if model is not None else "none (rules only)")
    unit_cases(model)
    if use_model and model is not None:
        accuracy(model, "WITH model")
    accuracy(None, "WITHOUT model (rules only)")
    print("\nFAILED: %d %s" % (len(FAILS), FAILS) if FAILS else "\nall unit cases passed")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
