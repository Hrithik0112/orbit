"""Typed fixture provider for deterministic generation."""

from copy import deepcopy
from typing import Protocol, TypeVar

from pydantic import BaseModel

Result = TypeVar("Result", bound=BaseModel)


class Provider(Protocol):
    async def generate(
        self, schema: type[Result], *, prompt_version: str, context: dict[str, object]
    ) -> Result: ...


class FixtureProvider:
    def __init__(self, fixtures: dict[str, dict[str, object]]) -> None:
        self._fixtures = deepcopy(fixtures)

    async def generate(
        self, schema: type[Result], *, prompt_version: str, context: dict[str, object]
    ) -> Result:
        # Fixture payloads are validated using the same schema as live provider results.
        if prompt_version not in self._fixtures:
            raise ValueError(f"Unknown fixture prompt version: {prompt_version}")
        return schema.model_validate(deepcopy(self._fixtures[prompt_version]))
