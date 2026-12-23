"""Relay local SQS workflow notifications into the existing Celery worker."""

import logging
from collections.abc import Callable
from time import sleep
from typing import Annotated
from uuid import UUID

from botocore.exceptions import ClientError
from opentelemetry.trace import SpanKind
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

from orbit.local_aws import workflow_queue
from orbit.telemetry import carrier, configure, span

logger = logging.getLogger(__name__)
TraceParent = Annotated[
    str, StringConstraints(pattern=r"^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$")
]


class WorkflowMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: UUID
    traceparent: TraceParent | None = None


def publish_sqs_step(step_id: UUID) -> None:
    with span("orbit.sqs.publish", kind=SpanKind.PRODUCER):
        client, url = workflow_queue()
        message = WorkflowMessage(step_id=step_id, traceparent=carrier().get("traceparent"))
        try:
            client.send_message(QueueUrl=url, MessageBody=message.model_dump_json())
        except client.exceptions.QueueDoesNotExist:
            workflow_queue.cache_clear()
            raise


def relay_once(publish: Callable[[UUID], None]) -> int:
    client, url = workflow_queue()
    try:
        response = client.receive_message(
            QueueUrl=url, WaitTimeSeconds=2, MaxNumberOfMessages=1, VisibilityTimeout=15
        )
    except client.exceptions.QueueDoesNotExist:
        workflow_queue.cache_clear()
        raise
    messages = response.get("Messages", [])
    for delivery in messages:
        handle = delivery["ReceiptHandle"]
        body = delivery.get("Body", "")
        try:
            if len(body) > 256:
                raise ValueError("Unexpected message size")
            message = WorkflowMessage.model_validate_json(body)
        except (ValidationError, ValueError):
            logger.warning("Discarding an invalid workflow notification.")
        else:
            parent = {"traceparent": message.traceparent} if message.traceparent else {}
            with span("orbit.sqs.receive", parent=parent, kind=SpanKind.CONSUMER):
                publish(message.step_id)
        # Leave the notification visible for retry after its visibility timeout if publish fails.
        client.delete_message(QueueUrl=url, ReceiptHandle=handle)
    return len(messages)


def main() -> None:
    from orbit.workers.app import publish_workflow_step

    configure("sqs-relay")
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            relay_once(publish_workflow_step)
        except Exception as exc:
            if isinstance(exc, ClientError):
                logger.warning("SQS relay will retry (%s)", exc.response["Error"]["Code"])
            else:
                logger.warning("SQS relay will retry (%s)", type(exc).__name__)
            sleep(1)


if __name__ == "__main__":
    main()
