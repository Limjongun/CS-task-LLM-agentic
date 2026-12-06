import React, { useMemo, useEffect, useState } from 'react';
import {
  ReactFlow,
  ReactFlowProvider,
  Background,
  Controls,
  Handle,
  Position,
  useReactFlow,
} from '@xyflow/react';
import dagre from '@dagrejs/dagre';
import {
  fmtMs,
  fmtMsPrecise,
  fmtTok,
  fmtTokPair,
  fmtGB,
  fmtModelLabel,
  fmtModelShort,
  nodeLabel,
  vramColor,
  budgetColor,
  latencyColor,
} from '../format';

const NODE_W = 200;
const NODE_H = 56;

const BASE_GRAPH_NODES = [
  'gatekeeper',
  'router',
  'planner',
  'librarian',
  'analyst',
  'policy_engine',
  'writer',
  'auditor',
];

const BASE_GRAPH_EDGES = [
  ['gatekeeper', 'router'],
  ['router', 'planner'],
  ['planner', 'librarian'],
  ['planner', 'analyst'],
  ['librarian', 'policy_engine'],
  ['analyst', 'policy_engine'],
  ['policy_engine', 'writer'],
  ['writer', 'auditor'],
];

function layoutWithDagre(nodeIds, edgePairs) {
  const g = new dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  g.setGraph({ rankdir: 'LR', ranksep: 80, nodesep: 24 });

  nodeIds.forEach((id) => g.setNode(id, { width: NODE_W, height: NODE_H }));
  edgePairs.forEach(([s, t]) => {
    if (g.hasNode(s) && g.hasNode(t)) {
      g.setEdge(s, t);
    }
  });

  dagre.layout(g);
  const positions = {};
  nodeIds.forEach((id) => {
    const n = g.node(id);
    if (n) {
      positions[id] = { x: Math.round(n.x - NODE_W / 2), y: Math.round(n.y - NODE_H / 2) };
    }
  });
  return positions;
}

function LiveTimer({ startedAt }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 120);
    return () => clearInterval(id);
  }, []);
  const elapsed = Math.max(0, now - (startedAt || now));
  return <>{fmtMs(elapsed)}</>;
}

function AgentNode({ data }) {
  const st = data.status || 'waiting';
  let statusClass = 'st-waiting';
  let dotClass = 'dot dot-muted';
  let metaText = 'menunggu';

  if (st === 'waiting-model') {
    statusClass = 'st-waiting-model';
    dotClass = 'dot dot-muted';
    metaText = `menunggu ${fmtModelLabel(data.model) || 'model'}`;
  } else if (st === 'running' || st === 'retry') {
    statusClass = 'st-running';
    dotClass = 'dot dot-accent dot-pulse';
  } else if (st === 'done') {
    statusClass = 'st-done';
    dotClass = 'dot dot-ok';
    const parts = [fmtMsPrecise(data.duration_ms || 0)];
    if ((data.tok_prompt || 0) > 0 || (data.tok_output || 0) > 0) {
      parts.push(fmtTokPair(data.tok_prompt || 0, data.tok_output || 0));
    } else if (data.model === 'python') {
      parts.push('deterministik');
    } else if (data.model === 'python-db') {
      parts.push('fungsi read-only');
    } else if (data.model === 'fork_cached') {
      parts.push('dari cache');
    }
    metaText = parts.join(' · ');
  } else if (st === 'failed') {
    statusClass = 'st-failed';
    dotClass = 'dot dot-err';
    metaText = data.error || 'gagal';
  } else if (st === 'skipped') {
    statusClass = 'st-skipped';
    dotClass = 'dot dot-hollow';
    metaText = data.skip_reason || 'tidak dibutuhkan';
  }

  return (
    <div
      className={`oc-node ${statusClass} ${data.selected ? 'is-selected' : ''}`}
      onClick={() => data.onSelect && data.onSelect(data.id)}
      title={`${data.label} (${fmtModelLabel(data.model) || 'belum dimuat'}) · ${st}`}
    >
      <Handle type="target" position={Position.Left} style={{ opacity: 0, width: 4, height: 4 }} />
      <div className="oc-node-top">
        <div className="oc-node-left">
          <span className={dotClass} />
          <span className="oc-node-name">{data.label}</span>
        </div>
        {data.model && <span className="oc-node-model">{fmtModelShort(data.model)}</span>}
      </div>
      <div className="oc-node-meta">
        {st === 'running' || st === 'retry' ? (
          <>
            <LiveTimer startedAt={data.started_at} />
            {data.live_tokens > 0 ? ` · ${data.live_tokens} token` : ' · berjalan'}
          </>
        ) : (
          metaText
        )}
      </div>
      <Handle type="source" position={Position.Right} style={{ opacity: 0, width: 4, height: 4 }} />
    </div>
  );
}

const nodeTypes = { agentNode: AgentNode };

function ChainGraphInner({
  hasRun,
  nodeStates,
  plannedEdges,
  activeEdgeIds,
  selectedNodeId,
  onSelectNode,
  fitTrigger,
}) {
  const { fitView } = useReactFlow();

  const { nodes, edges } = useMemo(() => {
    const idSet = new Set(BASE_GRAPH_NODES);
    Object.keys(nodeStates || {}).forEach((k) => idSet.add(k));
    const nodeIds = Array.from(idSet);

    const edgeMap = new Map();
    BASE_GRAPH_EDGES.forEach(([s, t]) => edgeMap.set(`${s}->${t}`, [s, t]));
    (plannedEdges || []).forEach(([s, t]) => edgeMap.set(`${s}->${t}`, [s, t]));
    const edgePairs = Array.from(edgeMap.values());

    const positions = layoutWithDagre(nodeIds, edgePairs);

    const builtNodes = nodeIds.map((id) => {
      const st = nodeStates?.[id] || {};
      return {
        id,
        type: 'agentNode',
        position: positions[id] || { x: 0, y: 0 },
        draggable: false,
        data: {
          id,
          label: nodeLabel(id),
          status: st.status || 'waiting',
          model: st.model || '',
          duration_ms: st.duration_ms || 0,
          tok_prompt: st.tok_prompt || 0,
          tok_output: st.tok_output || 0,
          live_tokens: st.live_tokens || 0,
          started_at: st.started_at || 0,
          skip_reason: st.skip_reason || '',
          error: st.error || '',
          selected: selectedNodeId === id,
          onSelect: onSelectNode,
        },
      };
    });

    const builtEdges = edgePairs.map(([s, t]) => {
      const eid = `${s}->${t}`;
      const isFiring = activeEdgeIds?.has(eid);
      const targetSkipped = nodeStates?.[t]?.status === 'skipped';
      return {
        id: eid,
        source: s,
        target: t,
        type: 'smoothstep',
        animated: Boolean(isFiring),
        style: {
          stroke: isFiring
            ? 'var(--accent)'
            : targetSkipped
              ? 'var(--text-3)'
              : 'var(--border-strong)',
          strokeWidth: isFiring ? 1.5 : 1,
          strokeDasharray: targetSkipped ? '4 4' : undefined,
        },
      };
    });

    return { nodes: builtNodes, edges: builtEdges };
  }, [nodeStates, plannedEdges, activeEdgeIds, selectedNodeId, onSelectNode]);

  useEffect(() => {
    const t = setTimeout(() => {
      fitView({ padding: 0.15, duration: 200 });
    }, 50);
    return () => clearTimeout(t);
  }, [fitView, fitTrigger, nodes.length]);

  return (
    <div style={{ flex: 1, minHeight: 0, position: 'relative' }}>
      {!hasRun && (
        <div className="canvas-empty">
          Kirim pesan atau pilih skenario untuk melihat agen bekerja.
        </div>
      )}
      <ReactFlow
        nodes={hasRun ? nodes : []}
        edges={hasRun ? edges : []}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.15 }}
        nodesDraggable={false}
        proOptions={{ hideAttribution: true }}
        minZoom={0.5}
        maxZoom={1.5}
      >
        <Background variant="dots" gap={24} size={1} color="var(--border)" />
        <Controls showInteractive={false} className="oc-controls" />
      </ReactFlow>
    </div>
  );
}

export default function ChainGraph({
  hasRun,
  nodeStates,
  plannedEdges,
  activeEdgeIds,
  selectedNodeId,
  onSelectNode,
  modelSlots,
  loadingModel,
  activeMetrics,
  tokenBudget,
  fitTrigger,
}) {
  const vram = modelSlots?.vram || { used_mb: 0, total_mb: 6141 };
  const vramPct = Math.min(100, Math.round((Number(vram.used_mb || 0) / Math.max(1, Number(vram.total_mb || 6141))) * 100));
  const vColor = vramColor(vram.used_mb, vram.total_mb);

  const slotAVal = loadingModel?.slot === 'A' ? null : fmtModelLabel(modelSlots?.slot_a) || 'kosong';
  const slotBVal = loadingModel?.slot === 'B' ? null : fmtModelLabel(modelSlots?.slot_b) || 'kosong';
  const cpuVal = (modelSlots?.cpu_loaded || []).map(fmtModelLabel).join(', ') || 'siaga';
  const ramCount = (modelSlots?.ram_warm || []).length;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 }}>
      {/* Baris status mesin tunggal di atas kanvas (28px, teks biasa + pemisah ·) */}
      <div className="machine-bar">
        <span>
          <span className="lbl">Slot A </span>
          {loadingModel?.slot === 'A' ? (
            <span className="status-inline">
              <span className="dot dot-accent dot-pulse" />
              <span className="val">memuat {fmtModelLabel(loadingModel.model)}…</span>
            </span>
          ) : (
            <span className="val">{slotAVal}</span>
          )}
        </span>

        <span className="sep">·</span>

        <span>
          <span className="lbl">Slot B </span>
          {loadingModel?.slot === 'B' ? (
            <span className="status-inline">
              <span className="dot dot-accent dot-pulse" />
              <span className="val">memuat {fmtModelLabel(loadingModel.model)}…</span>
            </span>
          ) : (
            <span className="val">{slotBVal}</span>
          )}
        </span>

        <span className="sep">·</span>

        <span>
          <span className="lbl">CPU </span>
          <span className="val">{cpuVal}</span>
        </span>

        <span className="sep">·</span>

        <span>
          <span className="lbl">RAM hangat </span>
          <span className="val">{ramCount} model</span>
        </span>

        <span className="sep">·</span>

        <span title={`VRAM terpakai ${Math.round(vram.used_mb || 0)} / ${Math.round(vram.total_mb || 6141)} MB (${vramPct}%)`}>
          <span className="lbl">VRAM </span>
          <span className="val" style={{ color: vColor }}>
            {fmtGB(vram.used_mb)} / {fmtGB(vram.total_mb)} GB
          </span>
          <span className="vram-track">
            <span className="vram-fill" style={{ width: `${vramPct}%`, background: vColor }} />
          </span>
        </span>
      </div>

      {/* Kanvas graf React Flow + Dagre */}
      <ReactFlowProvider>
        <ChainGraphInner
          hasRun={hasRun}
          nodeStates={nodeStates}
          plannedEdges={plannedEdges}
          activeEdgeIds={activeEdgeIds}
          selectedNodeId={selectedNodeId}
          onSelectNode={onSelectNode}
          fitTrigger={fitTrigger}
        />
      </ReactFlowProvider>

      {/* Ringkasan run di bawah kanvas (28px) */}
      <div className="run-footer-bar">
        {!activeMetrics ? (
          <span className="text-3">Belum ada eksekusi aktif</span>
        ) : (
          <>
            <span style={{ color: latencyColor(activeMetrics.total_wall_ms) }}>
              {fmtMs(activeMetrics.total_wall_ms)}
            </span>
            <span className="text-3">·</span>
            <span style={{ color: budgetColor(activeMetrics.tok_total, tokenBudget) }}>
              {fmtTok(activeMetrics.tok_total)}
              {activeMetrics.tok_total > tokenBudget ? ` (anggaran ${fmtTok(tokenBudget)})` : ''}
            </span>
            {activeMetrics.swap_count > 0 && (
              <>
                <span className="text-3">·</span>
                <span>{activeMetrics.swap_count} swap ({fmtMs(activeMetrics.total_swap_ms)})</span>
              </>
            )}
            {activeMetrics.prefetch?.triggered && (
              <>
                <span className="text-3">·</span>
                <span style={{ color: activeMetrics.prefetch.hit ? 'var(--ok)' : 'var(--text-3)' }}>
                  {activeMetrics.prefetch.hit
                    ? `prefetch tepat, hemat ${fmtMs(activeMetrics.prefetch.saved_ms)}`
                    : 'prefetch tidak terpakai'}
                </span>
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
