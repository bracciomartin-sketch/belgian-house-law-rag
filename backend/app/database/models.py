"""PostgreSQL data model: a temporal legal knowledge base.

Design principles
-----------------
* Nothing is overwritten. A change in the law creates a new `provision_versions`
  row; the previous row keeps its text and gets a `valid_to` date.
* "Work" vs "version": `legal_documents` and `provisions` are stable identities
  (e.g. "Vlaams Woninghuurdecreet, art. 2"); `document_versions` and
  `provision_versions` hold dated text.
* Every text is traceable to a stored raw download (`raw_documents`) and an
  official URL.
* PostgreSQL is the source of truth. Qdrant only holds derived vectors and a
  denormalised copy of filterable metadata; it can be rebuilt from here.

See docs/data-model.md for the full rationale.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID, ExcludeConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.legal.jurisdiction import (
    AccessMethod,
    DocumentType,
    Jurisdiction,
    Language,
    LanguageAuthority,
    LifecycleStatus,
    RelationType,
    UnitType,
    VerificationStatus,
)


def _in(column: str, enum: type[StrEnum]) -> str:
    values = ", ".join(f"'{m.value}'" for m in enum)
    return f"{column} IN ({values})"


class Base(DeclarativeBase):
    pass


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, server_default=sql_text("gen_random_uuid()"))


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# --------------------------------------------------------------------------- sources & raw storage


class Source(Base):
    """A publisher of legal texts (Justel, Vlaamse Codex, Wallex, ...)."""

    __tablename__ = "sources"
    __table_args__ = (CheckConstraint(_in("access_method", AccessMethod), name="ck_sources_access_method"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    access_method: Mapped[str] = mapped_column(String(32), nullable=False)
    is_official_publisher: Mapped[bool] = mapped_column(Boolean, nullable=False)
    terms_url: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class RawDocument(Base):
    """An immutable downloaded (or manually uploaded) file, stored on disk/object storage."""

    __tablename__ = "raw_documents"
    __table_args__ = (UniqueConstraint("source_id", "sha256", name="uq_raw_documents_source_sha256"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), nullable=False)
    url: Mapped[str | None] = mapped_column(Text)  # None for manual uploads without a URL
    retrieval_method: Mapped[str] = mapped_column(String(32), nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(255))
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    ingestion_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ingestion_runs.id"))


# --------------------------------------------------------------------------- works and their versions


class LegalDocument(Base):
    """A legal act as a stable identity, independent of language or version."""

    __tablename__ = "legal_documents"
    __table_args__ = (
        CheckConstraint(_in("jurisdiction", Jurisdiction), name="ck_legal_documents_jurisdiction"),
        CheckConstraint(_in("document_type", DocumentType), name="ck_legal_documents_document_type"),
        UniqueConstraint("source_id", "source_document_id", name="uq_legal_documents_source_ref"),
        Index("ix_legal_documents_jurisdiction", "jurisdiction"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), nullable=False)
    source_document_id: Mapped[str] = mapped_column(Text, nullable=False)  # e.g. Codex "1029963"
    jurisdiction: Mapped[str] = mapped_column(String(16), nullable=False)
    document_type: Mapped[str] = mapped_column(String(32), nullable=False)
    official_title: Mapped[str] = mapped_column(Text, nullable=False)
    short_title: Mapped[str | None] = mapped_column(Text)  # citeeropschrift / intitulé abrégé
    eli_uri: Mapped[str | None] = mapped_column(Text, unique=True)
    numac: Mapped[str | None] = mapped_column(String(16), index=True)  # Moniteur belge identifier
    enactment_date: Mapped[date | None] = mapped_column(Date)
    publication_date: Mapped[date | None] = mapped_column(Date)  # Moniteur belge; NOT an effective date
    publication_page: Mapped[str | None] = mapped_column(String(32))
    authentic_languages: Mapped[list[str]] = mapped_column(ARRAY(String(2)), nullable=False)
    topics: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default=sql_text("'{}'"))
    created_at: Mapped[datetime] = _created_at()

    versions: Mapped[list[DocumentVersion]] = relationship(back_populates="document")
    provisions: Mapped[list[Provision]] = relationship(back_populates="document")


class DocumentVersion(Base):
    """One dated, language-specific text of a document: the original publication
    or a consolidation (Justel, Codex and Wallex consolidations have no
    authentic status; only the Moniteur belge publication does)."""

    __tablename__ = "document_versions"
    __table_args__ = (
        CheckConstraint(_in("language", Language), name="ck_document_versions_language"),
        CheckConstraint(_in("language_authority", LanguageAuthority), name="ck_document_versions_language_authority"),
        CheckConstraint(_in("verification_status", VerificationStatus), name="ck_document_versions_verification"),
        CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to > valid_from", name="ck_document_versions_period"
        ),
        UniqueConstraint("document_id", "language", "content_hash", name="uq_document_versions_content"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("legal_documents.id"), nullable=False, index=True)
    raw_document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("raw_documents.id"))
    language: Mapped[str] = mapped_column(String(2), nullable=False)
    language_authority: Mapped[str] = mapped_column(String(32), nullable=False)
    is_consolidated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    consolidation_date: Mapped[date | None] = mapped_column(Date)
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    official_pdf_url: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="unverified")
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()

    document: Mapped[LegalDocument] = relationship(back_populates="versions")


# --------------------------------------------------------------------------- provisions (articles etc.)


class Provision(Base):
    """A stable structural unit of a document (book, chapter, article, paragraph).

    `canonical_key` is a language-independent path such as
    "chapter:3/section:2/article:25/1", so the FR and NL text of the same
    article map to the same provision.
    """

    __tablename__ = "provisions"
    __table_args__ = (
        CheckConstraint(_in("unit_type", UnitType), name="ck_provisions_unit_type"),
        UniqueConstraint("document_id", "canonical_key", name="uq_provisions_document_key"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("legal_documents.id"), nullable=False, index=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("provisions.id"), index=True)
    unit_type: Mapped[str] = mapped_column(String(16), nullable=False)
    number: Mapped[str | None] = mapped_column(String(32))  # "25/1", "1er", "§ 2"
    canonical_key: Mapped[str] = mapped_column(Text, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)  # order inside the parent
    source_item_id: Mapped[str | None] = mapped_column(Text)  # id in the source system, if any
    created_at: Mapped[datetime] = _created_at()

    document: Mapped[LegalDocument] = relationship(back_populates="provisions")
    versions: Mapped[list[ProvisionVersion]] = relationship(back_populates="provision")


class ProvisionVersion(Base):
    """The text of one provision, in one language, for one validity period.

    The exclusion constraint guarantees that, for a given provision and
    language, at most one *dated* version applies on any given day. Versions
    whose start date is unknown (valid_from IS NULL) are allowed but are never
    returned by date-aware retrieval.
    """

    __tablename__ = "provision_versions"
    __table_args__ = (
        CheckConstraint(_in("language", Language), name="ck_provision_versions_language"),
        CheckConstraint(_in("language_authority", LanguageAuthority), name="ck_provision_versions_language_authority"),
        CheckConstraint(_in("lifecycle_status", LifecycleStatus), name="ck_provision_versions_lifecycle"),
        CheckConstraint(_in("verification_status", VerificationStatus), name="ck_provision_versions_verification"),
        CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to > valid_from", name="ck_provision_versions_period"
        ),
        ExcludeConstraint(
            ("provision_id", "="),
            ("language", "="),
            (sql_text("daterange(valid_from, valid_to, '[)')"), "&&"),
            name="ex_provision_versions_no_overlap",
            using="gist",
            where=sql_text("valid_from IS NOT NULL"),
        ),
        Index("ix_provision_versions_validity", "valid_from", "valid_to"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    provision_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("provisions.id"), nullable=False, index=True)
    document_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("document_versions.id"))
    language: Mapped[str] = mapped_column(String(2), nullable=False)
    language_authority: Mapped[str] = mapped_column(String(32), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    heading: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # Headings above the article in this version ("TITRE XI ...", "CHAPITRE II ...").
    headings: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default=sql_text("'{}'"))
    # Amendment footnotes and editorial notes, as printed by the source.
    notes: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default=sql_text("'{}'"))
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    # How valid_from/valid_to were obtained; see docs/data-model.md.
    date_basis: Mapped[str | None] = mapped_column(String(48))
    lifecycle_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="unverified")
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()

    provision: Mapped[Provision] = relationship(back_populates="versions")
    chunks: Mapped[list[Chunk]] = relationship(back_populates="provision_version")


class LegalRelation(Base):
    """Amendment, repeal, annulment and citation links between documents or provisions."""

    __tablename__ = "legal_relations"
    __table_args__ = (
        CheckConstraint(_in("relation_type", RelationType), name="ck_legal_relations_type"),
        CheckConstraint(
            "source_document_id IS NOT NULL OR source_provision_id IS NOT NULL", name="ck_legal_relations_has_source"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    relation_type: Mapped[str] = mapped_column(String(16), nullable=False)
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("legal_documents.id"), index=True)
    source_provision_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("provisions.id"), index=True)
    target_document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("legal_documents.id"), index=True)
    target_provision_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("provisions.id"), index=True)
    target_reference_text: Mapped[str | None] = mapped_column(Text)  # unresolved reference, as written
    effective_date: Mapped[date | None] = mapped_column(Date)
    source_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


# --------------------------------------------------------------------------- retrieval units


class Chunk(Base):
    """A retrieval unit derived from a provision version (parent-child chunking).

    Short articles: one `article` chunk. Long articles: one `article` parent
    chunk plus `paragraph` children; retrieval matches children and returns the
    parent. `id` is also the Qdrant point id.
    """

    __tablename__ = "chunks"
    __table_args__ = (
        CheckConstraint("chunk_type IN ('article', 'paragraph')", name="ck_chunks_type"),
        UniqueConstraint("provision_version_id", "ordinal", name="uq_chunks_version_ordinal"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    provision_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("provision_versions.id"), nullable=False, index=True
    )
    parent_chunk_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("chunks.id"))
    chunk_type: Mapped[str] = mapped_column(String(16), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int | None] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding_model: Mapped[str | None] = mapped_column(Text)
    embedded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()

    provision_version: Mapped[ProvisionVersion] = relationship(back_populates="chunks")


# --------------------------------------------------------------------------- ingestion bookkeeping


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'succeeded', 'failed', 'partial')", name="ck_ingestion_runs_status"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="running")
    parameters: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=sql_text("'{}'::jsonb"))
    stats: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=sql_text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)


class IngestionEvent(Base):
    __tablename__ = "ingestion_events"
    __table_args__ = (
        CheckConstraint("level IN ('debug', 'info', 'warning', 'error')", name="ck_ingestion_events_level"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ingestion_runs.id"), nullable=False, index=True)
    level: Mapped[str] = mapped_column(String(8), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=sql_text("'{}'::jsonb"))
    created_at: Mapped[datetime] = _created_at()
