import asyncio
import json

import httpx
import pytest
from orbit.config import Settings
from orbit.llm.gateway import Gateway, ModelFailure, Usage
from orbit.llm.provider import FixtureProvider
from pydantic import BaseModel, ConfigDict


class Output(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str


def gateway(transport):
    settings = Settings(_env_file=None, model_provider="ollama", ollama_model="test-model")
    return Gateway(settings, FixtureProvider({}), transport=httpx.MockTransport(transport))


def generate(provider, usage):
    return asyncio.run(
        provider.generate(
            Output,
            prompt_version="planner-v1",
            context={"brief": "test"},
            validate=lambda _: None,
            usage=usage,
        )
    )


def test_ollama_repairs_malformed_output_and_totals_usage():
    requests = []

    def response(request):
        data = json.loads(request.content)
        requests.append(data)
        content = '{"title":"Plan"}' if len(requests) == 3 else '{"title":"Plan","unexpected":1}'
        return httpx.Response(
            200, json={"message": {"content": content}, "eval_count": 5, "prompt_eval_count": 8}
        )

    usage = Usage()
    assert generate(gateway(response), usage).title == "Plan"
    assert usage.attempts == 3
    assert usage.output_tokens == 15
    assert usage.input_tokens == 24
    assert usage.outcome == "valid"
    assert requests[0]["format"]["additionalProperties"] is False
    assert "extra_forbidden" in requests[1]["messages"][0]["content"]
    assert "unexpected" not in requests[1]["messages"][0]["content"]


def test_ollama_exhausts_two_repairs():
    usage = Usage()
    with pytest.raises(ModelFailure) as caught:
        generate(
            gateway(lambda _: httpx.Response(200, json={"message": {"content": "<invalid>"}})),
            usage,
        )
    assert caught.value.code == "INVALID_OUTPUT"
    assert usage.attempts == 3


def test_ollama_timeout_has_visible_failure():
    def timeout(request):
        raise httpx.ReadTimeout("fake secret timeout detail", request=request)

    usage = Usage()
    with pytest.raises(ModelFailure) as caught:
        generate(gateway(timeout), usage)
    assert caught.value.code == "MODEL_TIMEOUT"
    assert usage.attempts == 1
    assert "fake secret" not in str(caught.value)
