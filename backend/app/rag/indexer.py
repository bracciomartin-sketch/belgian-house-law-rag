"""Build chunks from provision versions and index them in Qdrant.

    python -m app.rag.indexer          # (re)index everything
Idempotent: chunk ids are deterministic (uuid5 of provision version + ordinal),
existing points are overwritten, and points of versions that no longer exist
are deleted.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import sys
import time
import uuid
from datetime import UTC, datetime

from qdrant_client import models
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.models import Chunk, LegalDocument, Provision, ProvisionVersion
from app.database.session import get_engine
from app.rag import sparse
from app.rag.chunking import chunk_article, context_prefix
from app.rag.embeddings import get_embedder
from app.rag.vector_store import DENSE_VECTOR, SPARSE_VECTOR, ensure_legal_collection, get_qdrant_client

logger = logging.getLogger("indexer")
NAMESPACE = uuid.UUID("6f1f0b8e-2a43-4c1e-9a55-4b2d7f0c9e11")


def _dt(d) -> str | None:
    return f"{d.isoformat()}T00:00:00Z" if d else None


def index_all(batch: int = 32) -> dict:
    s = get_settings()
    client = get_qdrant_client()
    ensure_legal_collection(client, s)
    started = time.perf_counter()

    with Session(get_engine()) as session, session.begin():
        rows = session.execute(
            select(ProvisionVersion, Provision, LegalDocument)
            .join(Provision, Provision.id == ProvisionVersion.provision_id)
            .join(LegalDocument, LegalDocument.id == Provision.document_id)
            .order_by(LegalDocument.jurisdiction, Provision.ordinal, ProvisionVersion.version_number)
        ).all()
        session.execute(delete(Chunk))
        drafts = []
        for pv, prov, doc in rows:
            act = doc.short_title or doc.official_title
            prefix = context_prefix(act, prov.number or "?", pv.heading, list(pv.headings))
            parent_id = uuid.uuid5(NAMESPACE, f"{pv.id}:0")
            for c in chunk_article(
                prefix, pv.text, split_threshold=s.chunk_split_threshold_chars, target=s.chunk_target_chars
            ):
                cid = uuid.uuid5(NAMESPACE, f"{pv.id}:{c.ordinal}")
                drafts.append((cid, parent_id if c.ordinal else None, c, pv, prov, doc))
        now = datetime.now(UTC)
        points_seen: set[str] = set()
        embedded = reused = 0
        for start in range(0, len(drafts), batch):
            part = drafts[start : start + batch]
            hashes = [hashlib.sha256(d[2].text.encode()).hexdigest() for d in part]
            known = {
                str(p.id): (p.payload or {}).get("content_hash")
                for p in client.retrieve(
                    s.qdrant_collection, ids=[str(d[0]) for d in part], with_payload=["content_hash", "embedding_model"]
                )
                if (p.payload or {}).get("embedding_model") == s.embedding_model
            }
            todo = [i for i, d in enumerate(part) if known.get(str(d[0])) != hashes[i]]
            dense = get_embedder().embed([part[i][2].text for i in todo]) if todo else []
            vectors = dict(zip(todo, dense, strict=True))
            points = []
            for i, (cid, parent, c, pv, prov, doc) in enumerate(part):
                session.add(
                    Chunk(
                        id=cid,
                        provision_version_id=pv.id,
                        parent_chunk_id=parent,
                        chunk_type=c.chunk_type,
                        ordinal=c.ordinal,
                        text=c.text,
                        content_hash=hashes[i],
                        embedding_model=s.embedding_model,
                        embedded_at=now,
                    )
                )
                points_seen.add(str(cid))
                if i not in vectors:
                    reused += 1  # same text, same model: keep the existing vectors
                    continue
                embedded += 1
                points.append(
                    models.PointStruct(
                        id=str(cid),
                        vector={
                            DENSE_VECTOR: vectors[i].tolist(),
                            SPARSE_VECTOR: sparse.document_vector(c.text, pv.language),
                        },
                        payload={
                            "chunk_id": str(cid),
                            "provision_version_id": str(pv.id),
                            "provision_id": str(prov.id),
                            "document_id": str(doc.id),
                            "parent_chunk_id": str(parent) if parent else None,
                            "jurisdiction": doc.jurisdiction,
                            "language": pv.language,
                            "language_authority": pv.language_authority,
                            "document_type": doc.document_type,
                            "chunk_type": c.chunk_type,
                            "article_number": prov.number,
                            "topics": list(doc.topics),
                            "lifecycle_status": pv.lifecycle_status,
                            "verification_status": pv.verification_status,
                            "valid_from": _dt(pv.valid_from),
                            "valid_to": _dt(pv.valid_to),
                            "embedding_model": s.embedding_model,
                            "content_hash": hashes[i],
                        },
                    )
                )
            session.flush()
            if points:
                client.upsert(collection_name=s.qdrant_collection, points=points, wait=True)
            logger.info(
                "chunks %d/%d (embedded %d, unchanged %d)",
                min(start + batch, len(drafts)),
                len(drafts),
                embedded,
                reused,
            )

    # Remove points that no longer correspond to a chunk.
    stale, offset = [], None
    while True:
        res, offset = client.scroll(s.qdrant_collection, limit=1000, offset=offset, with_payload=False)
        stale += [p.id for p in res if str(p.id) not in points_seen]
        if offset is None:
            break
    if stale:
        client.delete(s.qdrant_collection, points_selector=models.PointIdsList(points=stale), wait=True)
    stats = {
        "versions": len(rows),
        "chunks": len(drafts),
        "embedded": embedded,
        "unchanged": reused,
        "removed_points": len(stale),
        "seconds": round(time.perf_counter() - started, 1),
    }
    logger.info("done: %s", stats)
    return stats


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level="INFO", format="%(levelname)s %(message)s")
    argparse.ArgumentParser(prog="python -m app.rag.indexer").parse_args(argv)
    index_all()
    return 0


if __name__ == "__main__":
    sys.exit(main())
