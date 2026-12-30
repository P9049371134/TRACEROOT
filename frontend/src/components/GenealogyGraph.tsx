import dagre from '@dagrejs/dagre';
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import type { GenealogyGraphDTO, GraphNodeDTO } from '../types/traceability';

const NODE_W = 220;
const NODE_H = 88;

interface CardStyle {
  border: string;
  bg: string;
  badge: string;
  text: string;
  tag: string;
}

function getCardStyle(n: GraphNodeDTO): CardStyle {
  if (n.entity_type === 'SCRAP' || n.stock_status === 'CONSUMED') {
    return { border: '#94a3b8', bg: '#f1f5f9', badge: '#cbd5e1', text: '#334155', tag: n.stock_status === 'CONSUMED' ? 'CONSUMED' : 'SCRAP' };
  }
  if (n.entity_type === 'NCR' || n.quality_status === 'REJECTED' || n.quality_status === 'FAILED') {
    return { border: '#dc2626', bg: '#fef2f2', badge: '#fecaca', text: '#991b1b', tag: n.entity_type === 'NCR' ? 'NCR' : 'REJECTED' };
  }
  if (n.entity_type === 'REUSABLE_REMNANT') {
    return { border: '#ea580c', bg: '#fff7ed', badge: '#fed7aa', text: '#9a3412', tag: 'REMNANT' };
  }
  if (n.entity_type === 'PRODUCT' || n.entity_type === 'ASSEMBLY') {
    return { border: '#7c3aed', bg: '#f5f3ff', badge: '#ddd6fe', text: '#5b21b6', tag: n.entity_type };
  }
  if (n.quality_status === 'PENDING' || n.quality_status === 'ON_HOLD' || n.quality_status === 'CONDITIONAL') {
    return { border: '#d97706', bg: '#fffbeb', badge: '#fde68a', text: '#92400e', tag: n.quality_status };
  }
  if (n.entity_type === 'COMPONENT' && n.quality_status === 'PASSED') {
    return { border: '#059669', bg: '#ecfdf5', badge: '#a7f3d0', text: '#065f46', tag: 'COMPONENT' };
  }
  if (n.entity_type === 'CERTIFICATE' || n.entity_type === 'INSPECTION') {
    return { border: '#475569', bg: '#f8fafc', badge: '#e2e8f0', text: '#1e293b', tag: n.entity_type };
  }
  if (n.entity_type === 'CUTTING_OPERATION') {
    return { border: '#0f766e', bg: '#f0fdfa', badge: '#99f6e4', text: '#115e59', tag: 'CUTTING OP' };
  }
  return { border: '#2563eb', bg: '#eff6ff', badge: '#bfdbfe', text: '#1e40af', tag: n.entity_type.replace('_', ' ') };
}

type MaterialFlowNode = Node<{
  dto: GraphNodeDTO;
  highlight: 'root' | 'selected' | 'ancestor' | 'descendant' | 'dim' | 'normal';
  rankDir: 'LR' | 'TB';
}>;

function IndustrialNode({ data }: NodeProps<MaterialFlowNode>) {
  const { dto, highlight, rankDir } = data;
  const st = getCardStyle(dto);
  const srcPos = rankDir === 'LR' ? Position.Right : Position.Bottom;
  const tgtPos = rankDir === 'LR' ? Position.Left : Position.Top;

  const ring =
    highlight === 'selected'
      ? '0 0 0 3px #10b981'
      : highlight === 'ancestor'
        ? '0 0 0 2px #2563eb'
        : highlight === 'descendant'
          ? '0 0 0 2px #ea580c'
          : dto.is_root
            ? '0 0 0 2px #1b2538'
            : undefined;

  return (
    <div
      style={{
        width: NODE_W,
        minHeight: NODE_H,
        background: st.bg,
        border: `1.5px solid ${st.border}`,
        borderRadius: 6,
        padding: '8px 10px',
        boxShadow: ring,
        opacity: highlight === 'dim' ? 0.35 : 1,
        fontSize: 11,
      }}
    >
      <Handle type="target" position={tgtPos} style={{ background: st.border }} />
      <div className="flex items-center justify-between gap-1">
        <span
          style={{ background: st.badge, color: st.text }}
          className="rounded px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide"
        >
          {st.tag}
        </span>
        {dto.quality_status && (
          <span className="text-[9px] font-semibold text-[#475569]">
            {dto.quality_status.replace(/_/g, ' ')}
          </span>
        )}
      </div>
      <div className="mt-1 truncate font-mono text-[13px] font-bold text-[#0f172a]">{dto.label}</div>
      {dto.grade_name && <div className="truncate text-[11px] font-medium text-[#334155]">{dto.grade_name}</div>}
      <div className="mt-0.5 flex items-center justify-between gap-1 text-[11px] text-[#475569]">
        <span className="truncate">{dto.dimensions_label ?? dto.subtitle ?? ''}</span>
        {dto.quantity && dto.unit && (
          <span className="shrink-0 font-mono font-semibold">
            {dto.quantity} {dto.unit}
          </span>
        )}
      </div>
      <Handle type="source" position={srcPos} style={{ background: st.border }} />
    </div>
  );
}

const nodeTypes = { industrial: IndustrialNode };

function collectReachable(startId: string, edges: Array<{ source: string; target: string }>, dir: 'up' | 'down'): Set<string> {
  const visited = new Set<string>();
  const stack = [startId];
  while (stack.length > 0) {
    const cur = stack.pop() as string;
    for (const e of edges) {
      const next = dir === 'down' ? (e.source === cur ? e.target : null) : (e.target === cur ? e.source : null);
      if (next && !visited.has(next)) {
        visited.add(next);
        stack.push(next);
      }
    }
  }
  return visited;
}

interface GenealogyGraphProps {
  graph: GenealogyGraphDTO;
  highlightAffectedIds?: Set<string>;
}

export function GenealogyGraph({ graph, highlightAffectedIds }: GenealogyGraphProps) {
  const [rankDir, setRankDir] = useState<'LR' | 'TB'>('LR');
  const [showEvidence, setShowEvidence] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  const visibleNodes = useMemo(
    () =>
      graph.nodes.filter(
        (n) => showEvidence || !['CERTIFICATE', 'INSPECTION', 'NCR'].includes(n.entity_type),
      ),
    [graph.nodes, showEvidence],
  );
  const visibleNodeSet = useMemo(() => new Set(visibleNodes.map((n) => n.id)), [visibleNodes]);
  const visibleEdges = useMemo(
    () => graph.edges.filter((e) => visibleNodeSet.has(e.source) && visibleNodeSet.has(e.target)),
    [graph.edges, visibleNodeSet],
  );

  const ancestors = useMemo(
    () => (selectedId ? collectReachable(selectedId, visibleEdges, 'up') : new Set<string>()),
    [selectedId, visibleEdges],
  );
  const descendants = useMemo(
    () => (selectedId ? collectReachable(selectedId, visibleEdges, 'down') : new Set<string>()),
    [selectedId, visibleEdges],
  );

  const { flowNodes, flowEdges } = useMemo(() => {
    const g = new dagre.graphlib.Graph();
    g.setDefaultEdgeLabel(() => ({}));
    g.setGraph({ rankdir: rankDir, nodesep: 56, ranksep: 96 });

    for (const n of visibleNodes) g.setNode(n.id, { width: NODE_W, height: NODE_H });
    for (const e of visibleEdges) g.setEdge(e.source, e.target);
    dagre.layout(g);

    const nodes: MaterialFlowNode[] = visibleNodes.map((dto) => {
      const pos = g.node(dto.id) ?? { x: 0, y: 0 };
      let highlight: MaterialFlowNode['data']['highlight'] = 'normal';
      if (selectedId) {
        if (dto.id === selectedId) highlight = 'selected';
        else if (ancestors.has(dto.id)) highlight = 'ancestor';
        else if (descendants.has(dto.id)) highlight = 'descendant';
        else highlight = 'dim';
      } else if (highlightAffectedIds?.has(dto.entity_id)) {
        highlight = 'descendant';
      } else if (dto.is_root) {
        highlight = 'root';
      }
      return {
        id: dto.id,
        type: 'industrial',
        position: { x: pos.x - NODE_W / 2, y: pos.y - NODE_H / 2 },
        data: { dto, highlight, rankDir },
      };
    });

    const edges: Edge[] = visibleEdges.map((e) => {
      const onPath =
        !selectedId ||
        e.source === selectedId ||
        e.target === selectedId ||
        ((ancestors.has(e.source) || e.source === selectedId) &&
          (ancestors.has(e.target) || e.target === selectedId)) ||
        ((descendants.has(e.source) || e.source === selectedId) &&
          (descendants.has(e.target) || e.target === selectedId));
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        label: e.label,
        animated: e.category === 'TRANSFORMATION' && onPath,
        style: {
          opacity: onPath ? 1 : 0.18,
          strokeWidth: onPath ? 2 : 1.2,
          stroke:
            e.category === 'TRANSFORMATION'
              ? '#0f766e'
              : e.category === 'QUALITY'
                ? '#dc2626'
                : e.category === 'ASSEMBLY'
                  ? '#7c3aed'
                  : '#475569',
          strokeDasharray: e.category === 'EVIDENCE' ? '5 4' : undefined,
        },
        labelStyle: { fontSize: 10, fontWeight: 600, fill: '#0f172a' },
        markerEnd: { type: MarkerType.ArrowClosed },
      };
    });

    return { flowNodes: nodes, flowEdges: edges };
  }, [visibleNodes, visibleEdges, rankDir, selectedId, ancestors, descendants, highlightAffectedIds]);

  const selectedNode = useMemo(
    () => graph.nodes.find((n) => n.id === selectedId) ?? null,
    [graph.nodes, selectedId],
  );

  const toggleFullscreen = () => {
    setIsFullscreen((v) => !v);
    if (!document.fullscreenElement && containerRef.current?.requestFullscreen) {
      void containerRef.current.requestFullscreen().catch(() => undefined);
    } else if (document.fullscreenElement && document.exitFullscreen) {
      void document.exitFullscreen().catch(() => undefined);
    }
  };

  const exportGraphJson = () => {
    const blob = new Blob([JSON.stringify(graph, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `genealogy-${graph.root_code}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div ref={containerRef} className={`space-y-2 ${isFullscreen ? 'fixed inset-0 z-50 bg-white p-4' : ''}`}>
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-steel-line bg-white px-3 py-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setRankDir((d) => (d === 'LR' ? 'TB' : 'LR'))}
            className="rounded border border-steel-strong px-2.5 py-1 font-semibold text-navy hover:bg-steel"
          >
            Layout: {rankDir === 'LR' ? 'Left → Right' : 'Top → Bottom'}
          </button>
          <button
            type="button"
            onClick={() => setShowEvidence((v) => !v)}
            className={`rounded border px-2.5 py-1 font-semibold ${
              showEvidence
                ? 'border-steel-strong bg-white text-navy hover:bg-steel'
                : 'border-amber-400 bg-amber-50 text-amber-900'
            }`}
          >
            {showEvidence
              ? 'Collapse Evidence (Certs / QC / NCR)'
              : `Expand Evidence (${graph.nodes.length - visibleNodes.length} hidden)`}
          </button>
          {selectedId && (
            <button
              type="button"
              onClick={() => setSelectedId(null)}
              className="text-accent hover:underline"
            >
              Clear highlight
            </button>
          )}
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={exportGraphJson}
            className="rounded border border-steel-strong px-2.5 py-1 font-semibold text-navy hover:bg-steel"
          >
            Export JSON
          </button>
          <button
            type="button"
            onClick={toggleFullscreen}
            className="rounded border border-steel-strong px-2.5 py-1 font-semibold text-navy hover:bg-steel"
          >
            {isFullscreen ? 'Exit Fullscreen' : 'Fullscreen'}
          </button>
        </div>
      </div>

      {/* Color + text legend (accessible — never relies on color alone) */}
      <div className="flex flex-wrap gap-2 text-[10px] font-medium text-ink-muted">
        <span className="rounded border border-[#2563eb]/40 bg-[#eff6ff] px-2 py-0.5 text-[#1e40af]">Raw / Batch</span>
        <span className="rounded border border-[#059669]/40 bg-[#ecfdf5] px-2 py-0.5 text-[#065f46]">Approved Component</span>
        <span className="rounded border border-[#ea580c]/40 bg-[#fff7ed] px-2 py-0.5 text-[#9a3412]">Reusable Remnant</span>
        <span className="rounded border border-[#d97706]/40 bg-[#fffbeb] px-2 py-0.5 text-[#92400e]">Pending / Hold</span>
        <span className="rounded border border-[#dc2626]/40 bg-[#fef2f2] px-2 py-0.5 text-[#991b1b]">Rejected / NCR</span>
        <span className="rounded border border-[#7c3aed]/40 bg-[#f5f3ff] px-2 py-0.5 text-[#5b21b6]">Product / Assembly</span>
        <span className="rounded border border-[#94a3b8]/60 bg-[#f1f5f9] px-2 py-0.5 text-[#334155]">Scrap / Consumed</span>
      </div>

      <div className="relative grid gap-3 lg:grid-cols-4">
        <div
          className={`${selectedNode ? 'lg:col-span-3' : 'lg:col-span-4'} h-[480px] rounded-md border border-steel-line bg-[#f8fafc]`}
        >
          <ReactFlow
            nodes={flowNodes}
            edges={flowEdges}
            nodeTypes={nodeTypes}
            fitView
            onNodeClick={(_, node) => setSelectedId(node.id)}
          >
            <Background />
            <Controls />
            <MiniMap />
          </ReactFlow>
        </div>

        {selectedNode && (
          <aside className="space-y-2 rounded-md border border-steel-line bg-white p-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-mono text-sm font-bold text-navy">{selectedNode.label}</span>
              <button
                type="button"
                onClick={() => setSelectedId(null)}
                className="text-ink-muted hover:underline"
              >
                Close
              </button>
            </div>
            <div className="text-ink-muted">{selectedNode.entity_type.replace(/_/g, ' ')}</div>
            {selectedNode.subtitle && <div className="font-medium text-ink">{selectedNode.subtitle}</div>}
            {selectedNode.grade_name && <div>Grade: <strong>{selectedNode.grade_name}</strong></div>}
            {selectedNode.dimensions_label && <div className="font-mono">{selectedNode.dimensions_label}</div>}
            {selectedNode.quantity && selectedNode.unit && (
              <div>Available Qty: <strong className="font-mono">{selectedNode.quantity} {selectedNode.unit}</strong></div>
            )}
            {selectedNode.quality_status && (
              <div>Quality: <strong>{selectedNode.quality_status}</strong></div>
            )}
            {selectedNode.provenance_label && (
              <div className="rounded bg-steel-bg px-2 py-1 text-[10px] font-semibold uppercase text-navy">
                {selectedNode.provenance_label.replace(/_/g, ' ')}
              </div>
            )}
            <div className="border-t border-steel-bg pt-2 text-[11px] text-ink-muted">
              Upstream nodes highlighted: <strong>{ancestors.size}</strong>
              <br />
              Downstream nodes highlighted: <strong>{descendants.size}</strong>
            </div>
            {selectedNode.route_href && (
              <Link
                to={selectedNode.route_href}
                className="inline-block rounded bg-navy px-3 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover"
              >
                Open Record
              </Link>
            )}
          </aside>
        )}
      </div>
    </div>
  );
}
