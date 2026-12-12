# Evaluation

Status: **plan only for answer quality**; retrieval has only been spot-checked. The current automated tests cover the software foundation (temporal
logic, constraints, health checks), not legal answer quality.

## Current automated tests (Phase 1)
* `tests/unit`: temporal selection and classification, schema validation, settings, and health
  responses with mocked dependencies. No services are needed.
* `tests/integration` (`-m integration`): runs against live PostgreSQL and Qdrant. It covers the overlap
  exclusion constraint, CHECK constraints, Qdrant collection layout, idempotent bootstrap and the live
  readiness check. These tests skip if the stack is down.
* All database fixtures are labelled `[SYNTHETIC]` and are rolled back after each test.

## Legal benchmark (Phase 7)
* At least 100 questions, manually verified, in FR, NL and EN. They will cover every topic in the brief,
  regional differences and historical versions.
* Each item records the question, language, region, reference date, expected provisions
  (`provision_version_id`), the expected answer status and a reviewer.
* Retrieval metrics: Recall@K, Precision@K and MRR. Answer metrics: citation validity, faithfulness,
  correctness, language correctness, abstention accuracy and historical-version accuracy.
* Targets to measure, not to assume: Recall@10 ≥ 90%, citation validity 100%, language correctness ≥ 95%.
* Regression: the benchmark runs in CI on changes to embeddings, prompts or retrieval parameters.
