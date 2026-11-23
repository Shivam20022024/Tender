# Tender Prequalification Pipeline (Stage‑0 / Stage‑1 / Stage‑2)

This document covers the multi-stage prequalification and deep analysis pipeline in `eligibility_matcher.score_tender`. GeM and GAIL tenders both use it.

It explains what existed before, what was added, the business rules, the data flow, the new JSON fields, the policy keys, the measured runtime and verdict impact, and the frontend changes.

For the rest of the system (crawler, PDF scraper, bridge, scheduler) see [README.md](README.md).

---

## Contents

1. [What existed before](#1-what-existed-before)
2. [What was introduced](#2-what-was-introduced)
3. [Business logic](#3-business-logic)
4. [Data flow](#4-data-flow)
5. [Early rejection rules (Stage‑0)](#5-early-rejection-rules-stage0)
6. [Potential tender classification (Stage‑1)](#6-potential-tender-classification-stage1)
7. [Deep analysis, gap analysis and recommendation (Stage‑2)](#7-deep-analysis-gap-analysis-and-recommendation-stage2)
8. [New JSON fields](#8-new-json-fields)
9. [Policy configuration](#9-policy-configuration)
10. [Runtime improvements and validation](#10-runtime-improvements-and-validation)
11. [Frontend changes](#11-frontend-changes)
12. [Backward compatibility](#12-backward-compatibility)
13. [Code map](#13-code-map)
14. [Limitations](#14-limitations)

---

## 1. What existed before

Every tender went through the same single pass in `score_tender`. Nothing was skipped:

| Order | Step | Function | Cost |
|---|---|---|---|
| 1 | Token overlap, sector hints | inline | low |
| 2 | TF‑IDF + sentence-embedding similarity | `_similarity_scores` | **highest** |
| 3 | Requirement extraction (regex) | `extract_requirements` | low |
| 4 | Profile checks on those clauses | `assess_profile_requirements` | low |
| 5 | GeM bid-sheet checks | `structured_checks` | low |
| 6 | Startup / MSE exemption detection, checks and supersession | `exemption_assessment_for` → `exemption_detector` | medium (MiniLM per clause) |
| 7 | Score, match level, snippets, review flags | inline | low |

Supporting pieces that already existed and are reused unchanged:

- `gem_bid_parser.parse_bid_text` / `merge_parameters`: GeM bid-sheet fields, with corrigenda applied latest-wins.
- `exemption_detector.detect_company_status` / `detect_exemptions`: Startup and MSE evidence, kept separate per beneficiary.
- `apply_startup_exemption_check`, `apply_mse_exemption_check`, `apply_exemption_supersession`, `load_matching_policy`.
- `frontend/src/lib/decision.ts`: **Rejected** if any requirement row is *Potentially does not meet*, otherwise **Selected**.

**Problems with the single pass:**

- The exemption decision ran **last**, after the expensive similarity step, even though it never used that step's output.
- Closed bids and tenders that failed a hard criterion still paid for similarity, scoring and snippets.
- There was no "potential / not potential" concept, no grouped list of reasons, and no recommendation.

---

## 2. What was introduced

| Area | Addition |
|---|---|
| Status model | Every tender is in exactly one stage: **CLOSED**, **REJECTED_EARLY**, **NON_POTENTIAL** or **POTENTIAL** |
| Stage‑0 | Closed-bid check, then the early Startup/MSE exemption gate (explicit denial only) |
| Stage‑1 | The existing checks grouped as a prequalification filter; any hard failure → NON_POTENTIAL |
| Stage‑2 | Similarity, scoring and snippets run **only** for POTENTIAL tenders; deep analysis is built for them |
| New checks | OEM authorization (text, hard when explicitly mandatory); BEC/BCC and named licences (review only); GeM-list OEM authorization (review only by default) |
| Outputs | `status`, `prequalification`, `why_potential`, `why_non_potential`, `stage1`, `gap_analysis`, `deep_analysis`, `recommendation`; report-level `prequalification_counts`, `recommendation_counts` |
| Policy | `prefilter_skip_stage2`, `oem_authorization_gem_list_mandatory` |
| Reliability | `pytesseract` is imported only when a page needs OCR, so text-layer PDFs extract even when OCR is missing or blocked |
| Frontend | Stage column and filter, Recommendation column, gap analysis (✓ ✗ ⚠), risks and actions, Deep analysis card, stage counts, averages that leave out skipped tenders |

No second matcher, parser or exemption engine was added. Every stage calls the existing functions.

---

## 3. Business logic

```
Tender
  │
  ├─ Stage‑0a  Closed?            bid end date passed (corrigendum extension wins)   ──► CLOSED          stop
  │
  ├─ Stage‑0b  Exemption gate     company is Startup (or MSE, if enabled) AND the
  │                               tender explicitly denies that relaxation AND the
  │                               turnover/experience criterion exists              ──► REJECTED_EARLY  stop
  │
  ├─ Stage‑1   Prequalification   existing requirement + GeM + exemption checks;
  │                               any "Potentially does not meet"                   ──► NON_POTENTIAL   stop
  │
  └─ Stage‑2   POTENTIAL only     similarity, score, snippets, deep analysis,
                                  gap analysis, recommendation
```

**Precedence:** CLOSED > REJECTED_EARLY > NON_POTENTIAL > POTENTIAL.

**Two rules hold everywhere:**

1. **"Needs verification" never rejects.** Missing, unclear or conflicting information always moves the tender on to the next stage.
2. **A stage other than POTENTIAL always contains at least one *Potentially does not meet* row.** So the existing Selected / Rejected rule gives the same verdict whether Stage‑2 ran or not, and only POTENTIAL tenders can be Selected.

---

## 4. Data flow

```
tender_results.json ─┐
pdf_results.json ────┼─► eligibility_matcher.main()
downloaded_pdfs/ ────┘        │
                              │  load_pdf_texts()        PyMuPDF; OCR imported lazily
                              │  load_corrigendum_texts()
                              │  build_bid_parameters()  gem_bid_parser, corrigenda latest-wins
                              ▼
                     score_tender(tender, pdf_text, …, bid_parameters, corrigendum_entries, pre_rows)
                              │
             ┌────────────────┼──────────────────────────────────────────────────────┐
   Stage‑0a  │ _deadline_row()                                        CLOSED ──► _result_row()
   Stage‑0b  │ exemption_context()  ── detect_company_status, detect_exemptions,
             │                         apply_startup/mse_exemption_check  (run once)
             │ early_exemption_reasons()                       REJECTED_EARLY ──► _result_row()
   Stage‑1   │ prequalification_rows() ── extract_requirements, assess_profile_requirements,
             │                            structured_checks
             │ exemption_assessment_for(context=…)  ── supersession (reuses Stage‑0 detection)
             │ classify_prequalification()                      NON_POTENTIAL ──► _result_row()
   Stage‑2   │ _stage2()  ── overlap, sectors, TF‑IDF, embeddings, score, snippets
             │ deep_analysis()                                       POTENTIAL ──► _result_row()
             └───────────────────────────────────────────────────────────────────────┘
                              │
                 _result_row(): one builder for every stage
                   stage1_summary(), gap_analysis, recommendation_for()
                              ▼
                     eligibility_results.json  (+ prequalification_counts, recommendation_counts)
                              ▼
                     Node bridge /api/eligibility  (passes rows through unchanged)
                              ▼
                     React: decide() verdict + stage / recommendation / gap UI
```

**GAIL** (`gail_matcher.py`) builds the same inputs from the GAIL crawler output and calls the same `score_tender`. Its keyword-gate row is passed in as `pre_rows=[keyword_row]`: it stays the first requirement row and counts in the classification, so a failed keyword gate makes the tender NON_POTENTIAL.

---

## 5. Early rejection rules (Stage‑0)

### 5.1 Closed bids → CLOSED

- **Source:** `bid_end_datetime` from the bid sheet, with a corrigendum extension winning. If that is missing, the listing end date is used.
- **Rule:** if that date has passed, the tender is CLOSED and nothing else runs. Closed bids get their own stage so they are not confused with eligibility failures.

### 5.2 Exemption gate → REJECTED_EARLY

A tender is rejected early only when **all** of the following hold for the Startup or the MSE beneficiary:

| Condition | Source |
|---|---|
| The company has that status | `exemption_detector.detect_company_status(profile)` (explicit `is_startup` / `is_mse`, or registrations in the profile) |
| The tender has the turnover or experience criterion | GeM bid-sheet fields when present, otherwise document text |
| The tender **explicitly denies** the relaxation (`type == "none"` **and** `denied == true`) | e.g. GeM "Startup Relaxation for Years of Experience and Turnover: **No**", "not applicable", "no relaxation" |
| The policy flag for that beneficiary is `true` | `startup_reject_without_exemption` (default `true`), `mse_reject_without_exemption` (default `false`) |

**Never rejected early:**

- relaxation wording that is missing or merely not found;
- unclear or conflicting wording;
- a partial relaxation (it is compared later, in Stage‑1);
- no PDF text;
- an MSE denial while `mse_reject_without_exemption` is `false`.

**Company is both Startup and MSE:** the existing behaviour is kept. Each beneficiary is checked on its own, and an explicit denial for either one rejects.

**Reason strings:** `"Startup exemption unavailable"` and/or `"MSE exemption unavailable"`. They appear in `prequalification.reason`, `why_non_potential` and `gap_analysis.failed`.

**One detection per tender:** `exemption_context()` runs the detector and both checks once. Stage‑1's `exemption_assessment_for(context=…)` reuses that result instead of detecting again.

---

## 6. Potential tender classification (Stage‑1)

### 6.1 Which checks run

These are the existing checks. Rows are `{category, clause, status, reason}`.

| Criterion | Category | Decides |
|---|---|---|
| Experience | `gem_minimum_experience`, `minimum_experience` | years vs `years_experience` |
| Similar work | `gem_similar_services`, `prior_similar_work` | completed projects (`Client:` entries) |
| Turnover | `gem_minimum_turnover`, `minimum_turnover` | vs `annual_turnover_inr` |
| Financial capacity, EMD / ePBG | `gem_emd`, `gem_epbg`, `earnest_money_deposit`, `performance_security` | vs `financial_capacity` / `net_worth_inr` (EMD exempt for MSE/Startup) |
| GST, ISO, CMMI | `certification_or_registration` | named certificate vs profile credentials |
| Geography, office presence | `gem_location`, `geographic_or_site_condition` | states vs `operating_regions` / `head_office` |
| Startup / MSE relaxation | `startup_exemption_*`, `mse_exemption_*` | relaxation type vs company status (with supersession) |
| Bid deadline | `gem_bid_deadline` | open / closed |
| **OEM authorization (text)**, new | `oem_authorization` | **hard** only when the tender text makes it mandatory without a condition, and the profile has none |
| **OEM authorization (GeM list)**, new | `gem_oem_authorization` | review only by default (see section 9) |
| **BEC / BCC**, new | `bec_bcc_requirement` | always *Needs verification* (no profile mapping yet) |
| **Named licences / registrations**, new | `certification_or_registration` | CERT‑In, MeitY, STQC, BIS, NABL, PSARA, electrical / labour / trade / drug licence, FSSAI, EPF, ESI, PAN, incorporation: named in the reason, always *Needs verification* |
| Mandatory clauses | review flags | "shall / must / mandatory" clauses that no check could judge |

**When the OEM authorization (text) check fails.** All three must hold:

- The clause names an OEM authorization, a manufacturer authorization, a MAF, or an authorized partner / dealer / distributor / reseller of the OEM.
- It contains *must / shall / required / mandatory / compulsory / essential*.
- It has **no** condition (*if, in case, where required, as applicable, unless, optional, either, not required*).

**What counts as holding one.** The profile has an OEM authorization when:

- a sector `software_authorizations` value is filled in (not "none / nil / not any"), **or**
- certifications, licences or custom fields mention an OEM / manufacturer authorization, a MAF or an authorized partner.

### 6.2 Classification

| Result of Stage‑1 rows (after exemption supersession) | Stage |
|---|---|
| `gem_bid_deadline` fails | CLOSED |
| Stage‑0b reasons exist | REJECTED_EARLY |
| Any row *Potentially does not meet* | **NON_POTENTIAL** |
| Only *Potentially meets* / *Needs verification* | **POTENTIAL** |

`stage1_summary()` groups the rows into distinct criteria:

- `matched_criteria`, `failed_criteria`, `needs_verification`
- `missing_information`: profile fields whose absence stopped a check; rows already met, for example by an exemption, are ignored
- `potential_score` = 100 × matched ÷ (matched + failed + needs verification)

The potential score is informational and never changes the stage.

---

## 7. Deep analysis, gap analysis and recommendation (Stage‑2)

### 7.1 Stage‑2 work (POTENTIAL only)

`_stage2()` holds the original scoring logic, unchanged:

- token overlap (0.25)
- sector heuristics (0.15)
- TF‑IDF cosine (0.30)
- MiniLM embeddings (0.30)

Weights are renormalised when a component is unavailable. Stage‑2 also produces the match level, evidence snippets and unmatched profile terms.

### 7.2 Deep analysis (`deep_analysis`, POTENTIAL only)

It is assembled from data the parser and checks already produced; no second parser runs.

| Section | Built from |
|---|---|
| `scope_of_work` | item description, item / product / similar category, quantity, contract period, consignee locations |
| `technical_requirements` | clauses of `technical_staff_or_equipment`, `certification_or_registration`, `oem_authorization` rows |
| `financial_obligations` | estimated bid value, bidder minimum turnover, EMD required / amount, ePBG % / months / **computed ePBG amount** |
| `mandatory_documents` | GeM *Document required from seller* list |
| `compliance_requirements` | MII compliance / preference, MSE preference, inspection, price break-up |
| `contract_clauses` | type of bid, evaluation method, offer validity, bid-to-RA, RA rule, arbitration, mediation, bid splitting |
| `special_conditions` | BEC / BCC and site-condition clauses, documents "Requested in ATC" |
| `hidden_mandatory_clauses` | shall / must / mandatory clauses that no check could judge (up to 15) |
| `buyer_specific_requirements` | ministry / state, department, organisation, office, ATC documents |
| `risk_factors` | no PDF text · corrigenda changed the terms · closes in < 3 days · ePBG obligation · unclear / conflicting exemption wording · OEM authorization possibly needed and none in profile · MII declaration · low text match (< 30) · 8+ criteria to verify |

### 7.3 Gap analysis (`gap_analysis`, every tender)

There are three label lists, built from the same rows (no new checks):

- ✓ **matched**: "Experience matched", "Turnover matched", "GST matched", "Bid open", "Startup turnover relaxation applies" …
- ✗ **failed**: "OEM authorization missing", "Minimum turnover not met", "Startup exemption unavailable", "Bid closed" …
- ⚠ **needs_verification**: "Similar project proof required", "Buyer-specific document verification required", "ISO 9001 verification required", "BEC / BCC requirement to verify" …

### 7.4 Final recommendation (`recommendation`, every tender)

| Value | Rule |
|---|---|
| **Strong Candidate** | POTENTIAL, suitability ≥ 60, at most 2 risk factors |
| **Proceed with Caution** | POTENTIAL, suitability ≥ 30 |
| **Manual Review Required** | POTENTIAL, suitability < 30, or no PDF text |
| **Not Recommended** | CLOSED, REJECTED_EARLY or NON_POTENTIAL |

The other fields in `recommendation`:

- `strengths`: `why_potential`, plus "Strong text match" when the score is ≥ 60.
- `risks`: `deep_analysis.risk_factors`.
- `missing_requirements`: `why_non_potential` plus `missing_information`.
- `recommended_actions`, by stage:
  - **CLOSED:** "Skip".
  - **REJECTED_EARLY:** "Skip unless the normal criteria are met".
  - **NON_POTENTIAL:** "Resolve: …" for each failed item.
  - **POTENTIAL:** "Verify: …", review corrigenda, upload the Udyam / DPIIT certificate when a relaxation is used, arrange the ePBG.
  - **Any stage:** "Complete the company profile: …" when information is missing.

---

## 8. New JSON fields

All fields are **added**. No existing field was renamed, removed or retyped.

### 8.1 Per tender (`results[]` in `eligibility_results.json` and `gail_eligibility_results.json`)

```jsonc
{
  // … every existing field, unchanged …
  "status": "potential",                          // potential | non_potential | rejected_early | closed
  "prequalification": {
    "stage": "POTENTIAL",                         // POTENTIAL | NON_POTENTIAL | REJECTED_EARLY | CLOSED
    "reason": "No hard eligibility criterion failed.",
    "failed": [{ "category": "...", "clause": "...", "reason": "..." }],
    "needs_verification": 6,                      // number of review rows
    "stage2_ran": true,
    "skipped_stages": []                          // e.g. ["token_overlap","sector_heuristics","similarity","scoring","evidence_snippets"]
  },
  "why_potential": ["Experience matched", "Turnover matched", "GST matched"],
  "why_non_potential": [],
  "stage1": {
    "stage1_status": "POTENTIAL",
    "potential_score": 66.7,
    "matched_criteria":   [{ "criterion": "Turnover matched", "categories": ["gem_minimum_turnover"], "count": 1, "clause": "..." }],
    "failed_criteria":    [],
    "needs_verification": [{ "criterion": "Buyer-specific document verification required", "categories": ["gem_documents_required"], "count": 1, "clause": "..." }],
    "missing_information": ["annual_turnover_inr: needed for 'Turnover requirement needs verification'"]
  },
  "gap_analysis": {
    "matched": ["Turnover matched"],
    "failed": [],
    "needs_verification": ["Buyer-specific document verification required"]
  },
  "deep_analysis": {                              // null unless POTENTIAL
    "scope_of_work": {}, "technical_requirements": [], "financial_obligations": {},
    "mandatory_documents": [], "compliance_requirements": {}, "contract_clauses": {},
    "special_conditions": [], "hidden_mandatory_clauses": [], "buyer_specific_requirements": {},
    "risk_factors": []
  },
  "recommendation": {
    "recommendation": "Proceed with Caution",     // Strong Candidate | Proceed with Caution | Manual Review Required | Not Recommended
    "strengths": [], "risks": [], "missing_requirements": [], "recommended_actions": []
  }
}
```

**Tenders whose Stage‑2 was skipped** keep every existing key:

- `suitability_score` is a placeholder `0.0`, so existing sorting still works.
- `match_level` is "Rejected early", "Bid closed" or "Not potential".
- `score_components` values are `null`.
- Capability, snippet and term lists are empty.
- `similarity_notes` explains the skip.

### 8.2 Report header

| Field | Meaning |
|---|---|
| `prequalification_counts` | `{POTENTIAL, NON_POTENTIAL, REJECTED_EARLY, CLOSED}` counts |
| `recommendation_counts` | counts per recommendation value |
| `prefilter_skip_stage2` | the policy value used for this run |
| `method` | now also describes the prequalification stages |

### 8.3 New requirement-row categories

`oem_authorization`, `gem_oem_authorization`, `bec_bcc_requirement`.

---

## 9. Policy configuration

`matching_policy.json` is merged over these defaults; a missing or invalid key falls back to the default.

```json
{
  "startup_reject_without_exemption": true,
  "mse_reject_without_exemption": false,
  "semantic_threshold": 0.55,
  "gail_keyword_semantic_threshold": 0.50,
  "prefilter_skip_stage2": true,
  "oem_authorization_gem_list_mandatory": false
}
```

| Key | Default | Effect |
|---|---|---|
| `startup_reject_without_exemption` | `true` | A Startup company is rejected when the Startup relaxation is absent: early when it is explicitly denied, in Stage‑1 when it is merely not found. |
| `mse_reject_without_exemption` | `false` | When `false`, an MSE without relaxation is compared against the normal criteria; there is no early MSE rejection. |
| `semantic_threshold` | `0.55` | MiniLM agreement needed to accept a rule-detected relaxation grant. |
| `gail_keyword_semantic_threshold` | `0.50` | GAIL keyword gate, semantic fallback. |
| `prefilter_skip_stage2` | `true` | `false` runs Stage‑2 for every tender, as before. Stages, labels, gap analysis and recommendation are still produced; `deep_analysis` stays POTENTIAL-only. |
| `oem_authorization_gem_list_mandatory` | `false` | `true` makes "OEM Authorization Certificate" in the GeM seller-document list a hard failure. That list usually applies to resellers, so it is review-only by default. |

---

## 10. Runtime improvements and validation

### 10.1 Method

- **Inputs.** The 477 tenders in `tender_results.json` and the 476 downloaded bid PDFs with a text layer (94 tenders with corrigenda) were extracted **once** and cached, so every run scored identical inputs.
- **Runs compared.** The **baseline** is the pre-change matcher, kept as a snapshot copy. The **new** matcher ran with `prefilter_skip_stage2` set to `false` and to `true`.
- **Comparison.** Rows were diffed field by field, and verdicts were compared with the `decide()` rule (Rejected if any row is *Potentially does not meet*).
- **Environment:**
  - Windows 11, Python 3.11.
  - MiniLM embeddings were available in the harness.
  - Windows Smart App Control blocked pandas (OCR) on this machine. No PDF needed OCR: all 476 had a text layer.
- **Scope.** Matching time only. PDF extraction and download are the same in every run.

### 10.2 Results

Run date: 2026‑11‑20. Default policy: `oem_authorization_gem_list_mandatory: false`, `mse_reject_without_exemption: false`.

**Runtime (matching only, 477 tenders)**

| Run | Time | Stage‑2 executed for | Speed-up vs baseline |
|---|---|---|---|
| Baseline (before) | 323.2 s | 477 tenders | — |
| New, `prefilter_skip_stage2: false` | 257.9 s | 477 tenders | 1.25× (one exemption detection per tender) |
| New, `prefilter_skip_stage2: true` (default) | **105.3 s** | **162 tenders** | **3.1×** (−67 %) |

**Stage statistics (identical with the prefilter on and off)**

| Stage | Tenders | Share | Average `potential_score` |
|---|---|---|---|
| POTENTIAL | 162 | 34 % | 50.8 |
| NON_POTENTIAL | 41 | 9 % | 40.4 |
| REJECTED_EARLY | 244 | 51 % | 30.1 |
| CLOSED | 30 | 6 % | 0.0 |

**Verdicts (`decide()` rule)**

| Run | Selected | Rejected |
|---|---|---|
| Baseline | 171 | 306 |
| New (prefilter on or off) | 162 | 315 |

| Comparison | Result |
|---|---|
| Prefilter on vs off | 0 verdict differences, 0 stage differences; every POTENTIAL row byte-identical |
| Baseline → new | **9 verdicts changed (Selected → Rejected), all caused only by the new OEM-authorization text rule** (`oem_authorization`: the tender text explicitly makes MAF / OEM authorization mandatory and the profile has none) |
| REJECTED_EARLY and CLOSED tenders | none of them was Selected in the baseline |
| Prefilter off vs baseline, field by field | only added rows: 17 `oem_authorization` *does not meet*, 503 `oem_authorization` and 297 `gem_oem_authorization` *Needs verification*. No existing row was changed or removed, apart from 3 `gem_bid_deadline` rows that turned closed because those bids' end times passed between the runs (real time, not code). |
| Report size | 10.0 MB before and after: skipped tenders have empty score lists, which offsets the new fields |

**Recommendations**

| Value | Tenders |
|---|---|
| Strong Candidate | 0 |
| Proceed with Caution | 0 |
| Manual Review Required | 162 (all POTENTIAL) |
| Not Recommended | 315 |

**Most common reasons for NON_POTENTIAL**

| Reason | Tenders |
|---|---|
| Startup experience relaxation not available (relaxation not stated, Stage‑1 rule) | 19 |
| OEM authorization missing | 10 |
| Minimum experience not met | 10 |
| Startup turnover relaxation not available | 7 |
| Financial capacity below ePBG | 7 |
| MSE experience relaxation not available | 4 |

**Rule variants measured during development** (same inputs):

| Variant | Selected | Verdict changes vs baseline |
|---|---|---|
| GeM seller-document list OEM = hard failure (`oem_authorization_gem_list_mandatory: true`) | 47 | 124 (119 from the GeM list alone); judged too aggressive and switched off |
| GeM list = review only, OEM text rule without MAF / authorized-partner wording | 164 | 7 |
| **Final** (GeM list review only, OEM text rule including MAF / authorized partner) | **162** | **9** |

### 10.3 What the numbers show

- **Most of the speed-up is skipped Stage‑2 work.** Sixty-six percent of tenders (315 of 477) never reach similarity and scoring. A further gain comes from running exemption detection once instead of twice.
- **Skipping never changes a verdict.** The only verdict changes come from the intended new OEM rule.
- **REJECTED_EARLY is the largest group (244).** Most GeM bids in this crawl state "Startup Relaxation …: No" while the profile is registered as a Startup. Those tenders were already Rejected before; they now stop before any expensive work.
- **Every POTENTIAL tender is "Manual Review Required".** This is not a fault of the new code:
  - The baseline scores were just as low. Every tender was "Low text match", with a range of 7.4–26.0 and none at 30 or above.
  - The recommendation thresholds reuse the existing match-level bands (≥ 60 / ≥ 30), so they cannot be reached with the current profile text.
  - Either recalibrate those thresholds, or enrich the profile's description, sectors and capabilities so that the suitability score can rise.
- **Profile gaps drive many results.** Examples: `annual_turnover_inr` is empty, `completed_projects` is "Not any", and no OEM authorization is recorded. `stage1.missing_information` and `recommended_actions` list these per tender.

### 10.4 Other checks

| Check | Result |
|---|---|
| `tests/test_exemption_detector.py` | all unit cases passed |
| Synthetic stage cases (14) | all passed: closed bid, explicit Startup denial, relaxation granted, relaxation not stated, MSE denial with the policy off, GeM-list OEM (review only), MAF mandatory, authorized partner mandatory / conditional, OEM conditional / mandatory, BEC review only, GAIL keyword gate failed / matched |
| Lazy OCR import, with `pytesseract` blocked by Smart App Control | 476 / 476 text-layer PDFs extracted, identical to the cached inputs; a blank (scanned) page → `ocr_failed_or_unavailable` without crashing; a mixed PDF keeps its text pages |
| Frontend `tsc -b` | passes |
| `tests/test_gem_bid_parser.py` | fails on this machine only because its two fixture PDFs (bids 7432740, 7339397) are not in `downloaded_pdfs/`; `gem_bid_parser.py` is unchanged |
| `gail_matcher.py`, `scripts/check_gail_matcher.py` | not run here: `gail_config.json` points to a macOS path. The `pre_rows` path is covered by the synthetic GAIL cases, and the check script was updated to pass the same `pre_rows` and `extra_texts`. |

---

## 11. Frontend changes

| File | Change |
|---|---|
| `src/api/client.ts` | Types: `PrequalStage`, `Prequalification`, `Stage1Summary`, `Stage1Criterion`, `GapAnalysis`, `DeepAnalysis`, `Recommendation`, `RecommendationLabel`; report `prequalification_counts`, `recommendation_counts`, `prefilter_skip_stage2` |
| `src/lib/decision.ts` | `STAGES`, `STAGE_LABEL`, `stageOf()`, `scoreOf()` (null when Stage‑2 was skipped). **`decide()` is unchanged.** The text report adds stage, recommendation, why lists, ✓/✗/⚠ gap lines and actions. |
| `src/components/Chip.tsx` | `StageChip` (Potential green, Not potential amber, Rejected early red, Closed grey), `RecommendationChip` |
| `src/components/StageFilter.tsx` (new) | Stage filter chips with counts (All / Potential / Not potential / Rejected early / Closed); hidden for old reports |
| `src/components/DiagnosticReport.tsx` | Decision card: stage, recommendation, "criteria matched %", gap analysis ✓ / ✗ / ⚠, risks, missing items, recommended actions, skipped steps; stage counts in the report header; stage chip per tender |
| `src/routes/Eligibility.tsx` | **Stage** and **Recommendation** columns, stage filter, stage counts in the KPI strip, **Deep analysis** card in the drawer (POTENTIAL only); the score shows "—" when Stage‑2 was skipped |
| `src/routes/GailEligibility.tsx` | Same Stage / Recommendation columns and stage filter; uses the shared drawer (Deep analysis included) |
| `src/routes/Overview.tsx` | "Avg suitability" and "Top match" use scored tenders only; "Evaluated by matcher" shows the potential count |

The Node bridge (`frontend/server/index.ts`) needed no change: it passes result rows through as stored. Styling is unchanged; new elements reuse the existing chip and card styles.

---

## 12. Backward compatibility

- **API contracts.** Every existing result and report field keeps its name, type and position. All new data is in new keys.
- **Selected / Rejected.** `decide()` is unchanged. Skipping Stage‑2 never changes a verdict: prefilter on and off produced identical verdicts and stages for all 477 tenders, and POTENTIAL rows were byte-identical. The only verdict changes (9 tenders) come from the intended new OEM-authorization text rule (section 10).
- **Older reports.** Without the new fields the UI hides the stage, recommendation, gap and deep-analysis elements and falls back to the stored score.
- **GeM and GAIL.** Both use the same `score_tender`. GAIL passes its keyword row through `pre_rows`, and the final row order is unchanged (keyword row first).
- **Off switch.** `prefilter_skip_stage2: false` restores full processing for every tender.

---

## 13. Code map

All in `eligibility_matcher.py` unless noted.

| Function | Role | Reuses |
|---|---|---|
| `score_tender(…, pre_rows=None)` | Stage orchestration | everything below |
| `_deadline_row` | Stage‑0a | existing |
| `exemption_context` | Stage‑0b: one detection per tender | `detect_company_status`, `detect_exemptions`, `apply_startup/mse_exemption_check`, `load_matching_policy` |
| `early_exemption_reasons` | Stage‑0b decision (explicit denial only) | exemption check outcomes |
| `prequalification_rows` | Stage‑1 rows | `extract_requirements`, `assess_profile_requirements`, `structured_checks` |
| `exemption_assessment_for(…, context=None)` | Supersession, reusing the Stage‑0 detection | `apply_exemption_supersession`, `_exemption_view` |
| `classify_prequalification` | CLOSED > REJECTED_EARLY > NON_POTENTIAL > POTENTIAL | — |
| `_stage2` | Similarity and scoring (original logic) | `_similarity_scores`, `snippets_for` |
| `deep_analysis` | Stage‑2 structured view | parsed bid parameters, rows, review flags |
| `stage1_summary`, `missing_information` | Grouped criteria, potential score, profile gaps | requirement rows |
| `recommendation_for` | Final recommendation | stage, Stage‑1 summary, score, risks |
| `_result_row` | The single result builder for every stage | — |
| `prequalification_summary` | Report counts (GeM and GAIL) | — |
| `profile_oem_authorizations`, `_check_oem_authorization` | OEM authorization checks | `EXTRA_CHECKS` |
| `named_requirements`, `NAMED_REQUIREMENT_ROWS` | Named licences, BEC/BCC, OEM clause extraction (own 10-row pass, so the original 40-row extraction is unchanged) | `_pattern_rows` |
| `_ocr_modules` | Lazy OCR import | `extract_pdf_text` |
| `gail_matcher.main` | Passes `pre_rows=[keyword_row]`; adds report counts | `score_tender` |

---

## 14. Limitations

- **Screening only.** This is a screening aid, not a legal eligibility decision. Every *Needs verification* item must be checked against the official bid and corrigenda.
- **Profile completeness drives the results.** For example, with `completed_projects: "Not any"` the GeM "similar services required" check fails, and an empty `annual_turnover_inr` leaves turnover unverified.
- **Startup policy is strict.** With `startup_reject_without_exemption: true`, a Startup is rejected for any tender that has a turnover or experience criterion and no Startup relaxation: early when it is explicitly denied, otherwise in Stage‑1.
- **OEM text rule wording.** It depends on wording. Conditional phrasing keeps it a review item, while unusual mandatory phrasing may be missed (it is then a review item too).
- **Not a full reading of the document.** `deep_analysis` restructures data the parser and checks already extracted; free-form scope or technical text that no pattern captures does not appear in it.
- **Thresholds are untuned.** The recommendation thresholds (60 / 30, at most 2 risks) reuse the existing match-level bands. With the current profile, no tender reaches them (section 10.3), so they need calibration against real outcomes.
