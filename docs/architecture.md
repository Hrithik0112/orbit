# Architecture and delivery boundaries

Next.js → FastAPI → PostgreSQL, with Redis/Celery for work notifications. The API and workers share `backend/orbit`. Mailpit receives local test messages. Only web, API and Mailpit UI ports are published, on loopback.

Phase 0 supplies the service scaffold, settings guards, health/readiness, fixture provider protocol, dependency locks and CI. Phase 1 adds PostgreSQL migrations, workspace ownership, business context, CSV import, draft campaigns and audit events. Readiness checks PostgreSQL, Redis, Mailpit and the configured model provider. Liveness does not depend on those services. Readiness does not establish worker health; CI separately pings the worker.

## Model configuration

Use `MODEL_PROVIDER=fixture` for setup and CI: no model download or API key is needed. `FixtureProvider` accepts named prompt fixtures and validates them with Pydantic. Phase 2 provides campaign-specific fixtures and a local Ollama gateway with schema validation and bounded repair.

For live generation, install Ollama on the macOS host, benchmark RAM/latency, pull a suitable structured-output model, set `MODEL_PROVIDER=ollama` and `OLLAMA_MODEL` explicitly. Containers use `http://host.docker.internal:11434`; native development uses `http://127.0.0.1:11434`. Readiness verifies the selected model is installed via `/api/tags`. Real-model quality and latency depend on the selected model and have not been benchmarked.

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


## Phase 2 generation

The API captures the selected product, two personas, active claim revisions, brand rules, and
campaign brief in a workspace-scoped job before sending its ID to Celery. The worker claims the
job once, runs the versioned planner and creator prompts, and records per-stage model, latency,
attempts, and token usage where available. Generation gets one attempt and at most two repairs
per stage. One transaction writes the validated plan, assets, and initial revisions.

SSE publishes sanitized job snapshots with a sequence cursor. There is no model content in progress
events. A failed or expired job leaves an earlier review version available, or returns the campaign
to draft if one has never been generated. Expiration is reconciled when status is read or another
job is requested. Automatic delivery recovery and a transactional outbox are Phase 4 work.

Asset edits require the current revision and create a new hash and revision. Initial checks cover
budget, expected audience and channel coverage, claim reference scope and revision, plain text,
local CTA, and ad length. They do not establish factual accuracy of arbitrary model prose. Phase 3 runs a separate evaluation and approval flow.


## Phase 3 evaluation and authorization

An evaluation stores the policy version, campaign plan hash, exact asset revision IDs and hashes,
hard gate results, and optional rubric scores. The snapshot hash also covers current workspace
policy and the source revisions. Approvals reference a single evaluation. Editing an asset or
queuing regeneration supersedes the existing approval. Failed or stale evaluations cannot be
approved. Claim changes and policy changes also make a previous snapshot stale when rechecked.

The rule engine accepts neutral invitation copy and exact quotations from active, cited claims.
The plain-text boundary is intentionally conservative. It does not try to infer whether a new
paraphrase is factually supported. Reviewers can add explicit `Ban:` lines to brand rules.
The optional Ollama rubric is subjective, runs only after hard gates pass, and cannot authorize
an action. The local review UI shows the hard gate results independently.

The launch API acquires the workspace and campaign locks, rebuilds the snapshot, reruns the hard
gates, verifies the active approval, and stores an idempotent simulation authorization. Phase 4 now creates a workflow run and the initial outbox record in the same transaction.
The worker invokes the same execution guard before each step.


## Phase 4 durable workflow

An immutable local-trial graph and the exact approved asset revisions are pinned to each run. The
fixed graph verifies approval, publishes landing variants, records simulated ads, waits, sends
test emails, and checks for a bounded conversion before optionally writing simulated CRM leads.
The run selects at most four existing synthetic contacts. Phase 5 freezes these selections as experiment assignments for the exact approved revisions.

PostgreSQL owns step state, timers and SMTP attempt records. The dispatcher republishes messages
until a worker claims work and sweeps expired leases. Celery messages carry only a step ID and
can be delivered more than once. The local landing, ad, and CRM effects commit with their unique
action records, so repeating a broker delivery cannot duplicate them. Pausing disarms pending
signals and preserves deadlines. An in-flight SMTP attempt can still finish after pause or cancel.

SMTP starts with a persisted send intent and stable Message-ID. Connection failures before a send
and explicit transient SMTP replies can retry with bounded backoff. An interrupted send or an
expired in-flight lease is marked uncertain. An operator checks Mailpit and records the outcome
before processing continues. Mailpit receives reserved synthetic addresses through the Compose
service on port 1025. Compose leaves SMTP relay and forwarding unconfigured. See the
[Mailpit SMTP relay documentation](https://mailpit.axllent.org/docs/configuration/smtp-relay/).

Run events use workspace-scoped cursor sequences. Local landing links use an unguessable token
and record deduplicated visits and test signups. A late signup can remain an observed test event
without changing a finished graph branch. Run, step, action, and recipient IDs provide the
correlation needed for Phase 5 event normalization and measurement.


## Phase 5 experiments and optimization

The first launch of an exact campaign snapshot freezes its observed-local experiment and the
eligible synthetic contacts, whose segment names must match selected personas. A salted ordering
balances A/B within each persona. Repeat launches reuse the assignment rows. Legacy runs do not
receive inferred assignments. The simulator creates a distinct experiment with its own seeded
cohort, configurable signup probabilities, and a completed synthetic window.

Normalized events link to a workspace, experiment, assignment, and optional workflow run. Only
correlated events inside the fixed window contribute. Replays and repeated contact outcomes
deduplicate per event type. Signup rate uses assigned eligible contacts as the denominator.
Simulated spend is the persona-arm allocation multiplied by the share of enrolled contacts with
an impression, rounded down to cents. It stays within the campaign budget. Date, variant, and
audience filters are descriptive and keep the applicable frozen denominator.

The comparison requires a finalized window and at least 20 contacts in each arm. It uses a
two-sided Fisher exact test at 0.05 and a 95% Newcombe interval for B minus A. A proposal needs
both tests to support a direction. Method references:
[Fisher exact test](https://rweb.stat.umn.edu/R/library/stats/html/fisher.test.html) and
[confidence intervals for independent proportions](https://www.statsmodels.org/stable/generated/statsmodels.stats.proportion.confint_proportions_2indep.html).

An optimization proposal stores its evidence snapshot, uncertainty, and original and proposed
allocations. It can move up to 10% of each persona’s budget toward the supported arm. Both arms
must stay within 20–80% of that persona’s budget. Approval binds the proposal contents and the
measured campaign revisions. Applying it creates a new plan version, copies the approved copy
into independent asset revisions, and starts a fresh evaluation and approval cycle.

The follow-up stores before/after metrics with matching provenance. Simulated follow-ups use the
same seed, probabilities, and cohort cap as the simulated baseline. The before/after observation
is reusable through the workspace insights API. It does not establish a causal effect.
