"""Article-aware parent-child chunking.

* Every article version gives one `article` chunk (the parent): the whole article.
* An article longer than CHUNK_SPLIT_THRESHOLD_CHARS also gives `paragraph`
  chunks, cut at paragraph boundaries ("§ 2.", numbered lines, blank lines)
  and packed up to about CHUNK_TARGET_CHARS. Retrieval may match a child, but
  always returns the parent article.

The text that is embedded is prefixed with the act and article reference and
the headings above it, so a chunk carries its legal context. Justel amendment
markers ("[1 ... ]1") are removed from the embedded text only; the stored
article text is untouched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MARKERS = re.compile(r"\[\d+\s?|\]\d+")
PARA_START = re.compile(r"\n(?=§\s*\d|\d+°|[A-Z]\)|\(\d+\))")


@dataclass
class ChunkDraft:
    chunk_type: str  # "article" | "paragraph"
    ordinal: int
    text: str  # what is embedded and keyword-indexed


def embedding_text(text: str) -> str:
    return re.sub(r"[ \t]{2,}", " ", MARKERS.sub("", text)).strip()


def context_prefix(act: str, number: str, heading: str | None, headings: list[str]) -> str:
    parts = [f"{act}, art. {number}"]
    if heading:
        parts.append(heading)
    path = " > ".join(embedding_text(h) for h in headings)
    return " | ".join(parts) + (f"\n{path}" if path else "")


def split_paragraphs(text: str, target: int) -> list[str]:
    pieces = [p.strip() for p in PARA_START.split(text) if p.strip()]
    if len(pieces) == 1:
        pieces = [p.strip() for p in text.split("\n") if p.strip()]
    out: list[str] = []
    buf = ""
    for p in pieces:
        if buf and len(buf) + len(p) + 1 > target:
            out.append(buf)
            buf = p
        else:
            buf = f"{buf}\n{p}" if buf else p
    if buf:
        out.append(buf)
    return out


def chunk_article(prefix: str, text: str, *, split_threshold: int, target: int) -> list[ChunkDraft]:
    body = embedding_text(text)
    chunks = [ChunkDraft("article", 0, f"{prefix}\n{body}")]
    if len(body) > split_threshold:
        for i, part in enumerate(split_paragraphs(body, target), start=1):
            chunks.append(ChunkDraft("paragraph", i, f"{prefix}\n{part}"))
    return chunks
