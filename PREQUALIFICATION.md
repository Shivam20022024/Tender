# Tender Prequalification Pipeline (Stage‑0 / early checks / OpenAI matching)

This document covers the prequalification and matching pipeline in `eligibility_matcher.score_tender`. GeM and GAIL tenders both use it.

**How a tender is matched today:** the cheap, exact checks run first (closed bid, Startup/MSE gate, the GAIL keyword gate, the bid-sheet criteria). A tender that survives them is compared with the company profile by an OpenAI model (`openai_matcher.py`, [section 16](#16-openai-matching-the-default-method)). The older rule-based Stage‑1 checks and the similarity score ([sections 6 and 7](#6-rule-based-matching-stage1-legacy--fallback-method)) are now the **fallback**: they match a tender only when the OpenAI API cannot be used, or fails for that tender.

It explains what existed before, what was added, the business rules, the data flow, the new JSON fields, the policy keys, the measured runtime and verdict impact, and the frontend changes.

For the rest of the system (crawler, PDF scraper, bridge, scheduler) see [README.md](README.md).

---

## Contents

1. [What existed before](#1-what-existed-before)
2. [What was introduced](#2-what-was-introduced)
3. [Business logic](#3-business-logic)
4. [Data flow](#4-data-flow)
5. [Early rejection rules (Stage‑0)](#5-early-rejection-rules-stage0)
6. [Rule-based matching (Stage‑1, legacy / fallback method)](#6-rule-based-matching-stage1-legacy--fallback-method)
7. [Deep analysis, gap analysis and recommendation (Stage‑2; the legacy score is the fallback)](#7-deep-analysis-gap-analysis-and-recommendation-stage2)
8. [New JSON fields](#8-new-json-fields)
9. [Policy configuration](#9-policy-configuration)
10. [Runtime improvements and validation](#10-runtime-improvements-and-validation)
11. [Frontend changes](#11-frontend-changes)
12. [Backward compatibility](#12-backward-compatibility)
13. [Code map](#13-code-map)
14. [Limitations](#14-limitations)
15. [Criteria coverage and tiers](#15-criteria-coverage-and-tiers)
16. [OpenAI matching (the default method)](#16-openai-matching-the-default-method)
17. [Profile facts, Stage‑0b comparison, zero rule, status basis and EMD maximum](#17-profile-facts-stage0b-comparison-zero-rule-status-basis-and-emd-maximum)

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
  ├─ GAIL keyword gate (GAIL)     service type matches none of the keywords          ──► NON_POTENTIAL   stop, no OpenAI call
  │
  ├─ Early checks (no OpenAI)     bid-sheet turnover, years of experience, EMD, ePBG, similar
  │                               services, location, with the Startup/MSE relaxation per
  │                               criterion; any "Potentially does not meet"          ──► NON_POTENTIAL   stop, no OpenAI call
  │
  └─ Matching                     the API is tried first:
                                    works   → openai_matcher.match_tender → rows (verified quotes)
                                    unusable or failed for this tender → the legacy rule-based approach
                                  then classify_prequalification → POTENTIAL / NON_POTENTIAL, deep analysis, recommendation
```

**Precedence:** CLOSED > REJECTED_EARLY > NON_POTENTIAL > POTENTIAL.

**Two rules hold everywhere:**

1. **"Needs verification" never rejects.** Missing, unclear or conflicting information always moves the tender on to the next stage.
2. **A stage other than POTENTIAL always contains at least one *Potentially does not meet* row.** So the existing Selected / Rejected rule gives the same verdict whether Stage‑2 ran or not, and only POTENTIAL tenders can be Selected.

---

## 4. Data flow

```
tender_results.json ─┐
pdf_results.json ────┼─► eligibility_matcher.main()   (the API is checked first; see section 16.1)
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
   engine    │ _resolve_engine()  ── matching_engine policy + api_probe()
             │
   OpenAI    │ _score_with_openai()
             │   GAIL keyword gate failed                      NON_POTENTIAL ──► _result_row()   (no call)
             │   structured_checks + exemption_assessment_for  NON_POTENTIAL ──► _result_row()   (early checks, no call)
             │   openai_matcher.match_tender()  ── map → reduce, quote check, guards
             │   classify_prequalification(); deep_analysis()  POTENTIAL / NON_POTENTIAL ──► _result_row()
             │                         └─ API failed for this tender ──► falls through to the legacy approach
   legacy    │ prequalification_rows() ── extract_requirements, assess_profile_requirements,
             │                            structured_checks, criteria coverage checks
             │ exemption_assessment_for(context=…)  ── supersession (reuses Stage‑0 detection)
             │ classify_prequalification(); _stage2()  ── TF‑IDF, embeddings, score   ──► _result_row()
             └───────────────────────────────────────────────────────────────────────┘
                              │
                 _result_row(): one builder for every path
                   stage1_summary(), gap_analysis, recommendation_for()
                              ▼
                     eligibility_results.json  (+ prequalification_counts, recommendation_counts,
                                                matching_engine_summary / matching_engine_fallback)
                              ▼
                     Node bridge /api/eligibility  (passes rows through unchanged)
                              ▼
                     React: decide() verdict + stage / recommendation / tier / gap UI
```

**GAIL** (`gail_matcher.py`) builds the same inputs from the GAIL crawler output and calls the same `score_tender`. Its keyword-gate row is passed in as `pre_rows=[keyword_row]`: it stays the first requirement row and counts in the classification, so a failed keyword gate makes the tender NON_POTENTIAL.

---

## 5. Early rejection rules (Stage‑0)

### 5.1 Closed bids → CLOSED

- **Source:** `bid_end_datetime` from the bid sheet, with a corrigendum extension winning. If that is missing, the listing end date is used.
- **Rule:** if that date has passed, the tender is CLOSED and nothing else runs. Closed bids get their own stage so they are not confused with eligibility failures.

### 5.2 Exemption gate → REJECTED_EARLY

> **Superseded by [section 17](#17-profile-facts-stage0b-comparison-zero-rule-status-basis-and-emd-maximum).** An explicit denial no longer rejects by itself; Stage‑0b compares the profile with the requirement. The text below describes the previous rule.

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

## 6. Rule-based matching (Stage‑1, legacy / fallback method)

> **Status:** this is the original matching method. Since the OpenAI engine became the default ([section 16](#16-openai-matching-the-default-method)) it runs only as the fallback, or when `matching_engine` is set to `legacy`. Its checks are unchanged; the bid-sheet checks (`structured_checks`) and the Startup/MSE supersession also still run as the early checks before OpenAI.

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

> **Status:** `deep_analysis`, the gap analysis and the recommendation are used by both methods. The similarity score in 7.1 is the legacy method's; with OpenAI the score is the model's `fit_score` (section 16.3).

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

The keys for the OpenAI engine (`matching_engine`, `openai_model`, `openai_chunk_tokens`, `openai_max_chunks_per_tender`, `openai_max_concurrency`) are listed in [section 16.8](#16-openai-matching-the-default-method).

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
| `startup_reject_without_exemption` | `true` (**no effect since section 17**) | A Startup company is rejected when the Startup relaxation is absent: early when it is explicitly denied, in Stage‑1 when it is merely not found. |
| `mse_reject_without_exemption` | `false` (**no effect since section 17**) | When `false`, an MSE without relaxation is compared against the normal criteria; there is no early MSE rejection. |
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

---

## 15. Criteria coverage and tiers

This section covers two additions. Every requirement row now carries a **tier**, and Stage‑1 checks six criteria the earlier checks did not look at. Stage‑0 (CLOSED, REJECTED_EARLY), `classify_prequalification`, `decide()` and the GAIL keyword gate are unchanged, and no existing row changed its category, clause, status or reason.

### 15.1 Tiers

Each row in `potential_requirements` has a `criterion_tier`, added in one place (`_with_tier`, called from `_result_row`). The tier depends only on the row's category and status, never on the company or the tender, and it never changes the status.

| Tier | Meaning | Examples |
|---|---|---|
| `early_rejection` | Knock-out that no document can fix | A failing `gem_bid_deadline`, `startup_exemption_*` / `mse_exemption_*`, `restricted_participation`, `scope_match` or `manufacturer_only` row |
| `mandatory` | Must be met; documents or actions can satisfy it | Experience, turnover, similar work, EMD / ePBG / performance security, OEM authorization, location, certifications, `experience_client_type`, `mandatory_compliance`, the GAIL keyword gate |
| `potential` | Could pass if the company provides, changes or proves something | A mandatory row that is "Needs verification" only because a profile field is missing; `gem_past_performance`, `gem_oem_turnover`, `bec_bcc_requirement`, `technical_staff_or_equipment`, unclear `policy_applicability` |
| `benefit` | Never rejects | `gem_mse_purchase_preference`, EMD not required or waived, a policy benefit that applies to the company |

An unknown category is `mandatory` when it fails and `potential` otherwise. `gap_analysis.by_tier` groups the existing `gap_analysis` labels by tier: early rejection, mandatory and potential list what is still open (failed or needs verification), and benefit lists every benefit.

### 15.2 New Stage‑1 checks

They run after `structured_checks` (`criteria_coverage_rows`), each in its own try/except; an error produces one *Needs verification* row. Each quotes the tender text with its page ("bid document p.N", or "corrigendum").

| Category | What it detects | Hard failure only when |
|---|---|---|
| `restricted_participation` | Invitation-only / limited / enlisted-vendor bidding ("only those suppliers who are intimated …", "bids from any other supplier shall not be considered", "only registered vendors of <org>") | The clause is explicit and the profile shows no enlistment with the named organisation. "Limited tender" alone, or "registered on GeM", is *Needs verification*. |
| `scope_match` | The tender's item and category text against the company's capability phrases (description, sectors, sector details): a phrase hit, then MiniLM similarity against `scope_match_low` / `scope_match_high` | Similarity ≤ `scope_match_low` **and** `scope_mismatch_rejects` is true (default false, not yet calibrated). |
| `manufacturer_only` | "Only OEMs are eligible", "bidder must be the manufacturer", "resellers / dealers not allowed" | The restriction is explicit and unconditional and the profile shows no manufacturing evidence. A list of alternatives ("manufacturer / authorized dealer / trader") and the MSE purchase-preference wording are not restrictions. |
| `experience_client_type` | Experience must be with Central / State Govt or PSU clients | Never. Compared with the `Client:` entries of `completed_projects`. |
| `policy_applicability` | "Applicable / Not applicable" lines and tables (PPP‑MII, MSE preference, DPIIT, Startup provisions, EMD, Integrity Pact, tender fee) | Never. A tick-box whose mark is not in the extracted text is *Needs verification* ("check page N visually"). These rows are informational and never feed Stage‑0. |
| `mandatory_compliance` | Land-border, non-blacklisting, Integrity Pact (unless not applicable), zero deviation, GST updated on GeM, F‑6 letter, labour laws, toll-free number, bid validity, contract period, "rejected if a certificate is not uploaded" | Never. *Needs verification*, except a GSTIN in the profile marks the GST item *Potentially meets*. |

`policy_applicability_conflict` is added when a Startup provisions row reads Applicable but Stage‑0b concluded the Startup relaxation is unavailable. It can only appear with `prefilter_skip_stage2: false`, because a REJECTED_EARLY tender otherwise returns before Stage‑1.

### 15.3 Policy keys (`matching_policy.json`)

| Key | Default | Effect when changed |
|---|---|---|
| `restricted_participation_rejects` | `true` | `false`: the row is *Needs verification* |
| `manufacturer_only_rejects` | `true` | `false`: the row is *Needs verification* |
| `scope_mismatch_rejects` | `false` | `true`: a low-similarity scope mismatch rejects (calibrate the two thresholds first) |
| `scope_match_high` | `0.55` | Similarity at or above this is *Potentially meets* |
| `scope_match_low` | `0.30` | Similarity at or below this is a mismatch; in between is *Needs verification* |

### 15.4 Frontend

The tender drawer and the Diagnostic report group rows under "Early rejection", "Mandatory to pass", "Potential — provide or verify" and "Benefits", and show a "Mandatory: n open" chip next to the Stage chip. Reports without `criterion_tier` render exactly as before.

### 15.5 Limits

- `scope_match` thresholds are the initial values and are not calibrated; the rejection stays off.
- The semantic part of `scope_match` needs `sentence-transformers`; without it only a capability-phrase hit can decide, otherwise the row is *Needs verification*.
- Page numbers come from "Page n of N" footers (GAIL) or `--- PAGE n ---` markers; a document with neither is quoted without a page.

---

## 16. OpenAI matching (the default method)

`openai_matcher.match_tender` compares one tender with the company profile and returns requirement rows in the shape the rest of the program already uses. It replaces the rule-based Stage‑1 checks and the Stage‑2 score for tenders that survive Stage‑0, the GAIL keyword gate and the early checks. It never decides the stage or the verdict: its rows go to `classify_prequalification` and `decide()`, which are unchanged (any *Potentially does not meet* row means NON_POTENTIAL and Rejected).

### 16.1 When it runs, and the fallback

- `matching_engine` is `"openai"` by default. The API is checked **first**: a key must exist and the API must accept it and the model (one model lookup, no tokens, remembered for 10 minutes).
- If the API works, the tender is matched by OpenAI.
- If the API cannot be used (no key, the packages are missing, the key is refused, no network), the run continues with the **legacy** rule-based approach and everything after it runs as before. A notice names the reason once per run, each affected row carries `matching_engine: {name: "legacy", fallback: <reason>}`, and the report gets `matching_engine_fallback`.
- If a call fails for one tender after its retries, only that tender falls back to the legacy approach.
- `matching_engine: "legacy"` forces the old approach and never touches the API.
- CLOSED, REJECTED_EARLY, a failed GAIL keyword gate and an early-check failure end the tender **before** any call.

### 16.2 What is sent

1. The **redacted company profile**: the flat fields the matcher already uses, plus from `company_profile_v1` only the business description, products and capabilities, regions, recognition statuses and the **usable** financials, credentials and projects.
2. The **company status** (Startup / MSE, each with its basis and the onboarding mode; the policy flags are no longer sent) and the **Stage‑0 exemption detection** summary (per beneficiary and criterion: complete / partial / none / unknown, with the quote).
3. The structured **bid parameters** (`gem_bid_parser`, corrigenda already merged; the `gail_*` fields for GAIL) with their sources.
4. The **criteria already checked** by the early rules (`already_checked`), so the model does not repeat them.
5. The **document text**. Text up to about one chunk (`openai_chunk_tokens`, 12,000 tokens) is sent whole. Longer text is split page-aware (keeping `--- PAGE n ---` and `Page n of N` markers): an **extraction** call per chunk lists every eligibility, financial, compliance, restriction, scope and policy-applicability condition with a verbatim quote, then one **reduce** call compares the conditions with the profile. At most `openai_max_chunks_per_tender` (25) chunks are read; corrigenda and GAIL extra texts are read first, and a *Needs verification* row names any pages that were skipped.

### 16.3 What comes back

Each row has `category`, `clause`, `status`, `reason` (the shape the UI already shows) plus `quote`, `page`, `source` (`bid_sheet`, `bid_text`, `corrigendum`, `gail_document`, `listing`) and the model's tier as `llm_tier`. The row's `criterion_tier` is recomputed from category and status like for every method. The model also returns `fit_score` (0–100, used as `suitability_score`), matched capabilities and a short summary. Categories reuse the existing names (`minimum_turnover`, `minimum_experience`, `prior_similar_work`, `earnest_money_deposit`, `performance_security`, `certification_or_registration`, `oem_authorization`, …) plus `startup_relaxation`, `mse_relaxation`, `restricted_participation`, `scope_match`, `manufacturer_only`, `experience_client_type`, `policy_applicability`, `mandatory_compliance` and `other_condition`.

### 16.4 Rules the model follows (system prompt)

- *Potentially does not meet* only when the tender condition is explicit and unconditional **and** the profile clearly lacks or contradicts it. Missing, unclear, conditional or conflicting information is *Needs verification*, which never rejects.
- **Missing profile data is never a failure** (no years of experience, no GST number, "history not established"). A rejection needs a contradicting value or an explicit "none".
- Rows about applicability, benefits or obligations (`policy_applicability`, `mandatory_compliance`, `experience_client_type`) never reject.
- A requirement that can be met in several ways ("the bidder **or the OEM**", "manufacturer / authorized dealer") is not unconditional.
- **Startup / MSE relaxation:** rows only for a status the company holds, one per criterion the tender has; complete relaxation means the criterion is waived, partial is compared with the relaxed value, none is a failure only if the policy flag is on; the quote must be the tender's own wording for that status.
- Applicability tables and tick-boxes decide applicability; unreadable boxes are *Needs verification*.
- Not bidder criteria: a bank's net worth, "turnover" in tax clauses, "start-up" meaning commissioning, blank form templates, the standard MSE-preference wording about OEMs and resellers.
- `scope_match` fails only for goods or services from a sector unrelated to the profile; software, licences, IT hardware and IT support are in scope for an IT company.
- Corrigenda override the original text. Nothing is invented.

### 16.5 Safety checks in code

After the model answers, every row is checked: the **quote** must occur in the source text (difflib ratio ≥ 0.90, numbers must match; an ellipsis-joined quote needs every fragment to occur) or the row becomes *Needs verification* with the prefix "Quote not found in the document"; invalid category, status or tier values fall back to `other_condition` / *Needs verification*; and guards only ever move a row **towards** *Needs verification* (never create a pass or a rejection): a Startup/MSE rejection needs the status and the policy flag; a rejection that conflicts with a complete relaxation found by Stage‑0 is downgraded; a rejection on experience, turnover, certificates, EMD, similar work, location or staff needs a profile value to compare; `policy_applicability`, `mandatory_compliance`, `experience_client_type` and `bec_bcc_requirement` rows cannot reject; MSE-preference text and alternative-role lists are never `manufacturer_only`; a scope rejection is downgraded when the item name belongs to a sector the profile lists; rows for criteria the early checks already judged are dropped.

### 16.6 Cache, retries, concurrency

- Answers are cached in `.cache/openai/<sha256>.json` (the key covers the model, the prompt version and every input). The cache stores the parsed answer and the token usage, **never the API key**. A repeat run with identical inputs makes no call (`matching_engine.cached: true`). `.cache/` is git-ignored.
- 429, 5xx and timeouts are retried up to 3 times with exponential backoff. After that the tender falls back (16.1); the run never stops. Error messages are scrubbed of anything key-shaped.
- Calls run with up to `openai_max_concurrency` workers inside a tender (and `openai_matcher.match_many` for several tenders). The two matcher scripts process tenders one after another.

### 16.7 Result keys (new keys only; nothing existing changed)

- Per tender: `matching_engine` (engine name, model, `calls`, `input_tokens`, `output_tokens`, `seconds`, `cached`, `truncated`, `errors`, or `skipped` / `fallback`); requirement rows additionally carry `quote`, `page`, `source`, `llm_tier`; `score_components.engine` and `llm_fit_score`.
- Report: `matching_engine_summary` (tenders matched and skipped, calls, tokens, seconds, cached, errors, truncated) and `matching_engine_fallback` (how many tenders used the legacy approach and why).

### 16.8 Policy keys (`matching_policy.json`)

| Key | Default | Meaning |
|---|---|---|
| `matching_engine` | `openai` | `openai` (API first, legacy as fallback) or `legacy` (always the rule-based approach) |
| `openai_model` | `gpt-4.1-mini-2025-04-14` | Model; the environment variable `TENDERCRAWL_MATCH_MODEL` overrides it |
| `openai_chunk_tokens` | `12000` | Size of a text chunk (about 4 characters per token) |
| `openai_max_chunks_per_tender` | `25` | Chunks read per tender; the rest is reported as skipped |
| `openai_max_concurrency` | `4` | Parallel calls inside a tender |

The keys also work without being in the file, through the defaults, so an existing `runtime/integration/app/matching_policy.json` keeps working.

### 16.9 Key and model setup

- Install into the app Python (the versions pinned in `requirements-onboarding.txt`): `pip install openai==2.54.0 pydantic==2.14.3 python-dotenv==1.2.4`.
- Put `OPENAI_API_KEY=...` in `.env` next to `openai_matcher.py`, or point `COMPANY_ENV_FILE` at another env file, or set the `OPENAI_API_KEY` environment variable (the env file wins). For the runtime copy in `runtime/integration/app`, set `COMPANY_ENV_FILE`, otherwise that copy falls back to the legacy approach.
- The key is never printed, logged, cached or written to a result file.

### 16.10 Privacy and redaction

The tender text and the company profile are sent to OpenAI (`store=False`). Before sending, the profile is redacted: registration, PAN, GSTIN, CIN, e-mail, phone and website values, the identity numbers and the recognition / credential / project reference numbers and evidence are removed, and identifiers inside free text are replaced (`[PAN]`, `[GSTIN]`, `[email]`, `[phone]`). A single `gstin_present` flag is kept so GST requirements can still be judged. Tender documents are public and are sent as they are.

### 16.11 Measured behaviour

On the real data of this project (Novalantis profile, GeM and GAIL, 65 calls): about 15,000 input and 1,600 output tokens and 9 seconds per tender that reaches OpenAI, against about 0.15 seconds for the rule-based approach. A cached repeat takes about a second. The GAIL keyword gate means few GAIL tenders reach OpenAI. The OpenAI method rejected 21 of 384 tenders that the rule-based method accepted and never accepted one it rejected; the guards in 16.5 were added after reading those rejections.

### 16.12 Limits

- A model answer can change when the prompt or the model changes; the prompt version is part of the cache key.
- About 46% of the model's rows were downgraded by the quote check in the first comparison run; the guards in 16.5 reduced this, but quotes the model rewrites still become *Needs verification*.
- Scope judgement is still the least consistent part; `scope_mismatch_rejects` from section 15 applies only to the rule-based method.
- The page number of a quote is only reliable when the text carries page markers (GAIL does; GeM bid text does not).

---

## 17. Profile facts, Stage‑0b comparison, zero rule, status basis and EMD maximum

This section replaces the blanket "Startup / MSE without a relaxation is rejected" rule of section 5.2 and the policy-flag guards of section 16. Nothing else about the stages, their order or their names changed.

### 17.1 Profile facts that reach the matcher

`company_profile.projection()` now returns, next to the old fields: `annual_turnover_inr` (average of the latest up to three **consecutive** usable INR financial years, with `turnover_financial_years`, `turnover_years_used` and a note when fewer than three), `net_worth_inr` (latest usable INR record), `max_emd_inr` (the "Maximum Acceptable EMD" preference; `0` means a zero EMD is the most accepted), `years_experience` with `years_experience_source` (the stated years, else whole years since the incorporation date), `onboarding_mode`, and separate `startup_status` / `mse_status` objects `{is, basis, number, category, note}`. `company_profile.facts_from_saved(profile)` computes these from a saved `company_profile.json` (its `company_profile_v1` block, including the mode and the preferences); `score_tender` overlays them on the profile at its start, so older saved files work without a re-save.

**Status basis.** Startup = the `startup` recognition is `yes` or the onboarding mode is `Startup`. MSE = the `msme` recognition is `yes` with category Micro or Small (or none), or the mode is `MSME`. A Medium category is never an MSE. `Experienced Company` is neither unless a recognition says yes. The basis is `document-verified` (a reviewed, document-supported recognition with a number), `self-declared in profile`, or `onboarding mode`; for the last two every row and report adds "upload DPIIT / Udyam proof with the bid".

### 17.2 Stage‑0b: the profile is compared with the requirement

Startup and MSE are detected, compared and reported separately. For each criterion the tender states with a number in its bid sheet (turnover, years of experience):

| Tender offers (for this criterion) | Company is | Result |
|---|---|---|
| Startup exemption, complete | Startup | Waived |
| Startup exemption, partial | Startup | Profile compared with the relaxed Startup value |
| MSE exemption, complete | MSE (Micro / Small) | Waived |
| MSE exemption, partial | MSE | Profile compared with the relaxed MSE value |
| Startup exemption only | MSE only | No exemption applies: full requirement |
| MSE exemption only | Startup only | No exemption applies: full requirement |
| Both offered | Both | The more favourable one (complete beats partial, then the lower value); both findings are recorded |
| None, or explicitly denied | anyone | Full requirement |
| No such criterion | anyone | Nothing to check |

A failed comparison is **REJECTED_EARLY** (rows `stage0b_turnover` / `stage0b_experience`, reason e.g. "Turnover ₹0 (treated as ₹0 because turnover is not in the company profile) < required ₹75,00,000; no Startup/MSE relaxation applies (…company: Experienced Company; neither Startup nor MSE)"). A passing comparison lets the tender continue. Unclear or unreadable relaxation wording never rejects. `exemption_assessment` gains `onboarding_mode`, `early_comparison` and, per beneficiary, `applies` and per criterion `required_value`, `compared_value` and `basis`. A tender whose document states no numeric requirement in a bid sheet has nothing to compare here; its turnover, experience and EMD are judged by the later checks and by OpenAI. A rejected-early tender also lists the other bid-sheet comparisons (EMD, ePBG, …) as `informational` rows; they never change its stage or reason.

### 17.3 The zero rule

A **missing turnover counts as ₹0 and a missing number of years of experience as 0**, in Stage‑0b, in the structured `gem_minimum_turnover` / `gem_minimum_experience` rows, in the regex `minimum_turnover` / `minimum_experience` rows, in the relaxed-value comparison and in the OpenAI payload (`annual_turnover_inr: 0`, `turnover_source: "not provided — treated as 0"`, and the same for years). The reason always says it was treated as 0 because the value is not in the company profile. Every other missing value (net worth, EMD limit, certificates, …) stays *Needs verification*.

### 17.4 EMD against the maximum

If an MSE or Startup EMD exemption applies, the EMD row is *meets* as before. Otherwise, when `max_emd_inr` is set, an EMD above it is *Potentially does not meet* ("EMD ₹7,60,000 exceeds the company's maximum acceptable EMD ₹5,00,000") and an EMD at or below it *meets*; with no maximum the old financial-capacity comparison runs. The ePBG / performance-security logic is unchanged.

### 17.5 OpenAI: facts, precedence, no duplication

The payload carries the facts of 17.1 (turnover with the years used, net worth, `max_emd_inr`, years with their source, the usable projects with quantity, unit, completion date and scope, and `company_status_detail` with the bases and the mode); the policy flags are not sent. A model rejection on a *Startup / MSE relaxation* row is always downgraded (the full criterion is judged on its own turnover / experience row). **Exact rules win**: for turnover, experience, EMD and ePBG a model row is not added when an exact rule already decided the criterion, so a criterion never appears twice and a model "meets" can never override an exact failure; only a model *failure* against an exact *meets* is kept, as a visible disagreement. For a tender with no exact rule on a criterion (text-only tenders) the model's row is used. The prompt version is `2026-11-24.6`, so earlier cached answers are not reused.

### 17.6 Policy keys with no effect

`startup_reject_without_exemption` and `mse_reject_without_exemption` stay in `matching_policy.json` but have no effect any more.

### 17.7 Extraction and the report

The onboarding extraction fills the recognition, category, years and incorporation date from DPIIT / Udyam certificates and years-in-business statements, and suggests a mode (Startup for DPIIT, MSME for Micro / Small Udyam, otherwise Experienced Company); the user can change it before saving. A capital `I` stuck to Indian-grouped digits (`I2,00,00,000`) is read as ₹, "Indian Rupees" is accepted, and a financial record whose source says assumed, fictional, **illustrative**, simulated or unverified stays unusable. The tender report prints each status with its basis and the onboarding mode.
