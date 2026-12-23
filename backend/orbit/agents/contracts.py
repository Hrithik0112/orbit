from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
Cents = Annotated[int, Field(strict=True, ge=0, le=100_000_000)]
Channel = Literal["email", "landing", "ad"]
CHANNELS: tuple[Channel, ...] = ("email", "landing", "ad")
Arm = Literal["A", "B"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PersonaContext(Contract):
    id: UUID
    name: Name
    description: str


class ClaimContext(Contract):
    id: UUID
    statement: str
    revision: int
    source: Name


class RetrievalNote(Contract):
    source_id: UUID
    kind: Literal["claim", "insight"]
    evidence: Text


class GenerationContext(Contract):
    campaign_name: Name
    objective: str
    budget_cents: Cents
    product_id: UUID
    product_name: Name
    product_description: str
    brand_rules: str
    personas: Annotated[list[PersonaContext], Field(min_length=2, max_length=2)]
    claims: Annotated[list[ClaimContext], Field(max_length=30)]
    retrieval: Annotated[list[RetrievalNote], Field(max_length=5)] = Field(default_factory=list)


def initial_allocations(context: GenerationContext) -> list[dict[str, object]]:
    share, remainder = divmod(context.budget_cents, 4)
    return [
        {
            "persona_id": str(persona.id),
            "A": share + (index * 2 < remainder),
            "B": share + (index * 2 + 1 < remainder),
        }
        for index, persona in enumerate(context.personas)
    ]


def planner_input(context: GenerationContext) -> dict[str, object]:
    return {**context.model_dump(mode="json"), "initial_allocations": initial_allocations(context)}


class GenerationInput(Contract):
    product_id: UUID
    persona_ids: Annotated[list[UUID], Field(min_length=2, max_length=2)]

    @model_validator(mode="after")
    def distinct_personas(self) -> "GenerationInput":
        if len(set(self.persona_ids)) != 2:
            raise ValueError("Choose two different personas.")
        return self


class Variant(Contract):
    key: Arm
    hypothesis: Text
    budget_cents: Cents


class Audience(Contract):
    persona_id: UUID
    rationale: Text
    variants: Annotated[list[Variant], Field(min_length=2, max_length=2)]


class Strategy(Contract):
    summary: Text
    success_criteria: Text
    conversion_goal: Literal["trial_signup"]
    target_conversions: Annotated[int, Field(strict=True, ge=1, le=100_000)]
    attribution_days: Annotated[int, Field(strict=True, ge=1, le=90)]
    channels: Annotated[list[Channel], Field(min_length=3, max_length=3)]
    audiences: Annotated[list[Audience], Field(min_length=2, max_length=2)]
    budget_cents: Cents


class AssetContent(Contract):
    headline: Name
    body: Text
    cta: Name
    cta_path: Literal["/trial"]
    claim_ids: Annotated[list[UUID], Field(max_length=12)]


class AssetDraft(AssetContent):
    persona_id: UUID
    variant: Arm
    channel: Channel


class AssetBatch(Contract):
    assets: Annotated[list[AssetDraft], Field(min_length=12, max_length=12)]


class OptimizationProposal(Contract):
    """Contract for future proposal generation. Applying proposals is a later phase."""

    hypothesis: Text
    expected_effect: Text
    evidence_summary: Text
    uncertainty: Text
    action: Literal["adjust_simulated_allocation"]
    persona_id: UUID
    variant: Arm
    proposed_budget_cents: Cents
    minimum_budget_cents: Cents
    maximum_budget_cents: Cents
    rollback_budget_cents: Cents

    @model_validator(mode="after")
    def within_bounds(self) -> "OptimizationProposal":
        if not self.minimum_budget_cents <= self.proposed_budget_cents <= self.maximum_budget_cents:
            raise ValueError("The proposed budget must be within the allowed range.")
        if not self.minimum_budget_cents <= self.rollback_budget_cents <= self.maximum_budget_cents:
            raise ValueError("The rollback budget must be within the allowed range.")
        return self
