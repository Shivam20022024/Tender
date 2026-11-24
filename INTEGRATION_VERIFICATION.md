# Focused integration verification

Observed 23 November 2026 IST. Site left running: **http://127.0.0.1:8792/profile**. One Express process (PID 26112) serves current built React assets and the real API. Startup: `Start-Integrated.cmd`. Base is the fetched latest source branch at `51fd384958ad62c66e4551accee5013d1b41bafe`; integrated worktree remains detached and uncommitted.

| Check | Result | Evidence / limit |
| --- | --- | --- |
| P0 onboarding page | PASS | Current component, exact corrected main upload heading and unchanged supporting-documents `(Optional)` label observed in browser. TypeScript + production build passed. |
| PDF uploads | PARTIAL | Five selected synthetic filenames displayed in their categories, including two company PDFs; all five category controls and enabled extraction button present. A new valid multipart upload was not submitted because it immediately starts paid extraction. |
| Live extraction | NOT VERIFIED in integrated site | Existing saved five-PDF Apex response replayed; no new provider request or OCR rerun. Current worker and normalizer match the P0 source byte for byte. |
| Review | PASS | Applied saved extracted subject; local Check draft changes endpoint worked. Skipped fictional PAN/GSTIN and assumed workforce. Existing uncertainty warnings remained actionable. |
| Profile Save | PASS | Actual browser PUT returned HTTP 200, exact disk path and SHA-256 version. |
| Disk/API persistence | PASS | Actual disk JSON equals API profile. Reload retained company, LLP, MSME mode, confirmed sectors and EMD 500000. Structured profile retains four normalized financial records, three project records, one credential, sources and review input. |
| Matcher input | PASS | Effective profile is `runtime/integration/app/company_profile.json`; running matcher absolute script path was in that same directory. Runtime script copies match authoritative source hashes. Profile version remained unchanged through matching/PDF export. GAIL imports the same unchanged matcher profile path. |
| GeM matching | PASS for one focused real invocation | Existing UI action ran unmodified `eligibility_matcher.py`; exit 0. One real public tender evaluated, one PDF with native PyMuPDF text. No new tender fetch. |
| GAIL matching | NOT VERIFIED | Actual source directory, Python and all six entry points resolve through existing overrides. Listing page loads; matcher/crawlers were not invoked. |
| Eligibility display | PASS for GeM | Fresh row and report button displayed after matching; old rows hidden before matching. Existing verdict was POTENTIAL with Manual Review Required, not a claim of legal qualification. |
| Individual-tender PDF | PASS for GeM | Existing button downloaded a valid 14-page, 78,578-byte PDF. Opened with PyMuPDF; saved company name, bid ID and fresh assessment timestamp recovered. No PDF code changed. |
| Fresh crawl | NOT VERIFIED | No crawler executed. |

## Concrete smoke data

Company: **Apex Integrated Technologies LLP** (synthetic). Confirmed sectors: IT services and Equipment supply. EMD preference: INR 500000 at `company_profile_v1.preferences.max_emd_inr`. Both recognition statuses remain unknown despite MSME mode. Fictional financials retain three FY turnover records plus a net-worth record with unknown currency/value and `usable=false`; root turnover/net worth remain null. Three project records retain their underlying evidence but normalized completion status is unknown. The UI retains raw review input separately; normalized duplicate financial records are consolidated by unchanged P0 rules. This is an integration test, not a new extraction-accuracy evaluation.

Tender: **GEM/2026/B/8191689**, electronic pocket dosimeters/readers. Original public PDF copied from existing local tender data; no network fetch. Matching started 02:23:58 IST and completed 02:26:04 IST (about 126 seconds, including local library initialization). Assessment generated **02:26:02 IST**. Actual recommendation: **Manual Review Required**, including financial-capacity and local-content verification. No eligibility or production-readiness claim is made.

Export: `runtime/integration/evidence/TenderCrawl_GeM_GEM_2026_B_8191689_20261122T205722Z.pdf`; exported 02:27:22 IST. Its existing disclaimer says profile version is not recorded in assessment/PDF metadata. This focused check establishes correspondence through the unchanged profile hash, matching company/bid identity and new assessment time; permanent version stamping was not added.

## Preservation and limits

SHA-256 checks show both assessment files unchanged immediately after profile Save. The authorized matcher subsequently replaced only its isolated GeM output; baseline copies remain in evidence. Original source checkout datasets, original P0 profile/data and reference directories were not written. Original P0 branch/HEAD and its 11 changed/untracked files remain intact; copied P0 source fingerprints match before/after. Only the five approved existing authoritative files differ. Matchers, crawlers, scoring/filtering/scheduling, PDF modules/assets and unrelated pages have no Git diff.

No paid calls, crawls, commits, pushes, merges or public deployment. GAIL matching and integrated live upload/extraction require later verification. FY financial records are preserved, but the existing matcher consumes flat financial scalars: no arbitrary FY/average is selected. EMD remains a preference, without new filtering.

Browser observations recorded no console errors or page exceptions. Existing React Router future-version warnings remain. Build succeeded with existing background-image-resolution and chunk-size warnings. The full historical regression suites were not rerun. A preliminary type check ran before dependency installation finished and reported incomplete dependencies; the actual launcher build passed after installation. Read-only verification-script checks were repeated to wait for cached job status and correct a Python Playwright harness property; matching itself ran exactly once.

Evidence: `runtime/integration/evidence/save-readback.json`, `smoke-results.json`, `profile-reloaded.png`, `gem-assessment.png`, downloaded report/text, baseline assessment copies, and `runtime/integration/app/dashboard_logs/eligibility_matcher.log`.
