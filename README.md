# Orbit

Orbit takes a campaign brief through generation, human approval, durable execution, and a measured optimization experiment. Everything runs locally with synthetic contacts. See the [PRD and phase plan](docs/Orbit-PRD.md), [implementation status](docs/implementation-status.md) and [architecture](docs/architecture.md).


## Portfolio demo

[Watch the recorded demo](docs/demo-media/orbit-demo.mp4) or follow the [demo walkthrough](docs/demo.md).
The [API guide](docs/api.md) describes the request and event contracts. See
[benchmark results](docs/benchmarks.md) for the measured fixture and local-model behavior.

```sh
./scripts/demo.sh start
```

This starts an isolated fixture stack and seeds the Archflow workspace. Open
[the demo app](http://127.0.0.1:3100/), choose **Open a workspace**, and paste the access key
stored in `.orbit-demo/access.json`. Mailpit is at [127.0.0.1:8125](http://127.0.0.1:8125/).
Use `./scripts/demo.sh stop` to stop the demo and keep its data, or
`./scripts/demo.sh reset` to clear the demo volume and local key before starting fresh.


## Start locally

Prerequisite: Docker Desktop with Compose running. Initial images/dependencies require internet. Fixture mode requires no model, account or paid API.

```sh
./scripts/dev.sh
```

This creates `.env` from `.env.example` if absent and builds/starts PostgreSQL, Redis, Mailpit, API, worker, dispatcher and web. Local credentials are development-only. Open:

- Workspace shell: http://127.0.0.1:3000
- API docs: http://127.0.0.1:8000/docs
- Health / readiness: http://127.0.0.1:8000/api/v1/health and http://127.0.0.1:8000/api/v1/ready
- Mailpit inbox: http://127.0.0.1:8025

`docker compose down` stops services and retains database data. `docker compose logs -f api worker` inspects startup. If Docker is unavailable, start Docker Desktop before running the script. Workflow delivery stays in simulation mode.

## Create a workspace

Open the web app and create a workspace. Select **Use the Archflow demo** to seed one product,
an approved claim, two personas, 200 synthetic contacts, and a draft campaign. Save the access
key shown during setup. After signing out, use it to reopen the workspace. Each workspace gets a
separate owner key. This local version has no account recovery or shared-workspace invitations.

To import a CSV, use the headers `name,email,segment`. Use addresses in reserved domains such
as `example.test`. Duplicate addresses are skipped within the workspace, and invalid data rows
are reported with line numbers. Malformed CSV files or files over the import limits are rejected
as a whole. Campaign budgets are simulated amounts in USD.

## Generate a plan and assets

Open a draft in **Campaigns**, select a product and two different personas, and choose
**Generate plan and assets**. Orbit saves the plan and 12 assets after validation. Review the
two variants per persona, inspect claim references, and edit assets to create new copy revisions.
A regeneration produces a new campaign version.

Open **Evidence** to search active approved claims and measured optimization insights. Results
show the source ID and any claim revision. Open **Journey** from a campaign to configure
steps and publish a version before evaluation and approval. The run page overlays step status
on the graph it executes.

## Evaluate, approve, and authorize a launch

1. Select **Evaluate draft** to check the plan and exact asset revisions. Review any failed gates.
2. Fix the issues, then evaluate the new revisions. Marketing assertions must quote and reference an
   active approved claim. Neutral invitations such as “Start a trial” are also accepted. To block
   specific phrases, add a line such as `Ban: guaranteed results; free forever` to workspace brand rules.
3. Approve a passing snapshot or reject it with a reason. Editing or regenerating the draft supersedes
   approval. Changes to the underlying review policy or referenced claims also require a fresh evaluation.
4. Select **Launch simulation** to open the run timeline. The local workflow selects up to two
   synthetic contacts per chosen persona by exact segment name. The Archflow demo already has
   matching contacts.

With local Ollama configured, you can opt into a subjective rubric. The rubric does not affect
approval eligibility.

Fixture mode runs locally without a model download. To try Ollama, install it on the host,
download a model that supports structured outputs, and set `MODEL_PROVIDER=ollama` and
`OLLAMA_MODEL=<installed-model>` in `.env`. Restart the stack. Containers use
`http://host.docker.internal:11434` by default. Native runs can use `http://127.0.0.1:11434`.
See [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs).

## Follow a simulation run

The run publishes local landing pages, records simulated ad impressions, waits briefly, then sends
test email to [Mailpit](http://127.0.0.1:8025/). Open a test signup link from the run or the inbox
and submit it before the conversion window closes. A qualifying signup records a simulated CRM lead.

Pause blocks the next action and resume uses the saved timer or step. Cancelling skips the remaining
steps. If Mailpit may have received a message before the worker lost its connection, the run displays
its stable message ID and waits for your review. Search the local inbox, then confirm whether it was
delivered. An email verified absent can be retried within the attempt limit.

The default delivery delay is 2 seconds and the conversion window is 45 seconds. Set
`WORKFLOW_WAIT_SECONDS` or `WORKFLOW_CONVERSION_SECONDS` in `.env` before creating a new run.
For an end-to-end check against the local stack, run
`python3 tests/e2e/workflow_smoke.py --restart-worker`.

## Measure and optimize a campaign

Open **Analytics and optimization** from the campaign. **Observed locally** shows events from
Mailpit and the test form, with separate simulated impression and spend counts. A launch freezes
the cohort and the attribution window from the campaign plan. The default local workflow can
enroll up to four test contacts, so it will show insufficient evidence once finalized.

For a complete experiment demo, choose **Simulated** and run the Archflow cohort with the default
seed and signup probabilities. The simulator completes the declared window using synthetic events.
The probability settings are assumptions you can change before the first simulation of a snapshot.

Select **Assess optimization** on a full experiment. If the fixed-window result supports a change,
review and approve the proposed allocation, then apply it to a new version. Evaluate and approve
that campaign version before launching. Use the same simulation settings on the new version to
record the before/after insight. The allocation keeps the total budget fixed. Simulation results
describe this test setup, including its configured probabilities.

Run the full loop against the running Compose stack with `python3 tests/e2e/experiment_smoke.py`.

## Inspect traces and metrics

Enable the optional observability services for the isolated demo:

```sh
./scripts/demo.sh compose -f compose.yml -f compose.observability.yml up --build --wait
```

Open [Grafana](http://127.0.0.1:3300/) for API, worker, model, and experiment metrics.
Grafana Explore can query Tempo using the trace ID in an API response's `traceparent` header.
See the [Phase 7 guide](docs/phase-7.md) for the live smoke test and prompt comparison.

## Connect a local MCP client or try AWS emulation

Orbit’s stdio MCP server can read product context, campaign status, analytics, and evaluation
summaries for one workspace. An opt-in tool can create an optimization proposal for human
review. The optional Floci profile stores downloaded asset revisions in S3 and routes workflow
notifications through SQS. See the [Phase 8 guide](docs/phase-8.md) for setup and verification.

## Native development and checks

Prerequisites: Python 3.12+, uv 0.9.18, Node.js 22+, npm. Locks pin dependency resolution. To run the API natively, configure reachable dependency URLs in your environment; Compose services use internal hostnames by default.

```sh
uv sync --frozen
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
npm ci
npm run lint
npm run typecheck
npm run build
```

Run the web with `npm run dev`. With PostgreSQL configured, run `uv run alembic upgrade head` before starting the API with `uv run uvicorn apps.api.main:app --reload`. The Compose API applies migrations on startup. The web reads `API_BASE_URL` server-side (default `http://127.0.0.1:8000`). CI checks the fixture-only code and boots the full Compose stack without model keys. [Model configuration](docs/architecture.md#model-configuration) covers host Ollama setup.
