from unittest.mock import Mock
from uuid import uuid4

import pytest
from orbit.asset_exports import file_export
from orbit.config import Settings
from orbit.mcp_server import OrbitAPI
from orbit.workflow import sqs


def test_file_export_reuses_the_stored_revision(tmp_path):
    key = f"{uuid4()}/assets/{uuid4()}/1.json"
    body = b'{"number":1}'
    assert file_export(tmp_path, key, body) == body
    assert (tmp_path / key).read_bytes() == body
    assert file_export(tmp_path, key, b"different revision") == body


@pytest.mark.parametrize("endpoint", ["https://sqs.us-east-1.amazonaws.com", "http://example.test"])
def test_local_clients_reject_remote_endpoints(endpoint):
    with pytest.raises(ValueError, match="local Floci"):
        Settings(workflow_transport="sqs", orbit_aws_endpoint=endpoint)
    with pytest.raises(ValueError, match="local Orbit"):
        OrbitAPI(endpoint, "x" * 43)


def test_sqs_acknowledges_only_after_successful_relay(monkeypatch):
    step_id = uuid4()
    client = Mock()
    client.receive_message.return_value = {
        "Messages": [
            {
                "ReceiptHandle": "one",
                "Body": sqs.WorkflowMessage(step_id=step_id).model_dump_json(),
            }
        ]
    }
    url = "http://floci:4566/000000000000/orbit-workflow"
    monkeypatch.setattr(sqs, "workflow_queue", lambda: (client, url))
    publish = Mock(side_effect=RuntimeError("queue unavailable"))
    with pytest.raises(RuntimeError, match="queue unavailable"):
        sqs.relay_once(publish)
    client.delete_message.assert_not_called()

    publish.side_effect = None
    assert sqs.relay_once(publish) == 1
    assert publish.call_count == 2
    publish.assert_called_with(step_id)
    client.delete_message.assert_called_once_with(QueueUrl=url, ReceiptHandle="one")
