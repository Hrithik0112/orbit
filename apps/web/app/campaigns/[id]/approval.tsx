import { authorizeLaunch, decideCampaign, evaluateCampaign } from "../../actions";
import type { GeneratedVersion, ReviewState } from "../../api-client";
import { ActionForm } from "../../form";

export function ApprovalPanel({ workspace, campaign, version, review, busy }: {
  workspace: string;
  campaign: string;
  version: GeneratedVersion;
  review: ReviewState;
  busy: boolean;
}) {
  const result = review.evaluation;
  const decision = review.decision;
  const failed = result?.gates.filter(gate => !gate.passed) ?? [];
  const canDecide = !busy && Boolean(result) && review.evaluation_current && !review.evaluation_decided;
  const current = review.evaluation_current;
  const personas = new Map(version.personas.map(persona => [persona.id, persona.name]));
  const assets = new Map(version.assets.map(asset => [asset.id, asset]));

  return <section className="panel">
    <h2>Evaluation and approval</h2>
    {busy ? <p className="muted">Evaluation is available when generation finishes.</p> :
      <ActionForm action={evaluateCampaign.bind(null, workspace, campaign, version.id)}
        label={result ? "Re-evaluate current revisions" : "Evaluate draft"}>
        {review.rubric_available && <label className="check">
          <input name="include_rubric" type="checkbox" /> Include a subjective Ollama rubric
        </label>}
      </ActionForm>}
    {!result && <p className="muted">Evaluate the plan and asset revisions before making a decision.</p>}
    {result && <div className="review-result">
      <p role="status" className={current && result.passed ? "muted" : "error"}>
        {current ? (result.passed ? "All hard gates passed." : `${failed.length} hard gates failed.`)
          : "The draft or its policy changed after this evaluation."}
      </p>
      <details open={current && failed.length > 0}>
        <summary>Gate results</summary>
        <ul>{[...result.gates].sort((a, b) => Number(a.passed) - Number(b.passed)).map(gate => {
          const asset = gate.asset_id ? assets.get(gate.asset_id) : null;
          return <li key={`${gate.asset_id ?? "plan"}-${gate.code}`}>
            <strong>{gate.passed ? "Pass" : "Fail"}</strong>{asset
              ? ` · ${personas.get(asset.persona_id)} · ${asset.channel} ${asset.variant}` : " · Plan"}
            { ` · ${gate.message}`}
          </li>;
        })}</ul>
      </details>
      {result.rubric && <details>
        <summary>Subjective rubric · {result.rubric.model}</summary>
        {result.rubric.scores ? <>
          <p>{result.rubric.scores.explanation}</p>
          <ul>{Object.entries(result.rubric.scores).filter(([key]) => key !== "explanation").map(([key, value]) =>
            <li key={key}>{key.replaceAll("_", " ")} · {value}/5</li>)}</ul>
        </> : <p>Rubric {result.rubric.outcome}. The hard gate results are still available.</p>}
      </details>}
    </div>}
    {decision && <p>
      {review.approval_current ? "Approved snapshot." :
        decision.verdict === "REJECTED" ? "Most recent decision: rejected." : "The previous approval is no longer current."}
      {decision.reason && ` ${decision.reason}`}
    </p>}
    {canDecide && result && <div className="columns">
      {result.passed && <details><summary>Approve this snapshot</summary>
        <ActionForm action={decideCampaign.bind(null, workspace, campaign, result.id, "APPROVED")}
          label="Approve plan and assets">
          <label>Review note (optional)<textarea name="reason" maxLength={1000} /></label>
        </ActionForm>
      </details>}
      <details><summary>Reject this snapshot</summary>
        <ActionForm action={decideCampaign.bind(null, workspace, campaign, result.id, "REJECTED")} label="Reject draft">
          <label>Reason<textarea name="reason" maxLength={1000} required /></label>
        </ActionForm>
      </details>
    </div>}
    {review.approval_current && decision && <div className="review-result">
      <ActionForm action={authorizeLaunch.bind(null, workspace, campaign, decision.id)}
        label="Authorize simulation launch" confirm="Record a launch authorization for this approved snapshot?" />
      <p className="muted">This records the authorization. The workflow runner is part of Phase 4.</p>
    </div>}
  </section>;
}
