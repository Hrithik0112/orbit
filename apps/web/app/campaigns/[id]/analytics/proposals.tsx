import { applyAllocation, decideAllocation } from "../../../actions";
import type { CampaignInsight, Proposal } from "../../../api-client";
import { ActionForm } from "../../../form";
import { money, provenanceLabel, rate } from "./report";

export function Proposals({ workspace, campaign, latest, proposals, insights }: {
  workspace: string;
  campaign: string;
  latest?: string;
  proposals: Proposal[];
  insights: CampaignInsight[];
}) {
  return <section className="panel" id="optimization">
    <h2>Optimization</h2>
    {proposals.length === 0 && <p className="muted">Assess a full experiment to see whether it supports a budget change.</p>}
    {proposals.map(proposal => {
      const insight = insights.find(row => row.proposal_id === proposal.id);
      const current = proposal.base_version_id === latest;
      return <details key={proposal.id} open={proposal === proposals[0]}>
        <summary>{provenanceLabel(proposal.evidence.provenance)} · {proposal.status.replaceAll("_", " ").toLowerCase()}</summary>
        <p>{proposal.change.reason}</p>
        <p>{proposal.change.expected_effect}</p>
        {proposal.status !== "INSUFFICIENT_EVIDENCE" && <div className="table-scroll"><table>
          <thead><tr><th scope="col">Audience</th><th scope="col">Variant</th><th scope="col">Before</th><th scope="col">Proposed</th></tr></thead>
          <tbody>{proposal.change.before.map((arm, index) => <tr key={`${arm.persona_id}-${arm.variant}`}>
            <td>{arm.segment}</td><td>{arm.variant}</td><td>{money(arm.budget_cents)}</td>
            <td>{money(proposal.change.after[index].budget_cents)}</td>
          </tr>)}</tbody>
        </table></div>}
        <p className="muted">{proposal.evidence.arms.map(arm =>
          `${arm.variant}: ${arm.converted}/${arm.assigned} signups`).join(" · ")}. {proposal.change.uncertainty}</p>
        {proposal.decision_note && <p>Review note: {proposal.decision_note}</p>}
        {!current && ["PROPOSED", "APPROVED"].includes(proposal.status) &&
          <p className="muted">This proposal belongs to an earlier campaign version.</p>}
        {current && proposal.status === "PROPOSED" && <div className="columns">
          <ActionForm action={decideAllocation.bind(null, workspace, campaign, proposal.id, "APPROVE")}
            label="Approve allocation change" confirm="Approve this simulated allocation change?" />
          <ActionForm action={decideAllocation.bind(null, workspace, campaign, proposal.id, "REJECT")} label="Reject proposal">
            <label>Reason<textarea name="note" required maxLength={1000} /></label>
          </ActionForm>
        </div>}
        {current && proposal.status === "APPROVED" &&
          <ActionForm action={applyAllocation.bind(null, workspace, campaign, proposal.id)}
            label="Apply to new campaign version" confirm="Create a new campaign version with this allocation?" />}
        {proposal.status === "APPLIED" && <p>Evaluate and approve the new campaign version before launching it.
          Run the same type of experiment on the new version to record follow-up results.</p>}
        {insight && <div className="review-result">
          <h3>Recorded follow-up</h3>
          <ul>{insight.evidence.after.arms.map(arm => {
            const previous = insight.evidence.before.arms.find(row => row.variant === arm.variant);
            return <li key={arm.variant}>Variant {arm.variant}: {rate(previous?.conversion_rate ?? null)} → {rate(arm.conversion_rate)}</li>;
          })}</ul>
          <p>{insight.limitations}</p>
        </div>}
      </details>;
    })}
  </section>;
}
