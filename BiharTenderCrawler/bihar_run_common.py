"""Shared helpers for the two Bihar runner scripts (run_listing_crawler.py, run_view_extractor.py).

The two crawler scripts themselves (bihar_listing_scraper.py, bihar_view_extractor.py) are not changed; the runners
call them. This module only reads TenderCrawl's configuration and enforces a polite time gap so the portal never
sees a burst of requests: a minimum wait between runs, and longer delays between requests than the scripts' defaults.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE_FILE = HERE / ".bihar_last_run.json"
DEFAULTS = {
    "max_tenders_per_keyword": None,  # None = no limit
    "request_delay_seconds": 5.0,
    "request_jitter_seconds": 3.0,
    "keyword_gap_seconds": 20.0,
    "stage_gap_seconds": 20.0,
    "min_seconds_between_runs": 300.0,
}


def tendercrawl_root() -> Path:
    env = os.environ.get("TENDERCRAWL_ROOT")
    return Path(env) if env else HERE.parent


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_settings() -> dict:
    """bihar_config.json values over the defaults; the request delay can never go below the scripts' own 3s / 1.5s."""
    config = read_json(tendercrawl_root() / "bihar_config.json", {})
    settings = dict(DEFAULTS)
    if isinstance(config, dict):
        for key in DEFAULTS:
            if isinstance(config.get(key), (int, float)) and config[key] >= 0:
                settings[key] = config[key]
            elif key == "max_tenders_per_keyword" and key in config and config[key] is None:
                settings[key] = None
    settings["request_delay_seconds"] = max(3.0, float(settings["request_delay_seconds"]))
    settings["request_jitter_seconds"] = max(1.5, float(settings["request_jitter_seconds"]))
    return settings


def load_keywords() -> list[str]:
    """The same keyword list GeM and GAIL use (scheduler_config.json -> keywords)."""
    config = read_json(tendercrawl_root() / "scheduler_config.json", {})
    raw = config.get("keywords") if isinstance(config, dict) else None
    seen: list[str] = []
    for item in raw if isinstance(raw, list) else []:
        text = " ".join(str(item).split())
        if text and text.casefold() not in {k.casefold() for k in seen}:
            seen.append(text)
    return seen


def wait_since_last_run(stage: str, minimum: float) -> float:
    """Seconds still to wait before this stage may touch the portal again (0 when it may start now)."""
    state = read_json(STATE_FILE, {})
    last = state.get(stage) if isinstance(state, dict) else None
    if not isinstance(last, (int, float)):
        return 0.0
    return max(0.0, float(last) + minimum - time.time())


def remember_run(stage: str) -> None:
    state = read_json(STATE_FILE, {})
    state = state if isinstance(state, dict) else {}
    state[stage] = time.time()
    try:
        STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


def enforce_gap(stage: str, settings: dict) -> bool:
    """Refuse to start when the previous run of this stage was too recent. Returns True when the run may go ahead."""
    remaining = wait_since_last_run(stage, float(settings["min_seconds_between_runs"]))
    if remaining > 0:
        print(
            f"NOT STARTED: the {stage} stage ran {settings['min_seconds_between_runs'] - remaining:.0f}s ago. "
            f"Wait {remaining:.0f}s more (min_seconds_between_runs in bihar_config.json) so the portal does not see repeated bursts.",
            file=sys.stderr, flush=True,
        )
        return False
    return True


def keep_previous(path: Path) -> None:
    """Move an existing output aside (name.previous.json) before it is replaced by an empty result."""
    if path.is_file():
        try:
            path.replace(path.with_name(path.stem + ".previous" + path.suffix))
        except OSError:
            pass


def pause(seconds: float, label: str) -> None:
    if seconds > 0:
        print(f"Waiting {seconds:.0f}s {label}...", flush=True)
        time.sleep(seconds)
