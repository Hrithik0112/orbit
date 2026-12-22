import re
from uuid import UUID

from orbit.agents.contracts import CHANNELS, AssetBatch, AssetContent, GenerationContext, Strategy

UNSAFE_MARKUP = re.compile(r"<[^>]*>|(?:https?://|www\.|javascript:)", re.IGNORECASE)


def validate_strategy(plan: Strategy, context: GenerationContext) -> None:
    if {audience.persona_id for audience in plan.audiences} != {p.id for p in context.personas}:
        raise ValueError("The strategy must cover both selected personas.")
    if set(plan.channels) != set(CHANNELS):
        raise ValueError("The strategy must include email, landing, and ad.")
    for audience in plan.audiences:
        if {variant.key for variant in audience.variants} != {"A", "B"}:
            raise ValueError("Each persona requires exactly one A and one B variant.")
    allocated = sum(v.budget_cents for a in plan.audiences for v in a.variants)
    if plan.budget_cents != context.budget_cents or allocated != context.budget_cents:
        raise ValueError("Variant budgets must add up to the campaign's simulated budget.")


def validate_asset(content: AssetContent, channel: str, approved: set[UUID]) -> list[str]:
    if len(set(content.claim_ids)) != len(content.claim_ids):
        raise ValueError("Each claim reference may appear only once per asset.")
    if not set(content.claim_ids) <= approved:
        raise ValueError("The asset references a claim outside the approved product context.")
    if UNSAFE_MARKUP.search(" ".join([content.headline, content.body, content.cta])):
        raise ValueError(
            "Use plain text and the local trial CTA instead of markup or external URLs."
        )
    if channel == "ad" and (len(content.body) > 280 or len(content.headline) > 80):
        raise ValueError("Ad copy must fit within 80 headline and 280 body characters.")
    return [
        "Plain text and local CTA",
        "Claim references match the selected product snapshot",
        "Channel length limits",
    ]


def validate_assets(batch: AssetBatch, context: GenerationContext) -> None:
    expected = {
        (p.id, variant, ch) for p in context.personas for variant in ("A", "B") for ch in CHANNELS
    }
    if {(a.persona_id, a.variant, a.channel) for a in batch.assets} != expected:
        raise ValueError("Provide one asset for each selected persona, variant, and channel.")
    approved = {c.id for c in context.claims}
    for asset in batch.assets:
        validate_asset(asset, asset.channel, approved)
