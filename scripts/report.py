"""docs/eval-results.md holds one section per eval script; each script rewrites only its own."""

import re
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "docs" / "eval-results.md"
TITLE = "# Ask Your Data — Evaluation Results\n"
ORDER = ["gtm", "shop"]


def write_section(name: str, body: str) -> None:
    text = REPORT.read_text(encoding="utf-8") if REPORT.exists() else TITLE
    sections = dict(re.findall(r"<!-- (\w+):start -->\n(.*?)<!-- \1:end -->", text, flags=re.S))
    if not sections:  # first run after the single-report format: start fresh
        text = TITLE
    sections[name] = body.rstrip() + "\n"
    out = TITLE + "".join(f"\n<!-- {n}:start -->\n{sections[n]}<!-- {n}:end -->\n"
                          for n in ORDER + sorted(set(sections) - set(ORDER)) if n in sections)
    REPORT.write_text(out, encoding="utf-8", newline="\n")
