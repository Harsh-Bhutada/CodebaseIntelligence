import { useEffect, useMemo, useState } from "react";
import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { AlertTriangle, ExternalLink, RotateCcw } from "lucide-react";
import { ApiClientError, type CodeIntelApiClient } from "../../api/client";
import { StatusBadge } from "../../components/StatusBadge";
import type {
  EntityId,
  GraphEdgeDTO,
  GraphNodeDTO,
  GraphNodeKind,
  GraphResponseDTO,
} from "../../types/contracts";
import type { SourceNavigationTarget } from "../explorer/CodeExplorerPanel";

export interface GraphExplorerPanelProps {
  client: CodeIntelApiClient;
  snapshotId: EntityId | null;
  onNavigateSource: (target: SourceNavigationTarget) => void;
}

const NODE_KIND_COLORS: Record<GraphNodeKind, string> = {
  file: "#38bdf8",
  module: "#818cf8",
  symbol: "#34d399",
};

const EDGE_KIND_COLORS: Record<GraphEdgeDTO["kind"], string> = {
  imports: "#6366f1",
  defines: "#38bdf8",
  calls: "#22c55e",
  inherits: "#f59e0b",
};

/**
 * Deterministic column-based layout by node kind (`file`, `module`, `symbol`).
 * Guarantees distinct coordinates without third-party layout dependencies.
 */
export function layoutGraphNodes(rawNodes: readonly GraphNodeDTO[]): Node[] {
  const columns: Record<GraphNodeKind, GraphNodeDTO[]> = {
    file: [],
    module: [],
    symbol: [],
  };
  for (const node of rawNodes) {
    columns[node.kind].push(node);
  }

  const orderedKinds: GraphNodeKind[] = ["file", "module", "symbol"];
  const positioned: Node[] = [];

  orderedKinds.forEach((kind, colIdx) => {
    const items = [...columns[kind]].sort((a, b) => a.label.localeCompare(b.label));
    items.forEach((item, rowIdx) => {
      positioned.push({
        id: item.id,
        position: { x: colIdx * 310 + 40, y: rowIdx * 96 + 40 },
        data: { label: `[${item.kind}] ${item.label}` },
        style: {
          background: "#131e30",
          color: "#f1f5f9",
          border: `1.5px solid ${NODE_KIND_COLORS[item.kind]}`,
          borderRadius: "8px",
          padding: "8px 12px",
          fontSize: "12px",
          fontFamily: "var(--font-mono)",
          minWidth: 190,
          maxWidth: 260,
          overflowWrap: "anywhere",
          wordBreak: "break-word",
        },
      });
    });
  });

  return positioned;
}

function buildFlowEdges(rawEdges: readonly GraphEdgeDTO[]): Edge[] {
  return rawEdges.map((edge) => ({
    id: edge.id,
    source: edge.source_id,
    target: edge.target_id,
    label: `${edge.kind} (${Math.round(edge.confidence * 100)}%)`,
    animated: false,
    markerEnd: {
      type: MarkerType.ArrowClosed,
      color: EDGE_KIND_COLORS[edge.kind],
    },
    style: {
      stroke: EDGE_KIND_COLORS[edge.kind],
      strokeWidth: 1.75,
    },
    labelStyle: {
      fill: "#cbd5e1",
      fontSize: 11,
    },
  }));
}

export function GraphExplorerPanel({
  client,
  snapshotId,
  onNavigateSource,
}: GraphExplorerPanelProps) {
  const [kindFilter, setKindFilter] = useState<GraphNodeKind | "all">("all");
  const [depth, setDepth] = useState<number>(2);
  const [limit, setLimit] = useState<number>(50);
  const [focusNodeId, setFocusNodeId] = useState<EntityId | undefined>(undefined);
  const [selectedNodeId, setSelectedNodeId] = useState<EntityId | null>(null);

  const [graph, setGraph] = useState<GraphResponseDTO | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Reset node focus cleanly on snapshot switch.
  useEffect(() => {
    setFocusNodeId(undefined);
    setSelectedNodeId(null);
  }, [snapshotId]);

  useEffect(() => {
    if (!snapshotId) {
      setGraph(null);
      setError(null);
      setLoading(false);
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setError(null);

    client
      .getGraph(
        snapshotId,
        {
          kind: kindFilter === "all" ? undefined : kindFilter,
          depth: focusNodeId ? depth : undefined,
          node_id: focusNodeId,
          limit,
        },
        controller.signal,
      )
      .then((res) => {
        if (!controller.signal.aborted) {
          setGraph(res);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (controller.signal.aborted) {
          return;
        }
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        const message =
          err instanceof ApiClientError
            ? `${err.code}: ${err.message}`
            : "Failed to load static dependency and call graph.";
        setGraph(null);
        setError(message);
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [client, depth, focusNodeId, kindFilter, limit, snapshotId]);

  const flowNodes = useMemo(
    () => (graph ? layoutGraphNodes(graph.nodes) : []),
    [graph],
  );
  const flowEdges = useMemo(
    () => (graph ? buildFlowEdges(graph.edges) : []),
    [graph],
  );

  const selectedNode = useMemo(
    () => graph?.nodes.find((n) => n.id === selectedNodeId) ?? null,
    [graph, selectedNodeId],
  );

  if (!snapshotId) {
    return (
      <section className="panel empty-panel">
        <h2>Dependency &amp; Call Graph Unavailable</h2>
        <p className="muted-text">Select a READY repository snapshot to explore graph relationships.</p>
      </section>
    );
  }

  const mightBeTruncated = (graph?.nodes.length ?? 0) >= limit;

  return (
    <div className="stack-lg">
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3>Static Dependency &amp; Call Graph</h3>
            <p className="muted-text small-text">
              Conservative AST-derived relationships (not verified runtime execution traces).
            </p>
          </div>
          <div className="graph-controls">
            <label className="inline-control">
              <span>Node Kind</span>
              <select
                id="graph-node-kind"
                name="nodeKind"
                aria-label="Filter graph node kind"
                className="select-input"
                value={kindFilter}
                onChange={(e) => setKindFilter(e.target.value as GraphNodeKind | "all")}
              >
                <option value="all">All kinds</option>
                <option value="file">File</option>
                <option value="module">Module</option>
                <option value="symbol">Symbol</option>
              </select>
            </label>

            <label className="inline-control">
              <span>Depth</span>
              <select
                id="graph-depth"
                name="depth"
                aria-label="Graph traversal depth"
                className="select-input"
                value={depth}
                disabled={!focusNodeId}
                onChange={(e) => setDepth(Number(e.target.value))}
              >
                <option value={1}>1 hop</option>
                <option value={2}>2 hops</option>
                <option value={3}>3 hops</option>
              </select>
            </label>

            <label className="inline-control">
              <span>Limit</span>
              <select
                id="graph-limit"
                name="limit"
                aria-label="Graph node limit"
                className="select-input"
                value={limit}
                onChange={(e) => setLimit(Number(e.target.value))}
              >
                <option value={25}>25 nodes</option>
                <option value={50}>50 nodes</option>
                <option value={100}>100 nodes</option>
              </select>
            </label>

            {focusNodeId && (
              <button
                type="button"
                className="btn-secondary btn-sm"
                onClick={() => setFocusNodeId(undefined)}
              >
                <RotateCcw size={14} aria-hidden="true" />
                <span>Reset Focus</span>
              </button>
            )}
          </div>
        </div>

        <div className="graph-legend" aria-label="Graph legend">
          <StatusBadge label="file" tone="accent" />
          <StatusBadge label="module" tone="neutral" />
          <StatusBadge label="symbol" tone="success" />
          <span className="muted-text small-text">
            Edges: imports · defines · calls · inherits
          </span>
          {graph && (
            <span className="mono-text small-text">
              Showing {graph.nodes.length} nodes · {graph.edges.length} edges (limit {limit})
            </span>
          )}
        </div>

        {mightBeTruncated && (
          <div className="alert-banner alert-banner--warning" role="status">
            <AlertTriangle size={15} aria-hidden="true" />
            <span>
              Node cap reached ({limit}). Select a focus node or adjust kind/limit to inspect a
              bounded subgraph.
            </span>
          </div>
        )}

        {error && (
          <div role="alert" className="alert-banner alert-banner--error">
            {error}
          </div>
        )}

        {loading && <p className="muted-text">Loading bounded graph slice…</p>}

        {!loading && !error && graph && graph.nodes.length === 0 && (
          <p className="muted-text">No graph nodes match the selected filter parameters.</p>
        )}

        {!loading && !error && graph && graph.nodes.length > 0 && (
          <div className="graph-canvas-wrapper" data-testid="graph-canvas">
            <ReactFlow
              nodes={flowNodes}
              edges={flowEdges}
              fitView
              onNodeClick={(_evt, node) => setSelectedNodeId(node.id)}
            >
              <Background color="#1e293b" gap={18} />
              <Controls />
              <MiniMap
                nodeColor="#6366f1"
                maskColor="rgba(11, 17, 32, 0.7)"
                style={{ backgroundColor: "#0b1120" }}
              />
            </ReactFlow>
          </div>
        )}

        {selectedNode && (
          <div className="selected-node-bar" role="region" aria-label="Selected graph node">
            <div>
              <strong>{selectedNode.label}</strong>{" "}
              <StatusBadge label={selectedNode.kind} tone="accent" />
              <span className="mono-text small-text muted-text"> ID: {selectedNode.id}</span>
            </div>
            <div className="button-row">
              <button
                type="button"
                className="btn-secondary btn-sm"
                onClick={() => setFocusNodeId(selectedNode.id)}
              >
                Focus Subgraph
              </button>
              {selectedNode.file_id && (
                <button
                  type="button"
                  className="btn-primary btn-sm"
                  onClick={() =>
                    onNavigateSource({
                      snapshotId,
                      fileId: selectedNode.file_id!,
                    })
                  }
                >
                  <ExternalLink size={14} aria-hidden="true" />
                  <span>Open Source File</span>
                </button>
              )}
            </div>
          </div>
        )}
      </section>

      {graph && (
        <section className="panel" aria-labelledby="unresolved-heading">
          <h3 id="unresolved-heading">
            Unresolved Static References ({graph.unresolved.length})
          </h3>
          {graph.unresolved.length === 0 ? (
            <p className="muted-text small-text">No unresolved references reported in this view.</p>
          ) : (
            <ul className="plain-list">
              {graph.unresolved.map((item) => (
                <li key={item.id} className="unresolved-row">
                  <div>
                    <span className="mono-text">{item.target_name}</span>{" "}
                    <StatusBadge label={item.kind} tone="warning" />
                    <p className="muted-text small-text">{item.reason}</p>
                  </div>
                  <button
                    type="button"
                    className="btn-secondary btn-sm"
                    onClick={() =>
                      onNavigateSource({
                        snapshotId,
                        fileId: item.evidence_file_id,
                        startLine: item.evidence_line,
                        endLine: item.evidence_line,
                      })
                    }
                  >
                    View Line {item.evidence_line}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}
