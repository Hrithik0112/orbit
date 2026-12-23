# Implementation status

Source of scope: [PRD](Orbit-PRD.md). The source PRD is preserved as supplied; this file tracks implementation evidence separately.

| Phase | Status | Gate |
| --- | --- | --- |
| 0: setup | Verified | Local Compose boot, readiness and worker ping passed |
| 1: context / UX | Implemented and verified locally | Workspace isolation, draft creation and safe contact import |
| 2: AI creation | Fixture flow verified locally | Typed plans, 12 assets, progress, and immutable revisions |
| 3: approval | Verified with fixtures | Exact snapshot approval and stale approval blocking |
| 4: execution | Verified locally | Durable local actions and crash recovery |
| 5: experiments | Verified locally | Separate provenance, fixed-horizon results, and approved optimization |
| 6: hardening | Verified locally in fixture mode | Reproducible complete MVP demo |
| 7: editor, retrieval, and observability | Verified locally in fixture mode | Validated workflow publication, workspace-scoped retrieval, and correlated traces |
| 8: MCP and local AWS | Verified locally | Scoped tools, gated proposals, and file/S3 and Redis/SQS parity |

## Phase 0 verification

Verified locally: 8 Pytest cases, Ruff lint/format, mypy, frontend ESLint/typecheck, production Next.js build and `docker compose config --quiet`. Dependency lockfiles were generated from installed dependencies. The test client currently emits one upstream httpx deprecation warning.

After Docker Desktop started during Phase 1, the full Compose stack built and started, API readiness returned 200, and Celery answered its worker ping.


## Phase 1 verification

- The local suite passes 12 tests, including migration upgrade/downgrade, workspace isolation, claim revisions and audit events, CSV validation and deduplication, and the Archflow demo seed.
- The Next.js production build, frontend lint/typecheck, and backend lint/typecheck pass.
- Against the Docker PostgreSQL stack, Alembic reports no model/schema drift. A live smoke test verified the 200-contact seed, cross-workspace access denial, four concurrent imports producing one new contact, campaign creation, audit history, and authenticated workspace and campaign page rendering.
- The interactive browser host was unavailable. The live web smoke test verified rendered pages over HTTP.


## Phase 2 verification

- The backend suite passes 18 tests. It covers duplicate job delivery, malformed or unsupported
  model output, bounded repair, timeouts, queue failure, and optimistic asset revision checks.
- Frontend lint, type checking, and the production build pass.
- Docker Compose started against the existing Phase 1 database. Alembic reported no schema drift.
  The Compose smoke test exercised Celery generation, PostgreSQL persistence, authenticated SSE
  through Next.js, rendered review pages, asset edits, and regeneration preserving previous versions.
- Ollama's HTTP contract is tested with mocked responses. No installed model was used for this
  verification. Live model quality and latency and interactive browser testing remain unverified.


## Phase 3 verification

- The local suite passes 27 tests. Golden cases cover unsupported claims, prompt injection,
  guarantees, budget mismatches, claim revocation, stale revisions, and missing or cross-workspace
  authorization. The optional rubric case uses a mock.
- Backend and frontend lint and type checks, and the frontend production build, pass.
- Docker Compose applied the Phase 3 migration. Alembic found no schema drift. The live smoke
  test covers generation, evaluation, approval, simulation launch authorization, edit
  invalidation, and the review page over HTTP.
- The launch endpoint records authorization. Durable dispatch is Phase 4. Live Ollama scoring
  and interactive browser verification remain pending.


## Phase 4 verification

- Backend lint/type checks, the production frontend build, and 34 backend tests pass. They cover
  losing a broker notification, retry timing, duplicate delivery, SMTP lease expiry and
  reconciliation, pause/resume, revoked approval, and condition timeouts.
- Docker Compose applied the workflow migration and Alembic found no schema drift. A live test
  confirmed four messages were stored in Mailpit, stopped the worker while the run was waiting
  for a conversion, submitted the local form twice, then restarted the worker. The same run
  completed with one test conversion, one simulated CRM lead, and four messages in the inbox.
  The run page and the Next.js SSE proxy were verified over HTTP.
- The fixed demo template selects up to four contacts. Sticky experiment assignment, attribution,
  engagement analysis, and optimization are part of Phase 5.


## Phase 5 verification

- All 40 backend tests and the frontend production build, lint, and type checks pass. The tests
  cover stable assignment, deduplicated workflow events, independent provenance, insufficient
  samples, fixed-window completion, allocation tampering, approval, and version integrity.
- Docker Compose started after the Phase 5 migration, and Alembic found no schema drift. The
  live smoke test captured a local signup and four test emails, ran a separate 200-contact
  simulation, approved and applied a bounded allocation change, recorded follow-up evidence,
  and launched and completed the updated campaign version.
- The analytics page was verified over HTTP. Local workflow runs are capped at four contacts,
  so the seeded simulator is the demonstration path for a statistically eligible sample.


## Phase 6 verification

- A clean isolated demo seed and reset were exercised. All 81 backend tests, including the
  40-case evaluation corpus and transaction rollback, passed. Frontend lint and type checks
  and the production web build passed.
- Playwright verified generation, revision, evaluation, approval, local launch and conversion,
  and the optimization UI. Screenshots and the browser recording are in the [demo walkthrough](demo.md).
- All 20 benchmark runs resumed after a worker restart with 80 replayed notifications and
  zero duplicate channel effects. The measured CRUD p95 was 6.96 ms with 1,000 synthetic
  contacts. The [benchmark report](benchmarks.md) includes the data and commands.
- The updated local Qwen planner passed three out of three trials. The small model's creator
  completed zero out of three batches, so the portfolio walkthrough uses the fixture provider.

## Phase 7 verification

- All 84 backend tests and the frontend production build, lint, and type checks pass.
- Both Chromium tests passed. They covered workflow editing, undo and publication, evidence
  search, step status on the run graph, and the full campaign and optimization flow.
- Docker Compose started against the existing PostgreSQL volume. Alembic reported no schema
  drift. The live smoke test verified lexical, vector-backed hybrid, and workspace-scoped
  retrieval, pinned graph execution through a test signup, correlated Tempo traces, and
  Prometheus metrics.
- The fixed-brief fixture comparison produced an accepted campaign plan and 12 gate-passing
  assets for each planner revision. The [Phase 7 guide](phase-7.md) lists commands for
  reproducing the comparison and running it with a local model.

## Phase 8 verification

- All 88 backend tests passed. Backend and frontend lint and type checks and the frontend
  production build passed. Both existing Chromium tests passed on baseline Compose.
- A real MCP client verified workspace isolation, read-only defaults, and opt-in proposal
  creation. Applying a new proposal before human approval returned a conflict.
- The same smoke test passed on baseline Compose and the Floci profile. File and S3 downloads
  matched their canonical asset revision. A workflow queued while the SQS relay was stopped,
  then completed after replay with one conversion and four test emails.
- The [Phase 8 guide](phase-8.md) documents client setup, Floci coverage, and the parity checks.
