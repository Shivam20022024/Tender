# TenderCrawl Complete Integrated

> **Company handoff:** the destination is the existing **PRIVATE** repository `Novalantis/TenderFilter`. This transfer is explicitly authorized by the requester; it is not a public release. Final handoff does not claim completed fresh-clone verification: that installation was stopped at the requester's instruction. No additional tests or installations were performed for the push.


Company onboarding, GeM/GAIL tender collection, company-to-tender screening, and individual eligibility PDF reports in one local application. This repository is a **source-code handoff**, not a copy of an operator's installed environments or saved company data.

The application and matching code are preserved from the integrated source at commit `92bfc43fe36b828c16d4d60ad675a527141f313c`. Packaging adds isolated Windows setup and portable launch configuration. It does not change extraction prompts, OCR implementation, matching/scoring/filtering algorithms, crawler behavior, or report rendering.

## Requirements

- Windows 10/11 x64, Python **3.12 x64** with the `py` launcher, and an Internet connection for initial dependency downloads. Python 3.12.10 was used for the company runtime in the source installation.
- Git if cloning; a downloaded ZIP also works. Node **22.23.5** is installed locally by setup with SHA-256 verification; no global Node installation is required.
- Several GB of free disk space for Python packages, Chromium and optional semantic-model packages. These are installed under ignored `.local` and are not Git LFS assets.
- A private OpenAI API key only when you choose live company extraction. Manual onboarding and viewing saved local data do not require one.
- **GAIL/scanned-tender OCR:** install a Windows Tesseract executable separately, including English data. For example, use the trusted installer your organization approves, or `winget install --id UB-Mannheim.TesseractOCR --exact`. Ensure `tesseract.exe` is in PATH. Setup reports its absence rather than silently claiming GAIL OCR is ready. Company OCR uses PyMuPDF plus the separately downloaded, checksum-verified English traineddata.

## Windows setup

In PowerShell, from this repository:

```powershell
py -3.12 --version
.\Setup-Windows.cmd
```

Setup creates three **new isolated environments** for company extraction, the existing application/matcher, and GAIL; installs their pinned direct dependencies; installs Chromium; downloads the exact English traineddata used by the source company worker; runs `npm ci` against the inherited frontend lockfile; and builds the current frontend. It creates only local private/runtime configuration. No company document extraction, paid API request, tender crawl, matching job or scheduler is started.

For the existing optional semantic model, preload the free model download when desired:

```powershell
.\Setup-Windows.cmd --download-model
```

This loads `sentence-transformers/all-MiniLM-L6-v2`, the same model identifier used by the unchanged matcher. The identifier follows upstream's default revision, as in the application; it is not a new pinned scoring model. Installed Python packages are pinned in the requirement files, while frontend transitive dependencies are pinned in `frontend/package-lock.json`. Python transitive resolutions are recorded locally by pip and may change when upstream permits them.

For a smaller installation, `--skip-semantic` omits only the libraries the existing matcher already treats as optional. Its existing fallback then applies; this is not equivalent to claiming semantic-model verification. Rerun setup without that option to install them later. Do not combine `--skip-semantic` and `--download-model`.

All dependencies are installed through their package managers or documented public download endpoints. No machine-specific virtual environment, `node_modules`, browser binary, API key, document or model cache is copied from the original installation.

The existing HTML also requests Inter/Source Serif interface fonts from Google Fonts; browser/system fallback fonts apply if that CDN is unavailable. The five PDF font files are bundled locally with their original notices and do not require that CDN.

## Private OpenAI configuration

Setup creates **`.local/company.env`** from the empty template in `config`. Open that local file and set:

```dotenv
OPENAI_API_KEY=your_actual_private_key_here
```

Do not paste a key into source, README, a screenshot, a GitHub issue, or a commit. `.local/` is ignored. Setup never asks for, prints or validates a real key with an API call. The extraction worker reads the private file named in local settings. Its existing model is `gpt-4.1-mini-2025-04-14`, with its existing prompt, request timeout and retry policy.

## Launch and stop

```powershell
.\Start-Integrated.cmd
```

Open **http://127.0.0.1:8792/profile**. Keep the terminal open. Startup refuses to take over an occupied port or stop another process. The current production frontend build is served by the Express bridge. Rebuild after editing frontend source with:

```powershell
.\Start-Integrated.cmd --build
```

To verify another copy alongside an existing app:

```powershell
.\Start-Integrated.cmd --port 8892
```

Use Ctrl+C to stop the launcher. The unchanged bridge launches engine jobs as detached processes; an already running crawl/matcher can outlive the web server. Check job status/logs before closing a terminal, and do not assume a page reload cancels a job. The server binds only to loopback; this is not public website deployment.

Local executable and resource paths are generated in ignored `.local/settings.json`. If the repository is moved, rerun setup to recreate paths for the new folder. The launcher discovers Tesseract in PATH and the usual Windows installation directories. No path to the original operator's workspace is required.

## Architecture and files

```mermaid
flowchart LR
  UI[React frontend] --> API[Local Express bridge]
  API --> Worker[Company extraction and review worker]
  Worker --> Profile[Runtime company_profile.json]
  API --> GeM[Existing GeM crawler and PDF scraper]
  API --> GAIL[Existing GAIL stages]
  GeM --> Match[Existing eligibility matcher]
  GAIL --> Match
  Profile --> Match
  Match --> Assessments[Local assessment JSON]
  Assessments --> UI
  UI --> PDF[Existing individual-tender PDF renderer and fonts]
```

| Location | Responsibility |
| --- | --- |
| `frontend/src/routes/CompanyOnboarding.tsx` | Current P0 upload, review, manual corrections and Save UI |
| `frontend/server/companyOnboarding.ts` | Multipart uploads, extraction jobs, review and versioned publication |
| `frontend/server/companyProfileAdapter.ts` | Legacy profile compatibility and stale-assessment visibility guard |
| `company_profile.py`, `company_profile_extract.py` | Existing schema, grounding, normalization, native/OCR ingestion and provider request |
| `frontend/server/index.ts` | Existing local APIs and GeM/GAIL job orchestration |
| `tender_scrapper.py`, `pdf_scrapper.py`, `gem_corrigendum.py` | Existing GeM listing/document/corrigendum workflow |
| `eligibility_matcher.py`, `gem_bid_parser.py`, `exemption_detector.py` | Existing company comparison, tender conditions and exemptions |
| `Gail_crawler/Gail_crawler2/`, `gail_matcher.py` | Existing GAIL collection/extraction and shared-matcher adapter |
| `frontend/src/reports/`, `frontend/src/components/DownloadReportButton.tsx` | Existing report model, renderer, fonts and download controls |
| `scripts/bootstrap.py`, `scripts/launch.py` | Dependency setup, portable paths and isolated runtime preparation only |
| `requirements-*.txt`, `frontend/package-lock.json` | Dependency specifications |
| `tests/`, `frontend/tests/` | Existing tests and explicitly invoked verification utilities |
| `dashboard.py`, `scheduler.py`, auxiliary source tools | Preserved legacy dashboard/scheduling and diagnostic source; not auto-started |

## Data and profile contract

The Node bridge and unchanged Python script copies use the **same** `runtime/integration/app/company_profile.json`. Startup copies source scripts there and seeds only missing generic scheduler/policy configuration. It never imports the original operator's data or replaces a saved runtime profile, tender file or assessment.

Company saves retain both legacy flat fields and `company_profile_v1`: document provenance, review input, financial-year records, projects, credentials, recognition, mode and preferences. Explicit zero remains distinct from unknown. Missing turnover/net-worth scalars remain unknown; no arbitrary FY average or qualification is invented. The existing matcher still consumes flat financial scalars, so structured FY observations can coexist with financial conditions requiring verification.

DPIIT Startup and Micro/Small/Medium recognition are independent. Selecting a mode does not establish recognition. Maximum EMD is stored at `company_profile_v1.preferences.max_emd_inr`; no new EMD tender filter is introduced. The publication adapter maps `Private Limited Company` to the legacy `Private limited` enum while retaining the structured original. Unresolved company-name evidence still needs the existing explicit field-level confirmation.

Profile Save preserves assessment files. Earlier assessments are hidden by the API when they predate or belong to another saved profile. Use the existing matching action to generate current results; reports reproduce stored assessments and do not independently rerun eligibility.

GAIL writes its own ignored `Gail_crawler/Gail_crawler2/output` tree. Company uploads, private keys/settings, current company profiles, tender results, PDFs, OCR text, logs and model/browser caches are not distributed in this handoff. A new installation therefore starts without the original demo company's records.

## Company workflow

1. Open Company Profile and choose Startup, MSME or Experienced Company.
2. Select PDFs in the five document sections. A section is a recommendation; relevant information is accepted from any document.
3. Limits remain 10 PDFs, 25 MiB per file, 50 MiB unique total, 100 pages and 12 OCR pages.
4. Choose Extract only when you authorize a paid provider call. Select the intended subject and apply its draft.
5. Review evidence and unknowns. Correct, explicitly confirm as self-declared, or skip uncertain values. Confirm business sectors, review, Save and reload.

Document support is not independent authentication. Invalid identifiers and unsupported completion/recognition claims are not silently confirmed.

## GeM workflow

Use the existing tender-listing/crawler controls and scheduler settings. The existing pipeline collects tenders, downloads PDFs and checks corrigenda, then runs matching. Existing local tender data can be matched independently without a new crawl. Open `/tenders` and `/eligibility`; use the existing individual-tender report button after an assessment exists. Avoid rerunning a crawl just to view saved results.

Downloads, corrigendum requests, local OCR/model initialization and document sizes affect elapsed time. The number of listed tenders is not a reliable runtime estimate. Screening results require human verification and are not legal qualification decisions.

## GAIL workflow and existing limitations

The six existing stages are listing, details, document download, PDF text/OCR, tender-information extraction, and matching. Startup configures the actual `Gail_crawler/Gail_crawler2` path. It does not automatically run any stage.

The original last observed GAIL run completed stages 1-3, had 29 OCR failures in stage 4 because Tesseract was unavailable despite process exit 0, completed stage 5 over available text, and ended stage 6 with Windows `0xC000013A` without a traceback. Its interruption trigger was not established. Packaging does not fix, retry, or assert successful execution of that workflow. Older text files can remain in GAIL's output tree; a successful exit does not certify complete extraction coverage. This handoff starts without those old outputs.

## Verification and tests

Fresh-install/clone observations are recorded in `HANDOFF_VERIFICATION.md`. They distinguish actual dependency installation and HTTP/browser startup from live provider, crawler, scoring and OCR execution. No paid extraction or fresh crawl is part of handoff verification.

Existing focused unit checks can be invoked explicitly after setup, for example:

```powershell
.local\venvs\company\Scripts\python.exe -m pytest tests/test_company_onboarding.py
.local\tools\node-v22.23.5-win-x64\node.exe frontend/node_modules/tsx/dist/cli.mjs --test frontend/server/onboardingRefinement.test.ts
```

Some preserved diagnostic/live-job scripts contact public portals or write their own test outputs; inspect them before invoking. Do not run a broad collection of live scripts during a demo.

## Security, licensing and publication

- This repository is intended to contain source/resources only, with a complete manifest and exclusion summary. The old Git history and tracked runtime datasets are not imported.
- The PDF fonts retain their SIL OFL notices under `frontend/src/reports/assets` and the public font notice. Runtime dependencies retain their separate upstream licenses; PyMuPDF has AGPL/commercial licensing terms that the project owners must review for their distribution/use.
- A project-wide software license has **not** been invented or assigned. The team must confirm its authority to publicly release the combined code and choose any desired project license. Public visibility alone is not a new license grant.
- Initial setup uses Node's official distribution, PyPI/npm, Microsoft Playwright browser downloads, and a pinned `tesseract-ocr/tessdata_fast` asset. Optional semantic-model loading contacts Hugging Face. No paid storage or Git LFS is needed for the source/resources in this handoff.
- Any future PUBLIC release remains gated on separate owner authorization. The current PRIVATE company-repository transfer is authorized.

Legacy source helpers and launchers from the working project are retained for completeness. Use Setup-Windows.cmd and the prepared portable Start-Integrated.cmd for the documented workflow; older delivery launchers can reference obsolete local layouts.
