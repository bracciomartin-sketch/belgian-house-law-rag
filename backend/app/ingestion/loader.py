"""Load the local corpus into PostgreSQL as dated provision versions.

The corpus files in git are the source of truth. The database rows for a
document are *derived* from them, so loading a document replaces its derived
rows in one transaction (the stored files themselves are never touched, so no
historical text is ever lost).

    python -m app.ingestion.loader            # load every document in corpus/
    python -m app.ingestion.loader --only wallonia/decret-bail-habitation-2018
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database.models import (
    Chunk,
    DocumentVersion,
    LegalDocument,
    Provision,
    ProvisionVersion,
    RawDocument,
    Source,
)
from app.database.session import get_engine
from app.ingestion.corpus import DEFAULT_CORPUS_ROOT, CorpusDocument, StoredFile, iter_documents
from app.ingestion.parsers import ParsedArticle, codex, justel_pdf, wallex

logger = logging.getLogger("corpus.loader")

# Deterministic ids: reloading unchanged text gives the same ids, so the Qdrant index stays valid.
ID_NAMESPACE = uuid.UUID("3b9e2f4a-8c61-4d0e-9f27-5a1c6e8b7d20")
CODEX_PAGE = "https://codex.vlaanderen.be/Zoeken/Document.aspx?DID={id}&param=inhoud"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class VersionRow:
    article: ParsedArticle
    language: str
    language_authority: str
    valid_from: date | None
    valid_to: date | None
    date_basis: str | None
    source_url: str
    file: StoredFile


def _text_files(doc: CorpusDocument) -> list[StoredFile]:
    return [f for f in doc.files if f.kind == "consolidated_text"]


def build_versions(doc_dir: Path, doc: CorpusDocument) -> list[VersionRow]:
    """Parse every text file of a document into article versions with periods."""
    rows: list[VersionRow] = []
    files = _text_files(doc)
    if doc.source == "wallex":
        # One page per validity period. Merge consecutive periods where an article's text is unchanged.
        timeline: dict[str, list[VersionRow]] = defaultdict(list)
        for f in sorted(files, key=lambda f: f.valid_from or date.min):
            for a in wallex.parse((doc_dir / "files" / f.file).read_bytes()):
                timeline[a.number].append(
                    VersionRow(
                        a,
                        f.language,
                        f.language_authority,
                        f.valid_from,
                        f.valid_to,
                        "source_version_period",
                        f"{f.source_url}#{a.source_anchor}" if a.source_anchor else str(f.source_url),
                        f,
                    )
                )
        for versions in timeline.values():
            merged: list[VersionRow] = []
            for v in versions:
                last = merged[-1] if merged else None
                if (
                    last
                    and last.valid_to == v.valid_from
                    and sha(last.article.text) == sha(v.article.text)
                    and last.article.headings == v.article.headings
                ):
                    last.valid_to = v.valid_to
                else:
                    merged.append(v)
            rows.extend(merged)
    elif doc.source == "vlaamse_codex":
        for f in files:
            for a in codex.parse((doc_dir / "files" / f.file).read_bytes()):
                rows.append(
                    VersionRow(
                        a,
                        f.language,
                        f.language_authority,
                        a.valid_from,
                        a.valid_to,
                        "source_article_dates",
                        CODEX_PAGE.format(id=doc.source_document_id),
                        f,
                    )
                )
    elif doc.source == "justel":
        for f in files:
            if f.format != "pdf":
                raise ValueError(f"{f.file}: only Justel PDFs are supported so far")
            for a in justel_pdf.parse((doc_dir / "files" / f.file).read_bytes()):
                rows.append(
                    VersionRow(
                        a,
                        f.language,
                        f.language_authority,
                        a.valid_from,
                        a.valid_to,
                        "derived_from_amendment_footnotes" if a.valid_from else None,
                        str(doc.eli_uri or f.source_url),
                        f,
                    )
                )
    else:
        raise ValueError(f"no parser for source {doc.source!r}")
    return rows


def load_document(session: Session, root: Path, doc_dir: Path, doc: CorpusDocument) -> dict:
    source_id = session.execute(select(Source.id).where(Source.code == doc.source)).scalar_one()
    values = dict(
        source_id=source_id,
        source_document_id=doc.source_document_id,
        jurisdiction=doc.jurisdiction.value,
        document_type=doc.document_type.value,
        official_title=doc.official_title,
        short_title=doc.short_title,
        eli_uri=str(doc.eli_uri) if doc.eli_uri else None,
        numac=doc.numac,
        enactment_date=doc.enactment_date,
        publication_date=doc.publication_date,
        publication_page=doc.publication_page,
        authentic_languages=[lang.value for lang in doc.authentic_languages],
        topics=doc.topics,
    )
    stmt = insert(LegalDocument).values(**values)
    stmt = stmt.on_conflict_do_update(constraint="uq_legal_documents_source_ref", set_=values)
    document_id = session.execute(stmt.returning(LegalDocument.id)).scalar_one()

    # Replace this document's derived rows.
    prov_ids = select(Provision.id).where(Provision.document_id == document_id)
    pv_ids = select(ProvisionVersion.id).where(ProvisionVersion.provision_id.in_(prov_ids))
    session.execute(delete(Chunk).where(Chunk.provision_version_id.in_(pv_ids)))
    session.execute(delete(ProvisionVersion).where(ProvisionVersion.provision_id.in_(prov_ids)))
    session.execute(delete(Provision).where(Provision.document_id == document_id))
    session.execute(delete(DocumentVersion).where(DocumentVersion.document_id == document_id))

    # Register stored files (immutable) and one document_version per text file.
    doc_versions: dict[str, DocumentVersion] = {}
    for f in _text_files(doc):
        raw = (
            insert(RawDocument)
            .values(
                source_id=source_id,
                url=str(f.source_url),
                retrieval_method=f.retrieval_method,
                retrieved_at=f.retrieved_at,
                content_type=f.format,
                storage_path=(doc_dir / "files" / f.file).relative_to(root).as_posix(),
                sha256=f.sha256,
                size_bytes=f.size_bytes,
            )
            .on_conflict_do_nothing(constraint="uq_raw_documents_source_sha256")
        )
        session.execute(raw)
        raw_id = session.execute(
            select(RawDocument.id).where(RawDocument.source_id == source_id, RawDocument.sha256 == f.sha256)
        ).scalar_one()
        dv = DocumentVersion(
            document_id=document_id,
            raw_document_id=raw_id,
            language=f.language.value,
            language_authority=f.language_authority.value,
            is_consolidated=f.is_consolidated,
            valid_from=f.valid_from,
            valid_to=f.valid_to,
            source_url=str(f.source_url),
            official_pdf_url=str(doc.official_pdf_url) if doc.official_pdf_url else None,
            content_hash=f.sha256,
        )
        session.add(dv)
        doc_versions[f.file] = dv
    session.flush()

    rows = build_versions(doc_dir, doc)
    provisions: dict[str, Provision] = {}
    counters: dict[str, int] = defaultdict(int)
    for r in sorted(rows, key=lambda r: (r.valid_from is None, r.valid_from or date.min)):
        key = r.article.canonical_key
        if key not in provisions:
            provisions[key] = Provision(
                document_id=document_id,
                unit_type="article",
                number=r.article.number,
                canonical_key=key,
                ordinal=len(provisions) + 1,
            )
            session.add(provisions[key])
    session.flush()
    for r in sorted(rows, key=lambda r: (r.valid_from is None, r.valid_from or date.min)):
        p = provisions[r.article.canonical_key]
        counters[p.canonical_key + r.language.value] += 1
        session.add(
            ProvisionVersion(
                id=uuid.uuid5(
                    ID_NAMESPACE,
                    f"{doc.source}:{doc.source_document_id}:{p.canonical_key}:{r.language.value}:"
                    f"{r.valid_from}:{r.valid_to}:{sha(r.article.text)}",
                ),
                provision_id=p.id,
                document_version_id=doc_versions[r.file.file].id,
                language=r.language.value,
                language_authority=r.language_authority.value,
                version_number=counters[p.canonical_key + r.language.value],
                heading=r.article.heading,
                text=r.article.text,
                headings=r.article.headings,
                notes=r.article.notes,
                valid_from=r.valid_from,
                valid_to=r.valid_to,
                date_basis=r.date_basis,
                lifecycle_status="active",
                verification_status="unverified",
                source_url=r.source_url,
                content_hash=sha(r.article.text),
            )
        )
    session.flush()
    stats = {
        "articles": len(provisions),
        "versions": len(rows),
        "undated_versions": sum(1 for r in rows if r.valid_from is None),
    }
    logger.info("%s: %s", doc_dir.relative_to(root).as_posix(), stats)
    return stats


def load_corpus(root: Path = DEFAULT_CORPUS_ROOT, only: list[str] | None = None) -> dict:
    out = {}
    with Session(get_engine()) as session, session.begin():
        for doc_dir, doc in iter_documents(root):
            rel = doc_dir.relative_to(root).as_posix()
            if only and rel not in only:
                continue
            if not _text_files(doc):
                logger.warning("%s: no text files yet, skipped", rel)
                continue
            out[rel] = load_document(session, root, doc_dir, doc)
    return out


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level="INFO", format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m app.ingestion.loader")
    parser.add_argument("--root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--only", action="append")
    args = parser.parse_args(argv)
    load_corpus(args.root, args.only)
    return 0


if __name__ == "__main__":
    sys.exit(main())
