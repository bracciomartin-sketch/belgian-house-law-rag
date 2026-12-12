# Belgian Housing Legal AI

A multilingual (FR / NL / EN) assistant for Belgian residential rental and housing law.
It will retrieve official legislation for the right region and the right date, and explain
it with traceable citations.

> **Legal information, not legal advice.** The system will never replace a qualified lawyer.

## Status: Phase 1, foundation

| Component | Status |
|---|---|
| Docker Compose stack: FastAPI, PostgreSQL 16, Qdrant 1.20 | ✅ working, tested |
| `GET /health` (liveness) and `GET /health/ready` (PostgreSQL + Qdrant + schema + collection) | ✅ working, tested |
| Temporal legal schema (Alembic migration `0001`) with a database-enforced no-overlap rule | ✅ working, tested |
| Qdrant collection `legal_chunks_v1` (dense + BM25 sparse, payload indexes, alias) | ✅ created, tested (empty) |
| Temporal version selection logic (`app/legal/versioning.py`) | ✅ unit-tested |
| Research on legal sources and access methods | ✅ [docs/legal-sources.md](docs/legal-sources.md) |
| Local legal corpus in git: manifest, metadata, `verify`, manual `add`, one-time `fetch` | ✅ tested with synthetic data; **no real texts downloaded yet** ([corpus/](corpus/README.md)) |
| GitHub Actions CI | ⚠️ written, **not yet run** (no repository yet) |
| Source connectors, parsing, embeddings, retrieval, LLM, citations, frontend, auth | ⏳ placeholders only |

No legal text has been downloaded or ingested yet. Test fixtures are synthetic and labelled `[SYNTHETIC]`.

## Quick start

Requirements: Docker with Compose v2.

```bash
cp .env.example .env          # then change POSTGRES_PASSWORD
docker compose up -d --build --wait
curl localhost:8000/health
curl localhost:8000/health/ready
```

`--wait` returns once PostgreSQL and Qdrant are healthy, the one-shot `init` job has run
the migrations, registered the sources and created the Qdrant collection, and the API
reports ready. API docs: http://localhost:8000/docs (disabled when `APP_ENV=production`).

Example readiness response:

```json
{"status":"ok","version":"0.1.0","components":{
  "postgres":{"status":"ok","latency_ms":3.6,"details":{"server_version":"16.16","schema_revision":"0001"}},
  "qdrant":{"status":"ok","latency_ms":3.1,"details":{"collection":"legal_chunks_v1","collection_exists":true,
            "alias":"legal_chunks","alias_target":"legal_chunks_v1"}}}}
```

If a dependency is down, or the schema or collection is missing, it returns **503** with the failing component.

## Tests

```bash
make test        # all 40 tests, inside the backend container, against the live stack
make test-unit   # unit tests only
make lint        # ruff
```

Without Docker for the API (the databases still need to run in Compose):

```bash
cd backend
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m app.bootstrap
.venv/bin/pytest -v
```

## Repository layout

```
backend/
  app/
    main.py, config.py, bootstrap.py
    api/health.py            health endpoints
    database/                SQLAlchemy models and session
    legal/                   jurisdictions and vocabularies, temporal logic, (citations: planned)
    ingestion/               connector contract, internal document schema, connector placeholders
    rag/vector_store.py      Qdrant collection definition; other rag modules are placeholders
    security/, evaluation/   placeholders
  alembic/                   migrations
  tests/unit, tests/integration
  Dockerfile, requirements*.txt
data/raw, data/processed, data/evaluation   (raw/processed are git-ignored)
corpus/                      the legal texts, stored as files with metadata (see corpus/README.md)
docs/                        architecture, legal sources, data model, privacy, evaluation
frontend/                    empty until Phase 5
docker-compose.yml, Makefile, .env.example
```

## Documentation

* [Architecture and decisions](docs/architecture.md)
* [Legal sources and real access methods](docs/legal-sources.md)
* [PostgreSQL and Qdrant data model](docs/data-model.md)
* [Privacy, GDPR and AI Act outline](docs/privacy.md)
* [Evaluation plan](docs/evaluation.md)

## Roadmap

1. ~~Foundation~~ (this milestone)
2. **Legal data ingestion:** fill `corpus/` (Codex and Wallex by the fetcher, Justel by hand), then the parser and version manager reading from `corpus/`
3. RAG engine: BGE-M3 embeddings, BM25 sparse, hybrid search with RRF, reranking, jurisdiction and date filters
4. LLM: question interpretation, clarification, structured answers, citation validation
5. Frontend: Next.js, FR/NL/EN
6. Accounts, private lease upload and analysis, privacy controls
7. Legal benchmark, security tests, deployment

## Security

Never commit `.env`, API keys, private documents or personal data. Database ports are bound to
`127.0.0.1`. Set `QDRANT_API_KEY` outside local development.
