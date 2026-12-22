from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from orbit.agents.contracts import Arm, Cents

Provenance = Literal["observed_local", "simulated"]
MinimumPerArm = 20


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SimulationInput(Input):
    probability_a: Annotated[float, Field(ge=0, le=1)] = 0.12
    probability_b: Annotated[float, Field(ge=0, le=1)] = 0.38
    seed: Annotated[int, Field(strict=True, ge=0, le=2**31 - 1)] = 42
    max_contacts_per_persona: Annotated[int, Field(strict=True, ge=2, le=250)] = 100

    @field_validator("probability_a", "probability_b")
    @classmethod
    def preserve_basis_points(cls, value: float) -> float:
        return round(value, 4)


class Allocation(BaseModel):
    persona_id: UUID
    segment: str
    variant: Arm
    budget_cents: Cents


class ArmMetrics(BaseModel):
    variant: Arm
    assigned: int
    simulated_impressions: int
    emails: int
    clicked: int
    visited: int
    converted: int
    conversion_rate: float | None
    simulated_spend_cents: int
    allocation_cents: int


class Comparison(BaseModel):
    status: Literal["COLLECTING", "INSUFFICIENT_SAMPLE", "EXPLORATORY", "INCONCLUSIVE", "WINNER"]
    explanation: str
    difference_b_minus_a: float | None = None
    confidence_interval: tuple[float, float] | None = None
    p_value: float | None = None
    winner: Arm | None = None


class Metrics(BaseModel):
    experiment_id: UUID
    provenance: Provenance
    metric: str
    hypothesis: str
    starts_at: datetime
    ends_at: datetime
    closed: bool
    min_per_arm: int
    arms: list[ArmMetrics]
    comparison: Comparison
    configuration: SimulationInput | None = None


class ProposalInput(Input):
    experiment_id: UUID


class ProposalDecision(Input):
    verdict: Literal["APPROVE", "REJECT"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""
