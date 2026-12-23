"use client";

import { useState } from "react";
import { publishJourney } from "../../../actions";
import type { GraphLayout, Journey, NodeKey, WorkflowGraph } from "../../../api-client";
import { ActionForm } from "../../../form";
import { labels, WorkflowCanvas } from "../../../workflow-canvas";

type Draft = { graph: WorkflowGraph; layout: GraphLayout };

export function JourneyEditor({ workspace, campaign, journey, readOnly }: {
  workspace: string; campaign: string; journey: Journey; readOnly: boolean;
}) {
  const [draft, setDraft] = useState<Draft>(journey);
  const [history, setHistory] = useState<Draft[]>([]);
  const [selected, setSelected] = useState<NodeKey>("approval");
  const [canvasKey, setCanvasKey] = useState(0);
  const node = draft.graph.nodes.find(node => node.key === selected)!;

  function update(next: Draft) {
    setHistory(previous => [...previous.slice(-19), draft]);
    setDraft(next);
  }
  function patch(key: NodeKey, values: Partial<WorkflowGraph["nodes"][number]>) {
    update({ ...draft, graph: { ...draft.graph,
      nodes: draft.graph.nodes.map(node => node.key === key ? { ...node, ...values } : node),
    } });
  }
  function undo() {
    const previous = history.at(-1);
    if (!previous) return;
    setHistory(history.slice(0, -1));
    setDraft(previous);
    setCanvasKey(v => v + 1);
  }

  return <>
    <section className="panel">
      <WorkflowCanvas key={canvasKey} graph={draft.graph} layout={draft.layout} onSelect={setSelected}
        onMove={readOnly ? undefined : (key, position) => update({ ...draft, layout: { ...draft.layout, [key]: position } })}
        onConnect={readOnly ? undefined : connection => {
          const source = connection.source as NodeKey;
          if (source === connection.target || source === "end" || connection.target === "approval") return;
          const field = connection.sourceHandle === "otherwise" ? "otherwise" : "next";
          patch(source, { [field]: connection.target });
        }} />
    </section>
    {!readOnly && <section className="panel">
      <h2>Step settings</h2>
      <div className="analytics-filters">
        <label>Step<select value={selected} onChange={event => setSelected(event.target.value as NodeKey)}>
          {draft.graph.nodes.map(node => <option key={node.key} value={node.key}>{labels[node.key]}</option>)}
        </select></label>
        {node.key !== "end" && (node.key === "converted" ? (["next", "otherwise"] as const) : (["next"] as const))
          .map(port => <label key={port}>{node.key === "converted" ? port === "next" ? "Signup" : "Timeout" : "Next step"}
            <select value={node[port] ?? ""} onChange={event => patch(node.key, { [port]: event.target.value || null })}>
              <option value="">Choose a step</option>
              {draft.graph.nodes.filter(target => target.key !== node.key && target.key !== "approval")
                .map(target => <option key={target.key} value={target.key}>{labels[target.key]}</option>)}
            </select></label>)}
        {node.seconds !== null && <label>Wait seconds<input type="number" min={1} max={300} value={node.seconds}
          onChange={event => patch(node.key, { seconds: Number(event.target.value) })} /></label>}
      </div>
      <div className="run-controls">
        <button type="button" onClick={undo} disabled={!history.length}>Undo</button>
        <ActionForm action={publishJourney.bind(null, workspace, campaign, journey.number)}
          label="Publish workflow" confirm="Publish this workflow and require a fresh campaign approval?">
          <input type="hidden" name="graph" value={JSON.stringify(draft.graph)} />
          <input type="hidden" name="layout" value={JSON.stringify(draft.layout)} />
        </ActionForm>
      </div>
    </section>}
  </>;
}
