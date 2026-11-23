from __future__ import annotations
import json
import os
import sys
import subprocess
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON = Path(os.environ.get("TENDERCRAWL_PYTHON") or sys.executable)
CONFIG = ROOT / "scheduler_config.json"
CRAWLER = ROOT / "tender_scrapper.py"
PDF_SCRIPT = ROOT / "pdf_scrapper.py"
LOGS = ROOT / "dashboard_logs"
LOGS.mkdir(exist_ok=True)
LOG = LOGS / "scheduler.log"

def log(message):
    line = f"[{datetime.now().isoformat(timespec='seconds')}] {message}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")

def read_config():
    defaults = {
        "enabled": False, "time": "09:30",
        "run_pdf_after_crawl": False,
        "keywords": ["solar", "construction", "electrical"],
        "max_pages": 10, "max_results": 100,
    }
    try:
        if CONFIG.exists():
            data = json.loads(CONFIG.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
    except (OSError, json.JSONDecodeError) as exc:
        log(f"Could not read scheduler config: {exc}")
    return defaults

def run_script(script, logfile):
    if not PYTHON.exists():
        log(f"Python environment not found: {PYTHON}")
        return 127
    if not script.exists():
        log(f"Script not found: {script}")
        return 127
    log_path = LOGS / logfile
    log(f"Starting {script.name}")
    with log_path.open("a", encoding="utf-8") as output:
        output.write(f"\n===== Started {datetime.now().isoformat(timespec='seconds')} =====\n")
        result = subprocess.run(
            [str(PYTHON), str(script)], cwd=str(ROOT),
            stdout=output, stderr=subprocess.STDOUT, check=False
        )
    log(f"{script.name} finished with exit code {result.returncode}")
    return result.returncode

def main():
    log("Scheduler started; it reads scheduler_config.json continuously.")
    last_run_date = None
    while True:
        now = datetime.now()
        config = read_config()
        run_time = str(config.get("time", "09:30"))
        if config.get("enabled") and now.strftime("%H:%M") == run_time:
            today = now.date().isoformat()
            if last_run_date != today:
                code = run_script(CRAWLER, "crawler.log")
                if code == 0 and config.get("run_pdf_after_crawl"):
                    run_script(PDF_SCRIPT, "pdf_scraper.log")
                last_run_date = today
        time.sleep(20)

if __name__ == "__main__":
    main()
