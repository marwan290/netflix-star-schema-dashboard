"""
Rewrite the Power BI DataFolder parameter to this clone's absolute powerbi_data path.

Run once after cloning (Windows / macOS / Linux):

    python configure_data_folder.py

Then open Movie analysis.pbip and Refresh in Power BI Desktop.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXPRESSIONS = ROOT / "Movie analysis.SemanticModel" / "definition" / "expressions.tmdl"
DATA_DIR = ROOT / "powerbi_data"


def main() -> int:
    if not EXPRESSIONS.exists():
        print(f"ERROR: missing {EXPRESSIONS}", file=sys.stderr)
        return 1
    if not DATA_DIR.is_dir():
        print(f"ERROR: missing {DATA_DIR} — run prepare_netflix_data.py first.", file=sys.stderr)
        return 1

    # Power Query / M string: backslashes escaped, trailing slash required
    folder = str(DATA_DIR.resolve()).replace("\\", "\\\\") + "\\\\"
    text = EXPRESSIONS.read_text(encoding="utf-8")
    pattern = r'expression DataFolder = ".*?" meta'
    replacement = f'expression DataFolder = "{folder}" meta'
    new_text, n = re.subn(pattern, replacement, text, count=1)
    if n != 1:
        print("ERROR: could not locate DataFolder expression in expressions.tmdl", file=sys.stderr)
        return 1

    EXPRESSIONS.write_text(new_text, encoding="utf-8", newline="\n")
    print(f"Updated DataFolder -> {DATA_DIR.resolve()}{chr(92)}")
    print("Next: open Movie analysis.pbip in Power BI Desktop and click Refresh.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
