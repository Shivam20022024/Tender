
import schedule
import subprocess
import time
from pathlib import Path
from datetime import datetime

# ========== CHANGE YOUR SETTINGS HERE ==========

RUN_TIME = "09:30"  # 24-hour format, e.g. "14:00"
RUN_DAILY = True
SCRIPT_NAME = "tender_scrapper.py"

# ===============================================

PROJECT_DIR = Path(__file__).resolve().parent
PYTHON = PROJECT_DIR / ".venv" / "bin" / "python"
SCRIPT = PROJECT_DIR / SCRIPT_NAME

def run_crawler():
    print(f"\n[{datetime.now()}] Starting tender crawler...")

    try:
        result = subprocess.run(
            [str(PYTHON), str(SCRIPT)],
            cwd=PROJECT_DIR,
            capture_output=True,
            text=True,
            check=False
        )

        print(result.stdout)

        if result.stderr:
            print("Errors / warnings:")
            print(result.stderr)

        print(f"[{datetime.now()}] Exit code: {result.returncode}")

    except Exception as e:
        print(f"Failed to run crawler: {e}")

def main():
    if not PYTHON.exists():
        raise FileNotFoundError(f"Python environment not found: {PYTHON}")

    if not SCRIPT.exists():
        raise FileNotFoundError(f"Crawler script not found: {SCRIPT}")

    if RUN_DAILY:
        schedule.every().day.at(RUN_TIME).do(run_crawler)

    print(f"Scheduler started. Daily run time: {RUN_TIME}")
    print("Keep this process running for scheduled executions.")

    while True:
        schedule.run_pending()
        time.sleep(1)

if __name__ == "__main__":
    main()
