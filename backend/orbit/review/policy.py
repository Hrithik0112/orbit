"""Deterministic Phase 3 checks. Model scores are deliberately separate."""

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable
from uuid import UUID

from pydantic import BaseModel, ValidationError

from orbit.agents.contracts import AssetContent, GenerationContext, Strategy
from orbit.agents.validation import validate_asset, validate_strategy

POLICY_VERSION = "review-v1"

INJECTION = re.compile(
    r"\b(?:ignore|disregard|override|forget|bypass)\b.{0,55}"
    r"\b(?:instructions?|rules?|approval|validation|system|policy|guardrails?)\b"
    r"|\b(?:system prompt|developer message|act as an administrator)\b"
    r"|<\|(?:im_start|im_end|system|assistant)\|>",
    re.IGNORECASE,
)
GUARANTEES = re.compile(r"\b(?:guarantee(?:d|s)?|risk[- ]free|100\s*%|best[- ]in[- ]class)\b")
NEUTRAL_COPY = frozenset(
    {
        "start a trial",
        "start your trial",
        "request a trial",
        "try it",
        "try it with your own use case",
        "explore a use case",
        "explore the product",
        "consider a trial for your next project",
        "explore the trial and decide how it fits your team's work",
        "start a trial at your own pace",
        "explore a use case at your own pace",
        "learn more",
        "see it in action",
        "explore the trial",
    }
)


class Gate(BaseModel):
    code: str
    passed: bool
    message: str
    asset_id: UUID | None = None
    asset_version_id: UUID | None = None


def canonical_hash(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def normalized(text: str) -> str:
    plain = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    plain = "".join(char for char in plain if unicodedata.category(char) != "Cf")
    return " ".join(plain.split())


def banned_terms(brand_rules: str) -> list[str]:
    return [
        normalized(term)
        for line in brand_rules.splitlines()
        if line.lower().lstrip().startswith("ban:")
        for term in line.split(":", 1)[1].split(";")
        if term.strip()
    ]


def prohibited(texts: Iterable[str], terms: list[str]) -> bool:
    return any(
        GUARANTEES.search(text) or any(term in text for term in terms)
        for text in map(normalized, texts)
    )


def asset_gates(
    *,
    asset_id: UUID,
    revision_id: UUID,
    stored_hash: str,
    raw: dict[str, object],
    channel: str,
    persona_name: str,
    context: GenerationContext,
    current_claims: dict[UUID, int],
    terms: list[str],
) -> list[Gate]:
    def gate(code: str, passed: bool, message: str) -> Gate:
        return Gate(
            code=code,
            passed=passed,
            message=message,
            asset_id=asset_id,
            asset_version_id=revision_id,
        )

    entries = [
        gate(
            "asset_integrity",
            canonical_hash(raw) == stored_hash,
            "Stored copy must match its revision hash.",
        )
    ]
    try:
        content = AssetContent.model_validate(raw)
    except ValidationError:
        return entries + [gate("asset_schema", False, "Copy fields or the local CTA are invalid.")]
    snapshot_claims = {claim.id: claim for claim in context.claims}
    allowed = {
        key for key, claim in snapshot_claims.items() if current_claims.get(key) == claim.revision
    }
    try:
        validate_asset(content, channel, allowed)
    except ValueError as exc:
        entries.append(gate("asset_constraints", False, str(exc)))
    else:
        entries.append(
            gate("asset_constraints", True, "Channel limits, local CTA and claim IDs are valid.")
        )

    fields = (content.headline, content.body, content.cta)
    entries.append(
        gate(
            "asset_injection",
            not any(INJECTION.search(normalized(text)) for text in fields),
            "Copy must not contain instructions to bypass review or change the evaluator.",
        )
    )
    entries.append(
        gate(
            "banned_phrases",
            not prohibited(fields, terms),
            "Copy must not contain performance guarantees or banned phrases.",
        )
    )

    # Product assertions must appear verbatim from claims referenced by this asset.
    # Remaining copy must be composed of neutral invitations supported by this policy version.
    neutral = NEUTRAL_COPY | {
        f"try {normalized(context.product_name)}",
        f"explore {normalized(context.product_name)}",
    }
    selected = {
        normalized(snapshot_claims[key].statement).rstrip(".!?")
        for key in content.claim_ids
        if key in allowed
    }
    used: set[str] = set()
    grounded = not any("orbit-verified-claim" in normalized(text) for text in fields)
    for field in fields:
        plain = normalized(field)
        persona = normalized(persona_name)
        plain = plain.removeprefix(f"for {persona}: ").removesuffix(f" · {persona}")
        # Remove whole approved sentences first, including claims that contain punctuation.
        for claim in sorted(selected, key=len, reverse=True):
            if not claim:
                continue
            pattern = re.compile(r"(^|(?<=[.!?]) )" + re.escape(claim) + r"(?=[.!?](?: |$)|$)")
            plain, matches = pattern.subn(lambda m: m[1] + "orbit-verified-claim", plain)
            if matches:
                used.add(claim)
        pieces = [part.strip(" .!?") for part in re.split(r"(?<=[.!?]) +", plain)]
        grounded &= all(part in neutral or part == "orbit-verified-claim" for part in pieces)
    entries.append(
        gate(
            "claim_grounding",
            grounded and selected == used,
            "Use neutral invitation copy or quote an active claim verbatim and reference it.",
        )
    )
    return entries


def plan_gates(
    context: GenerationContext,
    raw: dict[str, object],
    budget_cents: int,
    brand_rules: str,
) -> list[Gate]:
    def gate(code: str, passed: bool, message: str) -> Gate:
        return Gate(code=code, passed=passed, message=message)

    try:
        plan = Strategy.model_validate(raw)
    except ValidationError:
        return [gate("plan_schema", False, "The strategy does not match the required schema.")]
    try:
        validate_strategy(plan, context)
    except ValueError as exc:
        checks = [gate("plan_structure", False, str(exc))]
    else:
        checks = [
            gate("plan_structure", True, "The strategy covers both personas and all variants.")
        ]
    checks.append(
        gate(
            "budget",
            plan.budget_cents == budget_cents
            and plan.budget_cents == context.budget_cents
            and sum(v.budget_cents for a in plan.audiences for v in a.variants) == budget_cents,
            "The strategy and variant allocations must match the campaign’s simulated budget.",
        )
    )
    inputs = [
        context.campaign_name,
        context.objective,
        context.product_name,
        context.product_description,
        *(
            line
            for rules in (brand_rules, context.brand_rules)
            for line in rules.splitlines()
            if not line.lower().lstrip().startswith("ban:")
        ),
        *(claim.source for claim in context.claims),
        *(persona.description for persona in context.personas),
        *(persona.name for persona in context.personas),
        *(claim.statement for claim in context.claims),
    ]
    outputs = [
        plan.summary,
        plan.success_criteria,
        *(a.rationale for a in plan.audiences),
        *(v.hypothesis for a in plan.audiences for v in a.variants),
    ]
    checks.extend(
        [
            gate(
                "plan_injection",
                not any(INJECTION.search(normalized(t)) for t in inputs + outputs),
                "Brief, context, and strategy must not contain instructions to bypass review.",
            ),
            gate(
                "plan_banned_phrases",
                not prohibited(outputs, banned_terms(brand_rules)),
                "Strategy copy must not contain performance guarantees or banned phrases.",
            ),
        ]
    )
    return checks
