"""Justel / Moniteur belge. PLACEHOLDER: manual ingestion workflow in Phase 2.

Federal and Brussels texts are published here (e.g. the Brussels Housing Code:
https://www.ejustice.just.fgov.be/eli/ordonnance/2003/07/17/2013A31614/justel).
Automated retrieval of /eli/ pages was refused by robots rules when tested, so
until permission is clarified a curator downloads the official PDF/HTML and
registers it through the manual connector, recording URL, dates and language.
"""

from collections.abc import Iterator

from app.ingestion.connectors.base import SOURCES, SourceConnector
from app.ingestion.schemas import ParsedDocumentVersion


class JustelConnector(SourceConnector):
    source = SOURCES["justel"]

    def fetch(self, source_document_id: str) -> Iterator[ParsedDocumentVersion]:
        raise NotImplementedError("Justel uses the manual ingestion workflow (Phase 2)")
