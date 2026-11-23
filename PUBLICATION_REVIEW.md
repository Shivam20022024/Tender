# Public-release review — approval required

Requested destination: `yasharth-stack17/TenderCrawl-Complete-Integrated`, **PUBLIC**. The authenticated account has been checked read-only. No destination repository has been created or pushed as part of preparation.

## Owner authorization

Before publication, the requester must explicitly confirm that the team/code owners, including Anurag and the relevant contributors, authorize public release of the combined source. Public means anyone on the Internet can view, clone or download it, not only named teammates. Prior permission to push a feature branch does not substitute for this public-release approval.

No project-wide license has been selected on the owners' behalf. Existing font licenses remain intact. PyMuPDF's installed metadata states dual AGPL/commercial licensing; owners must confirm the relevant distribution/use terms. This handoff does not assert legal clearance.

## Included scope

Company onboarding/extraction/normalization, GeM collection/PDF/corrigendum/matching, GAIL source and matching adapter, frontend/backend, PDF reports and licensed font assets, existing tests/diagnostic source, configuration templates, dependency specifications, Windows setup and launcher. `FILE_MANIFEST.json` lists release candidates and hashes.

Existing application engines, routes, prompts, OCR code and report logic are copied without business-logic changes. Setup/launch packaging supplies private local paths and an isolated data root. It does not repair or rerun GAIL.

## Exclusions

| Excluded category | Reason |
| --- | --- |
| `.git` from the source workspace | Do not publish old history or inherited private/generated blobs |
| `.env` variants and actual `.local` settings | Credentials/private machine configuration; only an empty example is included |
| Saved company profiles, assessments, tender results, GAIL `output`, captured portal HTML, uploaded/downloaded PDFs and OCR text | Confidential/runtime information; not needed to distribute source |
| `node_modules`, virtual environments, caches, browser installations and models | Machine-specific installed resources, recreated by setup |
| Logs, databases, backups and source-workspace verification artifacts | Runtime/history, not application source |
| Old delivery launchers, historical integration reports, retired experiments and agent caches | Reference private/obsolete layouts or duplicate current packaging |

The complete original-folder inventory and exact exclusion-by-path review stay outside the public candidate because those paths may themselves reveal private runtime/document information. Only category counts, release-relative paths and non-secret verification observations are suitable for publication.

## Remaining operational limits

- A private OpenAI key is intentionally absent. Live provider extraction is not validated during setup and costs money when an operator explicitly invokes it.
- Fresh install/start verification covers the setup scripts and expected local routes; it does not establish production readiness, legal eligibility, fresh portal access or end-to-end GAIL success.
- GAIL still has its documented prior OCR/dependency and interrupted-matcher limitations. Tesseract's executable is a separately installed prerequisite; no automatic system-wide installation is performed during verification.
- First matching-model loading can require a free upstream model download. The unchanged matcher uses its existing model identifier/default revision and fallback behavior.
- This is a local loopback application. Creating a public source repository does not deploy the application publicly or provide multi-user authentication.

Publication must stop until explicit authorization is received after reviewing these points and the actual verification report.
