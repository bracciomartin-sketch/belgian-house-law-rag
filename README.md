# Belgian Housing Legal AI

A personal, local assistant for Belgian residential rental law (FR / NL / EN). The official
texts are stored in this repository, parsed into dated article versions, and indexed for
hybrid search. **Claude Code does the answering**, through a local MCP server that searches
the texts, returns the wording in force on a given date, and checks every citation.

There is no API key, no paid service and no public web app.

> **Legal information, not legal advice.** The system never replaces a qualified lawyer.

## What is in the corpus

| Region | Act | Articles | History |
|---|---|---|---|
| Wallonia | Décret du 15 mars 2018 relatif au bail d'habitation (Wallex) | 98 | every wording since 2018-09-01 (108 versions) |
| Flanders | Vlaams Woninghuurdecreet of 9 November 2018 (Vlaamse Codex) | 84 | current wording only (the Codex API has no older wordings) |
| Brussels | Code bruxellois du Logement (Justel PDF, situation 2026-06-26) | 338 | current wording plus 1 future wording; dates **derived** from the PDF footnotes |

Federal law is not in the corpus yet. Sources, licences and how each file was obtained are in
[corpus/README.md](corpus/README.md) and [docs/legal-sources.md](docs/legal-sources.md).

## Setup

Requirements: Docker with Compose v2, about 3 GB of free disk, and internet access the first time.

```bash
cp .env.example .env          # then change POSTGRES_PASSWORD
make up                       # PostgreSQL, Qdrant, migrations, API
make index                    # parse corpus/ and build the search index
```

The first `make index` downloads the BGE-M3 model (about 2.3 GB, into the `models_data`
Docker volume) and embeds about 950 chunks, which takes about 10 minutes on 4 CPU cores.
After that, it only re-embeds chunks whose text changed.

## Using it from Claude Code

Open Claude Code in this folder with the stack running. `.mcp.json` registers the
`belgian-housing-law` MCP server (it runs inside the backend container), and `CLAUDE.md`
tells Claude how to answer: establish region and date, search, quote, validate the citation,
and state limitations. Then ask, for example:

> Mijn verhuurder in Gent vraagt een huurwaarborg van drie maanden. Mag dat?

| MCP tool | What it does |
|---|---|
| `list_acts` | The acts in the database, with region, dates and source |
| `search_legislation` | Hybrid search (BGE-M3 dense + BM25, RRF fusion), filtered by region and by the date the wording must be in force |
| `get_article` | One article: the wording in force on a date, and all its versions |
| `validate_citation` | Checks act, article, region, that the version applies on the date, and that the quoted text is really there |

A quick search from the terminal:

```bash
make search Q="huurwaarborg" J=flanders
make search Q="garantie locative" J=wallonia D=2019-06-01
```

## Status

| Component | Status |
|---|---|
| Docker stack, health checks, temporal schema (no overlapping versions, enforced by the database) | ✅ tested |
| Local corpus in git with checksums (`corpus verify`) | ✅ tested |
| Parsers: Wallex HTML, Codex JSON, Justel PDF | ✅ tested on the real files |
| Loading into dated article versions, with stable ids | ✅ tested |
| BGE-M3 (ONNX, CPU) + BM25 hybrid search with region and date filters | ✅ working, spot-checked |
| MCP server for Claude Code, citation validation | ✅ tested end to end |
| Search quality measured on a benchmark | ⏳ not yet |
| Federal law, reranker, private lease analysis | ⏳ not started |

## Known limitations

* Search quality has only been spot-checked, not measured. Example: an English question about
  the Brussels rental deposit finds art. 249 but not art. 248 in the top 5.
* Brussels dates are derived from the "En vigueur" footnotes of the Justel PDF, not from a
  source that publishes version periods. Such answers say so.
* Flanders has only the current wording, so questions about past dates in Flanders cannot be
  answered from the corpus.
* Neither the original lease, nor regional transitional rules for older leases, are modelled.

## Tests

```bash
make test        # all tests, inside the backend container
make lint        # ruff
```

The search tests are skipped when the model or the index is missing (as in CI).

## Documentation

* [Architecture and decisions](docs/architecture.md)
* [Legal sources and access methods](docs/legal-sources.md)
* [PostgreSQL and Qdrant data model](docs/data-model.md)
* [Privacy outline](docs/privacy.md)
* [Evaluation plan](docs/evaluation.md)

## Security

Never commit `.env`, private documents or personal data. Database ports are bound to `127.0.0.1`.
