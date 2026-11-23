# TenderCrawl: Separate Startup and MSE Exemption-First Checks (GeM + GAIL), plus a GAIL Keyword Gate (Phased)

You are working in the existing **TenderCrawl** project. It contains:
- the GeM crawler, `pdf_scrapper.py` with corrigenda, and `eligibility_matcher.py` with `gem_bid_parser.py` bid parameters and `gem_*` structured checks;
- the GAIL integration: `gail_matcher.py`, which calls the same `score_tender`, plus the `/api/gail/*` bridge routes and the GAIL pages.

The GAIL crawler lives in a **separate folder**, configured in `gail_config.json`.

## What must change (the only behaviour changes in this whole prompt)

### A. Exemption-first matching, for GeM and GAIL, with SEPARATE Startup and MSE checks
Before turnover or years of experience are compared, the matcher must run **two independent checks**. Each one has its own detection, its own company status, its own result rows and its own decision. **They never borrow from each other.** An MSE exemption never satisfies the Startup check, and a Startup exemption never satisfies the MSE check.

**Check 1: Startup exemption check**
1. Semantically detect whether the tender gives a **Startup** exemption or relaxation of **turnover** and/or **years of experience**. Search the structured bid parameters, the document text, the corrigendum text, and GAIL's extracted-information JSON.
2. Check the company profile: **is the company a Startup?** (DPIIT / startup registration only.)
3. Decide per criterion (turnover and experience separately):

| Tender's **Startup** exemption | Company is a Startup | Result |
|---|---|---|
| Yes, Complete | Yes | `startup_exemption_<scope>` = `Potentially meets`. That criterion is **ignored** for matching. |
| Yes, Partial (relaxed values) | Yes | Compare the company's values with the **relaxed Startup values** → meets / does not meet / `Needs verification` (profile value missing) |
| No / not applicable | Yes | `Potentially does not meet` → **tender Rejected**, reason "Startup profile: tender gives no Startup relaxation for <scope>". This is controlled by `startup_reject_without_exemption` (default `true`). |
| any | No | Check not applicable. No Startup row except the summary. |

**Check 2: MSE (MSME) exemption check**
1. Semantically detect whether the tender gives an **MSE** exemption or relaxation of turnover and/or years of experience.
2. Check the company profile: **is the company an MSE?** Micro/Small via Udyam/NSIC/MSME registration. "Medium" enterprise alone does **not** count.
3. Decide per criterion:

| Tender's **MSE** exemption | Company is an MSE | Result |
|---|---|---|
| Yes, Complete | Yes | `mse_exemption_<scope>` = `Potentially meets`. That criterion is ignored for matching. |
| Yes, Partial | Yes | Compare with the **relaxed MSE values** → meets / does not meet / `Needs verification` |
| No / not applicable | Yes | Controlled by a **separate** flag `mse_reject_without_exemption` (default **`false`**). If false → `mse_exemption_<scope>` = `Needs verification` ("no MSE relaxation, normal criterion applies") and the **normal comparison** decides. If true → `Potentially does not meet`. |
| any | No | Check not applicable. No MSE row except the summary. |

**How the two checks combine with the original criterion rows** (turnover: `gem_minimum_turnover` + regex `minimum_turnover`; experience: `gem_minimum_experience`, `gem_similar_services` + regex `minimum_experience`, `prior_similar_work`):
- If **either** check gives the company a **Complete** exemption for a scope, the original rows of that scope become `Potentially meets`, "superseded by <Startup|MSE> exemption check", with `original_status` kept. The criterion is ignored.
- Otherwise, if either check gives a **Partial** exemption, the original rows of that scope become `Needs verification`, "superseded by <Startup|MSE> partial relaxation check". The decision comes from the check's own relaxed comparison row.
- Otherwise the original rows stay as they are (the normal comparison).
- **The check rows themselves always count.** So a startup company with no Startup exemption is **Rejected** even if the tender has an MSE exemption: the MSE check may make the criterion rows pass, but the `startup_exemption_<scope>` row still says `Potentially does not meet`. This is intended; the checks are separate.
- A tender with **no** turnover/experience criterion gets no check rows for that scope and is never rejected by these checks.

### B. GAIL only: keyword gate on the service type, then profile matching
After GAIL extraction, and **before** profile matching, each GAIL tender's service/product type is matched against the **same keyword list GeM uses**: the `keywords` array in TenderCrawl's `scheduler_config.json` (edited on the Schedule page; read-only here).
- **Match:** a `gail_keyword_match` row = `Potentially meets`, then profile matching continues as normal.
- **No match:** a `gail_keyword_match` row = `Potentially does not meet` ("service type does not match keywords: …") → **tender Rejected**, regardless of the profile result.
- GeM is **not** affected. GeM tenders already come from a keyword search.

### C. New config file `matching_policy.json`
```json
{
  "startup_reject_without_exemption": true,
  "mse_reject_without_exemption": false,
  "semantic_threshold": 0.55,
  "gail_keyword_semantic_threshold": 0.50
}
```

---

## 0. GLOBAL RULES (apply to every phase, no exceptions)

### 0.1 Phase by phase
- Do one phase at a time.
- At the end of each phase:
  - run the acceptance checks;
  - show me the **full diff** of every changed file, a list of every created file, and the check output;
  - then **STOP and wait for my "approved, go to next phase"**.
- Never start the next phase on your own. Never combine phases.

### 0.2 Never modify
| File / area | Rule |
|---|---|
| **The GAIL folder** (all code, config including its `config/keywords.json`, `.venv`, `output/`) | Read-only. Never edit, add or delete files there |
| `tender_scrapper.py`, `pdf_scrapper.py`, `gem_corrigendum.py`, `scheduler.py`, `scheduler_config.json` (read-only: keywords are only read), `dashboard.py`, backups, `inspect_*`, `test_gem_*` | Not touched |
| `company_profile.json`, `tender_results.json`, `pdf_results.json`, `downloaded_pdfs/`, `gail_config.json` | Not touched. Result JSONs only change by running the matchers |
| `gem_bid_parser.py` | Not touched. You may **import** from it |
| `frontend/server/index.ts` | Not touched (no new endpoints are needed) |
| `frontend/src/lib/decision.ts` | Not touched. The Selected/Rejected rule stays "any `Potentially does not meet` row → Rejected" |
| All frontend files except the additions named in Phase 4 | Not touched |

### 0.3 Never change
- **The suitability score.** That covers its formula, weights, inputs and every scoring helper. `suitability_score`, `score_components`, `match_level`, `matched_capabilities` and `evidence_snippets` must be **identical** before and after, for GeM and GAIL.
- **Every check unrelated to turnover/experience** stays exactly as it is: EMD (including its existing EMD exemption), ePBG, past performance, documents, location, deadline, MSE purchase preference, MII, and the other regex categories.
- **Existing JSON keys** stay; only new keys are added.
- **No new dependencies.** Semantic matching reuses the sentence-transformers model the matcher already loads. Reuse its loader; don't load a second copy. If the model isn't available, fall back to the rule-based methods below.
- **No refactors, renames or formatting passes.** Anything else goes in a "Suggestions (not done)" list.
- Python 3.9 compatible. **Do not commit or push to git.**
- After each phase, run `git diff --stat` and confirm only the files allowed for that phase changed. Also confirm the GAIL folder file hashes are unchanged.

---

## PHASE 0: Reconnaissance (read-only, no file changes)

1. Read the current `eligibility_matcher.py`, `gail_matcher.py`, `gem_bid_parser.py`, `frontend/src/routes/Eligibility.tsx` and `frontend/src/routes/GailEligibility.tsx`.
2. Report where each of these lives today (function name and line numbers):
   - company MSE/Startup detection;
   - the exemption branches inside the `gem_minimum_turnover`, `gem_minimum_experience` and `gem_similar_services` checks;
   - the old "conflict rule";
   - where `structured_checks` is called in `score_tender`;
   - where `gail_matcher.py` builds the tender dict and calls `score_tender`.
3. Save baselines **outside the repo**: copy `eligibility_results.json` and `gail_eligibility_results.json` to a temp folder.
4. Collect at least 25 real exemption-related sentences from the GeM bid texts, the GAIL `output/extracted_text/**` files and `tender_intelligence_candidates.json`.
   - Cover sentences that grant, deny, or only mention exemptions, sentences covering **Startup only**, **MSE only** and **both**, and EMD-only exemptions.
   - For each one, record the source, the sentence, and a human label: beneficiary (startup / mse / both), scope, type, polarity.
5. **Check the GeM boilerplate.** Check whether notes like "If the bidder is a DPIIT registered Startup, the bidder shall be relaxed from … Experience Criteria" also appear in bids whose `Startup Relaxation…` field is `No`. Do the same for the MSE note. Report counts.
6. **GAIL service-type fields.** Print the distinct values of `Tender Type`, `Tender Category` and `Product Category` across `gail_tender_details.json`, and the current `keywords` from `scheduler_config.json`.

**STOP. Wait for approval.**

---

## PHASE 1: Exemption detector module (new files only)

**Allowed to create:** `exemption_detector.py`, `matching_policy.json`, `tests/test_exemption_detector.py` (or `scripts/check_exemption_detector.py`).
**Allowed to modify:** nothing.

`exemption_detector.py` is a pure library: no file writes, and no network apart from the existing local model.

### 1.1 Public functions
```python
detect_company_status(profile) -> {
  "startup": {"is": bool, "evidence": [str]},
  "mse":     {"is": bool, "evidence": [str], "notes": [str]}
}
detect_exemptions(bid_parameters, texts, model=None, threshold=0.55) -> {
  "startup": {"turnover": ScopeResult, "experience": ScopeResult},
  "mse":     {"turnover": ScopeResult, "experience": ScopeResult},
  "criteria_present": {"turnover": bool, "experience": bool},
  "conflicts": [...],
  "method": "structured+semantic | structured+rules | rules"
}
# ScopeResult = {"type": "complete|partial|none|unknown", "relaxed_turnover_inr": number|null,
#                "relaxed_experience_years": number|null, "evidence": [{sentence, source, similarity, polarity}],
#                "source": str|null, "confidence": float}
```
- `texts` is a list of `{"text", "source", "is_corrigendum", "date"}`.
- **Startup and MSE are detected and stored separately.** A sentence is attached to a beneficiary only if it names that beneficiary. A sentence naming both updates both, each with its own copy of the evidence. Never copy a result from one beneficiary to the other.

### 1.2 Company status
- **Search these fields:** `licenses_approvals`, `certifications`, `tax_registrations`, `custom_fields_text`, `custom_fields`, `description`, `legal_entity_type`. Honour optional explicit keys `is_startup` / `is_mse` if they exist; don't add them anywhere.
- **Startup:** `startup|start-up|start up|DPIIT`. **MSE:** `MSME|MSE|Udyam|NSIC|micro enterprise|small enterprise`.
- **Negation:** "not a startup", "not MSME", "no MSME registration" → false.
- **Medium enterprise:** "medium enterprise" alone → MSE false, with a note.
- The current profile (`"MSME REGISTERED,\nSTARTUP REGISTERED"`) → startup true, mse true. Each is decided separately.

### 1.3 Exemption detection: three layers, in this priority (run separately for Startup and MSE)
1. **Corrigendum statements** (structured or text), applied **latest last**. They override older sources for that beneficiary and scope.
2. **Structured GeM fields** from `bid_parameters`:
   - Startup check: only `startup_relaxation`, `startup_relaxation_turnover`, `startup_relaxation_experience`.
   - MSE check: only the three `mse_relaxation*` fields.
   - The parsed `{granted, type, relaxed_experience_years, relaxed_turnover_inr}` maps directly: combined field → both scopes, specific field → that scope.
   - For GeM-format documents these are **authoritative over body text**. Per the Phase 0 finding, boilerplate notes must not turn a structured `No` into a `Yes`.
3. **Semantic text detection**, for documents without structured fields (most GAIL NIT / tender documents) and for corrigendum / ATC text:
   - **Candidates.** Split into sentences, merge wrapped lines, skip `--- PAGE N ---`. Keep sentences that mention a beneficiary **and** a scope or exemption word:
     - Startup beneficiary words: `startup`, `start-up`, `DPIIT`.
     - MSE beneficiary words: `MSE`, `MSME`, `micro and small`, `Udyam`, `NSIC`.
     - Scope or exemption words: `turnover`, `experience`, `eligibility criteria`, `qualifying criteria`, `PQC`, `prior`, `relax`, `exempt`, `waive`, `relaxation`.
   - **Semantic.** Embed each candidate with the existing MiniLM model and compare it by cosine with the positive and negative template sets. A **grant** needs best positive ≥ `semantic_threshold`, above the best negative, **and** agreement from the rule check. A **denial** is when the negative side wins. Anything else is a mention and is ignored.
   - **Rule check** (always applied; it is the whole method when there is no model):
     - Negation in the same sentence (`not`, `no`, `shall not`, `will not`, `not applicable`, `not eligible`, `not be given`, `without any relaxation`, `no exemption`, `no relaxation`, `withdrawn`) → denial.
     - Otherwise `relaxed from`, `exempted from`, `exemption from`, `relaxation in`, `waived`, `shall be relaxed` → grant.
   - **Scope.**
     - Turnover: `turnover` / `financial criteria`.
     - Experience: `experience` / `similar work` / `experience criteria`.
     - General `eligibility criteria` / `PQC` / `qualifying criteria` → both.
     - **EMD-only, tender-fee, bid-security and purchase-preference sentences are never a turnover/experience exemption.**
   - **Type.** `partial` if the sentence has relaxed values, "partial", "relaxed to", "reduced to" or "X% of". Extract years and amounts with `gem_bid_parser.parse_number` / `parse_amount_inr`. Otherwise `complete`.
   - **Templates.** Keep them in constants and extend them with the Phase 0 sentences:
     - Positive, Startup: "Startups are exempted from the prior experience and turnover criteria", "If the bidder is a DPIIT registered Startup, the bidder shall be relaxed from the eligibility criteria of Experience Criteria", "Startups shall be relaxed to 50% of the turnover requirement".
     - Positive, MSE: "MSEs are exempted from the requirement of prior turnover and experience", "If the bidder is a Micro or Small Enterprise, the bidder shall be relaxed from the eligibility criteria of Bidder Turnover".
     - Negative: "Startup Relaxation for Years of Experience and Turnover: No", "MSE Relaxation for Years of Experience and Turnover: No", "No relaxation in turnover and experience criteria shall be given to MSEs or Startups", "The exemption to Startups is not applicable for this tender", "MSEs are exempted from payment of EMD only", "Exemption from submission of bid security is available to MSEs".
4. **Combining, per beneficiary and scope.**
   - Grant vs denial at the same level → the later dated source wins. If they can't be ordered, the denial wins, `type` becomes `unknown`, and a `conflicts` entry is added.
   - No evidence → `none`.
5. `criteria_present` → true when `bid_parameters` has `bidder_min_avg_turnover` / `years_past_experience` / `past_experience_similar_required = Yes`, or when the text has a turnover/experience **requirement** sentence.

### 1.4 Acceptance checks
- **Unit tests on the Phase 0 sentences, plus these cases:**
  - A tender with Startup `Yes | Complete` and MSE `No` → Startup complete, MSE none, kept separate.
  - MSE `Yes | Partial | Experience - 1 year (s) | Turn over value - 35.52 (in lakhs)` and Startup `No` → MSE partial (1 year, 3552000), Startup none.
  - A sentence about MSEs only must **not** create a Startup exemption, and the reverse.
  - A structured `No` plus a boilerplate note → still `none`.
  - A corrigendum withdrawing an earlier Startup relaxation → Startup `none`.
  - EMD exemption sentences → no exemption.
  - The current profile → startup true and mse true, each decided separately.
- Show accuracy tables (per beneficiary) both with the model and with it disabled.
- `git diff --stat` shows only new files.

**STOP. Wait for approval.**

---

## PHASE 2: Apply the two separate checks in the matcher (shared by GeM and GAIL)

**Allowed to modify:**
- `eligibility_matcher.py`, only these edits:
  1. Import `exemption_detector` and load `matching_policy.json` (defaults if missing).
  2. Add **two new functions**, `apply_startup_exemption_check(...)` and `apply_mse_exemption_check(...)`, each implementing its own table from section A. Add a third new function, `apply_exemption_supersession(...)`, implementing the "how the two checks combine" rules.
  3. **In `score_tender`:** right after `structured_checks(...)` has been added to `requirements` (in place of the old conflict-rule call), call the Startup check, then the MSE check, then the supersession.
     - Build `texts` from the bid PDF text, the corrigendum texts (with sources and dates) and an optional new argument `extra_texts: list | None = None`.
     - Add a **new** result key `exemption_assessment`: `{company_status, startup: {...}, mse: {...}, applied: [...]}`.
     - Recompute `status_counts` / `requirement_summary` afterwards. **The score lines are untouched.**
  4. **Remove the duplicate logic.** In `gem_minimum_turnover`, `gem_minimum_experience` and `gem_similar_services`, delete only the MSE/Startup exemption branches, and delete the old conflict rule. Both are replaced by the two checks. Everything else in those functions stays. Show the exact removals in the diff.
- `gail_matcher.py`, one edit only in this phase: pass `extra_texts` = GAIL `tender_intelligence_candidates.json` evidence for that tender. Use the categories `eligibility`, `turnover`, `experience` and `corrigendum_changes`, with source `gail_intelligence <category>` and `is_corrigendum` true for items from corrigendum documents.

### 2.1 Rows written
- **`startup_exemption_turnover`, `startup_exemption_experience`:** only when the company is a Startup and that scope has a criterion. Status per table A, Check 1.
- **`mse_exemption_turnover`, `mse_exemption_experience`:** only when the company is an MSE and that scope has a criterion. Status per table A, Check 2.
- **`startup_exemption_check` and `mse_exemption_check` summary rows**, always written:
  - company status, the exemption found per scope, the evidence and its source, and the action taken;
  - status `Potentially meets` when nothing fails; `Needs verification` when it is not applicable, unknown or a conflict; `Potentially does not meet` when that check rejects.
- **`exemption_review`** (`Needs verification`), one for each conflict or `unknown` result. An unclear exemption never rejects by itself.
- **Original criterion rows:** changed only by `apply_exemption_supersession`, always keeping `original_status`.

### 2.2 Acceptance checks
- **Score unchanged:** for every tender in GeM and GAIL, `suitability_score`, `score_components`, `match_level`, `matched_capabilities` and `evidence_snippets` are identical to the baselines.
- **Other rows unchanged:** every row outside turnover/experience is identical to the baseline.
- **Separation proof:** show tenders where the Startup and MSE checks disagree, e.g. MSE exempt but Startup not → the startup row rejects. Confirm the result follows the tables.
- **Report, for GeM and GAIL separately:**
  - counts of Startup complete / partial / none and MSE complete / partial / none;
  - the Selected ↔ Rejected changes against the baseline, with 5 examples each, showing the evidence sentence and source.
- **Flags:**
  - `startup_reject_without_exemption: false` → those startup rejections go away.
  - `mse_reject_without_exemption: true` → MSE-only rejections appear.
  - Restore the defaults afterwards.
- `git diff --stat` shows only `eligibility_matcher.py`, `gail_matcher.py` and `matching_policy.json`. The GAIL folder is unchanged.

**STOP. Wait for approval.**

---

## PHASE 3: GAIL keyword gate (service type → keywords, then profile)

**Allowed to modify:** `gail_matcher.py`, additions only.

1. **Load keywords** from TenderCrawl's `scheduler_config.json` → `keywords`. Read only, the same list GeM uses. If it is empty, the gate is **skipped**: add a row `gail_keyword_match` = `Needs verification`, "no keywords configured".
2. **Service-type text** for each GAIL tender, kept as separate named fields:
   - `Tender Subject`, `Tender Type`, `Tender Category`, `Product Category`;
   - if available, the GeM `item_category`, `primary_product_category` and `similar_category` from `bid_parameters`;
   - the first 3 `scope_of_work` evidence items from `tender_intelligence_candidates.json`.
3. **Matching, in this order** (first hit wins; record the method):
   1. **Exact phrase:** the normalised keyword (lower case, punctuation → space, collapsed spaces) appears in a service-type field.
   2. **All tokens:** every non-stopword token of the keyword appears in the same field, using the matcher's existing `tokenize`.
   3. **Semantic:** MiniLM cosine between the keyword and each field ≥ `gail_keyword_semantic_threshold` (reuse the already-loaded model; skip this step if it isn't available).
4. **Order of operations in `gail_matcher.py`:** run the keyword gate **first** for each tender, then call `score_tender` exactly as now, so the profile matching runs after the gate and the result schema stays the same. **Insert** the `gail_keyword_match` row at **index 0** of `potential_requirements`:
   - Match → `Potentially meets`: "Service type matches keyword '<kw>' via <method> in <field>: <text>".
   - No match → `Potentially does not meet`: "Service type does not match any keyword (<list>); checked <fields>". The tender is **Rejected**.
   - Recompute `status_counts` / `requirement_summary` after inserting.
5. Add a new result key `keyword_match: {matched: bool, keyword, method, field, text, similarity, keywords_checked}`, and new report counters `gail_keyword_matched` / `gail_keyword_not_matched`.
6. **Acceptance checks:**
   - Show the matched / not-matched counts and 5 examples each, including at least one semantic match.
   - Suitability scores stay identical to the baseline.
   - Changing the keywords on the Schedule page and re-running `gail_matcher` changes only the gate results.
   - GeM results are untouched.
   - `git diff --stat` shows only `gail_matcher.py`.

**STOP. Wait for approval.**

---

## PHASE 4: UI (small additions only)

**Allowed to modify:**
- `frontend/src/api/client.ts`: add optional types `exemption_assessment?` and `keyword_match?` to `MatchResult`.
- `frontend/src/routes/Eligibility.tsx`: inside the existing "Bid parameters & corrigenda" card in `EvidenceDetail`, add **two separate sub-sections at the top**: **"Startup exemption check"** and **"MSE (MSME) exemption check"**. Each one shows:
  - the company status chip;
  - Turnover and Experience rows with the exemption type chip: Complete / Partial (values) / None / Unclear;
  - the action taken;
  - collapsible evidence with its source.

  No other change. If `exemption_assessment` is missing, show nothing.
- `frontend/src/routes/GailEligibility.tsx`, additions only:
  - a **"Keyword match"** column (a chip with the keyword, or "No match") and a filter (All / Matched / Not matched);
  - a small "Keyword match" block in the GAIL-only card of the drawer (keyword, method, field, text).

GeM pages get the exemption sub-sections automatically. The GAIL drawer gets them through the shared `EvidenceDetail`.

**Checks:**
- `npm run build` passes.
- Both drawers display correctly at phone width and on desktop.
- Old reports still render.
- `git diff --stat` shows only these 3 files, with additions only.

**STOP. Wait for approval.**

---

## PHASE 5: End-to-end + docs

**Allowed to modify:** `README.md`, `WORKFLOW.txt` (adding sections only).

1. From the dashboard, run the GeM pipeline and the GAIL pipeline. Confirm:
   - both matchers write the separate Startup and MSE check rows and `exemption_assessment`;
   - GAIL also writes `keyword_match`, with the gate row first;
   - the verdicts follow the tables.
2. **Profile switch tests** (restore the original profile and rerun afterwards):
   - remove "STARTUP REGISTERED" only → the Startup check rows disappear, and the MSE check still works;
   - remove "MSME REGISTERED" only → the MSE check rows disappear, and the Startup check still works.
3. **Docs:** add sections covering:
   - "Startup and MSE exemption checks (separate)", with both tables, the combination rules, the detection priority (corrigendum > structured GeM field > semantic text) and `matching_policy.json`;
   - "GAIL keyword gate".
4. **Final report:**
   - every file changed or created, with a one-line reason each;
   - proof that the score is unchanged;
   - the Selected/Rejected changes for GeM and GAIL;
   - detector accuracy per beneficiary;
   - keyword gate stats;
   - "Suggestions (not done)".

**STOP.**
