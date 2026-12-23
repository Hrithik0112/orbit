import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { controlRun, reconcileEmail } from "../../actions";
import { api, ApiError, type RunDetails, type Workspace } from "../../api-client";
import { ActionForm } from "../../form";
import { Nav } from "../../nav";
import { LiveRun } from "./live";
import { defaultLayout, WorkflowCanvas } from "../../workflow-canvas";

const stepNames: Record<string, string> = {
  approval: "Verify approval", landing: "Publish local landing pages", ads: "Simulate ad impressions",
  wait: "Wait before email", email: "Send Mailpit emails", converted: "Wait for a test signup",
  crm: "Record a simulated CRM lead", end: "Finish",
};
const formatTime = new Intl.DateTimeFormat("en", { dateStyle: "short", timeStyle: "medium", timeZone: "UTC" });
function time(value: string) {
  return formatTime.format(new Date(/[Z+-]\d*:?\d*$/.test(value.slice(10)) ? value : `${value}Z`));
}

export default async function RunPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)) notFound();
  let workspace: Workspace;
  let run: RunDetails;
  try {
    workspace = await api<Workspace>("/workspaces/current");
    run = await api<RunDetails>(`/workspaces/${workspace.id}/runs/${id}`);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/");
    if (error.status === 404) notFound();
    return <main><Nav signedIn /><p className="error" role="alert">{error.message}</p></main>;
  }

  const mailpitPort = Number(process.env.MAILPIT_PUBLIC_PORT ?? 8025);
  const ended = ["SUCCEEDED", "FAILED", "CANCELLED"].includes(run.status);
  const canPause = ["QUEUED", "RUNNING", "WAITING_EVENT", "WAITING_TIME"].includes(run.status);
  return <main>
    <Nav signedIn />
    <LiveRun id={id} cursor={run.event_cursor} active={!ended} />
    <div className="intro">
      <Link href={`/campaigns/${run.campaign_id}`}>Campaign</Link>
      <h1>Run {run.id.slice(0, 8)}</h1>
      <span className="badge" role="status">{run.status.replaceAll("_", " ")}</span>
      {run.error && <p className="error" role="alert">{run.error}</p>}
    </div>
    <section className="panel">
      <h2>Local workflow</h2>
      <WorkflowCanvas key={run.event_cursor} graph={run.graph} layout={run.layout ?? defaultLayout}
        statuses={Object.fromEntries(run.steps.map(step => [step.node_key, step.status]))} />
      <div className="run-controls">
        {canPause && <ActionForm action={controlRun.bind(null, workspace.id, id, "pause")} label="Pause" />}
        {run.status === "PAUSED" && <ActionForm action={controlRun.bind(null, workspace.id, id, "resume")} label="Resume" />}
        {!ended && <ActionForm action={controlRun.bind(null, workspace.id, id, "cancel")}
          label="Cancel run" confirm="Cancel remaining workflow actions?" />}
      </div>
      <div className="table-scroll"><table>
        <thead><tr><th scope="col">Step</th><th scope="col">Status</th><th scope="col">Due (UTC)</th></tr></thead>
        <tbody>{run.steps.map(step => <tr key={step.node_key}>
          <td>{stepNames[step.node_key] ?? step.node_key}</td>
          <td>{step.status.replaceAll("_", " ")}{step.error && <div className="muted">{step.error}</div>}</td>
          <td>{step.due_at ? time(step.due_at) : "—"}</td>
        </tr>)}</tbody>
      </table></div>
      {run.landing_links.length > 0 && <p>Test signup pages · {run.landing_links.map((link, index) =>
        <a key={link} href={link}>Open page {index + 1} </a>)}</p>}
      <p><a href={`http://127.0.0.1:${mailpitPort}/`}>Open Mailpit inbox</a></p>
    </section>
    {run.uncertain_message_id && <section className="panel">
      <h2>Review uncertain email</h2>
      <p>Check Mailpit for this message ID before confirming the outcome.</p>
      <code className="access-key">{run.uncertain_message_id}</code>
      <ActionForm action={reconcileEmail.bind(null, workspace.id, id)} label="Record Mailpit outcome">
        <label>Outcome<select name="outcome" defaultValue="" required>
          <option value="" disabled>Choose an outcome</option>
          <option value="delivered">Found in Mailpit</option>
          <option value="not_delivered">Verified absent from Mailpit</option>
        </select></label>
        <label>Review note<textarea name="note" required maxLength={500} /></label>
      </ActionForm>
    </section>}
    <section className="panel">
      <h2>Run timeline</h2>
      <ol className="timeline">{[...run.events].reverse().map(event => <li key={event.sequence}>
        <strong>{event.detail}</strong><br />
        <span className="muted">{event.step_key ? `${stepNames[event.step_key]} · ` : ""}{time(event.created_at)} UTC</span>
      </li>)}</ol>
    </section>
  </main>;
}
