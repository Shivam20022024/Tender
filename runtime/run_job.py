"""Launch an unchanged GAIL entry point with explicit overrides of its existing job limits.

No parser, scraping, filtering or eligibility behavior is replaced. The original
entry-point module is imported, its existing configuration constants are set,
and its original main() runs in the original expected working directory.
"""
from pathlib import Path
import importlib.util
import os
import sys


def main():
    script = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(script.parent))
    spec = importlib.util.spec_from_file_location("tendercrawl_local_job", script)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load job entry point: {script.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for setting in ("MAX_PAGES", "MAX_TENDERS", "MAX_PDFS"):
        raw = os.environ.get("TENDERCRAWL_GAIL_" + setting)
        if raw and hasattr(module, setting):
            value = int(raw)
            if value < 1:
                raise ValueError(setting + " must be a positive integer")
            setattr(module, setting, value)
            print(f"Local runtime limit: {setting}={value}", flush=True)
    module.main()


if __name__ == "__main__":
    main()
