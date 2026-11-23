"""Copy SECTOR_FIELDS from dashboard.py into src/config/sectorFields.json.

dashboard.py is parsed with ``ast`` and never imported or executed, so the
Streamlit app (and the rest of the Python backend) is only read, not touched.
Run with: python3 -I scripts/extract_sector_fields.py
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent.parent / "dashboard.py"
OUTPUT = HERE.parent / "src" / "config" / "sectorFields.json"


def find_sector_fields(tree: ast.Module) -> ast.expr:
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "SECTOR_FIELDS":
            if node.value is not None:
                return node.value
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SECTOR_FIELDS" for t in node.targets):
            return node.value
    raise SystemExit(f"SECTOR_FIELDS assignment not found in {SOURCE}")


def main() -> None:
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"), filename=str(SOURCE))
    fields = ast.literal_eval(find_sector_fields(tree))
    if not isinstance(fields, dict):
        raise SystemExit("SECTOR_FIELDS is not a dict literal.")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(fields, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    field_count = sum(len(v) for v in fields.values())
    print(f"Wrote {len(fields)} sectors / {field_count} fields to {OUTPUT}")


if __name__ == "__main__":
    main()
