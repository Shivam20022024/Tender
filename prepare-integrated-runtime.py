"""Prepare a separate writable runtime; never overwrite existing runtime data."""
from pathlib import Path
import shutil

BASE = Path(__file__).resolve().parent
APP = BASE / "runtime" / "integration" / "app"
APP.mkdir(parents=True, exist_ok=True)
SCRIPTS = ["tender_scrapper.py", "pdf_scrapper.py", "eligibility_matcher.py",
           "exemption_detector.py", "gem_bid_parser.py", "gem_corrigendum.py",
           "gail_matcher.py", "bihar_matcher.py", "scheduler.py", "company_profile.py", "company_profile_extract.py", "openai_matcher.py"]
for name in SCRIPTS:
    shutil.copy2(BASE / name, APP / name)
for name in ["matching_policy.json", "scheduler_config.json"]:
    if not (APP / name).exists():
        shutil.copy2(BASE / name, APP / name)
print(f"Runtime prepared: {APP}")
