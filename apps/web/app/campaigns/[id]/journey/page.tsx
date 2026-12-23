import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { api, ApiError, type Campaign, type Journey, type Workspace } from "../../../api-client";
import { Nav } from "../../../nav";
import { JourneyEditor } from "./editor";

async function load(id: string, version?: string) {
  const workspace = await api<Workspace>("/workspaces/current");
  const path = `/workspaces/${workspace.id}/campaigns/${id}`;
  const [campaign, journey] = await Promise.all([
    api<Campaign>(path), api<Journey>(`${path}/journey${version && /^\d+$/.test(version) ? `?version=${version}` : ""}`),
  ]);
  return { workspace, campaign, journey };
}

export default async function JourneyPage({ params, searchParams }: {
  params: Promise<{ id: string }>; searchParams: Promise<{ version?: string }>;
}) {
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/i.test(id)) notFound();
  let data: Awaited<ReturnType<typeof load>>;
  try {
    data = await load(id, (await searchParams).version);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/");
    if (error.status === 404) notFound();
    return <main><Nav signedIn /><p role="alert">{error.message}</p></main>;
  }
  const { workspace, campaign, journey } = data;
  const latest = journey.history[0] ?? 0;
  const readOnly = journey.number !== latest || ["ACTIVE", "PAUSED", "GENERATING"].includes(campaign.status);
  return <main>
    <Nav signedIn />
    <div className="intro">
      <Link href={`/campaigns/${id}`}>{campaign.name}</Link>
      <h1>Campaign journey</h1>
      <p>{journey.number === 0 ? "Default local trial workflow" : `Published version ${journey.number}`}</p>
      {readOnly && <p>This version is read-only.</p>}
    </div>
    {journey.history.length > 0 && <nav className="panel" aria-label="Workflow versions">
      {[...journey.history, 0].map(number => <Link key={number}
        aria-current={number === journey.number ? "page" : undefined}
        href={number === latest ? `/campaigns/${id}/journey` : `?version=${number}`}>
        {number === 0 ? "Default" : `v${number}`}</Link>)}
    </nav>}
    <JourneyEditor key={journey.number} workspace={workspace.id} campaign={id} journey={journey} readOnly={readOnly} />
  </main>;
}
