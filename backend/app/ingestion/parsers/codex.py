"""Vlaamse Codex `VolledigDocument` JSON.

`Inhoudstafel` holds the hierarchy (ItemType H = heading, A = article,
AV = article version). `Inhoud.ArtikelVersies[*].ArtikelVersie` holds the text
(`Tekst`, HTML with <br>) and each version's own StartDatum / EindDatum.
Only the versions present in the file are returned; the Codex API does not
include earlier wordings of amended articles.
"""

from __future__ import annotations

import html
import json
import re
from datetime import date

from app.ingestion.parsers import ParsedArticle, clean_space, normalise_number


def _date(v: str | None) -> date | None:
    if not v or v.startswith("0001-01-01"):
        return None
    return date.fromisoformat(v[:10])


def _text(raw: str) -> tuple[str | None, str]:
    t = re.sub(r"<br\s*/?>", "\n", raw or "")
    t = clean_space(html.unescape(re.sub(r"<[^>]+>", "", t)))
    # The first line is the article's title in the Codex ("Huurwaarborg"), when followed by a blank line.
    first, sep, rest = t.partition("\n\n")
    if sep and len(first) < 150 and not first.endswith((".", ":", ";")):
        return first, rest
    return None, t


def parse(data: bytes | str | dict) -> list[ParsedArticle]:
    doc = data if isinstance(data, dict) else json.loads(data)
    versions = {}
    for entry in doc["Inhoud"]["ArtikelVersies"] + (doc["Inhoud"].get("ToekomstigeArtikelVersies") or []):
        av = entry["ArtikelVersie"]
        versions[int(av["Link"]["Href"].rstrip("/").rsplit("/", 1)[1])] = av

    out: list[ParsedArticle] = []

    def walk(node: dict, headings: list[str]) -> None:
        for item in node.get("Items") or []:
            kind = item.get("ItemType")
            if kind == "H":
                walk(item, headings + [clean_space(item["Titel"])])
            elif kind == "A":
                for v in item.get("Items") or []:
                    av = versions.get(v.get("Id"))
                    if v.get("ItemType") != "AV" or av is None:
                        continue
                    heading, text = _text(av.get("Tekst") or "")
                    start, end = _date(av.get("StartDatum")), _date(av.get("EindDatum"))
                    out.append(
                        ParsedArticle(
                            number=normalise_number(av.get("ArtikelNummer") or item["Titel"]),
                            text=text,
                            heading=heading,
                            headings=headings,
                            valid_from=start,
                            valid_to=end,
                            future=bool(start and start > date.today()),
                            source_anchor=str(v["Id"]),
                        )
                    )

    walk(doc["Inhoudstafel"], [])
    return out
