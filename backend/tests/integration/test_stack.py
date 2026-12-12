"""Integration tests against the running stack (docker compose up -d).

Run:  pytest -m integration
They skip automatically when PostgreSQL or Qdrant is not reachable.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.bootstrap import seed_sources
from app.config import get_settings
from app.database.session import check_database, get_engine
from app.main import app
from app.rag.vector_store import (
    DENSE_VECTOR,
    PAYLOAD_INDEXES,
    SPARSE_VECTOR,
    ensure_legal_collection,
    get_qdrant_client,
)

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module", autouse=True)
def stack():
    try:
        info = check_database()
        get_qdrant_client().get_collections()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"stack not running: {type(exc).__name__}")
    if info["schema_revision"] is None:
        pytest.skip("schema not migrated; run python -m app.bootstrap")
    ensure_legal_collection()


@pytest.fixture
def conn():
    """A connection whose work is always rolled back, so tests leave no data."""
    with get_engine().connect() as c:
        tx = c.begin()
        yield c
        tx.rollback()


def _synthetic_provision(conn) -> uuid.UUID:
    # SYNTHETIC rows for constraint testing; not real legislation.
    source_id = conn.execute(text("SELECT id FROM sources WHERE code = 'manual'")).scalar_one()
    doc_id = conn.execute(
        text(
            "INSERT INTO legal_documents (source_id, source_document_id, jurisdiction, document_type,"
            " official_title, authentic_languages)"
            " VALUES (:s, :ref, 'flanders', 'decree', '[SYNTHETIC] test', ARRAY['nl']) RETURNING id"
        ),
        {"s": source_id, "ref": f"synthetic-{uuid.uuid4()}"},
    ).scalar_one()
    return conn.execute(
        text(
            "INSERT INTO provisions (document_id, unit_type, number, canonical_key, ordinal)"
            " VALUES (:d, 'article', '1', 'article:1', 1) RETURNING id"
        ),
        {"d": doc_id},
    ).scalar_one()


def _add_version(conn, provision_id, valid_from, valid_to, n=1, language="nl"):
    conn.execute(
        text(
            "INSERT INTO provision_versions (provision_id, language, language_authority, version_number, text,"
            " valid_from, valid_to, source_url, content_hash)"
            " VALUES (:p, :lang, 'authentic', :n, '[SYNTHETIC]', :f, :t, 'https://example.org', :h)"
        ),
        {"p": provision_id, "lang": language, "n": n, "f": valid_from, "t": valid_to, "h": uuid.uuid4().hex},
    )


def test_seed_sources_is_idempotent(conn):
    seed_sources()
    seed_sources()
    codes = conn.execute(text("SELECT code FROM sources ORDER BY code")).scalars().all()
    assert codes == ["justel", "manual", "vlaamse_codex", "wallex"]


def test_consecutive_versions_allowed(conn):
    p = _synthetic_provision(conn)
    _add_version(conn, p, "2019-01-01", "2023-01-01", 1)
    _add_version(conn, p, "2023-01-01", None, 2)  # starts the day the previous one ends


def test_overlapping_versions_rejected_by_database(conn):
    p = _synthetic_provision(conn)
    _add_version(conn, p, "2019-01-01", None, 1)
    with pytest.raises(IntegrityError, match="ex_provision_versions_no_overlap"):
        with conn.begin_nested():
            _add_version(conn, p, "2022-01-01", "2024-01-01", 2)


def test_same_period_in_another_language_allowed(conn):
    p = _synthetic_provision(conn)
    _add_version(conn, p, "2019-01-01", None, 1, language="nl")
    _add_version(conn, p, "2019-01-01", None, 1, language="fr")


def test_undated_versions_are_stored_but_unconstrained(conn):
    p = _synthetic_provision(conn)
    _add_version(conn, p, None, None, 1)
    _add_version(conn, p, None, None, 2)


def test_invalid_jurisdiction_rejected_by_database(conn):
    source_id = conn.execute(text("SELECT id FROM sources WHERE code = 'manual'")).scalar_one()
    with pytest.raises(IntegrityError, match="ck_legal_documents_jurisdiction"):
        with conn.begin_nested():
            conn.execute(
                text(
                    "INSERT INTO legal_documents (source_id, source_document_id, jurisdiction, document_type,"
                    " official_title, authentic_languages) VALUES (:s, 'x', 'belgium', 'law', 't', ARRAY['fr'])"
                ),
                {"s": source_id},
            )


def test_qdrant_collection_layout():
    s = get_settings()
    info = get_qdrant_client().get_collection(s.qdrant_collection)  # resolved through the alias
    assert info.config.params.vectors[DENSE_VECTOR].size == s.embedding_dimension
    assert info.config.params.vectors[DENSE_VECTOR].distance.value == "Cosine"
    assert info.config.params.sparse_vectors[SPARSE_VECTOR].modifier.value == "idf"
    assert set(PAYLOAD_INDEXES) <= set(info.payload_schema)


def test_ensure_collection_is_idempotent():
    assert ensure_legal_collection() == ensure_legal_collection() == get_settings().qdrant_physical_collection


def test_readiness_endpoint_against_live_services():
    r = TestClient(app).get("/health/ready")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"
