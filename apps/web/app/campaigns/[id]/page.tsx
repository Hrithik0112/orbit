import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { api, ApiError, type Campaign, type Workspace } from "../../api-client";
import { Nav } from "../../nav";

const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

export default async function CampaignDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)) notFound();
  let campaign: Campaign;
  try {
    const workspace = await api<Workspace>("/workspaces/current");
    campaign = await api<Campaign>(`/workspaces/${workspace.id}/campaigns/${id}`);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/");
    if (error.status === 404) notFound();
    return <main><Nav signedIn /><p className="error" role="alert">{error.message}</p></main>;
  }
    return <main>
      <Nav signedIn />
      <div className="intro"><Link href="/campaigns">All campaigns</Link><h1>{campaign.name}</h1>
        <span className="badge">{campaign.status}</span>
      </div>
      <section className="panel"><h2>Campaign brief</h2>
        <dl><dt>Objective</dt><dd>{campaign.objective}</dd>
          <dt>Simulated budget</dt><dd>{dollars.format(campaign.budget_cents / 100)}</dd></dl>
      </section>
    </main>;
}
