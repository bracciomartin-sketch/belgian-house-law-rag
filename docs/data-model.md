# Data model

The schema is defined in `backend/app/database/models.py` and created by the migration
`backend/alembic/versions/0001_initial_temporal_legal_schema.py`. CI runs `alembic check`
to keep the two in sync.

## Entity overview

```
sources 1─* raw_documents
sources 1─* legal_documents 1─* document_versions *─1 raw_documents
                    │ 1
                    *
               provisions (self-referencing parent_id: book > title > chapter > section > article > paragraph)
                    │ 1
                    *
            provision_versions (text per language per validity period) 1─* chunks ══> Qdrant points
legal_relations: amends / repeals / replaces / inserts / annuls / implements / cites
                 between documents and/or provisions
ingestion_runs 1─* ingestion_events, 1─* raw_documents
```

## Tables

### `sources`
A publisher: `justel`, `vlaamse_codex`, `wallex`, `manual` (seeded by the init job).
Fields include `access_method` (`json_api`, `eli_html`, `pdf_download`, `manual`),
`is_official_publisher` (only Justel/Moniteur belge is true), `terms_url` and `notes`.

### `raw_documents`
An immutable stored download or upload: `url`, `retrieved_at`, `http_status`, `content_type`,
`storage_path`, `sha256`, `size_bytes`. It is unique on `(source_id, sha256)`, so re-downloading
an unchanged file is a no-op. This is how "unchanged since last check" is detected.

### `legal_documents`
The act as an identity: `jurisdiction`, `document_type`, `official_title`, `short_title`,
`eli_uri` (unique), `numac`, `enactment_date`, `publication_date` (Moniteur), `authentic_languages[]`, `topics[]`.
It is unique on `(source_id, source_document_id)`.

### `document_versions`
A dated, language-specific text of a whole document: `language`, `language_authority`,
`is_consolidated`, `consolidation_date`, `valid_from`/`valid_to`, `source_url`, `official_pdf_url`,
`content_hash`, `verification_status`, `last_verified_at`.

### `provisions`
A stable structural unit. `canonical_key` is language-independent
(`chapter:3/section:2/article:25/1`), so the FR and NL text of one article share one provision.
`parent_id` builds the hierarchy, and `ordinal` keeps the order.

### `provision_versions` (the heart of the temporal model)
This holds the text of one provision in one language for one period:
`version_number`, `heading`, `text`, `valid_from`, `valid_to`, `lifecycle_status`
(`active`, `repealed`, `annulled`, `suspended`), `verification_status`, `source_url`,
`content_hash` and `last_verified_at`.

Integrity rules enforced **by the database**:

* `valid_to > valid_from` when both are set.
* **Exclusion constraint** `ex_provision_versions_no_overlap`:
  `EXCLUDE USING gist (provision_id WITH =, language WITH =, daterange(valid_from, valid_to, '[)') WITH &&) WHERE (valid_from IS NOT NULL)`.
  At most one dated version applies on any day, per provision and language.
  Back-to-back versions (one ends the day the next starts) are allowed. This needs the `btree_gist` extension.
* Versions with `valid_from IS NULL` (start date not established) are stored but excluded from the constraint
  and from date-aware retrieval.

`date_basis` records how the period was obtained:

| Value | Source | Meaning |
|---|---|---|
| `source_version_period` | Wallex | the source page of this consolidation states "En vigueur du … au …" |
| `source_article_dates` | Vlaamse Codex | the source gives StartDatum/EindDatum for this article version |
| `derived_from_amendment_footnotes` | Justel | latest "En vigueur" date among the article's amendment footnotes on or before the consolidation's situation date. When there are no footnotes, the act's entry into force |
| NULL | any | start not established (e.g. a Justel "DROIT FUTUR" wording with "En vigueur : indéterminée") |

`headings` holds the headings above the article in that version, and `notes` holds the amendment footnotes
and editorial notes as printed by the source.

**Ids are deterministic** (uuid5 of source, act, article, language, period and text hash). Reloading an
unchanged corpus gives the same ids, so the Qdrant index stays valid. Chunk ids derive from the version id,
and unchanged chunks are not re-embedded.

**Loading** (`python -m app.ingestion.loader`): the corpus files are the source of truth. A document's
derived rows are replaced in one transaction. For Wallex, consecutive consolidations with identical
article text are merged into one version with the combined period.

Current, historical and future status is **computed** against a reference date
(`app/legal/versioning.py: classify`), never stored, so it cannot go stale.

| Situation | Representation |
|---|---|
| Current law | `valid_from <= ref < valid_to` (or `valid_to` NULL) |
| Historical | `ref >= valid_to`, lifecycle `active` (replaced by a newer version) |
| Repealed / annulled | `ref >= valid_to`, lifecycle `repealed` / `annulled`, plus a `legal_relations` row |
| Future-effective | `ref < valid_from` (e.g. Civil Code Book 7, in force 1 Sept 2027) |
| Unverified | `verification_status = 'unverified'` (default for every import) |
| Unknown date | `valid_from IS NULL` |

### `legal_relations`
`relation_type`, source and target document or provision, `target_reference_text` for references
not yet resolved to a row, `effective_date` and `source_url`.

### `chunks`
Built by `python -m app.rag.indexer`. The embedded text is prefixed with "act, art. N | heading" and the
heading path, and Justel amendment markers are removed from it (not from the stored article). Parent-child retrieval units: `chunk_type` is `article` or `paragraph`, with `parent_chunk_id` and `ordinal`.
It also records `text`, `token_count`, `content_hash`, `embedding_model` and `embedded_at`. `chunks.id` is the Qdrant point id.

### `ingestion_runs` / `ingestion_events`
Each run has a status (`running`, `succeeded`, `failed`, `partial`), `parameters`, `stats` and `error`,
plus leveled log events with JSON context.

### Not yet modelled (later phases)
Users, conversations, messages, uploaded private documents, audit log and retention policies (Phase 6).
Evaluation questions and runs (Phase 7). Machine translations are already allowed by
`language_authority = 'machine_translation'`, but nothing creates them yet.

## Qdrant collection

Physical collection `legal_chunks_v1`, reached through the alias `legal_chunks`. It is created by
`app/rag/vector_store.py: ensure_legal_collection` and is idempotent.

| Vector | Type | Config |
|---|---|---|
| `dense` | dense | size `EMBEDDING_DIMENSION` (1024 for BGE-M3), cosine |
| `bm25` | sparse | `modifier = idf` (BM25-style scoring computed by Qdrant) |

Payload, with every field indexed:

| Field | Index | Purpose |
|---|---|---|
| `chunk_id`, `provision_version_id`, `provision_id`, `document_id`, `parent_chunk_id` | uuid | join back to PostgreSQL, parent recovery |
| `jurisdiction` | keyword | region filter (mandatory in retrieval) |
| `language`, `language_authority` | keyword | prefer authentic texts, label translations |
| `document_type`, `chunk_type`, `article_number`, `topics` | keyword | filtering, boosting |
| `lifecycle_status`, `verification_status` | keyword | exclude repealed or unverified when required |
| `valid_from`, `valid_to` | datetime | date-aware retrieval: `valid_from <= d AND (valid_to IS NULL OR valid_to > d)` |
| `embedding_model` | keyword | guard against mixing models |
| `content_hash` | keyword | skip re-embedding unchanged chunks |

The payload is a **copy**. If it disagrees with PostgreSQL, PostgreSQL wins, and citation validation
re-reads the row.
