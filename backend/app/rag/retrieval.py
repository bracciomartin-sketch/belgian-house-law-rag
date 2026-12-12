"""Hybrid, date-aware retrieval of legal articles.

One Qdrant Query API call: dense (BGE-M3) and sparse (BM25) prefetches, fused
with Reciprocal Rank Fusion, under hard metadata filters:
  * jurisdiction (when known): never mix regions silently;
  * date: only versions with valid_from <= date < valid_to (valid_to null = open).
    Versions whose start date is unknown never match a date filter.
Matches on paragraph chunks are folded into their parent article, then the
article text and citation data are read from PostgreSQL (the source of truth).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date

from qdrant_client import models
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.models import LegalDocument, Provision, ProvisionVersion
from app.database.session import get_engine
from app.legal.versioning import ValidityPeriod, classify
from app.rag import sparse
from app.rag.embeddings import get_embedder
from app.rag.vector_store import DENSE_VECTOR, SPARSE_VECTOR, get_qdrant_client

logger = logging.getLogger(__name__)


@dataclass
class ArticleHit:
    rank: int
    score: float
    matched_chunks: int
    jurisdiction: str
    act: str
    act_official_title: str
    article_number: str
    heading: str | None
    headings: list[str]
    text: str
    language: str
    language_authority: str
    valid_from: str | None
    valid_to: str | None
    temporal_status: str  # current | historical | future | unknown, relative to the reference date
    date_basis: str | None
    verification_status: str
    source_url: str
    is_official_text: bool  # always False today: all three sources are unofficial consolidations
    provision_version_id: str
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def build_filter(jurisdiction: str | None, on_date: date | None) -> models.Filter:
    must: list = []
    if jurisdiction:
        must.append(models.FieldCondition(key="jurisdiction", match=models.MatchValue(value=jurisdiction)))
    if on_date:
        d = f"{on_date.isoformat()}T00:00:00Z"
        must.append(models.FieldCondition(key="valid_from", range=models.DatetimeRange(lte=d)))
        must.append(
            models.Filter(
                should=[
                    models.IsNullCondition(is_null=models.PayloadField(key="valid_to")),
                    models.FieldCondition(key="valid_to", range=models.DatetimeRange(gt=d)),
                ]
            )
        )
    return models.Filter(must=must)


def search(
    query: str, *, jurisdiction: str | None = None, on_date: date | None = None, limit: int | None = None
) -> list[ArticleHit]:
    """Search the legal corpus. `on_date` defaults to today: the law in force now."""
    s = get_settings()
    on_date = on_date or date.today()
    limit = limit or s.retrieval_default_results
    flt = build_filter(jurisdiction, on_date)
    dense = get_embedder().embed([query])[0].tolist()
    res = (
        get_qdrant_client()
        .query_points(
            collection_name=s.qdrant_collection,
            prefetch=[
                models.Prefetch(query=dense, using=DENSE_VECTOR, filter=flt, limit=s.retrieval_dense_candidates),
                models.Prefetch(
                    query=sparse.query_vector(query),
                    using=SPARSE_VECTOR,
                    filter=flt,
                    limit=s.retrieval_sparse_candidates,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=s.retrieval_fused_candidates,
            with_payload=["provision_version_id"],
        )
        .points
    )

    # Fold chunks into their article version, keeping the best score.
    best: dict[str, tuple[float, int]] = {}
    for p in res:
        pv = p.payload["provision_version_id"]
        score, n = best.get(pv, (0.0, 0))
        best[pv] = (max(score, p.score), n + 1)
    ranked = sorted(best.items(), key=lambda kv: kv[1][0], reverse=True)[:limit]
    hits = load_hits([uuid.UUID(k) for k, _ in ranked], on_date)
    by_id = {h.provision_version_id: h for h in hits}
    out = []
    stale = [pv for pv, _ in ranked if pv not in by_id]
    if stale:
        logger.warning("%d indexed versions no longer in the database; run the indexer", len(stale))
    for rank, (pv, (score, n)) in enumerate([r for r in ranked if r[0] in by_id], start=1):
        h = by_id[pv]
        h.rank, h.score, h.matched_chunks = rank, round(score, 4), n
        out.append(h)
    logger.info(
        "search %r jurisdiction=%s date=%s -> %s",
        query,
        jurisdiction,
        on_date,
        [f"{h.jurisdiction}:{h.article_number}" for h in out],
    )
    return out


def load_hits(ids: list[uuid.UUID], reference: date) -> list[ArticleHit]:
    if not ids:
        return []
    with Session(get_engine()) as session:
        rows = session.execute(
            select(ProvisionVersion, Provision, LegalDocument)
            .join(Provision, Provision.id == ProvisionVersion.provision_id)
            .join(LegalDocument, LegalDocument.id == Provision.document_id)
            .where(ProvisionVersion.id.in_(ids))
        ).all()
    return [to_hit(pv, prov, doc, reference) for pv, prov, doc in rows]


def to_hit(pv: ProvisionVersion, prov: Provision, doc: LegalDocument, reference: date) -> ArticleHit:
    status = classify(ValidityPeriod(pv.valid_from, pv.valid_to), reference)
    return ArticleHit(
        rank=0,
        score=0.0,
        matched_chunks=0,
        jurisdiction=doc.jurisdiction,
        act=doc.short_title or doc.official_title,
        act_official_title=doc.official_title,
        article_number=prov.number or "",
        heading=pv.heading,
        headings=list(pv.headings),
        text=pv.text,
        language=pv.language,
        language_authority=pv.language_authority,
        valid_from=pv.valid_from.isoformat() if pv.valid_from else None,
        valid_to=pv.valid_to.isoformat() if pv.valid_to else None,
        temporal_status=status.value,
        date_basis=pv.date_basis,
        verification_status=pv.verification_status,
        source_url=pv.source_url,
        is_official_text=False,
        provision_version_id=str(pv.id),
        notes=list(pv.notes),
    )
