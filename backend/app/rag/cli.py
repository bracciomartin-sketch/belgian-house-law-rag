"""Command-line search, for checking retrieval without Claude Code.

python -m app.rag.cli "huurwaarborg" --jurisdiction flanders --date 2022-05-01
"""

import argparse
import logging
import sys
from datetime import date

from app.rag.retrieval import search


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level="WARNING")
    p = argparse.ArgumentParser(prog="python -m app.rag.cli")
    p.add_argument("query")
    p.add_argument("--jurisdiction", choices=["federal", "brussels", "flanders", "wallonia"])
    p.add_argument("--date", type=date.fromisoformat)
    p.add_argument("--limit", type=int, default=8)
    a = p.parse_args(argv)
    for h in search(a.query, jurisdiction=a.jurisdiction, on_date=a.date, limit=a.limit):
        title = h.heading or (h.headings[-1] if h.headings else "")
        print(
            f"{h.rank}. [{h.jurisdiction}] {h.act}, art. {h.article_number} ({h.valid_from} -> {h.valid_to or '...'})"
            f" {title}\n   {h.text[:160]!r}\n   {h.source_url}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
