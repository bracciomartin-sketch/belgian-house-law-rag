"""The internal legal document format every connector must produce.

Connectors differ (JSON API, ELI HTML pages, PDF, manual upload); everything
after this boundary (parsing, versioning, chunking, embedding) sees only these
models.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field, HttpUrl, model_validator

from app.legal.jurisdiction import DocumentType, Jurisdiction, Language, LanguageAuthority, UnitType


class ParsedUnit(BaseModel):
    """A node of the legal hierarchy (book ... article, paragraph)."""

    unit_type: UnitType
    number: str | None = None
    heading: str | None = None
    text: str = ""  # own text only; children hold their own text
    source_item_id: str | None = None
    valid_from: date | None = None  # article-level dates when the source provides them
    valid_to: date | None = None
    children: list[ParsedUnit] = Field(default_factory=list)


class ParsedDocumentVersion(BaseModel):
    source_code: str
    source_document_id: str
    jurisdiction: Jurisdiction
    document_type: DocumentType
    official_title: str
    short_title: str | None = None
    eli_uri: str | None = None
    numac: str | None = None
    enactment_date: date | None = None
    publication_date: date | None = None
    language: Language
    language_authority: LanguageAuthority
    is_consolidated: bool
    consolidation_date: date | None = None
    # Effective dates must come from the source. Never default them to publication_date.
    valid_from: date | None = None
    valid_to: date | None = None
    source_url: HttpUrl
    official_pdf_url: HttpUrl | None = None
    retrieved_at: datetime
    raw_sha256: str
    units: list[ParsedUnit]

    @model_validator(mode="after")
    def _check_period(self) -> ParsedDocumentVersion:
        if self.valid_from and self.valid_to and self.valid_to <= self.valid_from:
            raise ValueError("valid_to must be after valid_from")
        return self
