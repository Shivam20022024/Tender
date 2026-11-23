# TenderCrawl frontend

React UI for Tender Intelligence. It replaces the Streamlit dashboard (`dashboard.py` still works as a fallback). The Python backend is not modified. A small Node bridge (`server/index.ts`) reads and writes the same JSON files and launches the same scripts that `dashboard.py` does.

## Run

```bash
cd frontend
npm install
npm run dev        # bridge on 127.0.0.1:8787 + Vite on http://localhost:5173
```

Production build, served together with the API from `http://127.0.0.1:8787`:

```bash
npm run build && npm start
```

Requires Node 22+ (the bridge uses `JSON.parse` source-text access to keep Python floats such as `20000000.0` intact).

## Notes

- The project root is `..` (the folder that contains `dashboard.py`). Set `TENDERCRAWL_ROOT=/path/to/root` to point the bridge somewhere else, e.g. a copy of the data for testing.
- The bridge only listens on `127.0.0.1`. It can only start `tender_scrapper.py`, `pdf_scrapper.py` and `eligibility_matcher.py`, only read the four logs in `dashboard_logs/`, and only serve PDFs from `downloaded_pdfs/`. Requests from other hosts or cross-site origins are refused.
- A script is never started twice: the bridge checks both its own runs and any Python process already running that script (dashboard, scheduler).
- `src/config/sectorFields.json` is generated from `dashboard.py`'s `SECTOR_FIELDS` without executing it. Regenerate after editing that dict: `npm run extract:sectors`.
- Optional: put a photo at `public/bg.jpg` to use it as the backdrop instead of the CSS desert gradient.

## GAIL section

The bridge also serves `/api/gail/*` for the separate GAIL crawler folder named in `../gail_config.json` (`gail_root`, or the `TENDERCRAWL_GAIL_ROOT` environment variable). Its scripts run in that folder with its own Python; matching runs in TenderCrawl via `gail_matcher.py`. The pages are `src/routes/GailTenders.tsx` and `src/routes/GailEligibility.tsx` (sidebar group "GAIL"). If GAIL is not configured, `/api/gail/*` returns a clear error and the GeM routes are unaffected.
