# Handoff exclusions and external resources

The complete source-folder metadata inventory covered **16,564 files**, including hidden trees. A private, local audit inventory records every original relative path, its size, inclusion/exclusion reason and hashes for copied files. That original inventory is not published because runtime/document names may be private. The release manifest contains only publication candidates.

Initial selection copied **148 project source/resource files** before adding bootstrap/dependency specifications and documentation. No original project file was changed. All copied application engines, UI/API modules, prompts, OCR implementation and PDF assets remain unchanged in meaning; ordinary Git Windows line-ending conversion is accounted for during clone checks.

| Original files excluded | Category |
| ---: | --- |
| 15,644 | Installed dependencies, private local state, caches, Git/editor/agent history |
| 744 | Runtime folders, uploads/downloads, OCR text and captured portal output |
| 13 | Private configuration or saved company/tender JSON |
| 12 | Historical delivery launchers/reports/experiments replaced by current packaging |
| 2 | Other runtime documents, backups or logs |
| 1 | Captured portal HTML rather than application UI |

File-format categories are mutually exclusive according to the recorded first matching exclusion rule. Example templates in this new handoff contain no actual API key or company qualification data.

## External resources identified in the source installation

| Resource | How the handoff reproduces it |
| --- | --- |
| Shared Node installation | Download Node 22.23.5 x64 from nodejs.org and verify its pinned SHA-256 |
| Company Python environment | New Python 3.12 environment; existing pinned onboarding requirements |
| Application/matching Python environment | New environment with pinned application and existing optional semantic package versions |
| GAIL Python environment | New environment with existing GAIL dependencies plus the necessary OCR libraries |
| Chromium/browser cache | Install through the pinned Playwright package into private `.local/browsers` |
| English company OCR traineddata | Download the exact public upstream asset, pinned revision and SHA-256; no model substitution |
| Tesseract executable | Separate Windows prerequisite for existing GAIL/scanned-tender OCR; detected/configured when installed, never blindly copied |
| Existing MiniLM cache | Optional free upstream preload using the unchanged model identifier; stored privately, not committed |
| Private OpenAI dotenv/settings | Empty template and generated local settings; operator supplies a new authorized key locally |
| Google Fonts interface styles | Existing optional CDN requests remain unchanged; PDF fonts are bundled and licensed separately |

No required project-owned code was found only in the external installed environments. Private company/tender documents and existing assessment datasets are not required source resources and are not distributed.

No file in the proposed source/resource release requires Git LFS. No storage purchase is requested. Public release remains subject to the owner-authorization gate in `PUBLICATION_REVIEW.md`.
