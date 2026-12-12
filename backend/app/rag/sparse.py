"""BM25-style sparse vectors for Qdrant (keyword search).

Qdrant applies IDF itself (Modifier.IDF on the `bm25` vector); this module
supplies the term-frequency part with BM25 saturation:
    w(t) = tf * (k1 + 1) / (tf + k1 * (1 - b + b * doc_len / avg_len))

Words are lowercased, accents kept, and stemmed with the Snowball stemmer of
the text's language. A query is stemmed with the French, Dutch AND English
stemmers and the terms are merged, so a keyword typed in one language still
matches stems of articles in another when the words are the same (e.g.
"indexation", "garantie", "Art. 248").
"""

from __future__ import annotations

import re
import zlib
from collections import Counter
from functools import lru_cache

import snowballstemmer
from qdrant_client import models

K1, B, AVG_LEN = 1.2, 0.75, 250.0
TOKEN = re.compile(r"[0-9]+(?:/[0-9]+)?|[^\W\d_]{2,}", re.UNICODE)
STEMMERS = {"fr": "french", "nl": "dutch", "en": "english", "de": "german"}


@lru_cache
def _stemmer(lang: str):
    return snowballstemmer.stemmer(STEMMERS[lang])


def tokens(text: str, lang: str) -> list[str]:
    words = TOKEN.findall(text.lower())
    return _stemmer(lang).stemWords(words) if lang in STEMMERS else words


def _index(term: str) -> int:
    return zlib.crc32(term.encode("utf-8")) & 0x7FFFFFFF


def _vector(counts: Counter, length: int) -> models.SparseVector:
    weights: dict[int, float] = {}
    for term, tf in counts.items():
        w = tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / AVG_LEN))
        i = _index(term)
        weights[i] = max(weights.get(i, 0.0), w)
    items = sorted(weights.items())
    return models.SparseVector(indices=[i for i, _ in items], values=[v for _, v in items])


def document_vector(text: str, lang: str) -> models.SparseVector:
    toks = tokens(text, lang)
    return _vector(Counter(toks), len(toks))


def query_vector(text: str) -> models.SparseVector:
    """Union of the query's stems in every supported language; each term counted once."""
    terms = {t for lang in ("fr", "nl", "en") for t in tokens(text, lang)}
    return _vector(Counter(terms), len(terms))
