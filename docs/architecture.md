# Architecture

Status: **local research tool**, working end to end (Dec 2026). Claude Code is the answering layer.

```
Claude Code ──MCP (stdio)──> app/mcp_server.py
                               ├─ search_legislation ─> app/rag/retrieval.py ─> Qdrant (dense+bm25, RRF, filters)
                               │                                               └> PostgreSQL (article text, citation data)
                               ├─ get_article / validate_citation ─> app/legal/citations.py ─> PostgreSQL
                               └─ list_acts
corpus/ (git) ─> app/ingestion/parsers/* ─> app/ingestion/loader.py ─> PostgreSQL ─> app/rag/indexer.py ─> Qdrant
```

The original pipeline diagram below is kept for the full target design. LLM answer generation is done
by Claude Code under the rules in `CLAUDE.md`, not by backend code. The provider stays pluggable for a
possible standalone app later.

## Overview

```
 Official sources            Ingestion (offline, batch)                    Storage
 ─────────────────           ───────────────────────────────────────       ───────────────────────
 Vlaamse Codex API  ─┐  one-time   corpus/ (git) ─> extractors          PostgreSQL (source of truth)
 Wallex ELI HTML    ─┼─ fetch ──> files+metadata    (planned)            · documents, versions
 Justel (by hand)   ─┘            (sha256)         │                             · provisions, versions
                                               v                             · relations, chunks
                             legal parser ─> version manager ─> chunker ──>  · ingestion runs/logs
                             (planned)       (temporal rules)   (planned)            │
                                                                   │                 │ ids
                                                                   v                 v
                                                          embeddings (BGE-M3) ─> Qdrant
                                                          (planned)              · dense + bm25 sparse
                                                                                 · filter payload

 Question answering (online, per request), all planned
 ───────────────────────────────────────────────────────────────────────────────────────────
 question -> interpretation (language, region, dates, role, missing facts)
          -> clarification?  ── yes ──> ask the user
          -> filters (jurisdiction, date, status) -> hybrid search (dense + BM25, RRF) -> rerank
          -> parent-article recovery -> context assembly -> LLM (structured JSON)
          -> citation validation against PostgreSQL -> answer + citations -> frontend
```

## Main decisions

| # | Decision | Why | Trade-off |
|---|---|---|---|
| 1 | **PostgreSQL is the source of truth; Qdrant is a rebuildable index** | Legal text, versions and citations must be transactional and auditable. Citation validation reads from PostgreSQL only. | Data is duplicated into Qdrant payloads, and a sync step is needed. |
| 2 | **Temporal model at provision level** (`provision_versions` with half-open `[valid_from, valid_to)`) enforced by a GiST exclusion constraint | A 2022 question must get the 2022 text. The database itself refuses two versions of one article in one language that overlap in time. | More rows than storing whole documents. Content hashes avoid re-embedding unchanged text. |
| 3 | **Unknown effective date = NULL, never guessed** | The brief forbids treating publication dates as effective dates. Undated versions are kept but excluded from date-aware retrieval and reported as "version unknown". | Some texts are unusable for dated questions until a human verifies them. |
| 4 | **Hybrid search inside Qdrant**: named dense vector (`dense`, BGE-M3, 1024-d cosine) + sparse vector (`bm25`, IDF modifier), fused with RRF in one Query API call | One engine, one filter language, no separate Elasticsearch. Qdrant applies IDF server-side, which gives BM25-style scoring. | Tokenisation and stemming for FR/NL must be done client-side (Phase 3). |
| 5 | **Versioned collection + alias** (`legal_chunks_v1` behind the alias `legal_chunks`) | Changing the embedding model means building `v2` alongside and switching the alias atomically. | Twice the storage during a migration. |
| 6 | **Language authority is explicit** (`authentic`, `official_translation`, `unofficial_translation`, `machine_translation`) | Brussels texts are authentic in FR and NL. Walloon texts are authentic in FR and officially translated into NL and DE. Flemish texts are authentic in NL. English is never authentic. The UI must label this. | None worth noting. |
| 7 | **Cross-language retrieval via a multilingual embedding**, not query translation | BGE-M3 maps FR, NL and EN into one space, so an English question can retrieve a Dutch article directly. Query translation can be added later as a recall booster and measured. | Must be measured on the evaluation set (Phase 7). multilingual-e5 is the comparison baseline. |
| 8 | **Manual ingestion is a supported path**, not a fallback hack | Justel (federal and Brussels) refuses automated fetching of ELI pages today, so a curator workflow is required to cover two of the four jurisdictions. | Slower updates for federal and Brussels texts. |
| 8b | **Legal texts live in the repo** (`corpus/`), downloaded once, with source URL, retrieval date and sha256 per file | Reproducible, offline and free. No API calls during ingestion or evaluation. Historical versions are kept as separate files. | The corpus must be refreshed deliberately (`app.ingestion.fetch`). The repo grows by a few MB per act. Each source's reuse terms must allow publishing in a public repo. |
| 9 | **Public and private data in separate Qdrant collections** (Phase 6) | A forgotten filter can then never leak a user's lease into public retrieval. | Two collections to maintain. |
| 10 | **Plain-string enums with CHECK constraints** rather than native PostgreSQL enums | Easier migrations when a value is added. | Validity is checked by constraint rather than by type. |
| 10b | **Claude Code answers; the backend only retrieves and validates** (local MCP server) | No API key or extra cost, personal local use. The rules for answers live in `CLAUDE.md`. Citations are checked by code, not trusted from the model. | Answers need Claude Code. A public web app would need its own LLM integration (Anthropic API or Ollama). |
| 10c | **BGE-M3 as the official ONNX export on onnxruntime (CPU)**, BM25 via Snowball stemmers | No PyTorch or GPU, works offline after one download. A query is stemmed in FR, NL and EN at once. | First indexing about 10 min on 4 cores. No reranker yet. |
| 11 | **Init job separate from the API** (`init` service runs migrations, source registry and collection setup, then exits) | The API never migrates on startup. Several API replicas can start safely. | One more compose service. |

## Code layout

`backend/app/` follows the brief's structure, with these changes:

* `config.py`: one Pydantic settings object, built from environment variables.
* `bootstrap.py`: the idempotent init job.
* `ingestion/schemas.py`: the single internal document format all connectors produce.
* `requirements*.txt` live in `backend/` (not the repo root), because the backend is the
  Docker build context and the frontend will have its own `package.json`.
* `infrastructure/` was dropped for now: `docker-compose.yml` and `backend/Dockerfile` are
  enough. It comes back when there are deployment manifests.

## Health and readiness

* `GET /health`: liveness, no dependency calls.
* `GET /health/ready`: PostgreSQL reachable **and** migrated, Qdrant reachable **and** collection plus alias present.
  Returns 503 with per-component status otherwise. Error details are reduced to the exception
  class name, so connection strings never reach a client.
