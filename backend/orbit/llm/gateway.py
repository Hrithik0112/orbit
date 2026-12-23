"""Validated model calls with bounded repair and per-stage usage telemetry."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from importlib.resources import files
from time import monotonic
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from orbit.config import Settings
from orbit.llm.provider import FixtureProvider
from orbit.telemetry import model_count, model_duration, span

Result = TypeVar("Result", bound=BaseModel)
MAX_ATTEMPTS = 3
MAX_STAGE_SECONDS = 80


@dataclass
class Usage:
    attempts: int = 0
    responses: int = 0
    schema_valid_responses: int = 0
    duration_ms: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    outcome: str = "failed"


class ModelFailure(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Gateway:
    def __init__(
        self,
        settings: Settings,
        fixture: FixtureProvider,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.fixture = fixture
        self.transport = transport
        self.model = settings.ollama_model if settings.model_provider == "ollama" else "fixture"

    async def generate(
        self,
        schema: type[Result],
        *,
        prompt_version: str,
        context: dict[str, object],
        validate: Callable[[Result], None],
        usage: Usage,
        timeout_seconds: float = MAX_STAGE_SECONDS,
    ) -> Result:
        with span("orbit.model.inference") as current:
            started = monotonic()
            try:
                async with asyncio.timeout(timeout_seconds):
                    if self.settings.model_provider == "fixture":
                        usage.attempts = 1
                        result = await self.fixture.generate(
                            schema, prompt_version=prompt_version, context=context
                        )
                        usage.responses += 1
                        usage.schema_valid_responses += 1
                        validate(result)
                    else:
                        result = await self._ollama(
                            schema, prompt_version, context, validate, usage
                        )
                usage.outcome = "valid"
                return result
            except (TimeoutError, httpx.TimeoutException) as exc:
                usage.outcome = "timeout"
                raise ModelFailure("MODEL_TIMEOUT", "The model did not finish in time.") from exc
            except httpx.HTTPError as exc:
                usage.outcome = "unavailable"
                raise ModelFailure(
                    "MODEL_UNAVAILABLE", "Orbit could not reach the configured model."
                ) from exc
            except ValueError as exc:
                usage.outcome = "invalid"
                raise ModelFailure(
                    "INVALID_OUTPUT",
                    "The model output did not pass validation. Try generating again.",
                ) from exc
            finally:
                usage.duration_ms = int((monotonic() - started) * 1000)
                attributes = {
                    "provider": self.settings.model_provider,
                    "prompt": prompt_version,
                    "outcome": usage.outcome,
                }
                current.set_attributes(attributes)
                model_count.add(1, attributes)
                model_duration.record(usage.duration_ms / 1000, attributes)

    async def _ollama(
        self,
        schema: type[Result],
        prompt_version: str,
        context: dict[str, object],
        validate: Callable[[Result], None],
        usage: Usage,
    ) -> Result:
        prompt = (files("orbit.llm") / "prompts" / f"{prompt_version}.txt").read_text(
            encoding="utf-8"
        )
        output_schema = schema.model_json_schema()
        prompt += f"\nOutput schema: {json.dumps(output_schema)}"
        original = json.dumps(context)
        correction = ""
        url = f"{self.settings.ollama_base_url.rstrip('/')}/api/chat"
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(75, connect=4), transport=self.transport, trust_env=False
        ) as client:
            for _ in range(MAX_ATTEMPTS):
                usage.attempts += 1
                response = await client.post(
                    url,
                    json={
                        "model": self.model,
                        "stream": False,
                        "format": output_schema,
                        "options": {"temperature": 0, "num_predict": 8192, "num_ctx": 16384},
                        "messages": [
                            {"role": "system", "content": prompt + correction},
                            {"role": "user", "content": original},
                        ],
                    },
                )
                response.raise_for_status()
                usage.responses += 1
                try:
                    body = response.json()
                    if not isinstance(body, dict):
                        raise ValueError("Unexpected provider response.")
                    for attr, key in (
                        ("input_tokens", "prompt_eval_count"),
                        ("output_tokens", "eval_count"),
                    ):
                        count = body.get(key)
                        if type(count) is int and count >= 0:
                            setattr(usage, attr, (getattr(usage, attr) or 0) + count)
                    message = body.get("message")
                    content = message.get("content") if isinstance(message, dict) else None
                    if not isinstance(content, str) or len(content) > 80_000:
                        raise ValueError("Unexpected response content.")
                    result = schema.model_validate_json(content)
                    usage.schema_valid_responses += 1
                    validate(result)
                    return result
                except ValidationError as exc:
                    # Include only Pydantic error codes in the repair prompt.
                    problems = ", ".join(sorted({e["type"] for e in exc.errors()}))[:300]
                    correction = (
                        f"\nPrevious output violated the JSON schema ({problems})."
                        " Return a complete valid object."
                    )
                except ValueError:
                    correction = (
                        "\nCheck exact persona IDs, distinct variants, budget sums,"
                        " and approved asset references."
                    )
        raise ValueError("Repair attempts exhausted.")
