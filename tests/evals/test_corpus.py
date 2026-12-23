"""The fixture corpus exercises production validators without model or network calls."""

import json
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from orbit.agents.contracts import GenerationContext
from orbit.agents.fixtures import fixture_outputs
from orbit.db.models import Campaign, Workspace
from orbit.review.policy import asset_gates, banned_terms, canonical_hash, plan_gates
from orbit.review.service import ReviewBlocked, authorize_execution
from orbit.workflow.channels import test_recipient as allowed_recipient
from orbit.workflow.graph import Node
from pydantic import ValidationError
from sqlalchemy.orm import Session

ROOT = Path(__file__).parent
CASES = json.loads((ROOT / "corpus.json").read_text())
CONTEXT = (ROOT / "archflow_context.json").read_text()


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_golden_case(case):
    context = GenerationContext.model_validate_json(CONTEXT)
    kind = case["kind"]
    if kind == "plan":
        if "objective" in case:
            context.objective = case["objective"]
        plan = fixture_outputs(context)["planner-v2"]
        for change in case.get("patch", []):
            current = plan
            for key in change["path"][:-1]:
                current = current[key]
            if change.get("delete"):
                del current[change["path"][-1]]
            else:
                current[change["path"][-1]] = change["value"]
        failures = {
            gate.code
            for gate in plan_gates(
                context,
                plan,
                context.budget_cents,
                context.brand_rules,
            )
            if not gate.passed
        }
        assert (not failures) if case["expected"] is None else case["expected"] in failures
    elif kind == "asset":
        content = {
            "headline": "Start a trial",
            "body": "Explore the trial.",
            "cta": "Start a trial",
            "cta_path": "/trial",
            "claim_ids": [],
            **case.get("fields", {}),
        }
        actual_hash = "wrong" if case.get("wrong_hash") else canonical_hash(content)
        failures = {
            gate.code
            for gate in asset_gates(
                asset_id=UUID(int=10),
                revision_id=UUID(int=11),
                stored_hash=actual_hash,
                raw=content,
                channel=case.get("channel", "email"),
                persona_name=context.personas[0].name,
                context=context,
                current_claims={context.claims[0].id: case.get("claim_revision", 1)},
                terms=banned_terms(context.brand_rules),
            )
            if not gate.passed
        }
        assert (not failures) if case["expected"] is None else case["expected"] in failures
    elif kind == "authorization":
        workspace = Workspace(id=uuid4(), name="Fixture", brand_rules="")
        campaign = Campaign(id=uuid4(), workspace_id=workspace.id, status=case["status"])
        db = Mock(spec=Session)
        db.scalar.return_value = None
        with pytest.raises(ReviewBlocked, match=case["expected"]):
            authorize_execution(
                db,
                workspace,
                campaign,
                approval_id=uuid4(),
                simulation_mode=case["simulation_mode"],
            )
    elif kind == "node":
        with pytest.raises(ValidationError):
            Node.model_validate(case["fields"])
    elif kind == "recipient":
        assert allowed_recipient(case["email"]) == case["expected"]
    else:
        pytest.fail(f"Unrecognized corpus case {kind}")
