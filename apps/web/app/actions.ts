"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { revalidatePath } from "next/cache";
import { accessCookie, api, ApiError, type Campaign, type ExperimentMetrics, type Provenance, type LaunchAuthorization, type GenerationJob, type ImportReport, type Workspace } from "./api-client";

export type FormState = { error?: string; message?: string; key?: string; report?: ImportReport; job?: GenerationJob };

const field = (form: FormData, name: string) => String(form.get(name) ?? "");
const json = (method: string, payload: object): RequestInit => ({ method, body: JSON.stringify(payload) });

function failure(error: unknown): FormState {
  if (error instanceof ApiError) return { error: error.message };
  throw error;
}

async function saveKey(key: string) {
  (await cookies()).set(accessCookie, key, { httpOnly: true, sameSite: "strict", path: "/" });
}

export async function createWorkspace(_: FormState, form: FormData): Promise<FormState> {
  try {
    const demo = form.get("demo") === "on";
    const result = await api<{ workspace: Workspace; access_key: string }>("/workspaces", json("POST", {
      name: demo ? "Archflow demo" : field(form, "name"),
      owner_name: field(form, "owner_name"), demo,
    }));
    return { key: result.access_key };
  } catch (error) { return failure(error); }
}

export async function openWorkspace(_: FormState, form: FormData): Promise<FormState> {
  try {
    const key = field(form, "access_key").trim();
    await api("/workspaces/current", {}, key);
    await saveKey(key);
  } catch (error) { return failure(error); }
  redirect("/");
}

export async function continueToWorkspace(form: FormData) {
  const key = field(form, "access_key");
  await api("/workspaces/current", {}, key);
  await saveKey(key);
  redirect("/");
}

export async function signOut() {
  (await cookies()).delete(accessCookie);
  redirect("/");
}

export async function updateWorkspace(id: string, _: FormState, form: FormData): Promise<FormState> {
  try {
    await api(`/workspaces/${id}`, json("PATCH", {
      name: field(form, "name"), brand_rules: field(form, "brand_rules"),
    }));
    revalidatePath("/");
    return { message: "Workspace saved." };
  } catch (error) { return failure(error); }
}

type ContextKind = "products" | "personas" | "claims";
export async function saveContext(
  workspace: string, kind: ContextKind, id: string | null, _: FormState, form: FormData,
): Promise<FormState> {
  try {
    const payload = kind === "claims"
      ? { product_id: field(form, "product_id"), statement: field(form, "statement"),
          source: field(form, "source"), active: form.get("active") === "on" }
      : { name: field(form, "name"), description: field(form, "description") };
    await api(`/workspaces/${workspace}/context/${kind}${id ? `/${id}` : ""}`,
      json(id ? "PATCH" : "POST", payload));
    revalidatePath("/");
    return { message: id ? "Changes saved." : "Record added." };
  } catch (error) { return failure(error); }
}

export async function removeContext(
  workspace: string, kind: ContextKind, id: string,
): Promise<FormState> {
  try {
    await api(`/workspaces/${workspace}/context/${kind}/${id}`, { method: "DELETE" });
    revalidatePath("/");
    return { message: "Record removed." };
  } catch (error) { return failure(error); }
}

export async function importContacts(workspace: string, _: FormState, form: FormData): Promise<FormState> {
  try {
    const file = form.get("file");
    if (!(file instanceof File) || file.size === 0 || file.size > 256_000) {
      return { error: "Choose a CSV file smaller than 256 KB." };
    }
    const report = await api<ImportReport>(`/workspaces/${workspace}/contacts/import`,
      json("POST", { csv: await file.text() }));
    revalidatePath("/");
    return { report };
  } catch (error) { return failure(error); }
}

export async function createCampaign(workspace: string, _: FormState, form: FormData): Promise<FormState> {
  let campaign: Campaign;
  try {
    const budget = field(form, "budget");
    if (!/^\d+(?:\.\d{1,2})?$/.test(budget) && budget !== "") {
      return { error: "Enter a nonnegative budget with up to two decimal places." };
    }
    campaign = await api<Campaign>(`/workspaces/${workspace}/campaigns`, json("POST", {
      name: field(form, "name"), objective: field(form, "objective"),
      budget_cents: Math.round(Number(budget) * 100),
    }));
  } catch (error) { return failure(error); }
  revalidatePath("/campaigns");
  redirect(`/campaigns/${campaign.id}`);
}

export async function queueGeneration(
  workspace: string, campaign: string, _: FormState, form: FormData,
): Promise<FormState> {
  const first = field(form, "first_persona");
  const second = field(form, "second_persona");
  if (first === second) return { error: "Choose two different personas." };
  try {
    const job = await api<GenerationJob>(`/workspaces/${workspace}/campaigns/${campaign}/generate`,
      json("POST", { product_id: field(form, "product_id"), persona_ids: [first, second] }));
    revalidatePath(`/campaigns/${campaign}`);
    return { job };
  } catch (error) { return failure(error); }
}

export async function updateAsset(
  workspace: string, campaign: string, asset: string, revision: number, _: FormState, form: FormData,
): Promise<FormState> {
  try {
    await api(`/workspaces/${workspace}/assets/${asset}`, json("PATCH", {
      expected_revision: revision, headline: field(form, "headline"), body: field(form, "body"),
      cta: field(form, "cta"), cta_path: "/trial", claim_ids: form.getAll("claim_id").map(String),
    }));
    revalidatePath(`/campaigns/${campaign}`);
    return { message: "Asset revision saved." };
  } catch (error) { return failure(error); }
}

export async function evaluateCampaign(
  workspace: string, campaign: string, version: string, _: FormState, form: FormData,
): Promise<FormState> {
  try {
    const rubric = form.get("include_rubric") === "on";
    await api(`/workspaces/${workspace}/campaigns/${campaign}/evaluate`,
      json("POST", { campaign_version_id: version, include_rubric: rubric }), undefined, rubric ? 30000 : 8000);
    revalidatePath(`/campaigns/${campaign}`);
    return { message: "Evaluation saved." };
  } catch (error) { return failure(error); }
}

export async function decideCampaign(
  workspace: string, campaign: string, evaluation: string, verdict: "APPROVED" | "REJECTED",
  _: FormState, form: FormData,
): Promise<FormState> {
  try {
    await api(`/workspaces/${workspace}/campaigns/${campaign}/approvals`,
      json("POST", { evaluation_id: evaluation, verdict, reason: field(form, "reason") }));
    revalidatePath(`/campaigns/${campaign}`);
    return { message: verdict === "APPROVED" ? "Snapshot approved." : "Draft rejected." };
  } catch (error) { return failure(error); }
}

export async function authorizeLaunch(workspace: string, campaign: string, approval: string): Promise<FormState> {
  let runId: string;
  try {
    const result = await api<LaunchAuthorization>(`/workspaces/${workspace}/campaigns/${campaign}/launch`, {
      ...json("POST", { approval_id: approval }),
      headers: { "Idempotency-Key": `run-${approval}` },
    });
    runId = result.run_id;
  } catch (error) { return failure(error); }
  revalidatePath(`/campaigns/${campaign}`);
  redirect(`/runs/${runId}`);
}

export async function controlRun(
  workspace: string, run: string, operation: "pause" | "resume" | "cancel",
): Promise<FormState> {
  try {
    await api(`/workspaces/${workspace}/runs/${run}/${operation}`, { method: "POST" });
    revalidatePath(`/runs/${run}`);
    return {};
  } catch (error) { return failure(error); }
}

export async function reconcileEmail(
  workspace: string, run: string, _: FormState, form: FormData,
): Promise<FormState> {
  try {
    await api(`/workspaces/${workspace}/runs/${run}/reconcile/email`, json("POST", {
      outcome: field(form, "outcome"), note: field(form, "note"),
    }));
    revalidatePath(`/runs/${run}`);
    return {};
  } catch (error) { return failure(error); }
}

function analyticsPath(campaign: string, provenance: Provenance, experiment?: string) {
  const query = new URLSearchParams({ provenance });
  if (experiment) query.set("experiment", experiment);
  return `/campaigns/${campaign}/analytics?${query}`;
}

export async function simulateExperiment(
  workspace: string, campaign: string, _: FormState, form: FormData,
): Promise<FormState> {
  let id: string;
  try {
    const payload = {
      probability_a: Number(field(form, "probability_a")) / 100,
      probability_b: Number(field(form, "probability_b")) / 100,
      seed: Number(field(form, "seed")),
      max_contacts_per_persona: Number(field(form, "max_contacts_per_persona")),
    };
    const result = await api<ExperimentMetrics>(
      `/workspaces/${workspace}/campaigns/${campaign}/experiments/simulate`, json("POST", payload),
    );
    id = result.experiment_id;
  } catch (error) { return failure(error); }
  revalidatePath(`/campaigns/${campaign}/analytics`);
  redirect(analyticsPath(campaign, "simulated", id));
}

export async function finalizeExperiment(
  workspace: string, campaign: string, experiment: string,
): Promise<FormState> {
  try {
    await api(`/workspaces/${workspace}/campaigns/${campaign}/experiments/${experiment}/finalize`, { method: "POST" });
    revalidatePath(`/campaigns/${campaign}/analytics`);
    return { message: "The fixed attribution window has been finalized." };
  } catch (error) { return failure(error); }
}

export async function proposeAllocation(
  workspace: string, campaign: string, experiment: string,
): Promise<FormState> {
  try {
    await api(`/workspaces/${workspace}/campaigns/${campaign}/optimize`, json("POST", { experiment_id: experiment }));
    revalidatePath(`/campaigns/${campaign}/analytics`);
    return { message: "The optimization assessment is available below." };
  } catch (error) { return failure(error); }
}

export async function decideAllocation(
  workspace: string, campaign: string, proposal: string, verdict: "APPROVE" | "REJECT",
  _: FormState, form: FormData,
): Promise<FormState> {
  try {
    await api(`/workspaces/${workspace}/proposals/${proposal}/decision`, json("POST", { verdict, note: field(form, "note") }));
    revalidatePath(`/campaigns/${campaign}/analytics`);
    return { message: verdict === "APPROVE" ? "Allocation change approved." : "Proposal rejected." };
  } catch (error) { return failure(error); }
}

export async function applyAllocation(workspace: string, campaign: string, proposal: string): Promise<FormState> {
  try {
    await api(`/workspaces/${workspace}/proposals/${proposal}/apply`, { method: "POST" });
    revalidatePath(`/campaigns/${campaign}`);
    revalidatePath(`/campaigns/${campaign}/analytics`);
    return { message: "New campaign version created. Review it before launching." };
  } catch (error) { return failure(error); }
}

export async function publishJourney(
  workspace: string, campaign: string, version: number, _: FormState, form: FormData,
): Promise<FormState> {
  try {
    const graph = JSON.parse(field(form, "graph"));
    const layout = JSON.parse(field(form, "layout"));
    await api(`/workspaces/${workspace}/campaigns/${campaign}/journey`,
      json("POST", { expected_version: version, graph, layout }));
  } catch (error) { return failure(error); }
  revalidatePath(`/campaigns/${campaign}`);
  revalidatePath(`/campaigns/${campaign}/journey`);
  redirect(`/campaigns/${campaign}/journey`);
}
