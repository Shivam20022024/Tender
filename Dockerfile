FROM node:22-bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUTF8=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    HOST=0.0.0.0 \
    PORT=10000 \
    TENDERCRAWL_MODE=live \
    TENDERCRAWL_ROOT=/app \
    TENDERCRAWL_BIHAR_ROOT=/app/BiharTenderCrawler \
    TENDERCRAWL_GAIL_ROOT=/app/Gail_crawler/Gail_crawler2 \
    TENDERCRAWL_PYTHON=/opt/venvs/app/bin/python \
    TENDERCRAWL_BIHAR_PYTHON=/opt/venvs/app/bin/python \
    TENDERCRAWL_GAIL_PYTHON=/opt/venvs/gail/bin/python \
    COMPANY_PYTHON=/opt/venvs/company/bin/python

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    procps \
    python3 \
    python3-pip \
    python3-venv \
    tesseract-ocr \
    tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements-app.txt requirements-gail.txt requirements-onboarding.txt ./
COPY Gail_crawler/Gail_crawler2/requirements.txt ./Gail_crawler/Gail_crawler2/requirements.txt

RUN python3 -m venv /opt/venvs/app \
    && /opt/venvs/app/bin/pip install --no-cache-dir -r requirements-app.txt \
    && /opt/venvs/app/bin/playwright install --with-deps chromium \
    && python3 -m venv /opt/venvs/gail \
    && /opt/venvs/gail/bin/pip install --no-cache-dir -r requirements-gail.txt \
    && python3 -m venv /opt/venvs/company \
    && /opt/venvs/company/bin/pip install --no-cache-dir -r requirements-onboarding.txt

COPY frontend/package.json frontend/package-lock.json ./frontend/
RUN cd frontend && npm ci --no-audit --no-fund

COPY . .

RUN cd frontend && npm run build

WORKDIR /app/frontend
EXPOSE 10000

CMD ["npm", "start"]
