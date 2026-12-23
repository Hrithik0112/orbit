"use client";

import {
  Background, Controls, Handle, MarkerType, Position, ReactFlow,
  type Connection, type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { GraphLayout, NodeKey, WorkflowGraph } from "./api-client";

export const labels: Record<NodeKey, string> = {
  approval: "Verify approval", landing: "Publish landing page", ads: "Simulate ads", wait: "Wait",
  email: "Send test email", converted: "Check signup", crm: "Record CRM lead", end: "Finish",
};
export const defaultLayout: GraphLayout = {
  approval: { x: 0, y: 100 }, landing: { x: 180, y: 100 }, ads: { x: 360, y: 100 },
  wait: { x: 540, y: 100 }, email: { x: 540, y: 250 }, converted: { x: 360, y: 250 },
  crm: { x: 180, y: 330 }, end: { x: 0, y: 250 },
};
type DiagramNode = Node<{ name: string; status?: string; action: NodeKey }, "workflow">;

function StepNode({ data }: NodeProps<DiagramNode>) {
  return <div className="workflow-node">
    {data.action !== "approval" && <Handle type="target" position={Position.Top} />}
    <strong>{data.name}</strong>
    {data.status && <small>{data.status.replaceAll("_", " ")}</small>}
    {data.action !== "end" && <Handle id="next" type="source" position={Position.Bottom}
      style={data.action === "converted" ? { left: "30%" } : undefined} />}
    {data.action === "converted" && <Handle id="otherwise" type="source" position={Position.Bottom} style={{ left: "70%" }} />}
  </div>;
}

const nodeTypes = { workflow: StepNode };

export function WorkflowCanvas({ graph, layout, statuses, onSelect, onMove, onConnect }: {
  graph: WorkflowGraph;
  layout: GraphLayout;
  statuses?: Partial<Record<NodeKey, string>>;
  onSelect?: (key: NodeKey) => void;
  onMove?: (key: NodeKey, position: { x: number; y: number }) => void;
  onConnect?: (connection: Connection) => void;
}) {
  const nodes: DiagramNode[] = graph.nodes.map(node => ({
    id: node.key, type: "workflow", position: layout[node.key],
    data: { name: labels[node.key], status: statuses?.[node.key], action: node.key },
  }));
  const edges: Edge[] = graph.nodes.flatMap(node =>
    (["next", "otherwise"] as const).flatMap(port => {
      const target = node[port];
      return target ? [{
        id: `${node.key}:${port}`, source: node.key, target, sourceHandle: port,
        label: node.key === "converted" ? (port === "next" ? "Signup" : "Timeout") : undefined,
        markerEnd: { type: MarkerType.ArrowClosed },
      }] : [];
    }),
  );
  return <div className="workflow-canvas" aria-label="Workflow graph">
    <ReactFlow
      defaultNodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      fitView
      minZoom={0.3}
      nodesConnectable={Boolean(onConnect)}
      nodesDraggable={Boolean(onMove)}
      deleteKeyCode={null}
      onNodeClick={(_, node) => onSelect?.(node.id as NodeKey)}
      onNodeDragStop={(_, node) => onMove?.(node.id as NodeKey, node.position)}
      onConnect={onConnect}
    >
      <Background />
      <Controls showInteractive={false} />
    </ReactFlow>
  </div>;
}
