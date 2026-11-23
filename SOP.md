# Standard Operating Procedure — Tender Intelligence

Use this to collect tenders, check them against your company, and read the result. Purpose, tools and the underlying workings are in [README.md](README.md).

## A. One-time setup

1. Install Python 3.9+, Node.js 22+ and (optionally) Tesseract.
2. Create the Python environment and install packages (README → *Install → 1*).
3. Install the frontend packages: `cd frontend && npm install`.
4. Confirm that `.venv/bin/python` exists in the project root.

## B. Start the application

1. Open a terminal.
2. `cd <project folder>/frontend`
3. `npm run dev`
4. Open http://localhost:5173 in a browser.
5. Keep the terminal open while you work.

Production alternative: `npm run build && npm start`, then open http://127.0.0.1:8787.

## C. Set up the company profile (first time, and whenever your details change)

1. Open **Company Profile**.
2. Fill in at least the company name and a description of what the company does. The matcher refuses to run without a company name and enough capability information.
3. Fill in the fields the checks use. The more complete they are, the more tenders can be checked automatically:
   - annual turnover (INR) and years of experience
   - employee count
   - business sectors
   - certifications, licences/approvals and tax registrations
   - completed projects, with each project written as `Client: …`
   - financial capacity and/or net worth
   - operating regions and head office
4. Click **Save**. Fix any error shown.

Enter only true information. Fields left blank are treated as "not provided", and clauses depending on them stay *Needs verification*.

## D. Set crawl settings

1. Open **Schedule**.
2. Enter the search keywords (one per topic you want to bid on).
3. Set **max pages** and **max results** (start small, e.g. 5 pages / 50 results).
4. Save. For automatic daily runs, enable the schedule, set the time, and keep `python scheduler.py` running in a second terminal.

## E. Run the pipeline

1. Open **Overview** or **Crawler controls**.
2. Click **Run crawler, PDFs + matching**. This starts a real crawl of GeM.
3. The button shows *Running…* while any step runs. Do not close the terminal.
4. Follow progress on **Crawler controls & logs**. Each step has its own log, and the log panels refresh every 10 seconds while a job runs.
5. Wait until the button returns to its normal label. Duration depends on the number of pages and PDFs.

If a step fails, the later steps are skipped and a line explaining this is added to the log. Fix the cause (see README → Troubleshooting) and run again.

To re-score tenders after editing the profile, without re-crawling: open **Eligibility** and click **Run suitability matching**.

## F. Read the results

1. Open **Tenders** to view every collected tender. Search, sort, filter by keyword, and open the bid link or the saved PDF.
2. Open **Eligibility**.
   - The **Decision** column shows *Selected* or *Rejected*.
   - Use the **All / Selected / Rejected** filters. The count of each is shown.
   - Click a row to see the **Decision** card (the criteria behind the verdict), the score breakdown, the requirement table, the evidence snippets and the review flags.
3. Click **Diagnostic report** for every tender in one place:
   - **Rejected tenders** first: the failed criteria, which are the reasons for rejection.
   - **Selected tenders**: the criteria met, the reasons for selection, the clauses that could not be verified, and supporting evidence.
   - **Download report (.txt)** saves the report.
4. **Download matching report (JSON)** saves the raw `eligibility_results.json`.

## G. Verify before bidding

The tool is a screening aid. For every tender you plan to bid on:

1. Open the official bid document and read all conditions and amendments.
2. Check every clause marked *Needs verification*.
3. Re-check clauses marked *Potentially does not meet*. They may come from a mis-read clause, so check the exact text before dropping a tender.
4. Confirm the end date has not passed.

## H. Stop and restart

- Stop: `Ctrl+C` in the terminal.
- A crawl started from the UI keeps running if you stop the server. Check the Logs page or `ps` before starting again.
- If a port is stuck: `pkill -f "tsx server/index.ts"`.

## I. Backup and housekeeping

- Back up these files regularly: `company_profile.json`, `scheduler_config.json`, `tender_results.json`, `pdf_results.json`, `eligibility_results.json`.
- `downloaded_pdfs/` and `dashboard_logs/` grow over time. Archive or delete old files when they are no longer needed.
- Do not edit the JSON files by hand while a script is running.
- Do not run two copies of the pipeline: the application refuses a start if the same script is already running.

## J. Responsible use

Crawl at modest limits (the delay settings exist for this), and follow the GeM portal's terms of use. Do not share `company_profile.json` outside your organisation.
