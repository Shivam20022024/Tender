# TenderCrawl — Tender Intelligence

TenderCrawl finds government tenders, downloads their documents, and checks each one against your company profile. For every tender it reports a **suitability score** and a decision, **Selected** or **Rejected**, with the reasons.

It works with two sources:

- **GeM** (Government e-Marketplace, `bidplus.gem.gov.in`): crawled by this project.
- **GAIL** (`gailtenders.in`): crawled by a separate project (`Gail_crawler2`) and matched here.

> This is a screening aid, **not a legal eligibility decision**. Always read the official bid document and its corrigenda before bidding.

There is **no database**. Every piece of data is a JSON file in the project folder.

---

## Contents

1. [What it does, in one picture](#1-what-it-does-in-one-picture)
2. [Project layout (every file)](#2-project-layout-every-file)
3. [Requirements and installation](#3-requirements-and-installation)
4. [Running the application](#4-running-the-application)
5. [Day-to-day workflow](#5-day-to-day-workflow)
6. [The GeM pipeline, step by step](#6-the-gem-pipeline-step-by-step)
7. [How matching works](#7-how-matching-works)
8. [Startup and MSE exemption checks](#8-startup-and-mse-exemption-checks)
9. [The decision rule and the diagnostic report](#9-the-decision-rule-and-the-diagnostic-report)
10. [GAIL tenders](#10-gail-tenders)
11. [Data files (the "database")](#11-data-files-the-database)
12. [Configuration files](#12-configuration-files)
13. [The Node bridge and its API](#13-the-node-bridge-and-its-api)
14. [The web frontend](#14-the-web-frontend)
15. [The scheduler](#15-the-scheduler)
16. [The Streamlit dashboard (fallback)](#16-the-streamlit-dashboard-fallback)
17. [Tests and check scripts](#17-tests-and-check-scripts)
18. [Logs](#18-logs)
19. [Security model](#19-security-model)
20. [Known limitations and issues](#20-known-limitations-and-issues)
21. [Troubleshooting](#21-troubleshooting)
22. [Responsible use](#22-responsible-use)

---

## 1. What it does, in one picture

```
                 Schedule page ──► scheduler_config.json (keywords, limits)
                                          │
GeM portal ──► tender_scrapper.py ──► tender_results.json
                                          │
                                          ▼
               pdf_scrapper.py ──► pdf_results.json + downloaded_pdfs/
               (+ gem_corrigendum.py)       downloaded_pdfs/corrigenda/
                                          │
Company Profile page ──► company_profile.json
                                          │
matching_policy.json ─────────────────────┤
                                          ▼
               eligibility_matcher.py ──► eligibility_results.json
               (+ gem_bid_parser.py, exemption_detector.py)
                                          │
                                          ▼
          React UI (via Node bridge): score, Selected / Rejected, diagnostic report


Gail_crawler2/ (separate project, 5 steps) ──► Gail_crawler2/output/*.json + text
                                          │
                                          ▼
               gail_matcher.py (uses eligibility_matcher.score_tender)
                                          │
                                          ▼
                              gail_eligibility_results.json ──► GAIL pages
```

The scripts always run in this order because each one needs the output of the one before it.

---

## 2. Project layout (every file)

### Core pipeline (Python)

| File | Role |
|---|---|
| `tender_scrapper.py` | GeM crawler. Opens GeM in headless Chromium (Playwright), runs GeM's own "Contains" search for each keyword, reads the tender cards page by page, and writes `tender_results.json`. |
| `pdf_scrapper.py` | Downloads each tender's bid PDF, validates it, saves it to `downloaded_pdfs/`, then fetches corrigenda. Writes `pdf_results.json`. |
| `gem_corrigendum.py` | Library used by `pdf_scrapper.py`. One browser session, one tender at a time: asks GeM whether a bid has corrigenda, records date extensions and saves corrigendum PDFs to `downloaded_pdfs/corrigenda/`. Never raises. |
| `gem_bid_parser.py` | Pure parser (no network, no file writes). Reads GeM bid-document text and extracts structured parameters (dates, buyer, turnover, experience, relaxations, EMD, ePBG, preferences, documents, locations). Also parses the corrigendum HTML page and merges corrigendum values over bid values. |
| `exemption_detector.py` | Pure library. Detects the company's Startup / MSE status and whether a tender relaxes turnover / experience for Startups and for MSEs, separately. |
| `eligibility_matcher.py` | The matcher. Scores each tender against `company_profile.json`, extracts and checks requirement clauses, runs structured GeM checks and exemption checks. Writes `eligibility_results.json`. |
| `gail_matcher.py` | Adapter that maps GAIL crawler output to the inputs of `eligibility_matcher.score_tender`, adds a keyword gate, and writes `gail_eligibility_results.json`. |
| `scheduler.py` | Optional daily loop: runs the crawler (and optionally the PDF scraper) at a configured time. |
| `dashboard.py` | The original Streamlit UI. Still works; kept as a fallback. Also the source of `SECTOR_FIELDS`. |

### Frontend (`frontend/`)

| Path | Role |
|---|---|
| `server/index.ts` | The Node "bridge" (Express on `127.0.0.1:8787`). Reads/writes the JSON files, starts the whitelisted scripts, serves logs and PDFs. |
| `server/pyjson.ts` | JSON reader/writer that keeps Python's int/float distinction, so files written by the bridge look exactly like files written by Python. |
| `src/main.tsx`, `src/App.tsx` | App entry, providers (React Query, toasts, search) and routes. |
| `src/api/client.ts` | All API types, the `fetch` wrapper and the React Query hooks. |
| `src/lib/decision.ts` | The Selected / Rejected rule and the text diagnostic report. |
| `src/lib/format.ts` | Date parsing (GeM format), tender state (open / closing / closed), helpers. |
| `src/routes/*.tsx` | Pages: Overview, Tenders, Profile, Eligibility, Schedule, Logs, GailTenders, GailEligibility. |
| `src/components/*.tsx` | Shared UI: DataTable, Drawer, Card, Chip, RunButton, RunPipelineButton, DiagnosticReport, LogPanel, Sidebar, TopBar, Toast, Menu, ProgressBar, Kpi, Feedback, Backdrop, TenderCells. |
| `src/context/SearchContext.tsx` | Global search box state shared by the top bar and the listing pages. |
| `src/config/sectorFields.json` | Sector-specific profile fields, generated from `dashboard.py`. |
| `scripts/extract_sector_fields.py` | Regenerates `sectorFields.json` from `dashboard.py` by parsing it with `ast` (never executes it). Run: `npm run extract:sectors`. |
| `vite.config.ts` | Dev server on `127.0.0.1:5173`, proxies `/api` to the bridge. |
| `tailwind.config.ts`, `postcss.config.js`, `src/index.css`, `src/styles/tokens.css` | Styling. |
| `README.md` | Short frontend notes. |

### Configuration and data (project root)

| File | Role |
|---|---|
| `scheduler_config.json` | Keywords, limits, delays, schedule. |
| `company_profile.json` | Your company details (written by the Profile page). |
| `matching_policy.json` | Exemption rejection policy and semantic thresholds. |
| `gail_config.json` | Path to the GAIL crawler folder. |
| `tender_results.json` | Crawler output. |
| `pdf_results.json` | PDF and corrigendum audit. |
| `eligibility_results.json` | GeM match results. |
| `gail_eligibility_results.json` | GAIL match results. |
| `downloaded_pdfs/` | Bid PDFs; `corrigenda/` subfolder for corrigendum PDFs. |
| `dashboard_logs/` | One log file per script. |
| `.env.example` | Documents the bridge's environment variables. |

### Tests and checks

| File | Role |
|---|---|
| `tests/test_gem_bid_parser.py` | Acceptance checks for `gem_bid_parser.py` against the PDFs in `downloaded_pdfs/`. Read-only. |
| `tests/test_exemption_detector.py` | Unit cases and accuracy checks for `exemption_detector.py`, with and without the semantic model. |
| `scripts/check_gail_matcher.py` | Acceptance checks for `gail_matcher.py`. Read-only. |

### Documentation

| File | Role |
|---|---|
| `README.md` | This file. |
| `SOP.md` | Step-by-step operating procedure for users. |
| `WORKFLOW.txt` | Plain-text description of how the program works. |
| `TenderCrawl_Startup_MSE_Exemption_Antigravity_Prompt.md` | Design brief for the Startup / MSE exemption feature. |

### Exploration scripts, backups and leftovers (not used by the pipeline)

| File | What it is |
|---|---|
| `inspect_portal.py`, `inspect_gem_search.py`, `inspect_gem_search_form.py`, `inspect_bids_browser.py`, `inspect_tender_card.py`, `inspect_tender_documents.py`, `instect_bids.py`, `check_document_response.py` | One-off scripts used to study GeM's page structure and responses. Some read a `tenders.json` that the pipeline no longer produces. |
| `test_gem_corrigendum.py`, `test_gem_keyword_search.py` | Manual experiments for corrigendum fetching and keyword search (not automated tests). |
| `crawler.js/Crawler.js` | Early Node experiment that fetches `gem.gov.in`. |
| `scheduler_prev.py` | Older scheduler based on the `schedule` package. |
| `untitled5.py` | Colab export, unrelated to the pipeline. |
| `*_backup*.py`, `*.bak`, `*.backup` | Old copies of scripts. Ignored by git. |
| `bids_inspection.json`, `portal_inspection.json`, `gem_corrigendum_diagnostics/`, `gem_corrigendum_test_9351087.html`, `pdf_inspection/` | Output of the exploration scripts. |
| `.vscode/launch.json` | Generic VS Code Chrome launcher (port 8080; not used by the app). |

---

## 3. Requirements and installation

**Requirements**

- Python 3.9+ (3.10+ for the OpenAI matching and for the bridge's Python check)
- Node.js 22+ and npm (the bridge needs `JSON.parse` source-text access, added in Node 22)
- Playwright Chromium
- Tesseract OCR (optional, only for scanned PDFs)
- An OpenAI API key (optional: without one the program matches tenders with the rule-based fallback)
- Internet access (GeM, GAIL, and the first download of the sentence-transformers model)

The project was written on macOS. The paths in the code assume a Unix layout (`.venv/bin/python`, the `ps` command). See [Known limitations](#20-known-limitations-and-issues) before running it on Windows.

**Install**

Run everything from the project root (the folder that contains `dashboard.py`).

```bash
# 1. Python environment
python3 -m venv .venv
source .venv/bin/activate
pip install playwright pypdf PyMuPDF pytesseract pillow requests numpy pandas scikit-learn sentence-transformers streamlit
playwright install chromium

# 1b. OpenAI matching (the default method): the versions pinned in requirements-onboarding.txt
pip install openai==2.54.0 pydantic==2.14.3 python-dotenv==1.2.4

# 2. Frontend
cd frontend
npm install
```

Notes:

- The bridge, the scheduler and `dashboard.py` run scripts with exactly `.venv/bin/python`.
- `sentence-transformers` is optional. Without it, semantic similarity is skipped and the other score weights are scaled up. Its model (`all-MiniLM-L6-v2`) downloads on first use.
- `scikit-learn` is optional. Without it, TF-IDF similarity is skipped.
- For OCR, install the Tesseract program itself (`brew install tesseract` on macOS). Without it, scanned PDFs give no text.
- `inspect_portal.py` and `instect_bids.py` also need `beautifulsoup4`; the pipeline does not.
- **OpenAI key:** create `.env` in the project root with `OPENAI_API_KEY=<your key>` (it is git-ignored), or set `COMPANY_ENV_FILE` to another env file, or set the `OPENAI_API_KEY` environment variable. The live copy in `runtime/integration/app` needs `COMPANY_ENV_FILE` too. The key is never logged or written to a result file.
- **Model:** `gpt-4.1-mini-2025-04-14` by default; change it with the environment variable `TENDERCRAWL_MATCH_MODEL` or the policy key `openai_model`.
- **How it is used:** the API is checked first. If it works, tenders that survive the early checks are matched by OpenAI; if it cannot be used (no key, bad key, no network), or fails for a tender, the rule-based method matches it instead and a notice says so. `matching_engine` in `matching_policy.json` is `openai` (default) or `legacy` (always rule-based). Tender text and the redacted company profile are sent to OpenAI; see [PREQUALIFICATION.md](PREQUALIFICATION.md#16-openai-matching-the-default-method).
- **Profile facts and early checks:** the matcher now compares the company profile with each tender's numeric turnover and experience requirement before any OpenAI call, taking the Startup / MSE relaxation that applies to the company (Startup and MSE are separate, each with its basis: recognition or onboarding mode). A missing turnover or experience counts as 0, an EMD above the company's "Maximum Acceptable EMD" does not meet, and exact rules take precedence over OpenAI rows; see section 17 of `PREQUALIFICATION.md`.

---

## 4. Running the application

**Development** (bridge on 8787 plus Vite on 5173, both with reload):

```bash
cd frontend
npm run dev
```

Open **http://localhost:5173**.

**Production** (UI and API on one port):

```bash
cd frontend
npm run build
npm start
```

Open **http://127.0.0.1:8787**.

**Other ways to run things**

- Daily automatic crawls: `source .venv/bin/activate && python scheduler.py` in a second terminal. Turn it on and set the time on the Schedule page.
- Old Streamlit UI: `.venv/bin/streamlit run dashboard.py`.
- Scripts by hand, from the project root, in this order: `.venv/bin/python tender_scrapper.py`, `.venv/bin/python pdf_scrapper.py`, `.venv/bin/python eligibility_matcher.py`.
- GAIL matching by hand: `.venv/bin/python gail_matcher.py`.

**Stop:** `Ctrl+C`. If a port is stuck: `pkill -f "tsx server/index.ts"`. A script started from the UI keeps running after the server stops; check the Logs page or `ps` before starting again.

**npm scripts** (`frontend/package.json`)

| Script | Does |
|---|---|
| `dev` | `tsx watch server/index.ts` and `vite`, together |
| `build` | `tsc -b && vite build` into `frontend/dist/` |
| `start` | `tsx server/index.ts --static` (serves `dist/` too) |
| `extract:sectors` | Regenerates `src/config/sectorFields.json` from `dashboard.py` |

---

## 5. Day-to-day workflow

1. **Start** the application (section 4).
2. **Company Profile:** fill in and save your company. The matcher refuses to run without a company name and enough capability text. Fill in the fields the checks use: turnover, years of experience, employee count, sectors, certifications, licences, tax registrations, completed projects (one per project, written as `Client: …`), financial capacity / net worth, operating regions and head office. Mention MSME / Udyam / NSIC or Startup / DPIIT registration (for example in *Licences and approvals*) if you have it.
3. **Schedule & keywords:** set the search keywords, max pages, max tenders per crawl and max tenders to check for PDFs. Save.
4. Click **Run crawler, PDFs + matching** (Overview or Logs page).
5. Follow progress on **Logs & tools** until the button stops showing *Running…*.
6. **Tender listings:** browse what was collected, filter by keyword, open the GeM link or the saved PDF.
7. **Eligibility matching:** filter *Selected / Rejected*, open a tender for its full breakdown, open the **Diagnostic report**.
8. For tenders you want, read the official bid document and check every *Needs verification* clause. Re-check *Potentially does not meet* clauses; they may come from a mis-read clause.
9. After changing the profile, click **Run suitability matching** (no new crawl needed).
10. For GAIL: open **GAIL tenders**, click **Run GAIL crawler, documents + matching**, then read **GAIL eligibility**.
11. Optional: turn on the schedule and keep `scheduler.py` running.

---

## 6. The GeM pipeline, step by step

The merged button calls `POST /api/run-pipeline`. The bridge:

1. Refuses if the PDF scraper or the matcher is already running.
2. Refuses if no company profile with a company name is saved ("Save a complete Company Profile first.").
3. Starts `tender_scrapper.py`.
4. When it exits with code 0, starts `pdf_scrapper.py`.
5. When that exits with code 0, starts `eligibility_matcher.py`.
6. If a step fails, the later steps are skipped and a line saying so is added to the failed step's log.

### 6.1 Crawler — `tender_scrapper.py`

1. Reads `keywords`, `max_pages`, `max_results`, `page_delay_seconds` from `scheduler_config.json` (default keywords if the list is empty: solar, construction, electrical).
2. Opens `https://bidplus.gem.gov.in/all-bids` in headless Chromium.
3. For each keyword: types it into GeM's search box, clicks search, and waits for GeM's own `/all-bids-data` POST response.
4. Reads each tender card: `bid_id`, `bid_url`, `item_description`, `quantity`, `department`, `start_date`, `end_date`.
5. Clicks Next (waiting `page_delay_seconds`, minimum 1 s) until a stop condition. The stop reason is recorded per keyword:
   `maximum_results_reached`, `maximum_pages_reached`, `next_button_missing_or_disabled`, `no_tender_cards_found`, `page_did_not_change`, `pagination_http_<code>`, `pagination_request_timeout`, `search_failed: …`.
6. Removes duplicate bid IDs (a bid found by several keywords keeps all of them in `matched_keywords`), cuts to `max_results`, and writes `tender_results.json`.

`max_pages` applies **per keyword**; `max_results` applies to the **whole crawl**.

### 6.2 PDF scraper — `pdf_scrapper.py`

1. Loads `tender_results.json` and takes the first `max_tenders_to_check` tenders.
2. For each, requests `bid_url` (user agent `TenderResearchBot/1.0`, `request_delay_seconds` between tenders).
3. Status per tender:
   - `skipped_not_pdf`: the response is not `application/pdf`
   - `skipped_too_large`: larger than `max_pdf_size_mb`
   - `skipped_invalid_pdf`: does not start with `%PDF-`
   - `downloaded`: saved as `downloaded_pdfs/<sanitised bid id>_<filename>.pdf`
   - `error`: anything else (message kept)
4. Records filename, size, page count, and which keywords appear in the PDF text (`matched_keywords`, informational only; no PDF is filtered out by keyword).
5. **Corrigenda** (unless `fetch_corrigenda` is `false`): `gem_corrigendum.fetch_corrigenda` opens one browser session, reads GeM's CSRF token, and for each tender:
   - POSTs `public-bid-other-details/<doc id>` to see if a corrigendum exists;
   - if so, POSTs `bidding/bid/viewCorrigendum/<doc id>` and parses it (`gem_bid_parser.parse_corrigendum_page`);
   - records each entry's `modified_on`, `bid_extended_to`, `bid_opening_date`;
   - downloads each corrigendum PDF to `downloaded_pdfs/corrigenda/<bid>_corr_<id>.pdf`.
   A failure here never stops the PDF step.
6. Writes `pdf_results.json` with a `corrigendum` object per tender and the counters `corrigenda_checked`, `tenders_with_corrigendum`, `corrigendum_pdfs_downloaded`.

### 6.3 Matcher — `eligibility_matcher.py`

1. Loads the profile; stops if the company name is missing.
2. Loads all tenders and the text of each downloaded PDF (PyMuPDF; Tesseract OCR for pages with no text, at most 10 OCR pages per PDF). `pytesseract` / Pillow are imported only when a page needs OCR. If they are missing or blocked (for example by Windows Smart App Control), only the scanned pages are skipped, and text-layer PDFs still extract normally. PDFs come from `saved_path` in `pdf_results.json`, plus any other `*.pdf` in `downloaded_pdfs/`.
3. Builds profile terms; stops if the profile has too little capability text.
4. Loads corrigendum texts and parses each corrigendum PDF.
5. For each tender: builds bid parameters (bid PDF, then corrigenda applied oldest first so the latest wins) and calls `score_tender`. It runs the prequalification stages first (section 7.0), then matching (section 7).
6. Sorts by score and writes `eligibility_results.json` atomically (`.tmp` then rename). It prints the count per prequalification stage.

---

## 7. How matching works

### 7.0 Prequalification stages

Full design, JSON schema, policy keys and before/after validation: **[PREQUALIFICATION.md](PREQUALIFICATION.md)**.

Every requirement row also carries a `criterion_tier` (early rejection, mandatory, potential or benefit), and Stage‑1 now checks invitation-only bidding, tender scope, manufacturer-only wording, Govt/PSU experience, policy applicability tables and mandatory declarations. The UI groups rows by tier. See [Criteria coverage and tiers](PREQUALIFICATION.md#15-criteria-coverage-and-tiers).

`score_tender` (GeM and GAIL) sorts every tender into one of four stages before the expensive work runs.

| Stage | When | What still runs |
|---|---|---|
| **CLOSED** | The latest bid end date has passed (`gem_bid_deadline` fails) | Nothing else |
| **REJECTED_EARLY** | The company is a Startup (or MSE) **and** the tender has the turnover/experience criterion **and** the tender **explicitly** denies that relaxation ("Startup Relaxation…: No", "not applicable"), **and** the policy flag for that status is `true`. Missing or unclear wording never triggers it. | Exemption check only |
| **NON_POTENTIAL** | Any Stage-1 row is *Potentially does not meet* (after the exemption supersession) | Stage-1 checks (requirement extraction, profile checks, structured GeM checks, exemption checks) |
| **POTENTIAL** | Nothing failed. *Needs verification* rows never make a tender non-potential. | Everything, including Stage-2 (token overlap, sectors, TF-IDF, embeddings, score, snippets) |

```
Tender ─► Stage-0a closed? ─► Stage-0b explicit Startup/MSE denial? ─► Stage-1 hard criteria ─► Stage-2 similarity + score
             │ CLOSED               │ REJECTED_EARLY                       │ NON_POTENTIAL           (POTENTIAL only)
             └──── stop ────────────┴──── stop ─────────────────────────────┴──── stop
```

- Exemption detection runs once per tender. Stage-0b and the full exemption assessment share it (`exemption_context`).
- The stages use the existing checks (`extract_requirements`, `assess_profile_requirements`, `structured_checks`, `exemption_detector`). No separate detectors exist for this.
- **Same verdicts.** A stage other than POTENTIAL always contains at least one *Potentially does not meet* row, so the Selected / Rejected rule in section 9 gives the same verdict whether or not Stage-2 is skipped.
- **Turning skipping off.** With `prefilter_skip_stage2: false` in `matching_policy.json`, every stage runs for every tender as before, and only the labels are added.
- **Skipped tenders.** When Stage-2 is skipped, `suitability_score` is a placeholder `0.0` (`prequalification.stage2_ran = false`). The UI shows "—" for it and leaves it out of the averages.
- **GAIL.** The GAIL keyword-gate row is passed in as `pre_rows`. A failed keyword gate makes the tender NON_POTENTIAL.

### 7.1 Suitability score (0–100)

| Component | Weight | How |
|---|---|---|
| Token overlap | 0.25 | Profile terms found in the listing (35%) and the PDF text (65%) |
| Sector heuristics | 0.15 | 12 points per chosen sector whose hint words appear in the tender |
| TF-IDF cosine similarity | 0.30 | Profile text against tender text (needs scikit-learn) |
| Semantic similarity | 0.30 | Sentence embeddings, `all-MiniLM-L6-v2` (needs sentence-transformers) |

Missing components are dropped and the remaining weights are renormalised. Labels: **Strong text match** (60+), **Possible match — review** (30–60), **Low text match** (below 30).

The score is supporting evidence only. **It never changes Selected / Rejected.**

### 7.2 Requirement rows

Every check produces rows of the form `{category, clause, status, reason}`. The status is one of:

- **Potentially meets**
- **Potentially does not meet**
- **Needs verification**

**a) Pattern rows** (found by text patterns in the tender + corrigendum text, up to 40):

| Category | Compared with |
|---|---|
| `minimum_turnover` | `annual_turnover_inr` (only when an INR / lakh / crore amount is in the clause) |
| `minimum_experience` | `years_experience` (only when a number of years is in the clause) |
| `certification_or_registration` | Named ISO 9001 / 14001 / 20000 / 27001 / 45001, CMMI, GST against certifications, licences, tax registrations, custom fields |
| `earnest_money_deposit`, `performance_security` | Explicit amount against `financial_capacity` or `net_worth_inr` (skipped if the clause says exempt / waived / nil) |
| `prior_similar_work` | Required count against the number of `Client:` entries in `completed_projects` |
| `technical_staff_or_equipment` | Required head-count against `employee_count` (equipment is never judged) |
| `geographic_or_site_condition` | Named Indian state / UT against `operating_regions` and `head_office` ("India", "pan India" etc. cover everything) |
| `oem_authorization` (own pass, up to 10) | Text clauses about an OEM / manufacturer authorization, a MAF, or being an authorized partner / dealer / distributor / reseller of the OEM. *Does not meet* only when **all** of the following hold:<br>• the tender text makes it mandatory ("must / shall / required / mandatory");<br>• the clause has no condition ("if", "in case", "where required", "unless", "optional"…);<br>• the profile records no OEM authorization (sector `software_authorizations`, or an OEM authorization / MAF / authorized-partner mention in certifications, licences or custom fields).<br>Otherwise *Needs verification*. This is the only OEM rule that rejects by default. |
| `bec_bcc_requirement` (own pass) | BEC / BCC mentions. Always *Needs verification*, since there is no profile mapping yet. |

Named licences and registrations in `certification_or_registration` clauses get a reason naming them, and stay *Needs verification*: CERT-In, MeitY, STQC, BIS, NABL, PSARA, electrical / labour / trade / drug licence, FSSAI, EPF, ESI, PAN, incorporation. Only the ISO / CMMI / GST rule above can fail.

Anything else stays *Needs verification*. Clauses containing "mandatory / shall / must / required" are added to the review flags.

**b) Structured GeM rows** (from `gem_bid_parser` parameters; category starts with `gem_`):

| Category | Rule |
|---|---|
| `gem_bid_deadline` | Latest bid end date (corrigendum extension wins; listing end date as fallback). Past = *does not meet*. |
| `gem_minimum_turnover` | Bidder minimum average turnover against profile turnover |
| `gem_oem_turnover` | Always *Needs verification* (not in profile) |
| `gem_minimum_experience` | Required years against profile years |
| `gem_similar_services` | "Not any / none / empty" completed projects = *does not meet*; `Client:` entries = *Needs verification* |
| `gem_past_performance` | Always *Needs verification* |
| `gem_emd` | MSE or Startup company = *meets* (exemption); otherwise amount against financial capacity; no EMD = *meets* |
| `gem_epbg` | ePBG % × estimated value against financial capacity; no exemption exists |
| `gem_documents_required` | Checklist, always *Needs verification*, marks what the profile seems to cover |
| `gem_oem_authorization` | "OEM Authorization Certificate" in the GeM *Document required from seller* list. By default always *Needs verification*: the GeM list alone never rejects, since it usually applies to resellers and not to the OEM itself. `oem_authorization_gem_list_mandatory: true` makes it *does not meet* when the profile has no OEM authorization. |
| `gem_location` | Required states / office presence against regions; otherwise buyer location |
| `gem_mse_purchase_preference` | Never rejects |
| `gem_mii_local_content` | Never rejects |
| `gem_checks_error` | Written only if the structured checks crash; *Needs verification* |

**c) Exemption rows**: see section 8.

### 7.3 Bid parameters

`gem_bid_parser.parse_bid_text` reads GeM bid sheets by their bilingual labels (`/Label value`). Extracted keys include:

- **Dates:** `bid_end_datetime`, `bid_opening_datetime`, `bid_offer_validity`, `pre_bid_datetime`, `pre_bid_venue`, `contract_period`, `bid_document_date`
- **Buyer:** `bid_number`, `ministry_state`, `department_name`, `organisation_name`, `office_name`, `item_category`, `primary_product_category`, `similar_category`, `total_quantity`, `estimated_bid_value`, `type_of_bid`, `evaluation_method`
- **Criteria:** `bidder_min_avg_turnover`, `oem_avg_turnover`, `turnover_eligibility_criteria`, `years_past_experience`, `past_experience_similar_required`, `past_performance`, `technical_clarification_time`, `inspection_required`, `price_breakup_required`, `bid_to_ra_enabled`, `ra_qualification_rule`
- **Relaxations:** `mse_relaxation`, `mse_relaxation_experience`, `mse_relaxation_turnover`, `startup_relaxation`, `startup_relaxation_experience`, `startup_relaxation_turnover` (each `{granted, type: complete|partial|none, relaxed_experience_years, relaxed_turnover_inr}`)
- **EMD / ePBG:** `emd_required`, `emd_amount`, `emd_advisory_bank`, `emd_exemption_clause`, `epbg_percentage`, `epbg_duration_months`, `epbg_advisory_bank`
- **Preferences:** `mse_purchase_preference`, `mse_preference_margin`, `mse_preference_quantity_pct`, `mii_compliance`, `mii_purchase_preference`, `mii_preference_quantity_pct`, `arbitration_clause`, `mediation_clause`, `bid_splitting`
- **Documents and locations:** `documents_required`, `office_in_consignee_state_required`, `geographic_presence_states`, `consignee_locations`

Each value is stored as `{label, value, raw, source}`. A corrigendum value replaces the bid value and keeps the old one as `original_value`. Bid parameters never change the score.

### 7.4 Result record

Each entry in `results` of `eligibility_results.json` has:
`bid_id`, `item_description`, `department`, `bid_url`, `start_date`, `end_date`, `suitability_score`, `match_level`, `score_components` (with `weights_used`), `matched_capabilities`, `matched_sector_hints`, `evidence_snippets`, `potential_requirements`, `requirement_summary`, `unmatched_profile_terms`, `pdf_text_status`, `pdf_filename`, `pdf_pages`, `similarity_notes`, `review_flags`, `bid_parameters`, `exemption_assessment`, `corrigendum` (`available`, `entries`, `latest_bid_end_datetime`).

Each record also has the following prequalification fields:

- `status`: `potential`, `non_potential`, `rejected_early` or `closed`
- `prequalification`: `stage`, `reason`, `failed` (category, clause, reason), `needs_verification`, `stage2_ran`, `skipped_stages`
- `why_potential`, for example `["Experience matched", "Turnover matched", "GST matched"]`
- `why_non_potential`, for example `["Startup exemption unavailable"]` or `["OEM authorization missing", "Minimum turnover not met"]`
- `stage1` (every tender):
  - `stage1_status`
  - `potential_score` = 100 × matched ÷ (matched + failed + needs verification), counted over distinct criteria
  - `matched_criteria`, `failed_criteria`, `needs_verification`: each entry is `{criterion, categories, count, clause}`; the full rows stay in `potential_requirements`
  - `missing_information`: profile fields whose absence stopped a check, e.g. `"annual_turnover_inr: needed for 'Turnover requirement needs verification'"`
- `gap_analysis` (every tender): `matched` / `failed` / `needs_verification` label lists, shown as ✓ / ✗ / ⚠ in the UI, e.g. ✓ "Experience matched", ✗ "OEM authorization missing", ⚠ "Similar project proof required", ⚠ "Buyer-specific document verification required"
- `deep_analysis` (POTENTIAL tenders only, otherwise `null`):
  - `scope_of_work`, `technical_requirements`, `financial_obligations` (incl. computed ePBG amount), `mandatory_documents`, `compliance_requirements`, `contract_clauses`
  - `special_conditions` (ATC documents, BEC/BCC, site conditions), `hidden_mandatory_clauses` (the shall/must/mandatory clauses no check could judge), `buyer_specific_requirements`
  - `risk_factors`: no PDF text, corrigenda, closing within 3 days, ePBG, unclear exemption wording, OEM authorization possibly needed, MII declaration, low text match, 8+ criteria to verify

  It is assembled from the already parsed bid parameters, requirement rows and review flags; no second parser runs.
- `recommendation` (every tender): `recommendation`, `strengths`, `risks`, `missing_requirements`, `recommended_actions`. The `recommendation` value is one of:
  - **Strong Candidate**: POTENTIAL, suitability ≥ 60 and at most 2 risks
  - **Proceed with Caution**: POTENTIAL, suitability ≥ 30
  - **Manual Review Required**: POTENTIAL, lower score or no PDF text
  - **Not Recommended**: CLOSED, REJECTED_EARLY or NON_POTENTIAL

None of these fields add requirement rows, so they cannot change Selected / Rejected.

The report header has `company_name`, `generated_at`, `method`, `profile_terms_compared`, `tenders_evaluated`, `pdfs_with_extractable_text`, `tenders_with_corrigendum`, `tenders_with_bid_parameters`, `prequalification_counts` (per stage), `recommendation_counts` and `prefilter_skip_stage2`.

---

## 8. Startup and MSE exemption checks

Before turnover and experience are judged, the matcher runs **two independent checks**, for GeM and GAIL alike. Each has its own detection, company status, rows and decision. An MSE exemption never satisfies the Startup check, and a Startup exemption never satisfies the MSE check.

Code: `exemption_detector.py` (detection) and `apply_startup_exemption_check`, `apply_mse_exemption_check`, `apply_exemption_supersession`, `exemption_assessment_for` in `eligibility_matcher.py`.

**Company status** (`detect_company_status`) looks at licences, certifications, tax registrations, custom fields, description and legal entity type:

- Startup = "startup" / "start-up" / DPIIT.
- MSE = MSME / MSE / Udyam / NSIC / micro or small enterprise. "Medium" alone is **not** an MSE.
- Negations ("not a startup", "MSME: N/A") and context such as "services for startups" do not count.
- Explicit profile keys `is_startup` / `is_mse`, if present, override detection.

**Detection priority** (separately for each beneficiary and each scope):

1. Corrigendum statements (latest wins)
2. Structured GeM fields (`startup_relaxation*`, `mse_relaxation*`); when present they override body text
3. Text detection in documents without those fields (most GAIL documents, plus GAIL's extracted-information JSON). Rules decide grant / deny; the semantic model can only confirm a rule's grant (similarity ≥ `semantic_threshold`), never create a denial.

Exemptions for EMD, tender fee, bid security, performance security or purchase preference are never counted as turnover / experience exemptions. Relaxations that depend on a registered domain or sector become *unclear*.

**Whether a criterion exists:** for a GeM bid sheet, the sheet's fields decide; otherwise turnover / experience requirement sentences in the text decide. A scope with no criterion gets no check rows and is never rejected by these checks.

**Check 1: Startup**

| Tender's Startup exemption | Company is a Startup | Result |
|---|---|---|
| Complete | Yes | `startup_exemption_<scope>` = *meets*; criterion ignored |
| Partial (relaxed values) | Yes | Profile compared with the relaxed value; *Needs verification* if a value is missing |
| None | Yes | *Does not meet* → tender Rejected (if `startup_reject_without_exemption` is `true`, the default) |
| Unclear / conflicting | Yes | *Needs verification* plus an `exemption_review` row; never rejects |
| any | No | Not applicable; only the summary row `startup_exemption_check` |

**Check 2: MSE**

| Tender's MSE exemption | Company is an MSE | Result |
|---|---|---|
| Complete | Yes | `mse_exemption_<scope>` = *meets*; criterion ignored |
| Partial | Yes | Compared with the relaxed MSE value |
| None | Yes | *Needs verification*; the normal comparison decides. With `mse_reject_without_exemption` = `true` it is *does not meet* |
| Unclear | Yes | *Needs verification* plus `exemption_review` |
| any | No | Not applicable; only `mse_exemption_check` |

**Supersession** of the original rows (turnover: `gem_minimum_turnover`, `minimum_turnover`; experience: `gem_minimum_experience`, `gem_similar_services`, `minimum_experience`, `prior_similar_work`):

- Complete exemption for the company → original rows become *meets* ("Superseded by … exemption check"); `original_status` keeps the old status.
- Otherwise partial → original rows become *Needs verification*; the check's own comparison row decides.
- Otherwise the original rows stay.
- Check rows always count: a Startup company is Rejected when the tender gives no Startup relaxation, even if an MSE exemption applies.

Each result carries `exemption_assessment` (company status, per-beneficiary and per-scope type, evidence, action, applied supersessions, conflicts, method, policy), shown in the Eligibility drawer as "Startup exemption check" and "MSE (MSME) exemption check".

Always verify the Udyam / DPIIT certificate and the tender text.

---

## 9. The decision rule and the diagnostic report

Applied in the browser (`frontend/src/lib/decision.ts`) to every result, GeM and GAIL:

- **Rejected** if **any** requirement row is *Potentially does not meet*.
- **Selected** otherwise.

*Needs verification* rows never reject; they are listed for manual checking. The suitability score never changes the verdict.

The prequalification stage (section 7.0) is shown next to the verdict. It appears as a **Stage** column and a stage filter (All / Potential / Not potential / Rejected early / Closed) on both Eligibility pages, as stage counts in the report KPIs and the Diagnostic report, and in each tender's Decision card. The Decision card shows:

- the stage
- the recommendation
- the share of criteria matched
- the gap analysis (✓ / ✗ / ⚠)
- risks, missing items and recommended actions

Both tables have a **Recommendation** column. POTENTIAL tenders get a **Deep analysis** card in the drawer. Only POTENTIAL tenders can be Selected.

Most real clauses state no number or name the matcher can compare, so many tenders are Selected with several clauses marked *Needs verification*.

**Diagnostic report** (Eligibility page button): every tender, rejected first.

- Rejected: the failed criteria (the reasons for rejection).
- Selected: criteria met, clauses that could not be verified, supporting evidence (score, matched sectors, PDF text status).
- **Download report (.txt)** saves the same content.

Clicking a single row shows the same breakdown in the **Decision** card of its drawer, followed by **Bid parameters & corrigenda**, **Matching explanation** (score components and weights), **Potential requirements**, **Evidence snippets** and **Review flags**.

---

## 10. GAIL tenders

GAIL tenders come from `gailtenders.in`, collected by the separate **GAIL crawler** project. The two projects stay separate and nothing is copied between them:

```
TenderCrawl/      GeM crawler, matcher, UI and the Node bridge (the only server)
Gail_crawler2/    GAIL crawler: its own .venv, scripts and output/ folder (never edited)
```

**Where the GAIL folder is:** `gail_config.json` in this folder:

```json
{ "gail_root": "/absolute/path/to/Gail_crawler2" }
```

The environment variable `TENDERCRAWL_GAIL_ROOT`, if set, overrides it. If it is missing or wrong, the GAIL pages show a notice and everything else keeps working.

**The six steps** (button "Run GAIL crawler, documents + matching"; each starts only if the previous one exited 0):

| # | Job | Script | Runs in | Output (in `Gail_crawler2/output/`) |
|---|---|---|---|---|
| 1 | `gail_listing` | `run_listing_crawler.py` | GAIL folder, GAIL Python | `gail_active_tenders.json` |
| 2 | `gail_details` | `run_detail_crawler.py` | GAIL folder | `gail_tender_details.json` |
| 3 | `gail_documents` | `run_document_downloader.py` | GAIL folder | `documents/<id>/tender|corrigenda/`, `document_download_report.json` |
| 4 | `gail_pdf_text` | `run_pdf_extraction.py` | GAIL folder | `extracted_text/<id>/…`, `pdf_extraction_report.json` |
| 5 | `gail_info` | `run_tender_information_extractor.py` | GAIL folder | `tender_intelligence_candidates.json` |
| 6 | `gail_matcher` | `gail_matcher.py` | TenderCrawl, TenderCrawl Python | `TenderCrawl/gail_eligibility_results.json` |

The GeM and GAIL pipelines are independent and can run at the same time.

**What `gail_matcher.py` does** (adapter only; no scoring logic of its own):

1. Reads the GAIL output folder (read-only).
2. For each tender, builds the `score_tender` inputs:
   - `bid_id` = Tender Reference No (or `GAIL-<id>`), subject, department, dates;
   - tender text and corrigendum text from `extracted_text/`;
   - bid parameters from GAIL documents that are GeM-format bid sheets, with corrigenda merged;
   - GAIL detail-page dates fill gaps, and a **later** GAIL closing date wins over the PDF;
   - GAIL tender type / category / form of contract / product category / location as extra parameters;
   - GAIL's extracted evidence (eligibility, turnover, experience, corrigendum changes) as extra texts for the exemption checks.
3. Runs the **keyword gate** before matching: the tender's service type (Tender Subject, Type, Category, Product Category, GeM `item_category` / `primary_product_category` / `similar_category`, first three scope-of-work snippets) is matched against the same `keywords` list GeM uses. First hit wins, in this order: exact phrase, all words of the keyword, semantic similarity ≥ `gail_keyword_semantic_threshold` (Type and Category are skipped for the semantic step).
   - Match → row `gail_keyword_match` *meets*.
   - No match → *does not meet*, so the tender is Rejected whatever the profile says.
   - No keywords configured → *Needs verification* (gate skipped).
4. Calls `score_tender`, inserts the keyword row first, and adds `keyword_match`, `source`, `gail_tender_id`, `gail_reference_no`, `gail_documents`, `gail_corrigenda`, `gail_evidence`, `also_on_gem` (same reference number exists in `tender_results.json`).
5. Writes `gail_eligibility_results.json` (same format as `eligibility_results.json`, plus `gail_keyword_matched`, `gail_keyword_not_matched`, `source`, `gail_root`).

**Pages:** *GAIL tenders* (list, documents, corrigenda, run buttons, per-step progress, logs) and *GAIL eligibility* (same layout as Eligibility, plus a Keyword match column and filter, and a GAIL documents / corrigenda / evidence card).

---

## 11. Data files (the "database")

All data is JSON in the project root. Python writes it with `json.dumps(indent=2, ensure_ascii=False)`; the bridge writes the same format through `pyjson.ts`. The matcher and the bridge write via a `.tmp` file and rename it, so a reader never sees half a file.

| File | Written by | Read by | Main keys |
|---|---|---|---|
| `scheduler_config.json` | Schedule page (bridge), by hand | All scripts, bridge, scheduler | see section 12 |
| `company_profile.json` | Profile page (bridge), `dashboard.py` | Matchers, bridge | see below |
| `tender_results.json` | `tender_scrapper.py` | PDF scraper, matcher, `gail_matcher.py`, bridge | `source`, `scraped_at`, `keywords`, `max_pages`, `max_results`, `pages_visited_total`, `unique_tenders_collected`, `records_saved`, `searches[]`, `stop_reasons{}`, `tenders[]` |
| `pdf_results.json` | `pdf_scrapper.py` | Matcher, bridge | `checked_at`, `keywords`, `tenders_checked`, `pdfs_downloaded`, `results[]` (`bid_id`, `url`, `status`, `filename`, `size_bytes`, `pages`, `matched_keywords`, `saved_path`, `error`, `http_status`, `content_type`, `corrigendum`), corrigendum counters |
| `eligibility_results.json` | `eligibility_matcher.py` | Bridge / UI | see 7.4 |
| `gail_eligibility_results.json` | `gail_matcher.py` | Bridge / UI | see section 10 |
| `downloaded_pdfs/*.pdf` | PDF scraper | Matcher, bridge (`/api/pdf`) | `<bid>_<name>.pdf` |
| `downloaded_pdfs/corrigenda/*.pdf` | `gem_corrigendum.py` | Matcher, bridge (`/api/corrigendum`) | `<bid>_corr_<id>[_n].pdf` |

**`company_profile.json` fields** (`schema_version` 1): `company_name`, `registration_number`, `legal_entity_type` (Private limited, Public limited, LLP, Partnership, Proprietorship, Trust / Society / NGO, Government entity, Other), `description`, `head_office`, `operating_regions`, `website`, `contact_email`, `years_experience`, `employee_count`, `business_sectors[]`, `annual_turnover_inr`, `turnover_financial_years`, `net_worth_inr`, `bank_solvency`, `financial_capacity`, `tax_registrations`, `completed_projects`, `certifications`, `licenses_approvals`, `technical_staff`, `equipment_facilities`, `known_limitations`, `sector_details{}`, `custom_fields_text`, `custom_fields[]`, `updated_at`.

Unknown numbers are saved as `null` (never as proof of eligibility). Validation on save: company name, description and at least one sector are required; email and website must look valid; custom fields must be `Field name | Value`, one per line.

**Sectors and their extra fields** (`sector_details`):

| Sector | Fields |
|---|---|
| IT services | it_service_lines, technologies, delivery_models, it_standards, team_roles, support_sla, data_center_cloud, software_authorizations |
| Electrical contracting | electrical_work_types, electrical_license_class, licensed_supervisors, voltage_range, electrical_safety, electrical_equipment, electrical_oem |
| Civil construction | civil_work_types, contractor_class, civil_project_values, civil_equipment, civil_engineers, civil_safety_quality, civil_material_approvals |
| Equipment supply | equipment_categories, brands_makes, dealer_status, authorization_documents, supply_capacity, warranty_service, product_standards, inventory_facilities |
| Consultancy & professional services | consultancy_domains, professional_qualifications, consultancy_assignments, consultancy_methodologies |
| Manufacturing | manufactured_products, manufacturing_capacity, factory_locations, quality_certifications, testing_lab, manufacturing_approvals |
| Healthcare & medical supplies | healthcare_categories, drug_device_licenses, regulatory_approvals, cold_chain, clinical_technical_staff, healthcare_service_network |
| Facility management | facility_services, facility_staffing, facility_equipment, facility_compliance, facility_sites |
| Transport & logistics | fleet_types, transport_routes, transport_licenses, warehouse_capacity, tracking_systems, special_handling |
| Security services | security_services, security_licenses, security_staff, security_equipment, security_compliance |
| Education & training | training_domains, accreditations, faculty_profiles, training_facilities, training_capacity |
| Agriculture & food supply | agri_products, food_agri_licenses, storage_processing, sourcing_capacity, food_quality |
| Other / custom sector | custom_sector_description, custom_sector_capabilities |

Sector hints used by the score exist for the first twelve sectors (`SECTOR_HINTS` in `eligibility_matcher.py`).

---

## 12. Configuration files

### `scheduler_config.json`

| Key | Used by | Default (in code) | Meaning |
|---|---|---|---|
| `enabled` | scheduler | `false` | Daily automatic run on/off |
| `time` | scheduler | `"09:30"` | Daily run time, `HH:MM`, local time |
| `run_pdf_after_crawl` | scheduler | `false` | Run the PDF scraper after a scheduled crawl |
| `keywords` | crawler, PDF scraper, GAIL keyword gate | crawler/PDF fallback: solar, construction, electrical | Search terms |
| `max_pages` | crawler | 100 | Maximum listing pages **per keyword** (UI allows 1–500) |
| `max_results` | crawler | 100 | Maximum tenders per crawl (UI allows 1–5000) |
| `max_tenders_to_check` | PDF scraper | 100 | How many saved tenders get their PDF fetched (UI allows 1–5000) |
| `max_pdf_size_mb` | PDF scraper | 20 | Larger PDFs are skipped |
| `request_delay_seconds` | PDF scraper, corrigenda | 1 (min 1) | Pause between tenders |
| `page_delay_seconds` | crawler | 2 (min 1) | Pause before each Next click |
| `fetch_corrigenda` | PDF scraper | `true` | Set `false` to skip corrigenda (edit by hand) |
| `pdf_keywords` | PDF scraper | none | Optional separate keyword list for the PDF `matched_keywords` info |

Settings take effect the next time a script starts; a running script keeps its values. The Schedule page edits `enabled`, `time`, `run_pdf_after_crawl`, `keywords`, `max_pages`, `max_results`, `max_tenders_to_check` and carries over `max_pdf_size_mb`, `request_delay_seconds`, `page_delay_seconds` (see section 20 about the other keys).

### `matching_policy.json` (defaults used if missing or invalid)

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

- `prefilter_skip_stage2`: skip similarity and scoring for tenders that are not POTENTIAL. `false` runs everything, as before.
- `matching_engine`: `openai` (default; the legacy approach is the automatic fallback) or `legacy`. `openai_model`, `openai_chunk_tokens`, `openai_max_chunks_per_tender` and `openai_max_concurrency` tune the OpenAI engine (see [PREQUALIFICATION.md](PREQUALIFICATION.md#168-policy-keys-matching_policyjson)).
- `oem_authorization_gem_list_mandatory`: `false` (default) means an OEM authorization in the GeM *Document required from seller* list is only *Needs verification*. `true` makes it a hard failure; in the validation run that dropped Selected from 162 to about 47 ([PREQUALIFICATION.md](PREQUALIFICATION.md), section 10).

### `gail_config.json`

`{ "gail_root": "<absolute path to Gail_crawler2>" }`. Overridden by `TENDERCRAWL_GAIL_ROOT`.

### Environment variables (bridge)

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8787` | Bridge port |
| `TENDERCRAWL_ROOT` | parent of `frontend/` | Folder with the scripts and JSON files (point it at a copy for testing) |
| `TENDERCRAWL_GAIL_ROOT` | from `gail_config.json` | GAIL crawler folder |
| `OPENAI_API_KEY` | none | OpenAI key for the matcher scripts, unless it is in the env file |
| `COMPANY_ENV_FILE` | `.env` next to the scripts | Env file that holds `OPENAI_API_KEY` |
| `TENDERCRAWL_MATCH_MODEL` | policy `openai_model` | Model used for matching |

The bridge does not load `.env` by itself; export the variables or prefix the command.

---

## 13. The Node bridge and its API

`frontend/server/index.ts` is a small Express server that mirrors `dashboard.py`. It never edits Python code, never installs anything, and listens only on `127.0.0.1`. Every request reads the JSON files fresh from disk.

**Jobs it may start** (nothing else):

| Job | Script | Log |
|---|---|---|
| `crawler` | `tender_scrapper.py` | `crawler.log` |
| `pdf` | `pdf_scrapper.py` | `pdf_scraper.log` |
| `matcher` | `eligibility_matcher.py` | `eligibility_matcher.log` |
| `gail_listing` … `gail_info` | GAIL scripts (in the GAIL folder) | `gail_*.log` |
| `gail_matcher` | `gail_matcher.py` | `gail_matcher.log` |

Jobs run detached with `cwd` = project root (GAIL steps: the GAIL folder) and their output is appended to the log after a `===== Started <time> =====` line. A script is never started twice: the bridge checks its own runs and any Python process already running that script (found with `ps`), such as one started by the scheduler.

**Endpoints**

| Method & path | Does |
|---|---|
| `GET /api/status` | Running GeM jobs |
| `GET /api/overview` | Tenders, crawl meta, PDF rows and counts, PDF file map, config, eligibility summary and results, profile summary, running jobs |
| `GET /api/tenders` | Tenders, crawl meta, PDF file map |
| `GET /api/eligibility` | Full `eligibility_results.json`, plus `profileReady`, `tendersExist` |
| `GET /api/eligibility/download` | Download `eligibility_results.json` |
| `GET /api/profile` / `PUT /api/profile` | Read / validate and save `company_profile.json` |
| `GET /api/sector-fields` | `sectorFields.json` |
| `GET /api/config` / `PUT /api/config` | Read / validate and save `scheduler_config.json` |
| `POST /api/run/:job` | Start `crawler`, `pdf` or `matcher` (matcher needs a profile and `tender_results.json`) |
| `POST /api/run-pipeline` | Crawler → PDF → matcher chain |
| `GET /api/logs/:name` | Last 12 000 characters of `crawler`, `pdf_scraper`, `scheduler` or `eligibility_matcher` log |
| `GET /api/pdf/:filename` | A PDF from `downloaded_pdfs/` |
| `GET /api/corrigendum/:filename` | A PDF from `downloaded_pdfs/corrigenda/` |
| `GET /api/gail/status` | GAIL configured?, Python found?, scripts found, running jobs, output timestamps, matcher report |
| `GET /api/gail/tenders` | GAIL tenders with documents (and whether each PDF is on disk) |
| `GET /api/gail/eligibility` | `gail_eligibility_results.json` |
| `GET /api/gail/eligibility/download` | Download it |
| `POST /api/gail/run/:job` | Start one GAIL step |
| `POST /api/gail/run-pipeline` | All six GAIL steps in order |
| `GET /api/gail/logs/:name` | A GAIL step's log |
| `GET /api/gail/document/:tenderId/:category/:filename` | A PDF from `Gail_crawler2/output/documents/<id>/<tender|corrigenda>/` |

Errors come back as `{ "error": "...", "errors": [...] }` with a matching HTTP status (400 bad input, 409 already running, 422 validation failed, 503 GAIL not configured). With `--static` it also serves `frontend/dist/`.

---

## 14. The web frontend

React 18, Vite, TypeScript, Tailwind, React Query, React Router, Recharts, lucide-react.

**Data flow:** pages call hooks in `src/api/client.ts` (`useOverview`, `useTenders`, `useEligibility`, `useProfile`, `useConfig`, `useLog`, `useStatus`, `useRunJob`, `useRunPipeline`, `useSaveProfile`, `useSaveConfig`, and the `useGail…` equivalents). Job status is polled every 10 s only while a job runs (GAIL: every 3 s). When a job finishes, all data queries reload (GAIL pages reload only GAIL queries). Saving the profile or config reloads the affected queries.

**Pages**

| Route | Page | What it shows |
|---|---|---|
| `/` | Overview | KPIs (bids, PDF downloads, scheduler, last update), activity chart by start date, latest tenders (sort, status filter, multi-select copy of bid IDs), pipeline progress, top match, run buttons |
| `/tenders` | Tender listings | Every tender; search, keyword filter, sort; GeM link and saved PDF; crawl details and stop reason per keyword |
| `/eligibility` | Eligibility matching | Score, Decision, match level, PDF text status; All / Selected / Rejected filters; per-tender drawer; Diagnostic report; Run suitability matching; JSON download |
| `/profile` | Company Profile | The profile form, including sector-specific fields and custom fields |
| `/schedule` | Schedule & keywords | Schedule switch, run time, limits, keywords, run-PDF-after-crawl |
| `/logs` | Logs & tools | Crawler, PDF scraper, scheduler and matcher logs; merged run button |
| `/gail/tenders` | GAIL tenders | GAIL list, detail drawer with documents and corrigenda, pipeline and single-step buttons, step progress, logs |
| `/gail/eligibility` | GAIL eligibility | Same as Eligibility, plus keyword match column / filter and GAIL extras |

The top bar has a global search (Ctrl/⌘ K), Refresh, and Run crawler. Tender states: *Open*, *Closing soon* (≤ 3 days), *Closed*, *No end date*. Optional: put a photo at `frontend/public/bg.jpg` to use it as the backdrop.

---

## 15. The scheduler

`scheduler.py` loops forever, every 20 seconds:

1. Reads `scheduler_config.json`.
2. If `enabled` is true, the clock matches `time` (to the minute) and it has not run today:
   - runs `tender_scrapper.py` (output to `crawler.log`);
   - if that exits 0 and `run_pdf_after_crawl` is true, runs `pdf_scrapper.py` (to `pdf_scraper.log`).
3. Logs its own activity to `dashboard_logs/scheduler.log`.

It does **not** run the matcher; run that from the website. It must be kept running in its own terminal.

---

## 16. The Streamlit dashboard (fallback)

`dashboard.py` is the original UI: Overview, Company Profile, Eligibility, Schedule, Crawler controls. It reads and writes the same files and launches the same scripts (with `.venv/bin/python`). It is also the source of `SECTOR_FIELDS`; after editing that dictionary, run `npm run extract:sectors` in `frontend/` so the React app gets the change.

---

## 17. Tests and check scripts

Run from the project root with the project's Python:

```bash
.venv/bin/python tests/test_gem_bid_parser.py        # parser against PDFs in downloaded_pdfs/
.venv/bin/python tests/test_exemption_detector.py    # exemption detection cases and accuracy
.venv/bin/python scripts/check_gail_matcher.py       # GAIL adapter checks (needs GAIL output)
```

All three are read-only. The two tests print PASS / FAIL results; the GAIL check prints example results for review. The parser test needs downloaded bid PDFs to be present.

---

## 18. Logs

All in `dashboard_logs/`:

| Log | From |
|---|---|
| `crawler.log` | `tender_scrapper.py` |
| `pdf_scraper.log` | `pdf_scrapper.py` (includes `Corrigendum i/n: …` lines) |
| `eligibility_matcher.log` | `eligibility_matcher.py` |
| `scheduler.log` | `scheduler.py` |
| `gail_listing.log`, `gail_details.log`, `gail_documents.log`, `gail_pdf_text.log`, `gail_info.log`, `gail_matcher.log` | GAIL steps |

Each run starts with `===== Started <time> =====`. Pipeline skip notes ("… skipped: … exited with code N") are added to the log of the step that failed. Logs grow forever; archive or delete old ones.

---

## 19. Security model

- The bridge listens only on `127.0.0.1`.
- Requests whose `Host` is not `127.0.0.1` / `localhost` are refused (DNS rebinding). Non-GET requests with a foreign `Origin` are refused (cross-site requests).
- Only the whitelisted scripts can be started, and only the listed logs can be read.
- PDF routes accept only plain file names, resolve real paths, and serve only files directly inside the expected folder.
- `company_profile.json` holds company and financial data; do not share it outside your organisation. `.env`, logs, PDFs and the virtual environment are git-ignored.

---

## 20. Known limitations and issues

**Behaviour by design**

- A screening aid, not a legal decision. Only the checks in sections 7 and 8 can reject a tender.
- The matcher reads whatever is currently in the data files. Re-run it after a new crawl or a profile change, otherwise the Eligibility page shows old results.
- A crawl stops at the first limit reached (pages per keyword or total tenders).
- GeM may change its page layout or block automated requests; then the crawler finds nothing.
- Scanned PDFs need Tesseract; OCR covers at most 10 pages per PDF.
- Empty profile fields are treated as "not provided".
- With the default policy, a company registered as a Startup is Rejected for every tender that has a turnover or experience criterion but no Startup relaxation.

**Running on Windows** (the project was built on macOS)

- The Python paths are hard-coded as `.venv/bin/python` (bridge, scheduler, `dashboard.py`). On Windows the venv's Python is `.venv\Scripts\python.exe`, so jobs cannot start as is.
- A `.venv` or `frontend/node_modules` copied from a Mac will not work on Windows (macOS Python; darwin-only esbuild / rollup builds). Recreate the venv and run `npm install` on the target machine.
- The duplicate-run check uses `ps`. When `ps` is missing it fails silently, so only runs started by the bridge itself are detected.
- Windows Smart App Control can block the DLLs of pandas, scikit-learn and sentence-transformers ("An Application Control policy has blocked this file").
  - Effect: OCR, TF-IDF and/or semantic similarity become unavailable. The matcher falls back to rules and its other score components, and text-layer PDFs still extract.
  - Fix: allow the venv's packages or turn Smart App Control off, then re-run.
- `gail_config.json`, and the `saved_path` values in `pdf_results.json`, contain absolute paths from the machine that produced them. Fix `gail_root` and re-run the PDF step after moving the project.

**Known code issues**

- Saving the Schedule page rewrites `scheduler_config.json` without `fetch_corrigenda` and `pdf_keywords`, so those hand-set keys are lost (corrigenda fetching then defaults back to on).
- When a PDF's `saved_path` cannot be found, the matcher's fallback guesses the bid ID from the file name up to the first underscore (`GEM_2026_B_…` → `GEM`), so the PDF text does not reach the right tender.
- Two separate Startup / MSE detectors exist: `_company_status` in `eligibility_matcher.py` (EMD and purchase-preference rows) and `exemption_detector.detect_company_status` (exemption checks). They use different rules and can disagree for the same profile.
- `tender_scrapper.py` reads `scheduler_config.json` from the current working directory, not from the script's folder. Run it from the project root (the bridge and scheduler already do).
- The diagnostic report's footnote says only turnover and experience are checked automatically; more checks exist (section 7).
- Every tender gets a "Tender PDF text" supporting-evidence line, because `decision.ts` compares the status with `"ok"`, a value the matcher never writes.
- `/api/overview`, which the sidebar also calls, parses the whole `eligibility_results.json` (can be many MB) on every request.

---

## 21. Troubleshooting

| Problem | Fix |
|---|---|
| `node: command not found` | Open a new terminal, or `export PATH=/opt/homebrew/bin:$PATH` (macOS) |
| "Python environment not found" | Create `.venv` in the project root (section 3); on Windows see section 20 |
| "Save a complete Company Profile first" | Fill in and save the Company Profile page |
| "… is already running" | Wait, or check the Logs page / `ps` |
| Crawler finds nothing | Check the keywords and `dashboard_logs/crawler.log`; GeM may have changed its layout or blocked the request |
| PDF text empty | Scanned PDF: install Tesseract. Also check that `saved_path` in `pdf_results.json` exists on this machine |
| Corrigenda all "not checked" | See `pdf_scraper.log`; GeM listing or CSRF token not reachable |
| GAIL pages say "not configured" | Fix `gail_root` in `gail_config.json` or set `TENDERCRAWL_GAIL_ROOT` |
| Port in use | `pkill -f "tsx server/index.ts"` and start again |
| `npm run dev` fails on esbuild / rollup | `node_modules` was installed on another OS: delete it and run `npm install` |
| Eligibility shows old results | Re-run matching |

---

## 22. Responsible use

Crawl at modest limits (the delay settings exist for this) and follow the GeM and GAIL portals' terms of use. Do not run two copies of the pipeline. Do not edit the JSON files by hand while a script is running. Back up `company_profile.json`, `scheduler_config.json` and the result files regularly.

More detail: [SOP.md](SOP.md) (step-by-step procedure), [WORKFLOW.txt](WORKFLOW.txt) (plain-text workflow), [frontend/README.md](frontend/README.md) (frontend notes).
