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
  steps: { node_key: string; status: string; due_at: string | null; error: string | null }[];
  events: { sequence: number; kind: string; step_key: string | null; detail: string; created_at: string }[];
  event_cursor: number;
  landing_links: string[];
  uncertain_message_id: string | null;
};
