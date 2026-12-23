# Phase 8

## Connect an MCP client

The MCP server runs over stdio and uses the same workspace access key as the local Orbit API.
Start the normal stack, then run `uv sync --frozen` from the repository. Configure the MCP
client to launch `.venv/bin/python -m orbit.mcp_server` using the absolute path to that
interpreter. Set `ORBIT_MCP_ACCESS_KEY` through your client's secret or environment settings.
`ORBIT_MCP_API_URL` defaults to `http://127.0.0.1:8000`. The isolated demo uses port 8100.

| Tool | Result |
| --- | --- |
| `product_context` | List products or get one product and its active claims with source and revision. |
| `campaign_status` | List campaigns or get one campaign's current status. |
| `campaign_analytics` | Read aggregate results for an observed or simulated experiment. |
| `evaluation_summaries` | Read evaluation outcomes and hard-gate results. |
| `propose_optimization` | Assess an experiment and create a proposal for human review. Requires `ORBIT_MCP_ALLOW_PROPOSALS=1` in the MCP server environment. |

Each tool resolves its workspace from the configured access key. To change workspaces, launch
the server with the other workspace's key. The proposal tool uses the existing optimization
endpoint, which validates the measured snapshot and deduplicates equivalent proposals. A workspace
owner can review, approve, and apply a proposal from **Analytics and optimization**.
See the [official MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).

## Enable the local AWS profile

```sh
./scripts/demo.sh compose -f compose.yml -f compose.aws-local.yml up --build --wait
./scripts/demo.sh seed
```

The profile pins Floci 2.7.0. Orbit's SDK clients use dummy credentials and the local emulator
endpoint. To verify the integration, Orbit exercises bucket creation and object reads and
writes in S3, and standard queue creation, send, receive, and acknowledgement in SQS.
See the [Floci release](https://github.com/floci-io/floci/releases/tag/2.7.0),
[S3 operation coverage](https://floci.io/floci/services/s3/), and
[SQS operation coverage](https://floci.io/floci/services/sqs/). EventBridge scheduling is
outside this profile.

In a generated campaign, expand an asset and select **Download revision JSON**. The first
download materializes the export, and subsequent downloads serve the same revision from
storage after verifying its contents. The normal stack uses a local volume, and the Floci
profile uses the `orbit-asset-exports` bucket. PostgreSQL remains the canonical source for
asset revisions and approvals, so exports can be recreated if the emulator is reset.

The dispatcher sends workflow outbox notifications to the `orbit-workflow` SQS queue.
The relay acknowledges a message after Redis accepts its Celery task. The database outbox
and worker leases recover lost or repeated deliveries. Campaign generation continues to use
the existing Redis worker queue.

## Verify both profiles

Run the same smoke test against either stack. When targeting the isolated demo, set the
following environment variables before running the test:

```sh
export ORBIT_TEST_STACK=demo
export ORBIT_TEST_WEB_URL=http://127.0.0.1:3100
export ORBIT_TEST_API_URL=http://127.0.0.1:8100
export ORBIT_TEST_MAILPIT_URL=http://127.0.0.1:8125
```

Run `uv run python tests/e2e/phase8_smoke.py` against the normal stack. Against the Floci
profile, add `--aws` to verify the stored S3 object, pause the SQS relay, replay a notification,
and verify that the run resumes with a single conversion and four test emails.

Stop the isolated AWS demo with
`./scripts/demo.sh compose -f compose.yml -f compose.aws-local.yml down`.
