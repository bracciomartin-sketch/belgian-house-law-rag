"""Justel consolidated PDF ("JUSTEL - Législation consolidée").

Layout observed (Brussels Housing Code, situation 26-06-2026):
  * a header block (title, "Situation : ...", "Entrée en vigueur : dd-mm-yyyy"),
    a table of contents, then a line "Texte" and the body;
  * headings at line start: "TITRE XI. ...", "CHAPITRE II. ...", "Section 1re. ...";
  * articles start with "Article 1er." or "Art. 217." ; a not-yet-applicable
    wording is printed after the current one as "Art. 217 DROIT FUTUR.";
  * each article ends with footnotes after a "----------" line:
    "(3)<ORD 2024-04-04/10, art. 13, 023; En vigueur : 01-11-2024>".

Dating rule (documented in docs/data-model.md): Justel gives no validity period
per article. The current wording is taken to apply from the latest
"En vigueur" date among its footnotes that is on or before the situation date
(or from the act's entry into force when it has no footnotes). A DROIT FUTUR
wording applies from its latest footnote date after the situation date; if that
date is "indéterminée", its start stays unknown. These derived dates are marked
unverified.
"""

from __future__ import annotations

import re
from datetime import date, datetime

import pymupdf

from app.ingestion.parsers import ParsedArticle, clean_space, normalise_number

NOISE = re.compile(r"^(Page \d+ de \d+|Copyright Moniteur belge|\d{2}-\d{2}-\d{4})$")
HEADING = re.compile(
    r"^(TITRE\s+[IVXLC]+[a-z]*\.?|CHAPITRE\s+[IVXLC]+[a-z]*(?:/\d+)?\.?|Section\s+\d+(?:re|er|bis|ter|/\d+)?\.?(?=\s*[\[\-]|$)|Sous-section\s+\d+(?:re|er)?\.?)(.*)$"
)
ARTICLE = re.compile(
    r"^(?:Article|Art\.)\s*(\d+(?:er|re)?(?:/\d+)?(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies|undecies|duodecies)?|N\d*)"
    r"(\s+DROIT FUTUR)?\.\s*(.*)$"
)
FOOTNOTE = re.compile(r"\((\d+)\)<(.*?)>", re.S)
EN_VIGUEUR = re.compile(r"En vigueur\s*:\s*(\d{2}-\d{2}-\d{4}|indéterminée)")
LEVEL = {"TITRE": 0, "CHAPITRE": 1, "Section": 2, "Sous-section": 3}


def _d(s: str) -> date:
    return datetime.strptime(s, "%d-%m-%Y").date()


def extract_text(pdf: bytes) -> str:
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        return "\n".join(page.get_text() for page in doc)


def header_facts(text: str) -> dict:
    facts = {}
    if m := re.search(r"publiées jusqu'au (\d{2}-\d{2}-\d{4}) inclus", text):
        facts["situation_date"] = _d(m.group(1))
    if m := re.search(r"Entrée en vigueur\s*:\s*(\d{2}-\d{2}-\d{4})", text):
        facts["entry_into_force"] = _d(m.group(1))
    if m := re.search(r"Publication\s*:\s*Moniteur belge du (\d{2}-\d{2}-\d{4}) page\s*:\s*(\d+)", text):
        facts["publication_date"], facts["publication_page"] = _d(m.group(1)), m.group(2)
    return facts


def _dates(notes: list[str]) -> list[date | None]:
    out: list[date | None] = []
    for n in notes:
        for v in EN_VIGUEUR.findall(n):
            out.append(None if v == "indéterminée" else _d(v))
    return out


def parse(
    pdf: bytes, *, situation_date: date | None = None, entry_into_force: date | None = None
) -> list[ParsedArticle]:
    text = extract_text(pdf)
    facts = header_facts(text)
    situation_date = situation_date or facts.get("situation_date")
    entry_into_force = entry_into_force or facts.get("entry_into_force")
    start = text.find("\nTexte\n")
    if start < 0:
        raise ValueError("not a Justel consolidated PDF: no 'Texte' section")
    lines = [ln.rstrip() for ln in text[start + 7 :].splitlines() if not NOISE.match(ln.strip())]

    headings: list[str] = []
    current: dict | None = None
    raw: list[dict] = []
    for line in lines:
        s = line.strip()
        if s.startswith("ANNEXE"):
            break  # the annex is a concordance table between the 2003 and 2013 numbering, not law text
        if hm := HEADING.match(s):
            kind = hm.group(1).split()[0]
            headings = headings[: LEVEL[kind]] + [clean_space(s)]
            current = None  # a heading always closes the previous article
            continue
        if am := ARTICLE.match(s):
            current = {
                "number": am.group(1),
                "future": bool(am.group(2)),
                "body": [am.group(3)],
                "notes": [],
                "headings": list(headings),
                "in_notes": False,
            }
            raw.append(current)
            continue
        if current is None:
            continue
        if s.startswith("----------"):
            current["in_notes"] = True
            continue
        (current["notes"] if current["in_notes"] else current["body"]).append(line)

    articles: list[ParsedArticle] = []
    for r in raw:
        body = clean_space("\n".join(r["body"]))
        notes = [clean_space(m.group(0)) for m in FOOTNOTE.finditer("\n".join(r["notes"]))]
        heading = None
        if hm := re.match(r"^\[\d+\s*-?\s*([^\n\]§]{2,120}?)\s*\n", body):
            heading = hm.group(1).strip()
        dates = _dates(notes)
        known = [d for d in dates if d is not None]
        if r["future"]:
            later = [d for d in known if situation_date and d > situation_date]
            valid_from = max(later) if later and None not in dates else None
        else:
            past = [d for d in known if not situation_date or d <= situation_date]
            valid_from = max(past) if past else entry_into_force
        articles.append(
            ParsedArticle(
                number=normalise_number(r["number"]),
                text=body,
                headings=r["headings"],
                heading=heading,
                valid_from=valid_from,
                future=r["future"],
                notes=notes,
            )
        )
    # A current wording ends where its known future wording starts.
    futures = {a.number: a for a in articles if a.future}
    for a in articles:
        f = futures.get(a.number)
        if not a.future and f and f.valid_from:
            a.valid_to = f.valid_from
    return articles
