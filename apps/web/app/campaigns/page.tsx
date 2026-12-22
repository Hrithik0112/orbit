import Link from "next/link";
import { redirect } from "next/navigation";
import { createCampaign } from "../actions";
import { api, ApiError, offsetOf, type Campaign, type Page, type Workspace } from "../api-client";
import { ActionForm } from "../form";
import { Nav, Pager } from "../nav";

export default async function Campaigns({ searchParams }: { searchParams: Promise<{ offset?: string }> }) {
  const offset = offsetOf((await searchParams).offset);
  let workspace: Workspace;
  let campaigns: Page<Campaign>;
  try {
    workspace = await api<Workspace>("/workspaces/current");
    campaigns = await api<Page<Campaign>>(`/workspaces/${workspace.id}/campaigns?offset=${offset}`);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/");
    return <main><Nav signedIn /><p className="error" role="alert">{error.message}</p></main>;
  }
    return <main>
      <Nav signedIn />
      <div className="intro"><h1>Campaigns</h1><p>{workspace.name}</p></div>
      <div className="columns">
        <section className="panel">
          <h2>Campaign drafts</h2>
          {campaigns.total === 0 && <p className="muted">No campaigns yet. Start with a brief.</p>}
          <ul className="campaign-list">{campaigns.items.map(campaign => <li key={campaign.id}>
            <Link href={`/campaigns/${campaign.id}`}>{campaign.name}</Link>
            <span className="badge">{campaign.status}</span>
          </li>)}</ul>
          <Pager offset={offset} total={campaigns.total} href={next => `/campaigns?offset=${next}`} />
        </section>
        <section className="panel">
          <h2>Create a campaign</h2>
          <ActionForm action={createCampaign.bind(null, workspace.id)} label="Create draft">
            <label>Name<input name="name" maxLength={120} required /></label>
            <label>Objective<textarea name="objective" maxLength={4000} required /></label>
            <label>Simulated budget (USD)<input name="budget" type="number" min={0} max={1000000} step="0.01" /></label>
          </ActionForm>
        </section>
      </div>
    </main>;
}
