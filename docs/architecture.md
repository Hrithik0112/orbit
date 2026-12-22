# Architecture and delivery boundaries

Next.js → FastAPI → PostgreSQL, with Redis/Celery for work notifications. The API and workers share `backend/orbit`. Mailpit receives local test messages. Only web, API and Mailpit UI ports are published, on loopback.

Phase 0 supplies the service scaffold, settings guards, health/readiness, fixture provider protocol, dependency locks and CI. Phase 1 adds PostgreSQL migrations, workspace ownership, business context, CSV import, draft campaigns and audit events. Readiness checks PostgreSQL, Redis, Mailpit and the configured model provider. Liveness does not depend on those services. Readiness does not establish worker health; CI separately pings the worker.

## Model configuration

Use `MODEL_PROVIDER=fixture` for setup and CI: no model download or API key is needed. `FixtureProvider` accepts named prompt fixtures and validates them with Pydantic. Campaign-specific fixtures and live generation/repair arrive in Phase 2.

For later live generation, install Ollama on the macOS host, benchmark RAM/latency, pull a suitable structured-output model, set `MODEL_PROVIDER=ollama` and `OLLAMA_MODEL` explicitly. Containers use `http://host.docker.internal:11434`; native development uses `http://127.0.0.1:11434`. Readiness verifies the selected model is installed via `/api/tags`. A ready Ollama endpoint does not imply generation is implemented. No unmeasured model or performance claims are made.

## Review of the PRD

The proposed order is sound: context → generation → approval → durable execution → analytics → hardening. Keep P1 graph editing, retrieval, MCP and AWS emulation outside the MVP gate. The 10–15 day estimate is a planning estimate, not a commitment; durable execution, attribution and adversarial tests carry the most uncertainty.

Future phases will define the immutable campaign and asset snapshots (2–3), late-event and paused-run semantics and SMTP reconciliation (4), and the experiment horizon, provenance separation and optimization allocation rules (5). The fictional target of 20 sign-ups is a demo objective, not a promised outcome.


## Phase 1 access and persistence

Each workstation workspace is created with an owner membership and a randomly generated access key.
PostgreSQL stores the key digest. The Next.js app passes the key to FastAPI from a local HTTP-only
cookie. Each scoped resource lookup checks membership and workspace ID. The database also enforces
that a claim references a product in its own workspace. This mode assumes local loopback access.

Workspace mutations and their audit events commit together. Claim edits increment a revision
counter. Phase 2 and Phase 3 will define immutable versions needed for generation and approval.
Contact imports accept synthetic addresses with reserved domains. A workspace row lock and a
unique workspace/email constraint guard concurrent imports and retries.
