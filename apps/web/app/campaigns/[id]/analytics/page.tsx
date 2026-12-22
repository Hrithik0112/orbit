import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { finalizeExperiment, proposeAllocation, simulateExperiment } from "../../../actions";
import { api, ApiError, type Campaign, type CampaignInsight, type ExperimentMetrics, type ExperimentRow,
  type GeneratedVersion, type Proposal, type Provenance, type Workspace } from "../../../api-client";
import { ActionForm } from "../../../form";
import { Nav } from "../../../nav";
import { Proposals } from "./proposals";
import { provenanceLabel, Report } from "./report";

type Query = { provenance?: string; experiment?: string; segment?: string; variant?: string; since?: string; until?: string };
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const day = /^\d{4}-\d{2}-\d{2}$/;

async function load(id: string, filters: Query, provenance: Provenance) {
  const workspace = await api<Workspace>("/workspaces/current");
  const path = `/workspaces/${workspace.id}/campaigns/${id}`;
  const [campaign, experiments, versions, proposals, insights] = await Promise.all([
    api<Campaign>(path), api<ExperimentRow[]>(`${path}/experiments`),
    api<GeneratedVersion[]>(`${path}/versions`), api<Proposal[]>(`${path}/proposals`),
    api<CampaignInsight[]>(`/workspaces/${workspace.id}/insights?campaign_id=${id}`),
  ]);
  const choices = experiments.filter(experiment => experiment.provenance === provenance);
  const selected = choices.find(experiment => experiment.id === filters.experiment) ?? choices[0];
  const query = new URLSearchParams({ provenance });
  if (selected) query.set("experiment_id", selected.id);
  if (filters.segment && filters.segment.length <= 120) query.set("segment", filters.segment);
  if (filters.variant === "A" || filters.variant === "B") query.set("variant", filters.variant);
  for (const key of ["since", "until"] as const) {
    const value = filters[key];
    if (value && day.test(value)) query.set(key, `${value}T00:00:00Z`);
  }
  const data = await api<ExperimentMetrics | null>(`${path}/analytics?${query}`);
  return { workspace, campaign, choices, selected, data, versions, proposals, insights };
}

export default async function AnalyticsPage({ params, searchParams }: {
  params: Promise<{ id: string }>;
  searchParams: Promise<Query>;
}) {
  const { id } = await params;
  if (!uuid.test(id)) notFound();
  const filters = await searchParams;
  const mode: Provenance = filters.provenance === "simulated" ? "simulated" : "observed_local";
  let detail: Awaited<ReturnType<typeof load>>;
  try {
    detail = await load(id, filters, mode);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/");
    if (error.status === 404) notFound();
    return <main><Nav signedIn /><p className="error" role="alert">{error.message}</p>
      <Link href={`/campaigns/${id}/analytics`}>Reset analytics filters</Link></main>;
  }
  const { workspace, campaign, choices, selected, data, versions, proposals, insights } = detail;
  const latest = versions[0];
  const selectedVersion = versions.find(version => version.id === selected?.campaign_version_id);
  const baseline = proposals.find(proposal => proposal.applied_version_id === latest?.id)?.evidence.configuration;
  const currentSimulation = mode === "simulated" && selected?.campaign_version_id === latest?.id
    ? data?.configuration : null;
  const defaults = baseline ?? currentSimulation;
  const filtersApplied = Boolean(filters.segment || filters.variant || filters.since || filters.until);
  const completeWindow = selected?.can_finalize;
  return <main>
    <Nav signedIn />
    <div className="intro">
      <Link href={`/campaigns/${id}`}>{campaign.name}</Link>
      <h1>Campaign analytics</h1>
    </div>
    <section className="panel">
      <nav aria-label="Event provenance">
        {(["observed_local", "simulated"] as const).map(provenance => <Link key={provenance}
          href={`?provenance=${provenance}`} aria-current={provenance === mode ? "page" : undefined}>
          {provenanceLabel(provenance)}
        </Link>)}
      </nav>
      {choices.length > 0 && <form method="get">
        <input type="hidden" name="provenance" value={mode} />
        <div className="analytics-filters">
          <label>Experiment<select name="experiment" defaultValue={selected?.id}>
            {choices.map(row => <option key={row.id} value={row.id}>
              {versions.find(version => version.id === row.campaign_version_id)?.number
                ? `Version ${versions.find(version => version.id === row.campaign_version_id)?.number} · ` : ""}
              {row.id.slice(0, 8)}
            </option>)}
          </select></label>
          <label>Audience<select name="segment" defaultValue={filters.segment ?? ""}>
            <option value="">All audiences</option>
            {selectedVersion?.personas.map(persona => <option key={persona.id}>{persona.name}</option>)}
          </select></label>
          <label>Variant<select name="variant" defaultValue={filters.variant ?? ""}>
            <option value="">Both arms</option><option>A</option><option>B</option>
          </select></label>
          <label>From (UTC)<input type="date" name="since" defaultValue={filters.since} /></label>
          <label>Before (UTC)<input type="date" name="until" defaultValue={filters.until} /></label>
        </div>
        <button>Filter results</button>
      </form>}
      {!data && <p className="muted">{mode === "simulated" ? "Run a synthetic experiment to populate this view." :
        "Launch an approved campaign to collect local events."}</p>}
    </section>
    {data && <Report data={data} />}
    {completeWindow && data && <section className="panel">
      <ActionForm action={finalizeExperiment.bind(null, workspace.id, id, data.experiment_id)} label="Finalize attribution window" />
    </section>}
    {data && selected?.campaign_version_id === latest?.id && !filtersApplied && <section className="panel">
      <ActionForm action={proposeAllocation.bind(null, workspace.id, id, data.experiment_id)} label="Assess optimization" />
    </section>}
    {latest && mode === "simulated" && <section className="panel">
      <h2>Simulate version {latest.number}</h2>
      <p>Configure trial signup probabilities for a seeded synthetic cohort.</p>
      {baseline && <p className="muted">The follow-up uses the same settings as the baseline.</p>}
      <ActionForm action={simulateExperiment.bind(null, workspace.id, id)} label="Run synthetic experiment">
        <div className="analytics-filters">
          <label>Signup probability A (%)<input name="probability_a" type="number" min={0} max={100} step="0.01"
            defaultValue={100 * (defaults?.probability_a ?? 0.12)} readOnly={Boolean(baseline)} required /></label>
          <label>Signup probability B (%)<input name="probability_b" type="number" min={0} max={100} step="0.01"
            defaultValue={100 * (defaults?.probability_b ?? 0.38)} readOnly={Boolean(baseline)} required /></label>
          <label>Seed<input name="seed" type="number" min={0} max={2147483647}
            defaultValue={defaults?.seed ?? 42} readOnly={Boolean(baseline)} required /></label>
          <label>Contact cap per audience<input name="max_contacts_per_persona" type="number" min={2} max={250}
            defaultValue={defaults?.max_contacts_per_persona ?? 100} readOnly={Boolean(baseline)} required /></label>
        </div>
      </ActionForm>
    </section>}
    <Proposals workspace={workspace.id} campaign={id} latest={latest?.id} proposals={proposals} insights={insights} />
  </main>;
}
