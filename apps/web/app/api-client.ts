import { cookies } from "next/headers";

export const accessCookie = "orbit_workspace";
const base = process.env.API_BASE_URL ?? "http://127.0.0.1:8000";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, options: RequestInit = {}, accessKey?: string, timeoutMs = 8000): Promise<T> {
  const token = accessKey ?? (await cookies()).get(accessCookie)?.value;
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body) headers.set("Content-Type", "application/json");
  let response: Response;
  try {
    response = await fetch(`${base}/api/v1${path}`, {
      ...options, headers, cache: "no-store", signal: AbortSignal.timeout(timeoutMs),
    });
  } catch {
    throw new ApiError(503, "Orbit’s API is unavailable. Check that the local services are running.");
  }
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new ApiError(response.status, error?.message ?? "The request could not be completed.");
  }
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export type Workspace = { id: string; name: string; brand_rules: string };
export type ContextRecord = { id: string; name: string; description: string };
export type Claim = { id: string; product_id: string; statement: string; source: string; active: boolean; revision: number };
export type Contact = { id: string; name: string; email: string; segment: string; synthetic: boolean };
export type Campaign = { id: string; name: string; objective: string; budget_cents: number; status: string };
export type Page<T> = { items: T[]; total: number };
export type ImportReport = { imported: number; duplicates: number; errors: { row: number; message: string }[] };

export function offsetOf(value: string | string[] | undefined) {
  const n = Number(value);
  return Number.isSafeInteger(n) && n > 0 && n <= 2_000_000_000 ? n : 0;
}

export type GenerationJob = {
  id: string;
  status: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED";
  stage: string;
  sequence: number;
  error_code: string | null;
  error_message: string | null;
};

export type AssetRevision = {
  number: number;
  content: { headline: string; body: string; cta: string; cta_path: string; claim_ids: string[] };
  checks: string[];
  content_hash: string;
};

export type GeneratedVersion = {
  id: string;
  number: number;
  product_name: string;
  personas: { id: string; name: string }[];
  claims: { id: string; statement: string; revision: number; source: string }[];
  plan: {
    summary: string;
    success_criteria: string;
    target_conversions: number;
    attribution_days: number;
    audiences: {
      persona_id: string;
      rationale: string;
      variants: { key: string; hypothesis: string; budget_cents: number }[];
    }[];
  };
  assets: { id: string; persona_id: string; variant: string; channel: string; revision: AssetRevision }[];
};

export type ReviewState = {
  snapshot_hash: string;
  evaluation_current: boolean;
  approval_current: boolean;
  evaluation_decided: boolean;
  rubric_available: boolean;
  evaluation: {
    id: string;
    passed: boolean;
    snapshot_hash: string;
    gates: { code: string; passed: boolean; message: string; asset_id: string | null }[];
    rubric: {
      model: string;
      outcome: string;
      scores: { relevance: number; brand_alignment: number; clarity: number;
        cta_quality: number; groundedness: number; explanation: string } | null;
    } | null;
  } | null;
  decision: { id: string; verdict: string; status: string; reason: string; snapshot_hash: string } | null;
};

export type LaunchAuthorization = { id: string; run_id: string; status: "AUTHORIZED"; simulation_mode: true };

export type WorkflowRun = {
  id: string;
  campaign_id: string;
  launch_id: string;
  status: string;
  created_at: string;
  error: string | null;
};

export type RunDetails = WorkflowRun & {
  template: string;
  graph: WorkflowGraph;
  layout: GraphLayout | null;
  steps: { node_key: string; status: string; due_at: string | null; error: string | null }[];
  events: { sequence: number; kind: string; step_key: string | null; detail: string; created_at: string }[];
  event_cursor: number;
  landing_links: string[];
  uncertain_message_id: string | null;
};

export type Provenance = "observed_local" | "simulated";
export type ExperimentRow = {
  id: string;
  campaign_version_id: string;
  provenance: Provenance;
  starts_at: string;
  ends_at: string;
  closed_at: string | null;
  can_finalize: boolean;
};
export type SimulationSettings = {
  probability_a: number;
  probability_b: number;
  seed: number;
  max_contacts_per_persona: number;
};
export type ArmMetrics = {
  variant: "A" | "B";
  assigned: number;
  simulated_impressions: number;
  emails: number;
  clicked: number;
  visited: number;
  converted: number;
  conversion_rate: number | null;
  simulated_spend_cents: number;
  allocation_cents: number;
};
export type ExperimentMetrics = {
  experiment_id: string;
  provenance: Provenance;
  metric: string;
  hypothesis: string;
  starts_at: string;
  ends_at: string;
  closed: boolean;
  min_per_arm: number;
  arms: ArmMetrics[];
  comparison: {
    status: string;
    explanation: string;
    difference_b_minus_a: number | null;
    confidence_interval: [number, number] | null;
    p_value: number | null;
    winner: "A" | "B" | null;
  };
  configuration: SimulationSettings | null;
};
export type Allocation = { persona_id: string; segment: string; variant: "A" | "B"; budget_cents: number };
export type Proposal = {
  id: string;
  experiment_id: string;
  base_version_id: string;
  applied_version_id: string | null;
  status: string;
  evidence: ExperimentMetrics;
  change: {
    before: Allocation[];
    after: Allocation[];
    reason: string;
    expected_effect: string;
    uncertainty: string;
  };
  decision_note: string | null;
};
export type CampaignInsight = {
  id: string;
  proposal_id: string;
  evidence: { before: ExperimentMetrics; after: ExperimentMetrics };
  limitations: string;
};

export type NodeKey = "approval" | "landing" | "ads" | "wait" | "email" | "converted" | "crm" | "end";
export type WorkflowGraph = {
  version: "local-trial-v1";
  entry: "approval";
  nodes: { key: NodeKey; next: NodeKey | null; otherwise: NodeKey | null; seconds: number | null }[];
};
export type GraphLayout = Record<NodeKey, { x: number; y: number }>;
export type Journey = { number: number; graph: WorkflowGraph; layout: GraphLayout; history: number[] };
export type RetrievedEvidence = {
  source_id: string; kind: "claim" | "insight"; title: string; body: string;
  revision: number | null; source: string | null;
};
