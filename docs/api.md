# Orbit API and event contracts

The running API serves its generated [OpenAPI reference](http://127.0.0.1:8000/docs) and
`/openapi.json`. The regular stack uses port 8000 and the isolated demo uses 8100.
API routes are under `/api/v1`.

`POST /workspaces` accepts `name`, `owner_name`, and optional `demo`. It returns a workspace
and its access key once. Other workspace and campaign routes use `Authorization: Bearer <key>`.
Only the workspace owner can read or change its data. The web UI keeps the key in an HTTP-only
cookie and calls the API server-side. API errors return `code`, `message`, and `trace_id`.
Each response also carries an `X-Trace-ID` for correlating audit records.

| Scope | Route | Contract |
| --- | --- | --- |
| Workspace | `GET /workspaces/current` | Return the workspace for the current owner key. |
| Workspace | `GET /context/products`, `/context/personas`, `/context/claims` | Scoped context collections; create, edit, and delete the corresponding resources. |
| Workspace | `GET /context/products/{id}` | Return a product and a paginated list of its active claims with source and revision. |
| Workspace | `POST /contacts/import` | Accept JSON with a `csv` string containing `name,email,segment`. Return imported, duplicate, and invalid-row counts or details. |
| Campaign | `POST /generate` | Accept `product_id` and exactly two distinct `persona_ids`. Return a queued job. |
| Campaign | `GET /generation`, `GET /versions` | Read job status and the versioned plan and asset revisions. |
| Campaign | `GET /journey`, `POST /journey` | Read the draft template and publication history, or publish immutable `graph` and `layout` with `expected_version`. A publication requires reevaluation before launch. |
| Workspace | `POST /retrieve` | Search active approved claims and measured optimization insights. Accept `query`, optional `product_id`, `method` (`hybrid`, `lexical`, or `vector`), and bounded `limit`. Results include source provenance. |
| Workspace | `PATCH /assets/{id}` | Submit copy and `expected_revision`; return an immutable new revision or a conflict. |
| Workspace | `GET /assets/{id}/versions/{number}/export` | Download one immutable asset revision as JSON. A temporary storage failure returns 503. |
| Campaign | `POST /evaluate`, `POST /approvals` | Evaluate the exact `campaign_version_id`; approve or reject a specific `evaluation_id`. |
| Campaign | `POST /launch` | Accept `approval_id` plus an `Idempotency-Key` header. A successful response includes the run ID. |
| Workspace | `GET /runs/{id}`, `POST /runs/{id}/{pause,resume,cancel}` | Inspect and operate the durable run. |
| Workspace | `POST /runs/{id}/reconcile/email` | Record the Mailpit outcome and a review note for an uncertain send. |
| Campaign | `GET /experiments`, `GET /analytics` | Read assignment and conversion metrics. Filter analytics by provenance, experiment, segment, variant, `since`, and `until`. |
| Campaign | `POST /experiments/simulate`, `POST /experiments/{id}/finalize` | Seed a separate synthetic dataset or finalize a fixed observed attribution window. |
| Campaign | `POST /optimize`, `GET /proposals` | Assess finalized evidence or return an insufficient-evidence result. |
| Workspace | `POST /proposals/{id}/decision`, `POST /proposals/{id}/apply` | Decide on the exact proposal and apply an approved allocation to a new version. |
| Workspace | `GET /insights`, `GET /audit` | Read recorded before/after measurements and audited changes. |

Workspace-relative routes begin with `/workspaces/{workspace_id}`. Campaign-relative routes append
`/campaigns/{campaign_id}` to that prefix. Collections with a `limit` and `offset` in OpenAPI use
bounded pagination.

With observability enabled, API responses also carry a W3C `traceparent` header. Use its trace
ID in Tempo to follow the associated API, queue, worker, and inference spans.

Generation status streams at `/campaigns/{campaign_id}/generation/{job_id}/stream` within a
workspace. Run events stream at `/runs/{run_id}/stream`. Both return server-sent events with
numeric IDs that support `Last-Event-ID` on reconnect. Workflow events include a sequence, kind,
step key, message, and creation time. The run stream emits `finished` when the terminal event
cursor has been read.

Local trial links are served under `/trial/{token}`. Their tokens identify the test recipient
and approved landing variant. The form accepts a test signup without asking for customer data.
Observed-local events join to assigned test contacts. Simulator events use a separate experiment
and cannot enter the observed-local dataset.
