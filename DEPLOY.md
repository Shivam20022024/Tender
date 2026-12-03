# Deploying TenderFilter to Render (Backend) & Vercel (Frontend)

## 1. Deploy Backend on Render (Docker)

1. In Render, click **New +** -> **Blueprint** (or **Web Service**) and connect `https://github.com/Shivam20022024/Tender`.
2. Render detects `render.yaml` and `Dockerfile` automatically:
   - **Environment:** Docker (`./Dockerfile`)
   - **Instance type:** Use **Standard (2 GB RAM)** or higher if running live Playwright crawlers (512 MB free tier may OOM during Chromium crawls; for 512 MB free tier, set `TENDERCRAWL_MODE=preview`).
   - **Health Check Path:** `/api/status`
3. Set environment variables on Render:
   - `CORS_ORIGINS`: `https://*.vercel.app` (or your exact Vercel domain, e.g. `https://tender-xxx.vercel.app`)
   - `OPENAI_API_KEY`: *(optional)* your OpenAI API key for AI matching / profile extraction
   - `TENDERCRAWL_MODE`: `live` (default in `Dockerfile`) or `preview`
4. Wait for the Render deploy to finish and copy your service URL (e.g. `https://tenderfilter-backend.onrender.com`).

> **Note:** Render's default disk is ephemeral, so newly crawled JSONs/PDFs reset on redeploy unless you attach a Render Persistent Disk at `/app`.

## 2. Deploy Frontend on Vercel

1. In Vercel, import `https://github.com/Shivam20022024/Tender`.
2. Set **Root Directory** to `frontend` (Framework Preset: **Vite**).
3. Connect the frontend to your Render backend using either option:
   - **Option A (Recommended — Environment Variable):**
     Add `VITE_API_URL=https://your-render-service.onrender.com` (no trailing slash) in Vercel **Settings -> Environment Variables**, then redeploy.
   - **Option B (Vercel Rewrite Proxy):**
     Replace `YOUR-RENDER-SERVICE.onrender.com` in `frontend/vercel.json` with your Render service hostname and push.
