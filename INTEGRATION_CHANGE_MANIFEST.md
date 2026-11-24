# Focused integration changes

## Existing authoritative files modified

| File | Purpose |
| --- | --- |
| `frontend/src/App.tsx` | Route Company Profile to the current P0 component. |
| `frontend/server/index.ts` | Mount onboarding, reuse existing read/build/write and job guards, return profile versions, delegate reviewed saves and install freshness middleware. |
| `frontend/src/api/client.ts` | Versioned profile types; refresh GAIL queries after save as well. |
| `frontend/package.json` | Add only P0-pinned `multer` 2.5.0 and `@types/multer` 2.3.0. |
| `frontend/package-lock.json` | Resolve those upload dependencies while retaining existing dependency pins, including PDF reporting. |
| `.gitignore` | Exclude newly generated GAIL outputs from accidental staging; existing local outputs remain on disk. |

## Owned modules added from current P0

`company_profile.py`, `company_profile_extract.py`, `requirements-onboarding.txt`, `frontend/src/lib/onboarding.ts` are unchanged copies.

`frontend/server/companyOnboarding.ts` retains the P0 workflow but calls the isolated publication adapter and preserves assessment files instead of deleting them. Rollback covers only the profile.

`frontend/src/routes/CompanyOnboarding.tsx` retains P0 layout and behavior. The main upload heading loses only its `(optional)` suffix. The save success message accurately says assessments are preserved and matching must be rerun.

## Small integration additions

- `frontend/server/companyProfileAdapter.ts`: retain zero counts, supported recognition text, unknown completion-history wording; API freshness guards prevent old rows/PDFs appearing as current without deleting their files.
- Meridian Save compatibility: the adapter maps the extracted `Private Limited Company` label to the legacy `Private limited` enum without changing structured source data; the bridge preserves detailed validation errors.
- `prepare-integrated-runtime.py`: refresh selected unchanged source scripts in an isolated writable runtime; preserve data.
- `Start-Integrated.cmd`: correct current source build, supported local environments, isolated data root and actual GAIL path.
- This manifest, `FINAL_INTEGRATION_README.md` and `INTEGRATION_VERIFICATION.md`.
- `.local/.gitignore` and `runtime/integration/.gitignore`: keep local configuration, dependencies referenced by path, data and verification outputs out of the handoff.
- `local-settings.example.json`: credential-free local path template.
- Existing P0 tests: `tests/test_company_onboarding.py` and `frontend/server/onboardingRefinement.test.ts` copied without modifying the original P0 workspace.

No source changes to matcher, crawler, scoring, eligibility, tender filtering, scheduler, PDF renderer/model/fonts/buttons, unrelated routes, original P0 workspace, or the authoritative branch. The integration is published separately on its new feature branch; local settings, uploads, data and generated outputs are excluded from its commit.
