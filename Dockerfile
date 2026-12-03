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
    TENDERCRAWL_PYTHON=/opt/venv/bin/python \
    TENDERCRAWL_BIHAR_PYTHON=/opt/venv/bin/python \
    TENDERCRAWL_GAIL_PYTHON=/opt/venv/bin/python \
    COMPANY_PYTHON=/opt/venv/bin/python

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

RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir \
       playwright==1.60.0 \
       requests==2.32.5 \
       beautifulsoup4==4.15.0 \
       lxml==6.1.3 \
       pypdf==6.21.2 \
       PyMuPDF==1.26.5 \
       pytesseract==0.3.13 \
       Pillow==11.3.0 \
       numpy==2.0.2 \
       scikit-learn==1.6.1 \
       truststore==0.10.4 \
       openai==2.54.0 \
       pydantic==2.14.3 \
       python-dotenv==1.2.4 \
    && /opt/venv/bin/playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY frontend/package.json frontend/package-lock.json ./frontend/
RUN cd frontend && npm ci --no-audit --no-fund

COPY . .

RUN cd frontend && npm run build

WORKDIR /app/frontend
EXPOSE 10000

CMD ["npm", "start"]
