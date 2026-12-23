"""Exercise the MCP protocol and asset/workflow contracts with either local profile."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from time import monotonic, sleep
from urllib.request import Request, urlopen

import boto3
from botocore.config import Config
from generation_smoke import API, call, page
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from workflow_smoke import compose_command, inbox_matches, wait_for

READ_TOOLS = {"product_context", "campaign_status", "campaign_analytics", "evaluation_summaries"}


async def check_mcp(
    key, other_key, campaign_id, product_id, evaluation_id, experiment_id, other_campaign
):
    def server(access_key, proposals):
        return StdioServerParameters(
            command=sys.executable,
            args=["-m", "orbit.mcp_server"],
            env={
                "ORBIT_MCP_API_URL": API.removesuffix("/api/v1"),
                "ORBIT_MCP_ACCESS_KEY": access_key,
                "ORBIT_MCP_ALLOW_PROPOSALS": "1" if proposals else "0",
            },
        )

    async def result(session, name, args):
        response = await session.call_tool(name, args)
        assert not response.isError, response.content
        return response.structuredContent

    async with (
        stdio_client(server(other_key, False)) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = (await session.list_tools()).tools
        assert {tool.name for tool in tools} == READ_TOOLS
        assert all(tool.annotations.readOnlyHint for tool in tools)
        own = await result(session, "campaign_status", {"campaign_id": other_campaign})
        assert own["id"] == other_campaign
        for name, args in (
            ("product_context", {"product_id": product_id}),
            ("campaign_status", {"campaign_id": campaign_id}),
            ("campaign_analytics", {"campaign_id": campaign_id}),
            ("evaluation_summaries", {"campaign_id": campaign_id}),
        ):
            denied = await session.call_tool(name, args)
            assert denied.isError and "not found" in str(denied.content).lower(), denied

    async with (
        stdio_client(server(key, True)) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        assert {tool.name for tool in (await session.list_tools()).tools} == READ_TOOLS | {
            "propose_optimization"
        }
        product = await result(session, "product_context", {"product_id": product_id})
        assert product["claims"]["items"][0]["revision"] == 1
        own = await result(session, "campaign_status", {"campaign_id": campaign_id})
        assert own["id"] == campaign_id
        summaries = await result(session, "evaluation_summaries", {"campaign_id": campaign_id})
        assert summaries["evaluations"][0]["id"] == evaluation_id
        assert summaries["evaluations"][0]["passed"]
        assert summaries["evaluations"][0]["gates"]
        analytics = await result(
            session, "campaign_analytics", {"campaign_id": campaign_id, "provenance": "simulated"}
        )
        assert analytics["analytics"]["experiment_id"] == experiment_id
        args = {"campaign_id": campaign_id, "experiment_id": experiment_id}
        proposed = await result(session, "propose_optimization", args)
        assert proposed["status"] == "PROPOSED"
        assert (await result(session, "propose_optimization", args))["id"] == proposed["id"]
        denied = await session.call_tool(
            "propose_optimization", {**args, "campaign_id": other_campaign}
        )
        assert denied.isError and "not found" in str(denied.content).lower()
        return proposed["id"]


def aws_client(service):
    return boto3.client(
        service,
        endpoint_url=os.getenv("ORBIT_TEST_FLOCI_URL", "http://127.0.0.1:4566"),
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
        config=Config(proxies={}, s3={"addressing_style": "path"}),
    )


def wait_for_sqs_notification():
    client = aws_client("sqs")
    url = client.get_queue_url(QueueName="orbit-workflow")["QueueUrl"]
    deadline = monotonic() + 20
    while monotonic() < deadline:
        response = client.receive_message(
            QueueUrl=url, WaitTimeSeconds=0, VisibilityTimeout=0, MaxNumberOfMessages=1
        )
        if messages := response.get("Messages"):
            message = json.loads(messages[0]["Body"])
            assert set(message) == {"step_id", "traceparent"}
            # Replay the notification to exercise at-least-once delivery.
            client.send_message(QueueUrl=url, MessageBody=json.dumps(message))
            return
        sleep(0.5)
    raise AssertionError("No workflow notification reached SQS")


def workspace(name):
    record = call(
        "/workspaces", body={"name": name, "owner_name": "Smoke", "demo": True}, status=201
    )
    key = record["access_key"]
    scope = f"/workspaces/{record['workspace']['id']}"
    campaign_id = call(f"{scope}/campaigns", key=key)["items"][0]["id"]
    return scope, key, campaign_id


def main(aws: bool) -> None:
    scope, key, campaign_id = workspace("Phase 8 smoke")
    other_scope, other_key, other_campaign = workspace("Separate MCP workspace")
    campaign = f"{scope}/campaigns/{campaign_id}"
    product_id = call(f"{scope}/context/products", key=key)["items"][0]["id"]
    personas = call(f"{scope}/context/personas", key=key)["items"]
    job = call(
        f"{campaign}/generate",
        key=key,
        body={"product_id": product_id, "persona_ids": [row["id"] for row in personas]},
        status=202,
    )
    assert '"status":"SUCCEEDED"' in page(
        f"/api/campaigns/{campaign_id}/generation/{job['id']}/stream", key
    )
    version = call(f"{campaign}/versions", key=key)[0]
    asset = version["assets"][0]
    export = f"/assets/{asset['id']}/versions/1/export"
    expected = asset["revision"]
    assert call(scope + export, key=key) == expected
    assert call(scope + export, key=key) == expected
    assert json.loads(page(f"/api/assets/{asset['id']}/1/export", key)) == expected
    call(other_scope + export, key=other_key, status=404)
    if aws:
        doc = aws_client("s3").get_object(
            Bucket="orbit-asset-exports", Key=f"{scope.split('/')[-1]}/assets/{asset['id']}/1.json"
        )
        with doc["Body"] as body:
            assert json.load(body) == expected

    evaluation = call(
        f"{campaign}/evaluate", key=key, body={"campaign_version_id": version["id"]}, status=201
    )
    approval = call(
        f"{campaign}/approvals",
        key=key,
        body={"evaluation_id": evaluation["id"], "verdict": "APPROVED"},
        status=201,
    )
    experiment = call(
        f"{campaign}/experiments/simulate",
        key=key,
        body={"seed": 42, "probability_a": 0.05, "probability_b": 0.8},
        status=201,
    )
    proposal_id = asyncio.run(
        check_mcp(
            key,
            other_key,
            campaign_id,
            product_id,
            evaluation["id"],
            experiment["experiment_id"],
            other_campaign,
        )
    )
    call(f"{scope}/proposals/{proposal_id}/apply", key=key, method="POST", status=409)

    compose = [*compose_command(), "-f", "compose.yml", "-f", "compose.aws-local.yml"]
    if aws:
        subprocess.run([*compose, "stop", "sqs-relay"], check=True, timeout=20)
    try:
        launch = call(
            f"{campaign}/launch",
            key=key,
            body={"approval_id": approval["id"]},
            idempotency_key="phase-eight-parity",
            status=202,
        )
        path = f"{scope}/runs/{launch['run_id']}"
        if aws:
            wait_for_sqs_notification()
            assert call(path, key=key)["status"] == "QUEUED"
    finally:
        if aws:
            subprocess.run([*compose, "start", "sqs-relay"], check=True, timeout=25)
    run = wait_for(path, key, "WAITING_EVENT")
    links = run["landing_links"]
    assert len(links) == len(inbox_matches(links)) == 4
    with urlopen(Request(links[0] + "/signup", method="POST"), timeout=5):
        pass
    completed = wait_for(path, key, "SUCCEEDED")
    assert len(inbox_matches(links)) == 4
    assert [event["kind"] for event in completed["events"]].count("lead.test_converted") == 1
    print(f"MCP scope, proposal approval, asset export, and workflow parity passed (Floci={aws}).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aws", action="store_true", help="Verify Floci objects and queue replay.")
    main(parser.parse_args().aws)
