"""Parsers against the real corpus files (skipped when a file is not present)."""

from collections import Counter
from datetime import date

import pytest

from app.ingestion.corpus import DEFAULT_CORPUS_ROOT
from app.ingestion.parsers import codex, justel_pdf, normalise_number, wallex
from app.rag import sparse
from app.rag.chunking import chunk_article, embedding_text, split_paragraphs

C = DEFAULT_CORPUS_ROOT


def _one(pattern: str):
    files = sorted(C.glob(pattern))
    if not files:
        pytest.skip(f"no corpus file {pattern}")
    return files


def test_normalise_number():
    assert [normalise_number(x) for x in ["1er", "25/1.", "200 bis", "2."]] == ["1", "25/1", "200bis", "2"]


def test_wallex_versions_parse_into_articles():
    files = _one("wallonia/decret-bail-habitation-2018/files/*.fr.html")
    first, last = wallex.parse(files[0].read_bytes()), wallex.parse(files[-1].read_bytes())
    assert len(first) >= 90 and len(last) >= len(first)
    nums = [a.number for a in last]
    assert nums[0] == "1" and len(nums) == len(set(nums))
    art62 = next(a for a in last if a.number == "62")
    assert any("Garantie" in h for h in art62.headings)
    assert "garantie" in art62.text.lower()


def test_codex_full_document():
    (f,) = _one("flanders/vlaams-woninghuurdecreet/files/codex-*-full-document-*.json")[-1:]
    arts = codex.parse(f.read_bytes())
    assert len(arts) == 84
    assert all(a.valid_from for a in arts)
    art37 = next(a for a in arts if a.number == "37")
    assert art37.heading == "Huurwaarborg" and art37.text.startswith("§ 1.")
    assert {a.valid_from.year for a in arts} >= {2019, 2021}


def test_justel_pdf():
    (f,) = _one("brussels/code-bruxellois-du-logement/files/*.pdf")[-1:]
    arts = justel_pdf.parse(f.read_bytes())
    current = [a for a in arts if not a.future]
    assert len(current) > 300
    assert not [n for n, k in Counter(a.number for a in current).items() if k > 1]  # annex table excluded
    a217 = next(a for a in current if a.number == "217")
    assert a217.headings[0].startswith("TITRE XI") and a217.valid_from == date(2024, 11, 1)
    future = [a for a in arts if a.future]
    assert [a.number for a in future] == ["217"] and future[0].valid_from is None  # "En vigueur : indéterminée"
    assert next(a for a in current if a.number == "1").valid_from == date(2013, 7, 28)


def test_sparse_vectors_share_terms_across_languages():
    doc = sparse.document_vector("La garantie locative ne peut excéder deux mois de loyer.", "fr")
    q = sparse.query_vector("garantie locative")
    assert set(q.indices) & set(doc.indices)
    assert len(doc.indices) == len(doc.values) and all(v > 0 for v in doc.values)


def test_chunking_parent_child():
    long_text = "\n".join(f"§ {i}. " + "Le bailleur doit " * 40 for i in range(1, 6))
    chunks = chunk_article("Act, art. 1", long_text, split_threshold=1500, target=900)
    assert chunks[0].chunk_type == "article" and all(c.chunk_type == "paragraph" for c in chunks[1:])
    assert len(chunks) > 2
    assert len(chunk_article("Act, art. 2", "Court.", split_threshold=1500, target=900)) == 1
    assert embedding_text("[1 texte modifié]1") == "texte modifié"
    assert len(split_paragraphs("§ 1. a\n§ 2. b", 3)) == 2
