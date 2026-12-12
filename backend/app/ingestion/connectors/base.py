"""Connector contract and the registry of known sources.

The registry only records facts that were checked; see docs/legal-sources.md
for the evidence and the date each one was checked.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass

from app.ingestion.schemas import ParsedDocumentVersion
from app.legal.jurisdiction import AccessMethod


@dataclass(frozen=True)
class SourceInfo:
    code: str
    name: str
    base_url: str
    access_method: AccessMethod
    is_official_publisher: bool
    terms_url: str | None
    notes: str


SOURCES: dict[str, SourceInfo] = {
    "justel": SourceInfo(
        code="justel",
        name="Justel / Moniteur belge (SPF Justice)",
        base_url="https://www.ejustice.just.fgov.be/eli/",
        access_method=AccessMethod.MANUAL,
        is_official_publisher=True,
        terms_url="https://www.ejustice.just.fgov.be/img_2024/pdf/GebruiksvoorwaardenFR.pdf",
        notes=(
            "ELI URIs with /justel (consolidated, no authentic status) and /moniteur (publication). "
            "Only the Moniteur belge publication is authentic. No public bulk API found. "
            "Automated fetching of /eli/ pages was refused by robots rules when tested on 2026-12-12, "
            "so ingestion is manual until permission is clarified."
        ),
    ),
    "vlaamse_codex": SourceInfo(
        code="vlaamse_codex",
        name="Vlaamse Codex (Vlaamse overheid)",
        base_url="https://codex.opendata.api.vlaanderen.be/api/",
        access_method=AccessMethod.JSON_API,
        is_official_publisher=False,
        terms_url=None,
        notes=(
            "Public JSON API: /WetgevingDocument, /WetgevingDocument/{id}, /{id}/Structuur?includeArtikelen=true, "
            "/{id}/ArtikelversieRelaties, /{id}/DocumentRelaties. Codex is an unofficial consolidation. "
            "Licence and rate limits not yet confirmed."
        ),
    ),
    "wallex": SourceInfo(
        code="wallex",
        name="Wallex (Service public de Wallonie)",
        base_url="https://wallex.wallonie.be/eli/",
        access_method=AccessMethod.ELI_HTML,
        is_official_publisher=False,
        terms_url=None,
        notes=(
            "ELI HTML pages with dated consolidated versions: /eli/loi-decret/YYYY/MM/DD/<numac>/<YYYY/MM/DD>. "
            "FR, NL and DE versions. No API documented; reuse terms and robots rules to confirm before crawling."
        ),
    ),
    "manual": SourceInfo(
        code="manual",
        name="Manual upload of an official file",
        base_url="file://",
        access_method=AccessMethod.MANUAL,
        is_official_publisher=False,
        terms_url=None,
        notes="A curator downloads an official PDF or HTML file and records its URL and dates by hand.",
    ),
}


class SourceConnector(ABC):
    """Fetches raw files from one source and converts them to ParsedDocumentVersion.

    Implementations must: respect rate limits and robots rules, store every
    raw response before parsing it, and never invent dates or URLs.
    """

    source: SourceInfo

    @abstractmethod
    def fetch(self, source_document_id: str) -> Iterator[ParsedDocumentVersion]:
        """Yield every available version (dates x languages) of one document."""
