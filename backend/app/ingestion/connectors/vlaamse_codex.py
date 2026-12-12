"""Vlaamse Codex JSON API connector. PLACEHOLDER: implemented in Phase 2.

Endpoints confirmed to answer publicly (see docs/legal-sources.md):
  GET /api/WetgevingDocument?skip=&take=           paged list (TotaalAantal, ResultatenLijst)
  GET /api/WetgevingDocument/{id}                  metadata: Datum, BSDatum, StartDatum, EindDatum, Numac
  GET /api/WetgevingDocument/{id}/VolledigDocument      every article version with its text and dates
  GET /api/WetgevingDocument/{id}/Structuur?includeArtikelen=true   hierarchy only, no article text
  GET /api/WetgevingDocument/{id}/ArtikelversieRelaties
Example: id 1029963 = Vlaams Woninghuurdecreet (decree of 9 Nov 2018, BS 7 Dec 2018, StartDatum 2019-01-01).
"""

from collections.abc import Iterator

from app.ingestion.connectors.base import SOURCES, SourceConnector
from app.ingestion.schemas import ParsedDocumentVersion


class VlaamseCodexConnector(SourceConnector):
    source = SOURCES["vlaamse_codex"]

    def fetch(self, source_document_id: str) -> Iterator[ParsedDocumentVersion]:
        raise NotImplementedError("Vlaamse Codex connector is planned for Phase 2")
