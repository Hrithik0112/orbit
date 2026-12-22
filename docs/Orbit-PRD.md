# Orbit — Product Requirements Document & Implementation Plan

**Version:** 1.0 | **Status:** Proposed | **Scope:** Local-first MVP | **Owner:** Hrithik Dutta

## 1. Product overview

Orbit is an AI-powered B2B marketing orchestration platform that takes a business objective, builds a personalized campaign, evaluates its assets, obtains human approval, executes a durable workflow, observes engagement, and proposes measurable improvements.

**Core promise:** Go from a campaign brief to an evaluated, approved, running campaign — and use the observed outcomes to make the next campaign better.

Orbit is an original, small-scale product inspired by the publicly documented campaign lifecycle of Different.ai. It is not a reproduction of Different's interface, internal architecture, branding, or proprietary assets.

### Problem

Small B2B teams coordinate separate CRM, content generation, email, landing page, scheduling and analytics tools. Generative AI speeds up writing, but does not solve the operational problems of approvals, reliable execution, attribution or continuous experimentation.

### Target users

- Founder or growth marketer at a small B2B SaaS business.
- Product marketer who needs persona-specific content and evidence of performance.
- Marketing operator who needs explicit approval, scheduling and traceability.

### Goals

1. Produce a complete campaign plan from structured business context.
2. Generate and evaluate assets for at least two buyer personas.
3. Execute approved workflows with persistent state, events and recoverable jobs.
4. Measure conversion outcomes and compare controlled experiment variants.
5. Recommend improvements with evidence, guardrails and explicit approval.
6. Run the entire demonstration on a local computer with no paid external APIs.
7. Showcase real AI full-stack depth: retrieval, tool calling, agent orchestration, evaluation, observability, backend reliability and UX.

### Non-goals for MVP

Real ad purchases, bulk cold outreach, lead scraping, production CRM integrations, billing, enterprise compliance certification, arbitrary generated code execution, fully autonomous budget changes, Kubernetes, image/video generation, and multi-channel attribution beyond a simple documented model.

## 2. Golden-path demo

**Example business:** Archflow, an AI-assisted diagramming product. Use only accurate product facts in the demo; do not claim unimplemented collaboration or other features.

**Brief:** Generate 20 qualified trial sign-ups in a fictional 30-day campaign targeting engineering managers and software architects.

1. Import a sample business profile, product facts, personas, brand rules and synthetic contacts.
2. Generate a structured plan with two audiences, two variants per audience, conversion goal and simulated budget.
3. Generate email, local landing page and simulated advertisement copy.
4. Evaluate every asset for schema, persona relevance, brand voice and authorized claims.
5. Review assets, edit a variant, re-evaluate it, and approve the exact version of the plan and assets.
6. Launch into a local execution environment. Email is routed to Mailpit; an actual locally hosted landing page accepts test submissions; ads and audiences are simulated.
7. Observe runs and engagement in the campaign dashboard. A deterministic simulator generates labeled synthetic interactions.
8. Run a controlled comparison of variants. If the evidence threshold is not met, show an insufficient-data result.
9. Review an optimization proposal, approve it, apply it to a new configuration version, and retain its outcome for a later campaign.
10. Restart the API/worker mid-run, demonstrate recovery and show that repeating a job does not repeat the campaign action.

All monetary values in demo mode are simulated. No actual external message, spend, or customer engagement is implied.

## 3. Scope and functional requirements

Priorities: P0 = mandatory end-to-end MVP; P1 = enhanced portfolio release; P2 = future.

| ID | Priority | Module | Requirement |
|---|---|---|---|
| FR-01 | P0 | Workspace | Create a local workspace and manage products, facts, personas, claims and brand rules. Scope reads and writes by workspace. |
| FR-02 | P0 | Contacts | Import fixture/CSV contacts and segments with validation, deduplication and synthetic data indicator. |
| FR-03 | P0 | Campaign planning | Convert brief + context into versioned typed strategy with success criteria, channels, experiment variants and budgets. |
| FR-04 | P0 | Assets | Generate and edit emails, landing-page copy and ad variants; retain source claim references and asset revisions. |
| FR-05 | P0 | Evaluation | Run deterministic gates and optional model rubric; record results and reasons against exact asset versions. |
| FR-06 | P0 | Approval | Explicitly approve a plan version and asset hashes; any material edit invalidates corresponding approval and requires re-evaluation. |
| FR-07 | P0 | Workflow | Support fixed campaign templates, send email, wait, condition, publish landing page, experiment, approval and end nodes. Validate graph; use bounded branching. |
| FR-08 | P0 | Runtime | Durable run/step state, scheduled execution, retries, cancellation, pause/resume, idempotency and failure visibility. |
| FR-09 | P0 | Channels | Mailpit SMTP adapter, local landing pages, fake ads and fake CRM adapters; normalized action and event contracts. |
| FR-10 | P0 | Events | Record delivered test messages, clicks, visits, sign-ups and failures. Deduplicate events and correlate to campaign/variant/contact. |
| FR-11 | P0 | Analytics | Report variant counts, funnel metrics, conversion rate and simulated spend; distinguish observed local interactions from synthetic ones. |
| FR-12 | P0 | Optimization | Compare variants using deterministic statistical checks; propose constrained actions or insufficient evidence; require approval to apply. |
| FR-13 | P0 | Audit | Record actor, action, version, trace ID, timestamps and result for launches, approvals, edits and optimization decisions. |
| FR-14 | P0 | Developer setup | One-command local startup after prerequisites/model download, seeded fixture, automated tests and a reproducible demo. |
| FR-15 | P1 | Visual editor | React Flow graph editing with validated nodes, edges, undo and run overlay. |
| FR-16 | P1 | Retrieval | Hybrid retrieval over approved product context and experiment learnings; citations back to records and workspace filters. |
| FR-17 | P1 | MCP | Read-only context and analytics tools; scoped write tools go through the normal approval/action service. |
| FR-18 | P1 | Observability | OpenTelemetry traces, Prometheus metrics, Grafana overview and agent cost/latency views. |
| FR-19 | P1 | Cloud learning | Optional AWS-local profile with compatible S3/SQS/EventBridge service adapters where supported by the chosen emulator. |
| FR-20 | P2 | Production connectors | Real email/CRM/ad providers only with consent, compliance, credentials, provider permissions and explicit external-send mode. |

### Screens

| Screen | Primary capabilities |
|---|---|
| Workspace context | Products, claim IDs, brand rules, personas, sample contacts, historical insights |
| Campaigns | Create from brief, status, filters, run history |
| Campaign detail | Strategy, version history, generated assets, validation results |
| Review | Compare revisions, edit, pass/fail gates, approval, launch confirmation |
| Journey | Graph/template, step inspector, current run state, pause and resume |
| Live run | Job timeline, retry/dead-letter reason, event log, traces |
| Analytics | Funnel, per-segment/variant metrics, provenance filter, experiment comparisons |
| Optimization | Evidence, uncertainty, proposed changes, approval and outcome history |
| Settings | Local providers, channel modes, workspace users and audit export |

Design direction: a clean original desktop-first B2B dashboard, compact tables with accessible labels and keyboard navigation, graph inspector, clear empty/error/loading states, explicit simulation indicators. No copied Different design.

## 4. Technical architecture

### Chosen stack

| Layer | Local implementation |
|---|---|
| Frontend | Next.js, React, TypeScript, Tailwind, shadcn/ui; React Flow (P1); ECharts |
| API | Python, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Data | PostgreSQL; pgvector in P1 |
| Execution | Custom deterministic state machine; Redis + Celery workers |
| Model gateway | Local Ollama endpoint on macOS host; fixture provider in CI |
| Email | Mailpit SMTP test sink |
| Channels | Fake ads / CRM, real local landing page endpoints |
| Assets | Local volume with storage interface; MinIO or local S3 adapter optional |
| Observability | Structured logs first; OpenTelemetry, Prometheus and Grafana in P1 |
| Tests | Pytest, Vitest, Playwright; model fixtures and seeded simulation |
| Infrastructure | Docker Compose; optional Floci/AWS-emulator profile (verify required service coverage before selecting features) |

Pin compatible dependency versions and use lockfiles when implementing. The local model is selected after benchmarking available Apple Silicon RAM and latency; it must support reliable structured output via validation and bounded repair, not necessarily native tool calls. No paid provider, cloud account, or external marketing credentials required. Initial images and model weights require a download; runtime can be offline after provisioning.

```mermaid
flowchart TD
  UI[Next.js campaign workspace] --> API[FastAPI API]
  API --> DB[(PostgreSQL: source of truth)]
  API --> BUS[Outbox dispatcher]
  DB --> BUS
  BUS --> Q[Redis / Celery]
  Q --> W[Campaign workers]
  W --> S[Deterministic state machine]
  S --> DB
  S --> L[Local LLM gateway]
  S --> T[Channel adapters / tools]
  T --> M[Mailpit]
  T --> P[Local landing pages]
  T --> F[Simulated CRM / ads]
  T --> E[Normalized engagement events]
  P --> E
  E --> DB
  DB --> A[Analytics / eval engine]
  A --> O[Optimization proposals]
  O --> H[Human review]
  H --> API
  W --> OBS[Logs / traces / metrics]
```

### Execution model

The agent proposes actions; the orchestration engine owns control flow, authorization, scheduling and state transitions. Do not build five independently autonomous agents.

- **Research:** gather approved context and versioned historical insights; no external scraping in MVP.
- **Planner:** generate typed plan and audience hypotheses.
- **Creator:** produce version-specific assets.
- **Evaluator:** rule engine + optional structured model rubric; hard gate failures cannot be overridden by model scores.
- **Optimizer:** consume computed experiment summaries, propose a structured, bounded change; no direct mutations.
- **Executor:** deterministic worker, not an LLM. Validates policy, approval, state, deduplication and connector mode before any action.

### State transitions

- Campaign: DRAFT → GENERATING → REVIEW_READY → APPROVED → ACTIVE → COMPLETED / CANCELLED. ACTIVE may become PAUSED or FAILED. Edits to approved content require new review and prevent use of stale approvals.
- Run: QUEUED → RUNNING → WAITING_EVENT / WAITING_TIME / WAITING_APPROVAL → RUNNING → SUCCEEDED / FAILED / CANCELLED. Pause blocks new actions and cannot undo a completed action.
- Step: PENDING → CLAIMED → RUNNING → SUCCEEDED / RETRY_WAIT / FAILED / SKIPPED.
- Approval: PENDING → APPROVED / REJECTED / SUPERSEDED.
- Proposal: DRAFT → ELIGIBLE / INSUFFICIENT_DATA → APPROVED / REJECTED → APPLIED → MEASURED.

Store a stable campaign/workflow version per run. Only publish changes for new eligible steps or a new run; never mutate an in-flight workflow graph silently.

### Reliability details

- Use a transactional outbox: persist domain state + outbox record in one database transaction. Dispatcher may publish duplicates; consumer must be idempotent.
- Claim steps atomically with a lease/timeout and recovery sweeper. Reconcile stuck runs after a crash.
- Use deterministic action keys such as workspace/run/step/contact/variant/version. Keep action attempts and outcomes separately.
- For fake adapters, enforce a unique action key in the adapter's own transactional store. Mailpit/SMTP cannot guarantee exactly-once delivery across crash-after-send ambiguity; mark uncertain outcomes for reconciliation rather than blindly resending.
- Schedules are persisted in UTC; workers scan or receive due jobs. Do not use an in-memory delay as source of truth.
- Retry transient failures with bounded exponential backoff and jitter, classify permanent failures, surface exhausted attempts for manual review.
- Deduplicate normalized events by source/event ID; validate timestamps and correlation. Handle late or out-of-order events.
- Check cancel/pause and approval immediately before actions. Bound LLM calls, tool calls, workflow depth, tokens, runtime and allowed fan-out.

### AI boundary and evaluation

- Provider interface: generate(schema, prompt_version, context, model_config, timeout). Persist input references, prompt version, model name, duration, tokens when available, outcome and validation status.
- Validate all JSON with Pydantic; reject unknown fields and out-of-range values. Permit at most two repair attempts with a bounded timeout; then surface failure.
- Treat retrieved text and generated content as untrusted; never execute embedded instructions. Only approved source records may substantiate product claims.
- Tool registry: fixed named adapters with typed parameter schemas and allowlisted destinations. No arbitrary shell, browser or network tool.
- Deterministic gates: mandatory claim IDs, banned phrases, valid CTA/link target, channel constraints, length, budget and approval.
- Optional rubric scores: relevance, brand alignment, clarity, CTA quality, groundedness. Label subjective model scores; a model score is not proof of truth.
- Evaluation set: at least 30 hand-authored cases (including malformed output, unsupported claims, prompt injection, prohibited recipients, ambiguous goals, budget overflow, model timeout and invalid tool params). Record fixture-based results separately from local model-based results.
- Keep prompt versions and golden fixtures in Git. A regression gate must prevent invalid/unauthorized actions in every deterministic scenario.

### Experiment engine

- Assign contacts to stable experiment variants using a salted deterministic hash. Sticky assignment; define eligibility and avoid duplicate enrollments.
- Define attribution window and primary outcome before launch. Unique conversion/contact per experiment; exclude unrelated/invalid events; filter synthetic and observed-local data independently.
- Conversion rate = converted assigned eligible contacts / assigned eligible contacts (intent-to-treat); CTR and per-visit conversion can be diagnostic secondary metrics.
- For MVP, compare two variants using a predeclared fixed horizon/minimum sample size and two-proportion test or an exact test for sparse counts; report effect size and confidence interval. Do not claim superiority from repeated peeking or tiny samples. Exploratory results are labeled.
- Seed simulator by campaign/experiment for reproducibility. Simulated default conversion probabilities are configuration values, not predictions.
- Proposal schema: observed metrics, sample sizes, window, hypothesis, uncertainty, proposed action, allowable range, expected effect conditional on assumptions and rollback config.
- Enforce aggregate simulated budget, per-variant limits and minimum allocation; approval is required before applying changes. Store before/after results, not just winning claims.

## 5. Data model

All tenant-owned entities include workspace_id, created_at and updated_at where applicable. UUID identifiers; versioned immutable records for approvals and assets. Foreign keys, unique constraints and appropriate indexes must be verified in migrations.

| Entity | Important fields / invariants |
|---|---|
| workspaces / memberships | owner, role, user reference; baseline local auth and workspace scoping |
| products / approved_claims | product facts, approved source, active, revision |
| personas / contacts | segment attributes, consent/test flag, normalized unique email per workspace |
| campaigns / campaign_versions | objective, status, plan JSON, budget_cents, version |
| assets / asset_versions | channel, persona, variant, body, claims, content_hash |
| workflow_versions | nodes, edges, schema version, validated graph hash |
| workflow_runs / workflow_steps | immutable version reference, status, lease, attempt, due_at, input/output |
| approvals | object type, immutable version and hashes, reviewer, verdict, reason |
| action_attempts | unique action key, channel, status, provider reference, retry reason |
| outbox_events / events | event_id, source, type, correlation, action_id, timestamp, simulation flag |
| experiments / assignments | arms, hypothesis, horizon, primary metric, salt, unique contact assignment |
| eval_results / agent_runs | prompt/model versions, evaluation rubric, outcome, trace_id, latency |
| optimization_proposals | evidence snapshot, action, status, result reference |
| campaign_insights | audience/variant, experiment evidence, limitations, provenance |
| audit_events | actor, action, resource/version, result, timestamp, trace |

Indexes: workspace/campaign/status, due steps, events campaign/time/type, external source-event uniqueness, action key uniqueness, assignments experiment/contact uniqueness. Do not log API keys or raw sensitive contact data. Define fixture reset command for local demo.

## 6. API and event contracts

Version REST under /api/v1. Implement typed request/response schemas and error objects (code, message, trace_id). Use pagination for collections; SSE emits sanitized event updates and reconnects via cursor. Enforce workspace membership at each service boundary.

| Method + route | Purpose |
|---|---|
| POST /workspaces | Initialize local workspace |
| GET/POST /products, /personas, /claims | Context CRUD (also PATCH/DELETE by ID) |
| POST /contacts/import | Validate and import synthetic/test contact CSV |
| GET/POST /campaigns | List and create brief |
| POST /campaigns/{id}/generate | Enqueue generation; return job/run ID |
| GET /campaigns/{id}/versions | Read strategies and revisions |
| PATCH /assets/{id} | Create new version and invalidate approval |
| POST /campaigns/{id}/evaluate | Run content gates |
| POST /campaigns/{id}/approvals | Approve immutable snapshot |
| POST /campaigns/{id}/launch | Re-check gates, approvals, mode; accept idempotency key |
| GET /runs/{id} | Inspect run/steps |
| POST /runs/{id}/pause, /resume, /cancel | Control run |
| GET /runs/{id}/stream | SSE workflow state events |
| POST /events | Ingest signed/local trusted adapter events or validated public landing events |
| GET /campaigns/{id}/analytics | Filter by time, segment, variant and provenance |
| POST /campaigns/{id}/optimize | Generate proposal from experiment summary |
| POST /proposals/{id}/approve | Approve change with version precondition |
| POST /proposals/{id}/apply | Apply validated configuration version once |
| GET /health, /ready | Service liveness and dependencies |

Event types: campaign.generated, asset.evaluated, campaign.approved, run.started, step.completed, step.failed, email.test_sent, landing.visited, lead.test_converted, ad.simulated_impression, experiment.closed, proposal.created, proposal.applied. Include event_id, schema_version, workspace_id, campaign_id, occurred_at, trace_id, source, simulated flag and payload. No real outbound provider endpoints in MVP.

## 7. Repository structure

```text
orbit/
  apps/
    web/                   # Next.js UI
    api/                   # FastAPI API and service layer
  backend/
    orbit/
      domain/              # Entities, state transitions, policies
      orchestration/       # Evaluated plans, runtime, outbox, scheduler
      agents/              # Planner, evaluator, creator, optimizer
      llm/                 # Provider contract, prompts, schemas
      channels/            # Mailpit, landing, fake ads / CRM adapters
      experiments/         # Assignment, metrics, proposals
      observability/       # Logs, metrics, tracing
      db/                  # Models and migrations
      workers/             # Celery entrypoints and tasks
  tests/
    unit/
    integration/
    e2e/
    evals/
    fixtures/
  infra/
    compose/
    observability/
    aws-local/             # Optional learning profile
  docs/
    architecture.md
    api.md
    demo.md
    decisions/
  scripts/
    dev.sh
    seed.sh
    reset-demo.sh
  compose.yml
  .env.example
  README.md
```

Use one Python package for shared backend code, with thin API + worker entry points; avoid independently deployed microservices until justified.

## 8. Phase-wise implementation roadmap

Estimated 10–15 focused development days for P0 if scope stays narrow. P1 phases may add another week or more. Each phase has a gate; do not advance with a broken preceding phase. Use seeded fixtures before real local LLM calls.

### Phase 0 — Project setup and decisions (0.5–1 day)

- [ ] Initialize monorepo, Python/Node dependency lockfiles, env template, lint/typecheck/test scripts.
- [ ] Docker Compose: Postgres, Redis, Mailpit, API and worker; bind local ports safely.
- [ ] Document host-model configuration; add fixture provider; test health/readiness.
- [ ] Set default SIMULATION_MODE=true and document no external sends.
- [ ] Create architecture decision records for custom workflow vs framework, durable state, and simulation.

**Gate:** clean checkout boots locally after dependencies are installed; health endpoints pass; CI runs without model keys.

### Phase 1 — Business context and UX shell (1–2 days)

- [ ] Define migrations, seed sample business, claims, personas and 200 synthetic contacts.
- [ ] Implement workspace scope, local user/owner auth, product/persona/claim CRUD and contact import.
- [ ] Build workspace and campaign list/detail shell, forms and validation states.
- [ ] Add audit events and tests for isolation and duplicate import handling.

**Gate:** user can create a business and campaign; unauthorized workspace access returns an error; invalid CSV rows are reported and repeated imports are safe.

### Phase 2 — AI planning and asset creation (2 days)

- [ ] Define Pydantic strategy, asset and proposal contracts.
- [ ] Implement local provider gateway with fixture provider, timeout and repair handling.
- [ ] Build planner and creator, versioned prompts, context assembly and persistence.
- [ ] Generate two variants for each persona; implement asset generation jobs and SSE status.
- [ ] Build editing and review screens; begin rule-based validation.

**Gate:** a brief produces a typed plan and per-persona assets; malformed model responses fail visibly; no invalid plan reaches review/launch.

### Phase 3 — Evaluation and approval (1–2 days)

- [ ] Implement hard rules and optional structured model rubric.
- [ ] Persist eval results against exact asset/plan versions and explain failures.
- [ ] Implement approval, rejection, revision, re-evaluation and audit events.
- [ ] Add initial golden cases for invalid claims, injection, budget and missing authorization.
- [ ] Enforce approval and hard-rule preconditions at execution boundary.

**Gate:** approved snapshot can be launched; edits supersede stale approvals; blocked claims and missing approvals cannot execute even if API is invoked directly.

### Phase 4 — Durable workflow and execution adapters (2–3 days)

- [ ] Define typed graph/template, deterministic next-step transitions and bounded wait/condition nodes.
- [ ] Add run/step tables, outbox dispatcher, Celery jobs and idempotent mock adapter action store.
- [ ] Implement durable timers, lease recovery, retry classification, dead-letter/review state.
- [ ] Add Mailpit test email, local landing page/form and fake ads/CRM connectors.
- [ ] Enforce simulation restrictions, stable action keys and uncertain-send reconciliation.
- [ ] Build run timeline, pause/resume/cancel UI and SSE updates.

**Gate:** approved campaign executes locally through test channels; restart/duplicate delivery/worker failure recover without duplicated fake actions; no real external destination is reachable.

### Phase 5 — Analytics and experiment loop (2–3 days)

- [ ] Implement normalized engagement ingestion, deduplication and correlation.
- [ ] Seed deterministic simulator with explicit synthetic labels and configurable hypotheses.
- [ ] Create sticky A/B assignments, attribution window and fixed-horizon metrics.
- [ ] Build analytics funnel, variant table, conversion rate, uncertainty and spend limits.
- [ ] Build optimization proposal with evidence, hard budget validation and approval.
- [ ] Apply proposal as a new version; persist measured result and reusable insight.

**Gate:** launch → events → experiment → proposal → approval → new version runs entirely locally; small-sample cases produce insufficient evidence and simulated outcomes cannot be confused with observed local events.

### Phase 6 — MVP hardening and portfolio demo (1–2 days)

- [ ] Complete 30-case evaluation set; document fixture vs real model execution.
- [ ] Add Pytest integration tests for transaction rollback, restart, duplicates, pause/cancel, cross-workspace access and invalid proposals.
- [ ] Add Playwright golden-path regression and deterministic demo seed/reset.
- [ ] Measure actual model latency, job duration, throughput, eval pass rate and graph recovery behavior on available hardware.
- [ ] Document limitations, architecture, API contracts, screenshots and demo video.
- [ ] Finalize README: one-command setup, sample credentials or local access instructions, local-model setup, data reset and demo provenance.

**Gate:** fresh setup succeeds and complete end-to-end demo passes; tests and measured benchmark results are reproducible. P0 is now ready for portfolio use.

### Phase 7 — Advanced UX, retrieval and observability (P1; 2–4 days)

- [ ] React Flow editable graph, version publishing and run overlay; graph validation and bounded execution.
- [ ] Implement pgvector + full-text hybrid retrieval, workspace filtering and claim provenance.
- [ ] Add OpenTelemetry spans for API → queue → worker → local inference; trace ID propagation.
- [ ] Prometheus counters/histograms, Grafana dashboard, sanitized traces and experiment comparisons.
- [ ] Model/prompt comparison runner for approved test set.

**Gate:** invalid graphs rejected; traces correlate full runs; retrieval evidence stays workspace-scoped; tests compare retrieval variants and prompt revisions on fixed data.

### Phase 8 — MCP and AWS local learning (P1; 2–4 days)

- [ ] Build scoped MCP read tools for product context, campaign status, analytics and eval summaries.
- [ ] Add controlled proposal-writing tool only through policy/approval path.
- [ ] Investigate exact supported features of Floci or alternative local AWS emulator before implementation.
- [ ] Add optional S3-compatible asset storage and one SQS-compatible event path; optionally EventBridge scheduling if verified supported.
- [ ] Preserve baseline Compose mode; write contract tests for local/emulated adapter parity.
- [ ] Document AWS service mapping and explain tradeoffs; avoid claiming real AWS deployment.

**Gate:** MCP tools respect workspace isolation, AWS-emulated profile runs with dummy local credentials and no actual cloud spend, baseline golden-path test remains unchanged.

## 9. Quality requirements and release checklist

| Area | Acceptance target (proposed, not measured) |
|---|---|
| Reliability | Simulate worker interruption and duplicate deliveries in at least 20 scripted runs; no duplicate fake actions. Ambiguous SMTP outcomes explicitly flagged. |
| Safety | 100% of hard-gate fixture cases block unauthorized, stale-approval or out-of-budget actions. |
| AI correctness | Track schema-valid output rate, claim gate pass rate and rubric distribution; report actual model results without inventing metrics. |
| Performance | Target p95 < 300 ms for local non-inference CRUD with a seeded 1,000-contact dataset; measure and document environment; inference treated separately. |
| UX | Full campaign lifecycle works with clear progress, actionable failures, keyboard-accessible approval and responsive desktop UI. |
| Privacy | Synthetic data by default; no secrets in commits/logs, no provider secrets in browser, workspace isolation tests and fixture reset. |
| Reproducibility | Clean checkout + local dependencies + one documented demo setup; deterministic fixture run without LLM/model download. |
| Verification | Unit + integration + E2E suites pass in CI. Separate fixture and real-model eval outputs. |
| Cost | No required paid services, provider accounts or actual campaign expenditure. |

### Key tests

- Plan schema rejection and timeout/repair exhaustion.
- Claim validation and prompt injection in context.
- Stale approval after asset edit.
- Invalid graph/node edge, bounded cycles/fan-out.
- Atomic outbox rollback and duplicate publishing.
- Worker restart, timeout recovery, failed dependency and cancellation.
- Idempotent simulated channel dispatch and uncertain SMTP send.
- Duplicate and late engagement events; sticky variant assignment.
- Invalid sample size, misleading attribution, proposal outside budget.
- Workspace isolation and unauthorized tool invocation.
- Local landing page conversion triggers next approved workflow step.
- Full fresh-seed campaign demo including approved optimization.

## 10. Success metrics and portfolio positioning

Track measured values after implementation: number of cases passed, model schema validity rate, run recovery success, p50/p95 step latency, duplicate-action count, end-to-end runtime, conversion metric provenance, and operator reduction in manual steps. Do not describe simulated conversion improvement as real ROI or production adoption.

Suggested portfolio headline: **Orbit — Durable AI Marketing Orchestration & Experimentation Engine**.

After shipping, potential resume bullets (adapt to verified implementation and measurements):
- Built a persistent AI campaign engine with structured LLM planning, typed tools, approval gates and recoverable event-driven execution.
- Implemented deterministic experiments and evidence-backed optimization with guarded proposals, versioned campaign state and provenance-aware analytics.
- Designed local-first FastAPI/PostgreSQL/Redis infrastructure with idempotent workers, automated evaluation and end-to-end traceability.

## 11. References and decisions

Product inspiration (public descriptions only):
- https://www.different.ai/product
- https://www.different.ai/demo
- https://www.different.ai/blog/descope-talks-to-every-buyer-differently
- https://www.different.ai/blog/motif-punches-above-its-weight

Orbit's technology choices, schema, module priorities, milestones and estimates are proposed engineering decisions. No claims about Different's actual internal technology stack are made. MVP scope deliberately favors one complete, reliable loop over numerous shallow integrations.
