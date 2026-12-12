"""Wallex ELI HTML connector. PLACEHOLDER: implemented in Phase 2.

Wallex exposes each consolidated version at a dated ELI URL, e.g. the
Décret du 15 mars 2018 relatif au bail d'habitation:
  https://wallex.wallonie.be/eli/loi-decret/2018/03/15/2018201408/2024/07/01
The page lists every version with its validity period ("En vigueur du ... au ...").
Before crawling: confirm reuse terms and robots rules, and rate-limit requests.
"""

from collections.abc import Iterator

from app.ingestion.connectors.base import SOURCES, SourceConnector
from app.ingestion.schemas import ParsedDocumentVersion


class WallexConnector(SourceConnector):
    source = SOURCES["wallex"]

    def fetch(self, source_document_id: str) -> Iterator[ParsedDocumentVersion]:
        raise NotImplementedError("Wallex connector is planned for Phase 2")
