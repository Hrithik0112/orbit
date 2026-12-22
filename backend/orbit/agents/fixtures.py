import re

from orbit.agents.contracts import CHANNELS, GenerationContext
from orbit.agents.validation import UNSAFE_MARKUP


def fixture_outputs(context: GenerationContext) -> dict[str, dict[str, object]]:
    """Deterministic, neutral copy grounded in inputs for a local demo without an LLM."""
    personas = context.personas
    budgets = [context.budget_cents // 4 + (i < context.budget_cents % 4) for i in range(4)]
    target = re.search(
        r"\b([1-9][0-9]{0,4})\s+(?:qualified\s+)?(?:trial|sign)", context.objective, re.I
    )
    horizon = re.search(r"\b([1-9][0-9]?)\s*[- ]day", context.objective, re.I)
    count = int(target[1]) if target else 20
    days = min(90, int(horizon[1])) if horizon else 30
    hypotheses = ["A direct invitation drives sign-ups.", "A use-case prompt drives sign-ups."]
    plan = {
        "summary": "Compare direct invitations and use-case prompts for two audiences.",
        "success_criteria": f"Record {count} unique trial sign-ups within {days} days.",
        "conversion_goal": "trial_signup",
        "target_conversions": count,
        "attribution_days": days,
        "channels": list(CHANNELS),
        "budget_cents": context.budget_cents,
        "audiences": [
            {
                "persona_id": str(persona.id),
                "rationale": f"Use language relevant to {persona.name}.",
                "variants": [
                    {"key": key, "hypothesis": hypotheses[j], "budget_cents": budgets[2 * i + j]}
                    for j, key in enumerate(("A", "B"))
                ],
            }
            for i, persona in enumerate(personas)
        ],
    }
    intros = {
        "email": "Consider a trial for your next project.",
        "landing": "Explore the trial and decide how it fits your team's work.",
        "ad": "Try it with your own use case.",
    }
    claim = next(
        (
            claim
            for claim in context.claims
            if len(claim.statement) <= 900 and not UNSAFE_MARKUP.search(claim.statement)
        ),
        None,
    )
    assets: list[dict[str, object]] = []
    for persona in personas:
        for variant in ("A", "B"):
            for channel in CHANNELS:
                invitation = "Start a trial" if variant == "A" else "Explore a use case"
                body = f"For {persona.name}: {intros[channel]} {invitation} at your own pace."
                referenced = claim if channel == "landing" else None
                if referenced:
                    body = f"{body} {referenced.statement}"
                assets.append(
                    {
                        "persona_id": str(persona.id),
                        "channel": channel,
                        "variant": variant,
                        "headline": f"{invitation} · {persona.name}"[
                            : 80 if channel == "ad" else 120
                        ],
                        "body": body,
                        "cta": invitation,
                        "cta_path": "/trial",
                        "claim_ids": [str(referenced.id)] if referenced else [],
                    }
                )
    return {"planner-v1": plan, "creator-v1": {"assets": assets}}
