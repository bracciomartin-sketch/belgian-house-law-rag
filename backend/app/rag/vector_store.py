"""Qdrant collection definition for public legal chunks.

One point per row of the `chunks` table (point id == chunks.id). Two vectors per point:

* `dense`  : BGE-M3 dense embedding (1024-d, cosine) for cross-language semantic search.
* `bm25`   : sparse lexical vector; Qdrant applies IDF at query time
             (Modifier.IDF), which gives BM25-style scoring inside Qdrant.

Both are queried in one request and fused with Reciprocal Rank Fusion via the
Query API (Phase 3). The payload carries only what retrieval must filter on,
plus ids to join back to PostgreSQL, which stays the source of truth.

User-uploaded documents will live in a separate collection (Phase 6) so a
missing filter can never leak private content into public legal retrieval.
"""

from __future__ import annotations

from functools import lru_cache

from qdrant_client import QdrantClient, models

from app.config import Settings, get_settings

DENSE_VECTOR = "dense"
SPARSE_VECTOR = "bm25"

# field name -> index type. Keep in sync with docs/data-model.md.
PAYLOAD_INDEXES: dict[str, models.PayloadSchemaType] = {
    "chunk_id": models.PayloadSchemaType.UUID,
    "provision_version_id": models.PayloadSchemaType.UUID,
    "provision_id": models.PayloadSchemaType.UUID,
    "document_id": models.PayloadSchemaType.UUID,
    "parent_chunk_id": models.PayloadSchemaType.UUID,
    "jurisdiction": models.PayloadSchemaType.KEYWORD,
    "language": models.PayloadSchemaType.KEYWORD,
    "language_authority": models.PayloadSchemaType.KEYWORD,
    "document_type": models.PayloadSchemaType.KEYWORD,
    "chunk_type": models.PayloadSchemaType.KEYWORD,
    "lifecycle_status": models.PayloadSchemaType.KEYWORD,
    "verification_status": models.PayloadSchemaType.KEYWORD,
    "topics": models.PayloadSchemaType.KEYWORD,
    "article_number": models.PayloadSchemaType.KEYWORD,
    "valid_from": models.PayloadSchemaType.DATETIME,
    "valid_to": models.PayloadSchemaType.DATETIME,  # null = open-ended
    "embedding_model": models.PayloadSchemaType.KEYWORD,
    "content_hash": models.PayloadSchemaType.KEYWORD,
}


@lru_cache
def get_qdrant_client() -> QdrantClient:
    s = get_settings()
    return QdrantClient(
        url=s.qdrant_url,
        api_key=s.qdrant_api_key.get_secret_value() if s.qdrant_api_key else None,
        timeout=int(max(1, s.health_check_timeout_seconds)),
    )


def collection_config(settings: Settings) -> dict:
    return {
        "vectors_config": {
            DENSE_VECTOR: models.VectorParams(size=settings.embedding_dimension, distance=models.Distance.COSINE),
        },
        "sparse_vectors_config": {
            SPARSE_VECTOR: models.SparseVectorParams(modifier=models.Modifier.IDF),
        },
    }


def ensure_legal_collection(client: QdrantClient | None = None, settings: Settings | None = None) -> str:
    """Create the versioned collection, its payload indexes and its alias if missing. Idempotent."""
    client = client or get_qdrant_client()
    settings = settings or get_settings()
    physical = settings.qdrant_physical_collection

    if not client.collection_exists(physical):
        client.create_collection(collection_name=physical, **collection_config(settings))

    existing = client.get_collection(physical).payload_schema or {}
    for field, schema in PAYLOAD_INDEXES.items():
        if field not in existing:
            client.create_payload_index(collection_name=physical, field_name=field, field_schema=schema)

    aliases = {a.alias_name: a.collection_name for a in client.get_aliases().aliases}
    if aliases.get(settings.qdrant_collection) != physical:
        ops: list = []
        if settings.qdrant_collection in aliases:
            ops.append(
                models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name=settings.qdrant_collection))
            )
        ops.append(
            models.CreateAliasOperation(
                create_alias=models.CreateAlias(collection_name=physical, alias_name=settings.qdrant_collection)
            )
        )
        client.update_collection_aliases(change_aliases_operations=ops)
    return physical


def check_qdrant() -> dict:
    """Return connectivity and collection state. Raises on connection failure."""
    client = get_qdrant_client()
    settings = get_settings()
    names = {c.name for c in client.get_collections().collections}
    aliases = {a.alias_name: a.collection_name for a in client.get_aliases().aliases}
    return {
        "collection": settings.qdrant_physical_collection,
        "collection_exists": settings.qdrant_physical_collection in names,
        "alias": settings.qdrant_collection,
        "alias_target": aliases.get(settings.qdrant_collection),
    }
