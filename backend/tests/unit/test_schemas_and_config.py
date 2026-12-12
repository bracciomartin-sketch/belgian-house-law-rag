from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.ingestion.connectors.base import SOURCES
from app.ingestion.schemas import ParsedDocumentVersion
from app.legal.jurisdiction import DocumentType, Jurisdiction, Language, LanguageAuthority


def _doc(**overrides):
    # SYNTHETIC fixture: not a real legal text.
    base = dict(
        source_code="manual",
        source_document_id="synthetic-001",
        jurisdiction=Jurisdiction.FLANDERS,
        document_type=DocumentType.DECREE,
        official_title="[SYNTHETIC] Test decree",
        language=Language.NL,
        language_authority=LanguageAuthority.AUTHENTIC,
        is_consolidated=True,
        source_url="https://example.org/synthetic",
        retrieved_at=datetime(2026, 12, 12, tzinfo=UTC),
        raw_sha256="0" * 64,
        units=[],
    )
    return ParsedDocumentVersion(**(base | overrides))


def test_effective_dates_are_optional_and_never_defaulted_from_publication():
    doc = _doc(publication_date=date(2018, 12, 7))
    assert doc.valid_from is None


def test_invalid_period_rejected():
    with pytest.raises(ValidationError):
        _doc(valid_from=date(2020, 1, 1), valid_to=date(2019, 1, 1))


def test_unknown_jurisdiction_rejected():
    with pytest.raises(ValidationError):
        _doc(jurisdiction="belgium")


def test_settings_build_urls_without_exposing_secret_in_repr():
    s = Settings(postgres_password="pw-123", postgres_host="db", qdrant_collection_version=3)
    assert s.database_url == "postgresql+psycopg://legal_ai:pw-123@db:5432/legal_ai"
    assert s.qdrant_physical_collection == "legal_chunks_v3"
    assert "pw-123" not in repr(s)


def test_only_official_publisher_is_justel():
    assert [s.code for s in SOURCES.values() if s.is_official_publisher] == ["justel"]
