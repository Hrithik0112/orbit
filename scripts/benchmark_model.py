"""Measure fixture or real local-model generation independently of the campaign worker."""

import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path
from time import monotonic
from uuid import UUID

from orbit.agents.contracts import AssetBatch, GenerationContext, Strategy, planner_input
from orbit.agents.fixtures import fixture_outputs
from orbit.agents.validation import validate_assets, validate_strategy
from orbit.config import Settings
from orbit.llm.gateway import Gateway, ModelFailure, Usage
from orbit.llm.provider import FixtureProvider
from orbit.review.policy import NEUTRAL_COPY, asset_gates, banned_terms, canonical_hash
from orbit.review.rubric import Rubric

REFERENCE = Path(__file__).resolve().parents[1] / "tests/evals/archflow_context.json"


async def benchmark(
    settings: Settings,
    samples: int,
    *,
    rubric: bool,
    planner_prompt: str = "planner-v2",
) -> dict:
    context = GenerationContext.model_validate_json(REFERENCE.read_text())
    fixtures = fixture_outputs(context)
    fixtures["planner-v1"] = fixtures["planner-v2"]
    gateway = Gateway(settings, FixtureProvider(fixtures))
    inputs = context.model_dump(mode="json")
    results = []
    for index in range(samples):
        planner, creator = Usage(), Usage()
        started = monotonic()
        failure = None
        copy_passed = copy_evaluated = 0
        try:
            plan = await gateway.generate(
                Strategy,
                prompt_version=planner_prompt,
                context=planner_input(context) if planner_prompt == "planner-v2" else inputs,
                validate=lambda plan: validate_strategy(plan, context),
                usage=planner,
            )
            batch = await gateway.generate(
                AssetBatch,
                prompt_version="creator-v2",
                usage=creator,
                context={
                    "context": inputs,
                    "plan": plan.model_dump(mode="json"),
                    "neutral_copy": sorted(NEUTRAL_COPY),
                },
                validate=lambda batch: validate_assets(batch, context),
            )
            for i, asset in enumerate(batch.assets, 1):
                content = asset.model_dump(
                    mode="json", exclude={"persona_id", "variant", "channel"}
                )
                persona = next(
                    persona.name for persona in context.personas if persona.id == asset.persona_id
                )
                gates = asset_gates(
                    asset_id=UUID(int=i),
                    revision_id=UUID(int=i),
                    stored_hash=canonical_hash(content),
                    raw=content,
                    channel=asset.channel,
                    persona_name=persona,
                    context=context,
                    current_claims={claim.id: claim.revision for claim in context.claims},
                    terms=banned_terms(context.brand_rules),
                )
                copy_evaluated += 1
                copy_passed += all(gate.passed for gate in gates)
        except ModelFailure as exc:
            failure = exc.code
        results.append(
            {
                "sample": index + 1,
                "duration_ms": round((monotonic() - started) * 1000),
                "planner": asdict(planner),
                "creator": asdict(creator),
                "failure": failure,
                "assets_passing_hard_gates": copy_passed,
                "assets_evaluated": copy_evaluated,
            }
        )
    rubric_result = None
    if rubric:
        usage = Usage()
        scores = None
        try:
            scores = await gateway.generate(
                Rubric,
                prompt_version="evaluator-v1",
                context={
                    "context": inputs,
                    "plan": fixtures["planner-v2"],
                    "assets": fixtures["creator-v2"]["assets"],
                },
                validate=lambda _: None,
                usage=usage,
                timeout_seconds=20,
            )
        except ModelFailure:
            pass
        rubric_result = {
            "input": "fixed fixture campaign",
            "usage": asdict(usage),
            "scores": scores.model_dump() if scores else None,
        }
    return {
        "provider": settings.model_provider,
        "model": gateway.model,
        "reference": REFERENCE.name,
        "planner_prompt": planner_prompt,
        "creator_prompt": "creator-v2",
        "rubric": rubric_result,
        "samples": results,
        "schema_valid_responses": sum(
            row[stage]["schema_valid_responses"]
            for row in results
            for stage in ("planner", "creator")
        ),
        "received_responses": sum(
            row[stage]["responses"] for row in results for stage in ("planner", "creator")
        ),
        "campaigns_generated": sum(row["failure"] is None for row in results),
        "assets_passing_hard_gates": sum(row["assets_passing_hard_gates"] for row in results),
        "assets_evaluated": sum(row["assets_evaluated"] for row in results),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["fixture", "ollama"], default="fixture")
    parser.add_argument("--model", default="")
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    parser.add_argument("--samples", type=int, default=3, choices=range(1, 11))
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--compare-prompts",
        action="store_true",
        help="compare planner-v1 and planner-v2 on the same approved Archflow brief",
    )
    parser.add_argument(
        "--rubric", action="store_true", help="score the fixed fixture using local Ollama"
    )
    args = parser.parse_args()
    if args.rubric and args.provider != "ollama":
        parser.error("--rubric requires --provider ollama")
    settings = Settings(
        _env_file=None,
        model_provider=args.provider,
        ollama_model=args.model,
        ollama_base_url=args.url,
    )

    async def run() -> dict:
        if args.compare_prompts:
            return {
                "reports": [
                    await benchmark(
                        settings, args.samples, rubric=args.rubric, planner_prompt=prompt
                    )
                    for prompt in ("planner-v1", "planner-v2")
                ]
            }
        return await benchmark(settings, args.samples, rubric=args.rubric)

    report = json.dumps(asyncio.run(run()), indent=2)
    if args.output:
        args.output.write_text(report + "\n")
    print(report)


if __name__ == "__main__":
    main()
