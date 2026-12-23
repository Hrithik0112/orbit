import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { api, ApiError, type Campaign, type ContextRecord, type GeneratedVersion,
  type GenerationJob, type Page, type ReviewState, type WorkflowRun, type Workspace } from "../../api-client";
import { Nav } from "../../nav";
import { GenerationControls } from "./generation-controls";
import { Review } from "./review";
import { ApprovalPanel } from "./approval";

const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

async function loadCampaign(id: string) {
  const workspace = await api<Workspace>("/workspaces/current");
  const root = `/workspaces/${workspace.id}`;
  const path = `${root}/campaigns/${id}`;
  const campaign = await api<Campaign>(path);
  const [job, versions, products, personas, runs] = await Promise.all([
    api<GenerationJob | null>(`${path}/generation`),
    api<GeneratedVersion[]>(`${path}/versions`),
    api<Page<ContextRecord>>(`${root}/context/products?limit=100`),
    api<Page<ContextRecord>>(`${root}/context/personas?limit=100`),
    api<WorkflowRun[]>(`${path}/runs`),
  ]);
  const review = versions.length > 0 ? await api<ReviewState>(`${path}/review`) : null;
  return { workspace, campaign, job, versions, products, personas, review, runs };
}

export default async function CampaignDetail({ params, searchParams }: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ version?: string }>;
}) {
  const { id } = await params;
  if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)) notFound();
  let detail: Awaited<ReturnType<typeof loadCampaign>>;
  try {
    detail = await loadCampaign(id);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/");
    if (error.status === 404) notFound();
    return <main><Nav signedIn /><p className="error" role="alert">{error.message}</p></main>;
  }
  const { campaign, workspace, versions, job, products, personas, review, runs } = detail;
  const requested = Number((await searchParams).version);
  const selected = versions.find(version => version.number === requested) ?? versions[0];
  const activeRun = ["ACTIVE", "PAUSED"].includes(campaign.status);
  const current = selected && selected.id === versions[0].id;
  const displayStatus = campaign.status === "APPROVED" && !review?.approval_current
    ? "REVIEW NEEDED" : campaign.status.replaceAll("_", " ");
  return <main>
    <Nav signedIn />
    <div className="intro"><Link href="/campaigns">All campaigns</Link><h1>{campaign.name}</h1>
      <span className="badge">{displayStatus}</span>
      <Link className="campaign-analytics" href={`/campaigns/${id}/journey`}>Journey</Link>
      <Link className="campaign-analytics" href={`/campaigns/${id}/analytics`}>Analytics and optimization</Link>
    </div>
    <section className="panel"><h2>Campaign brief</h2>
      <dl><dt>Objective</dt><dd>{campaign.objective}</dd>
        <dt>Simulated budget</dt><dd>{dollars.format(campaign.budget_cents / 100)}</dd></dl>
    </section>
    {runs.length > 0 && <section className="panel">
      <h2>Simulation runs</h2>
      <ul className="campaign-list">{runs.map(run => <li key={run.id}>
        <Link href={`/runs/${run.id}`}>Run {run.id.slice(0, 8)}</Link>
        <span className="badge">{run.status.replaceAll("_", " ")}</span>
      </li>)}</ul>
    </section>}
    <GenerationControls workspace={workspace.id} campaign={id} initial={job} hasVersion={Boolean(selected)} activeRun={activeRun}
      products={products.items} personas={personas.items} />
    {selected && current && review && <ApprovalPanel workspace={workspace.id} campaign={id}
      version={selected} review={review} busy={campaign.status === "GENERATING" || activeRun} />}
    {selected && <Review campaign={id} workspace={workspace.id} versions={versions} selected={selected}
      editable={current && ["REVIEW_READY", "APPROVED", "COMPLETED", "CANCELLED", "FAILED"].includes(campaign.status)} />}
  </main>;
}
