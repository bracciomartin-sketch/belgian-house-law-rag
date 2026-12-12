# Privacy, GDPR and AI safety

Status: **outline only**. No personal data is processed in Phase 1. There are no users, no
conversations and no uploads yet. This page lists the work required before they exist.

## Principles already applied
* Secrets come only from environment variables. `.env` is git-ignored, and `.env.example` holds placeholders.
* Database and Qdrant ports are bound to `127.0.0.1` in development.
* Health endpoints never return connection strings or stack traces.
* The API describes itself as legal information, not legal advice.

## To do before Phase 6 (users and uploads)
* Lawful basis per processing purpose (likely consent or contract for accounts, and legitimate
  interest for security logs), with a privacy notice in FR, NL and EN.
* Data protection impact assessment (DPIA). It is probably required, because users may upload
  leases that contain personal and financial data, and an AI system processes them.
* Retention periods for questions, answers and uploads, user-initiated deletion, and a deletion
  cascade covering PostgreSQL rows, stored files and Qdrant points.
* Strict tenant isolation: a separate Qdrant collection for private documents with a mandatory
  `user_id` filter enforced server-side, and object storage per user prefix.
* Choice of LLM provider and data processing agreement. Decide whether prompts may be retained
  by the provider, and where the data is hosted (EU).
* EU AI Act: assess the intended purpose (general legal information for the public, not a decision
  system). Check the transparency obligations (users must know they are talking to an AI) and
  whether any high-risk category applies. To be assessed, not assumed.
* Prompt-injection defences for uploaded documents, which are treated as untrusted input.
