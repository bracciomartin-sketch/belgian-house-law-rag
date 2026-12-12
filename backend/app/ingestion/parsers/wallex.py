"""Wallex consolidated-version HTML pages.

Structure observed on wallex.wallonie.be (Dec 2026):
  div.dispositif
    div.legal-context > div.chapter|div.section > span   (heading, <br> between number and title)
    div.body > div.article[id]
        p.article-title                                  ("Art. 1<sup>er</sup>.")
        div.article-paragraphs > div > p.article-paragraph
Editorial notes appear as paragraphs starting with "(NDLR".
Dates are not read from the page: they come from the corpus metadata of the
file (one validity period per page).
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from app.ingestion.parsers import ParsedArticle, clean_space, normalise_number

LEVELS = {"chapter": 0, "section": 1, "subsection": 2}


def parse(html: bytes | str) -> list[ParsedArticle]:
    soup = BeautifulSoup(html, "lxml")
    root = soup.select_one("div.dispositif")
    if root is None:
        raise ValueError("not a Wallex act page: no div.dispositif")
    headings: list[str] = []
    articles: list[ParsedArticle] = []
    for block in root.find_all("div", recursive=False):
        classes = block.get("class") or []
        if "legal-context" in classes:
            for h in block.find_all("div", class_=list(LEVELS)):
                level = LEVELS[next(c for c in h["class"] if c in LEVELS)]
                text = clean_space(h.get_text("\n")).replace("\n", ". ", 1).replace("\n", " ")
                headings = headings[:level] + [text]
        elif "body" in classes:
            for art in block.find_all("div", class_="article"):
                title = art.find("p", class_="article-title")
                m = re.match(r"Art\.\s*([0-9]+(?:\s*er)?(?:/[0-9]+)?(?:\s*[a-z]+)?)", clean_space(title.get_text()))
                if not m:
                    continue
                paragraphs, notes = [], []
                for p in art.find_all("p", class_="article-paragraph"):
                    t = clean_space(p.get_text())
                    if not t:
                        continue
                    (notes if t.startswith("(NDLR") else paragraphs).append(t)
                articles.append(
                    ParsedArticle(
                        number=normalise_number(m.group(1)),
                        text="\n".join(paragraphs),
                        headings=list(headings),
                        notes=notes,
                        source_anchor=art.get("id"),
                    )
                )
    return articles
