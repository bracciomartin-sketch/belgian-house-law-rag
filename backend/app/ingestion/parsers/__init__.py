"""Turn stored corpus files into articles. One parser per source format.

Parsers are pure functions over bytes: no network, no database. They keep the
article text faithful to the source (amendment markers included) and never
invent dates: a date is only set when the file itself states it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date


@dataclass
class ParsedArticle:
    number: str  # as printed, normalised: "1", "25/1", "200bis", "N"
    text: str  # full article text, faithful to the source
    headings: list[str] = field(default_factory=list)  # e.g. ["TITRE XI. Des baux d'habitation", "CHAPITRE II. ..."]
    heading: str | None = None  # article's own title when the source has one (Codex first line, Justel "[1 - ...")
    valid_from: date | None = None
    valid_to: date | None = None
    future: bool = False  # Justel "DROIT FUTUR": a not-yet-applicable wording
    notes: list[str] = field(default_factory=list)  # amendment footnotes, editorial notes
    source_anchor: str | None = None  # id of the article inside the source page, if any

    @property
    def canonical_key(self) -> str:
        return f"article:{self.number}"


def clean_space(s: str) -> str:
    s = unicodedata.normalize("NFC", s).replace("\xa0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def normalise_number(raw: str) -> str:
    """'1er' -> '1', '25/1.' -> '25/1', '200 bis' -> '200bis'."""
    n = raw.strip().rstrip(".").replace(" ", "")
    n = re.sub(r"^(\d+)(er|re|ste|de|e)$", r"\1", n)
    return n
