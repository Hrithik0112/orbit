# Phase 7

## Journey versions

Open **Journey** from a campaign. The editor uses the eight existing local execution
steps. You can reposition them, update the timers, and change valid transitions. The API requires
landing publication before email, routes signup through the simulated CRM, and routes conversion
timeout to Finish. Use **Undo** to revert an unpublished edit.

Publishing saves an immutable graph and layout. If another editor has published since you opened
the journey, reload to get the latest version before retrying. Evaluate and approve the exact
campaign snapshot after publishing. A run displays its pinned version and step statuses.

## Evidence retrieval

**Evidence** searches the workspace's active claims and measured optimization insights. It offers
lexical, vector, and hybrid ranking. Results display the source ID and, for claims, the
recorded source and revision. Generation searches the selected product and carries a bounded set of
retrieved evidence into the generation context. Approval still checks current claim references.

PostgreSQL uses an English full-text index and pgvector cosine distance. The deterministic
128-dimensional vector combines word features, a small synonym dictionary, and character trigrams.
The fixture stack can run without an embedding model or external service. SQLite uses
in-process scoring for development tests.

## Local observability

```sh
./scripts/demo.sh compose -f compose.yml -f compose.observability.yml up --build --wait
ORBIT_TEST_WEB_URL=http://127.0.0.1:3100 \
  ORBIT_TEST_API_URL=http://127.0.0.1:8100 \
  ORBIT_TEST_MAILPIT_URL=http://127.0.0.1:8125 \
  uv run python tests/e2e/phase7_smoke.py --telemetry
```

The smoke test exercises hybrid retrieval, workspace isolation, journey publication, and a local
signup. With `--telemetry`, it also queries Tempo for generation and launch traces and
Prometheus for queue, model, and finalized experiment metrics.

Open [Grafana](http://127.0.0.1:3300/) and select the Orbit dashboard. In **Explore**, choose
**Tempo** and search for the trace ID, the second field of the W3C `traceparent` response
header. Model spans capture inference duration and include the provider, prompt revision, and
outcome. HTTP spans record route templates and queue spans identify the task. The demo trace
store uses local container storage.

## Prompt comparison

```sh
uv run python scripts/benchmark_model.py --provider fixture --samples 1 \
  --compare-prompts --output .orbit-demo/phase7-prompt-comparison.json
```

The report runs planner-v1 and planner-v2 on the same brief and records contract validation,
generated asset counts, evaluation results, and latency. The fixture verifies the comparison
against a fixed response. Use `--provider ollama` and an installed structured-output model
to measure actual generation behavior.
