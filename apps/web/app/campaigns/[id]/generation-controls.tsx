"use client";

import { useActionState, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { queueGeneration } from "../../actions";
import type { ContextRecord, GenerationJob } from "../../api-client";

const stages: Record<string, string> = {
  queued: "Waiting for the worker…",
  planning: "Building the campaign plan…",
  creating_assets: "Writing assets for both audiences…",
  complete: "Campaign plan and assets are ready for review.",
};

export function GenerationControls({ workspace, campaign, initial, products, personas, hasVersion, activeRun }: {
  workspace: string;
  campaign: string;
  initial: GenerationJob | null;
  products: ContextRecord[];
  personas: ContextRecord[];
  hasVersion: boolean;
  activeRun: boolean;
}) {
  const router = useRouter();
  const [state, submit, pending] = useActionState(queueGeneration.bind(null, workspace, campaign), {});
  const [progress, setProgress] = useState<GenerationJob | null>(null);
  const job = state.job ?? initial;
  const latest = progress?.id === job?.id && progress && progress.sequence >= (job?.sequence ?? 0)
    ? progress : job;
  const running = latest?.status === "QUEUED" || latest?.status === "RUNNING";
  const jobId = latest?.id;

  useEffect(() => {
    if (!jobId || !running) return;
    const stream = new EventSource(`/api/campaigns/${campaign}/generation/${jobId}/stream`);
    stream.onmessage = event => {
      const update: GenerationJob = JSON.parse(event.data);
      setProgress(update);
      if (update.status === "FAILED" || update.status === "SUCCEEDED") {
        stream.close();
        router.refresh();
      }
    };
    return () => stream.close();
  }, [campaign, jobId, router, running]);

  return <section className="panel">
    <h2>Generate campaign</h2>
    {latest && <p role={latest.status === "FAILED" ? "alert" : "status"}
      className={latest.status === "FAILED" ? "error" : "muted"}>
      {latest.error_message ?? stages[latest.stage] ?? latest.status}
    </p>}
    {products.length === 0 || personas.length < 2
      ? <p>Add a product and two personas in Workspace to generate a plan.</p>
      : <form action={submit}>
        <fieldset disabled={pending || running || activeRun}>
          <label>Product<select name="product_id">{products.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
          {["first_persona", "second_persona"].map((field, index) => <label key={field}>
            {index === 0 ? "First persona" : "Second persona"}
            <select name={field} defaultValue={personas[index].id}>
              {personas.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>)}
          <button type="submit">{pending ? "Queuing…" : hasVersion ? "Generate new version" : "Generate plan and assets"}</button>
        </fieldset>
      </form>}
    {state.error && <p role="alert" className="error">{state.error}</p>}
  </section>;
}
