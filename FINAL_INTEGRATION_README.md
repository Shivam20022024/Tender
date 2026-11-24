# Local integrated TenderCrawl

Base: `preintegration/tender_crawling-extracting-matching-filtering`, commit `51fd384958ad62c66e4551accee5013d1b41bafe`. Integration branch: `feature/company-onboarding-tendercrawl-integration`. The base branch is unchanged.

## Start

On this Windows machine, run `Start-Integrated.cmd` from this folder. It checks port 8792, refreshes unchanged Python runtime copies from current source, rebuilds the current frontend, and starts the real Express server. Open **http://127.0.0.1:8792/profile**. A server already occupying that port is left alone.

Local interpreter, Node, dotenv and OCR-data **paths** are in ignored `.local/settings.json`; credentials remain in the existing external dotenv file. Required environments are the compatible existing Node 22 runtime, company Python from `requirements-onboarding.txt`, TenderCrawl Python (Playwright, requests, pypdf, PyMuPDF and existing optional matching libraries), and GAIL Python from `Gail_crawler/Gail_crawler2/requirements.txt`. No environments or credentials are bundled. `npm ci` installs the pinned frontend dependencies if absent. Existing browser binaries are referenced by the launcher. Sentence-transformer downloads are disabled for this local demonstration; available local models or the matcher's existing fallback apply.

For a new Windows machine, copy `local-settings.example.json` to `.local/settings.json` and replace each path with a compatible local installation. Use Python 3.11+ virtual environments outside tracked source, install `requirements-onboarding.txt` for the company worker, and install the listed TenderCrawl packages in the application environment. Install Chromium with that application's `python -m playwright install chromium`. Update the launcher's `PLAYWRIGHT_BROWSERS_PATH` to that browser cache (normally `%LOCALAPPDATA%/ms-playwright` on Windows); its checked-in path currently references this machine's existing shared cache. Keep `OPENAI_API_KEY` only in the private dotenv file referenced by `envFile`. The worker requires a Tesseract language-data directory containing `eng.traineddata`. GAIL's separate pytesseract-based OCR additionally requires the Tesseract executable in PATH. Install frontend packages with `npm ci` inside `frontend` before the first launch, or let the launcher do it. No existing data or private settings are distributed by the integration commit.

## Source and data

- Current P0 UI: `frontend/src/routes/CompanyOnboarding.tsx`; API: `frontend/server/companyOnboarding.ts`.
- Extraction/normalization: `company_profile_extract.py`, `company_profile.py`, copied unchanged from current uncommitted P0.
- Publication/freshness boundary: `frontend/server/companyProfileAdapter.ts`.
- GeM/GAIL matchers, crawlers and PDF reporting remain the authoritative branch versions. GAIL source is `Gail_crawler/Gail_crawler2`, supplied through its existing environment override.
- Writable company-profile and GeM data lives in **`runtime/integration/app`** (ignored). Both Node and the actual matcher script copies use **that directory's `company_profile.json`**. Startup refreshes only the selected source scripts and seeds missing policy/scheduler configuration; it never replaces existing runtime profiles or tender results. GAIL's existing stages write their own configured `output` directory, also excluded from newly staged integration files.
- The initial integration smoke used one real public GeM tender and a reused saved synthetic Apex extraction. The local demo runtime has since been changed by the operator; its data is not included in Git. A fresh checkout starts without that local runtime profile or assessment data. GAIL reads its existing checkout data through the configured root.
- Evidence is in ignored `runtime/integration/evidence`. Baseline assessment copies are retained there. Runtime save preserves active GeM/GAIL assessment files; stale assessments are hidden at the API boundary until the existing matching action regenerates them. No assessment algorithm or PDF renderer changed.

## Profile contract

Reviewed P0 publication writes legacy flat fields **and** `company_profile_v1` (financial years, projects, credentials, provenance, review input, mode and preferences). Explicit workforce/experience zero survives the old builder. Missing completion history is described as requiring verification. Only the P0 normalizer's supported affirmative recognition flags generate legacy recognition text; selecting Startup/MSME mode does not confer recognition. Unknown recognition remains unknown in the structured profile. Annual turnover and net-worth scalars remain unspecified: no financial year or average is invented. This means existing financial eligibility checks can still require verification despite structured FY records. Maximum EMD is retained at `company_profile_v1.preferences.max_emd_inr`; EMD filtering is not added.

## Two-minute demonstration

1. Open `/profile`. The main heading is **Upload relevant PDFs**; the supporting-documents heading still says **(Optional)**.
2. In this demo workspace, inspect the already saved Meridian profile. Existing extraction responses can be reviewed using their local extraction reference; they are not bundled in Git. For a separately authorized live demonstration, choose your PDFs in the five sections and use **Extract company information**; that button makes a paid provider request.
3. Review fields/warnings, confirm appropriate sectors and EMD, check the reviewed confirmation, and Save. Reload `/profile` and show the same structured records.
4. Open **GeM Eligibility** to inspect saved assessments. Use the existing **Run suitability matching** action only when you intend to regenerate them using the current saved tender data. Matching is not a guarantee of qualification.
5. Open the assessed tender and use its existing eligibility-report download button. Open the PDF and check company name, bid ID and assessment time.

No automatic new paid extraction or crawler execution is part of this delivery. See `INTEGRATION_CHANGE_MANIFEST.md`, `INTEGRATION_VERIFICATION.md` and local ignored evidence for the historical verification results. Synthetic test documents and live runtime outputs are not included in Git. The final freeze checked configuration and existing UI/data without starting jobs. GAIL remains a known limitation: its last run had 29 OCR failures due to unavailable Tesseract, followed by an interrupted matcher; it is not required for the GeM demo.

## Relevant existing tests

The current P0 normalization/extraction tests are included in `tests/test_company_onboarding.py`; provider responses are mocked in extraction tests. Existing preference/sector/publication helper tests are in `frontend/server/onboardingRefinement.test.ts`. Run them, when desired, with the configured company Python's `-m pytest tests/test_company_onboarding.py` and, inside `frontend`, `node node_modules/tsx/dist/cli.mjs --test server/onboardingRefinement.test.ts`. They were not rerun during the final demo freeze. The isolated Meridian Save verification additionally confirmed the publication alias `Private Limited Company` to `Private limited`, precise validation errors, persistence and assessment preservation. A name whose evidence remains unresolved still requires the existing field-level confirmation.
