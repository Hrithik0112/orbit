"""Structured advisory rubric used by Orbit and the local benchmark."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Score = Annotated[int, Field(strict=True, ge=1, le=5)]


class Rubric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relevance: Score
    brand_alignment: Score
    clarity: Score
    cta_quality: Score
    groundedness: Score
    explanation: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)
    ]
