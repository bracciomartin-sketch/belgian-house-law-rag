"""Corpus loading, article lookup and citation validation against the live database.

Loads the real corpus (idempotent). Search tests also need the BGE-M3 model and
a built index; they skip otherwise.
"""

from datetime import date

import pytest
from sqlalchemy import text

from app.config import get_settings
from app.database.session import check_database, get_engine
from app.ingestion.loader import load_corpus
from app.legal import citations
from app.rag.vector_store import get_qdrant_client

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module", autouse=True)
def loaded():
    try:
        if check_database()["schema_revision"] is None:
            pytest.skip("schema not migrated")
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"database not running: {type(exc).__name__}")
    return load_corpus()


def test_load_is_idempotent(loaded):
    again = load_corpus()
    assert again == loaded
    with get_engine().connect() as c:
        n = c.execute(text("SELECT count(*) FROM provision_versions")).scalar_one()
    assert n == sum(s["versions"] for s in loaded.values())


def test_wallonia_history_is_kept():
    res = citations.get_article("bail d'habitation", "62", date(2019, 6, 1))
    old = res["applicable_version"]
    new = citations.get_article("bail d'habitation", "62", date(2026, 1, 1))["applicable_version"]
    assert old and new and old["provision_version_id"] != new["provision_version_id"]
    assert old["valid_to"] == new["valid_from"]


def test_validate_citation():
    ok = citations.validate_citation(
        "Woninghuurdecreet",
        "37",
        quote="De huurder kan om de naleving van zijn verplichtingen te waarborgen",
        jurisdiction="flanders",
        on_date=date(2024, 3, 1),
    )
    assert ok.valid and ok.source_url and "art. 37" in ok.citation

    assert not citations.validate_citation("Woninghuurdecreet", "37", quote="vijf maanden huur").valid
    assert not citations.validate_citation("Woninghuurdecreet", "999").checks["article_exists"]
    assert not citations.validate_citation("Woninghuurdecreet", "37", jurisdiction="wallonia").valid
    before = citations.validate_citation("bail d'habitation", "62", on_date=date(2017, 1, 1))
    assert not before.valid and not before.checks["version_applies_on_date"]


def test_future_version_with_unknown_date_is_never_applicable():
    res = citations.get_article("Code bruxellois", "217", date(2030, 1, 1))
    assert any(v["valid_from"] is None for v in res["all_versions"])
    assert res["applicable_version"]["valid_from"] == "2024-11-01"


def test_search_filters_by_region_and_date():
    s = get_settings()
    if not (s.embedding_model_dir / "onnx" / "model.onnx").exists():
        pytest.skip("BGE-M3 model not downloaded")
    if not get_qdrant_client().count(s.qdrant_collection).count:
        pytest.skip("index not built (make index)")
    from app.rag.retrieval import search

    hits = search("garantie locative", jurisdiction="wallonia", on_date=date(2019, 6, 1), limit=5)
    assert hits and all(h.jurisdiction == "wallonia" for h in hits)
    for h in hits:
        assert h.valid_from <= "2019-06-01" and (h.valid_to is None or h.valid_to > "2019-06-01")
    assert "62" in [h.article_number for h in hits]
