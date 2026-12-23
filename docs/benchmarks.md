# Phase 6 verification and benchmarks

Local measurements were collected on an Apple M1 Pro Mac with 8 CPU cores and 16 GB RAM. The
runtime uses Docker Desktop with the standard Compose services. The Ollama measurements use
the macOS runtime, outside Docker. These are single-machine development measurements.

## Fixture evaluation and browser regression

The fixture corpus contains 40 cases for strategy structure, asset claims and revisions, brand
restrictions, prompt injection, approval, local recipient restrictions, and workflow limits. All
40 matched their expected pass or block outcome. The backend suite also exercises launch/outbox
rollback, retry and recovery, pause and cancellation, workspace scoping, and guarded proposals.

Playwright ran the complete UI path in Chromium on an isolated fixture workspace. It generated
copy, edited a revision, evaluated and approved the draft, submitted a local signup, and applied
and measured a budget change. The recorded run took 22.9 seconds.
[Walkthrough and captures](demo.md).

```sh
uv run pytest
./scripts/demo.sh start
npm ci
npx playwright install --only-shell chromium
ORBIT_TEST_WEB_URL=http://127.0.0.1:3100 \
ORBIT_TEST_API_URL=http://127.0.0.1:8100 npm run test:e2e
```

## Model measurements

Each benchmark used the same fixed Archflow brief, two persona IDs, and approved claim in
[the reference context](../tests/evals/archflow_context.json). The fixture and local model each
ran three trials. A schema-valid result can still fail a hard constraint.

| Provider and prompt | Valid responses / received | Accepted plans | Complete campaigns | Elapsed per trial |
| --- | ---: | ---: | ---: | --- |
| Fixture, planner v2 | 6 / 6 | 3 / 3 | 3 / 3 | 1–2 ms |
| Qwen2.5 1.5B, planner v1 | 9 / 9 | 0 / 3 | 0 / 3 | 15.41–20.24 s |
| Qwen2.5 1.5B, planner v2 | 11 / 11 | 3 / 3 | 0 / 3 | 83.50–86.69 s |

The original local planner assigned the full budget to each persona instead of reconciling all
four variants. Planner v2 supplies an initial allocation calculated by Orbit and keeps the
existing budget gate. The v2 planner took 5.40–6.69 seconds. The local creator still failed two
trials and timed out on one, so the local model produced no complete asset batch for claim-gate
scoring. The fixture produced 36 assets and all 36 passed. One advisory rubric on the fixed
fixture returned 4/5 on each dimension in 4.41 seconds. The rubric sample has no bearing on
launch eligibility.

The measured model is a small test candidate. Fixture mode is the reproducible demo path.
Raw measurements: [fixture](benchmarks/fixture-model.json),
[original planner](benchmarks/ollama-planner-v1.json),
[updated local model](benchmarks/ollama-model.json).
Model details: [Qwen2.5 1.5B](https://ollama.com/library/qwen2.5:1.5b).

```sh
uv run python scripts/benchmark_model.py --provider fixture --samples 3
# With a local Ollama server running and the model installed:
uv run python scripts/benchmark_model.py --provider ollama --model qwen2.5:1.5b --samples 3 --rubric
```

## Live runtime and recovery

The [raw runtime report](benchmarks/runtime.json) comes from a fresh isolated demo stack. The
CRUD sample is 25 cycles of persona creation, listing, editing, deletion, and a contact list
request, with 1,000 synthetic contacts already loaded. Times use localhost HTTP wall time.

| Measurement | Result |
| --- | ---: |
| CRUD and contact reads, 125 requests | p50 4.89 ms, p95 6.96 ms |
| Fixture generation to terminal status, 20 jobs | p50 257.35 ms, p95 583.09 ms |
| Mailpit send intent to recorded success, 80 actions | p50 8.63 ms, p95 14.59 ms |
| Full run from creation to completion, 20 runs | p50 25.58 s, p95 25.77 s |
| Elapsed batch time and observed throughput | 26.22 s, 45.76 runs/minute |
| Worker stop to all runs complete | 12.36 s |
| Resumed runs / notifications replayed / duplicate effects | 20 of 20 / 80 / 0 |

The measurement stopped one worker while all 20 runs were waiting for local conversions. The
test submitted each signup twice and replayed two notifications each for the completed ad step
and the pending conversion step before restarting the worker. Each run kept four recorded
emails, four simulated impressions, one signup, and one simulated CRM lead. This exercise
covers a worker restart at a durable wait. Separate integration tests cover uncertain SMTP
settlement and manual reconciliation.

```sh
./scripts/demo.sh start
uv run python scripts/benchmark_runtime.py --runs 20 --output .orbit-demo/runtime.json
```

The benchmark restarts the worker for the isolated demo project and leaves the regular project
running. Its p95 is a nearest-rank estimate for this workload.
