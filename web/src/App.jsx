import React, { useState, useEffect, useCallback } from 'react';
import { MessageSquare, Columns, BarChart3, Sliders } from 'lucide-react';
import { api } from './api';
import ChatPanel from './components/ChatPanel';
import ChainGraph from './components/ChainGraph';
import BlackboardPanel from './components/BlackboardPanel';
import InspectorPanel from './components/InspectorPanel';
import TimelinePanel from './components/TimelinePanel';
import ComparePanel from './components/ComparePanel';
import MetricsPanel from './components/MetricsPanel';
import StudioPanel from './components/StudioPanel';
import EvidenceDrawer from './components/EvidenceDrawer';
import CommerceDrawer from './components/CommerceDrawer';

export default function App() {
  const [mainTab, setMainTab] = useState('workspace'); // workspace | compare | metrics | studio
  const [rightTab, setRightTab] = useState('graph');   // graph | blackboard | inspector | timeline

  const [health, setHealth] = useState(null);
  const [scenarios, setScenarios] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [modelsList, setModelsList] = useState([]);
  const [modelSlots, setModelSlots] = useState(null);
  const [agentAssignments, setAgentAssignments] = useState({});

  const [customerId, setCustomerId] = useState('CUST-001');
  const [sessionId, setSessionId] = useState(null);
  const [sessionContext, setSessionContext] = useState(null);
  const [mode, setMode] = useState('orkestra_full');
  const [tokenBudget, setTokenBudget] = useState(4000);
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [streamingAnswer, setStreamingAnswer] = useState('');
  const [forking, setForking] = useState(false);

  // Active run visualization state
  const [hasRun, setHasRun] = useState(false);
  const [activeConvId, setActiveConvId] = useState(null);
  const [nodeStates, setNodeStates] = useState({});
  const [plannedEdges, setPlannedEdges] = useState([]);
  const [activeEdgeIds, setActiveEdgeIds] = useState(() => new Set());
  const [blackboardEvents, setBlackboardEvents] = useState([]);
  const [blackboardSnapshot, setBlackboardSnapshot] = useState(null);
  const [activeSpans, setActiveSpans] = useState([]);
  const [activeMetrics, setActiveMetrics] = useState(null);
  const [selectedNodeId, setSelectedNodeId] = useState(null);
  const [loadingModel, setLoadingModel] = useState(null);
  const [fitTrigger, setFitTrigger] = useState(0);
  const [drawerItem, setDrawerItem] = useState(null);
  const [commerceDrawer, setCommerceDrawer] = useState({ open: false, tab: 'session' });

  const bootstrap = useCallback(async () => {
    try {
      const [h, sc, mod] = await Promise.all([api.health(), api.scenarios(), api.models()]);
      setHealth(h);
      setScenarios(sc.scenarios || []);
      setCustomers(sc.customers || []);
      setModelSlots(mod.pool);
      setModelsList(Object.keys(mod.pool?.models || {}));
      setAgentAssignments(mod.agent_assignments || {});
    } catch (err) {
      console.error('Bootstrap error:', err);
    }
  }, []);

  useEffect(() => {
    bootstrap();
  }, [bootstrap]);

  const pulseEdge = useCallback((source, target) => {
    const eid = `${source}->${target}`;
    setPlannedEdges((prev) => {
      if (prev.some(([s, t]) => s === source && t === target)) return prev;
      return [...prev, [source, target]];
    });
    setActiveEdgeIds((prev) => {
      const next = new Set(prev);
      next.add(eid);
      return next;
    });
    // Dash aktif 600 ms lalu kembali default (Bagian 6.4 & 8)
    setTimeout(() => {
      setActiveEdgeIds((prev) => {
        if (!prev.has(eid)) return prev;
        const next = new Set(prev);
        next.delete(eid);
        return next;
      });
    }, 600);
  }, []);

  const initialWaitingStates = useCallback(() => {
    const base = ['gatekeeper', 'router', 'planner', 'librarian', 'analyst', 'policy_engine', 'writer', 'auditor'];
    const map = {};
    base.forEach((id) => {
      map[id] = {
        status: 'waiting',
        model: id === 'policy_engine' ? 'python' : (mode === 'one_brain_4b' ? 'qwen35-4b' : (agentAssignments[id] || '')),
      };
    });
    return map;
  }, [agentAssignments, mode]);

  const handleNewConversation = async (nextCustomerId = null) => {
    if (sessionId) {
      api.resetSession(sessionId).catch(() => {});
    }
    if (nextCustomerId) setCustomerId(nextCustomerId);
    setSessionId(null);
    setSessionContext(null);
    setMessages([]);
    setStreamingAnswer('');
    setHasRun(false);
    setNodeStates({});
    setPlannedEdges([]);
    setActiveEdgeIds(new Set());
    setBlackboardEvents([]);
    setBlackboardSnapshot(null);
    setActiveSpans([]);
    setActiveMetrics(null);
    setSelectedNodeId(null);
    setDrawerItem(null);
  };

  const handleCustomerChange = (nextCid) => {
    if (nextCid !== customerId) {
      handleNewConversation(nextCid);
    }
  };

  const sendMessage = async (text, overrideCustomerId = null, forceFreshSession = false) => {
    const cid = overrideCustomerId || customerId;
    const activeSid = forceFreshSession ? null : sessionId;
    if (forceFreshSession) {
      setSessionId(null);
      setSessionContext(null);
    }
    setLoading(true);
    setStreamingAnswer('');
    setHasRun(true);
    setNodeStates(initialWaitingStates());
    setPlannedEdges([]);
    setActiveEdgeIds(new Set());
    setBlackboardEvents([]);
    setBlackboardSnapshot(null);
    setActiveSpans([]);
    setActiveMetrics(null);
    setSelectedNodeId(null);
    setLoadingModel(null);
    setFitTrigger((n) => n + 1);

    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: 'user', text, customer_id: cid },
    ]);

    try {
      const { conv_id, session_id: returnedSid, stream_url } = await api.startChat({
        message: text,
        customer_id: cid,
        session_id: activeSid,
        mode,
        token_budget: tokenBudget,
      });
      setActiveConvId(conv_id);
      if (returnedSid) setSessionId(returnedSid);

      await new Promise((resolve) => {
        const es = new EventSource(stream_url);

        const updateNode = (nid, patch) => {
          setNodeStates((prev) => ({
            ...prev,
            [nid]: { ...(prev[nid] || {}), ...patch },
          }));
        };

        es.addEventListener('plan.ready', (e) => {
          const tasks = JSON.parse(e.data).data?.tasks || [];
          setNodeStates((prev) => {
            const next = { ...prev };
            tasks.forEach((t) => {
              if (!next[t.id] || next[t.id].status === 'waiting') {
                next[t.id] = { status: 'waiting', model: t.model || next[t.id]?.model || '' };
              }
            });
            return next;
          });
          const newEdges = [];
          tasks.forEach((t) => {
            (t.deps || []).forEach((d) => newEdges.push([d, t.id]));
          });
          setPlannedEdges((prev) => [...prev, ...newEdges]);
          setFitTrigger((n) => n + 1);
        });

        es.addEventListener('node.queued', (e) => {
          const d = JSON.parse(e.data).data;
          updateNode(d.node_id, { status: 'waiting', model: d.model });
        });

        es.addEventListener('model.loading', (e) => {
          const d = JSON.parse(e.data).data;
          setLoadingModel({ model: d.model, slot: d.slot });
          if (d.node_id) {
            updateNode(d.node_id, { status: 'waiting-model', model: d.model });
          }
        });

        es.addEventListener('model.loaded', (e) => {
          const d = JSON.parse(e.data).data;
          setLoadingModel(null);
          setModelSlots((prev) => ({
            ...(prev || {}),
            slot_a: d.slots?.slot_a,
            slot_b: d.slots?.slot_b,
            cpu_loaded: d.slots?.cpu || [],
            vram: d.vram || prev?.vram,
          }));
        });

        es.addEventListener('node.running', (e) => {
          const d = JSON.parse(e.data).data;
          updateNode(d.node_id, {
            status: 'running',
            model: d.model,
            swap_ms: d.swap_ms || 0,
            live_tokens: 0,
            started_at: Date.now(),
          });
        });

        es.addEventListener('node.token', (e) => {
          const d = JSON.parse(e.data).data;
          updateNode(d.node_id, { live_tokens: d.token_count });
        });

        es.addEventListener('node.retry', (e) => {
          const d = JSON.parse(e.data).data;
          updateNode(d.node_id, { status: 'retry' });
        });

        es.addEventListener('node.skipped', (e) => {
          const d = JSON.parse(e.data).data;
          updateNode(d.node_id, { status: 'skipped', model: 'skipped', skip_reason: d.reason || 'tidak dibutuhkan' });
        });

        es.addEventListener('node.done', (e) => {
          const d = JSON.parse(e.data).data;
          updateNode(d.node_id, {
            status: 'done',
            model: d.model,
            duration_ms: d.duration_ms,
            swap_ms: d.swap_ms || 0,
            tok_prompt: d.tok_prompt || 0,
            tok_output: d.tok_output || 0,
          });
        });

        es.addEventListener('edge.fired', (e) => {
          const d = JSON.parse(e.data).data;
          pulseEdge(d.source, d.target);
        });

        es.addEventListener('blackboard.write', (e) => {
          const d = JSON.parse(e.data).data;
          setBlackboardEvents((prev) => [...prev, d]);
        });

        es.addEventListener('answer.delta', (e) => {
          const d = JSON.parse(e.data).data;
          setStreamingAnswer((prev) => (d.reset ? d.delta : prev + d.delta));
        });

        es.addEventListener('conv.done', async () => {
          es.close();
          setLoadingModel(null);
          setStreamingAnswer('');
          try {
            const fullRes = await api.getChatResult(conv_id);
            setActiveSpans(fullRes.spans || []);
            setActiveMetrics(fullRes.metrics || null);
            setBlackboardSnapshot(fullRes.blackboard || null);
            if (fullRes.model_slots) setModelSlots(fullRes.model_slots);
            if (fullRes.session_id) setSessionId(fullRes.session_id);
            if (fullRes.session_context) setSessionContext(fullRes.session_context);

            // Tandai node yang tidak terpakai pada rencana sebagai dilewati
            setNodeStates((prev) => {
              const executedIds = new Set((fullRes.spans || []).map((s) => s.node_id));
              const next = { ...prev };
              Object.keys(next).forEach((k) => {
                if (!executedIds.has(k) && next[k].status === 'waiting') {
                  next[k] = { ...next[k], status: 'skipped', skip_reason: 'tidak dibutuhkan' };
                }
              });
              return next;
            });

            setMessages((prev) => [
              ...prev,
              {
                id: conv_id,
                role: 'assistant',
                text: fullRes.final_answer,
                blocked: fullRes.status === 'blocked',
                auditor: fullRes.auditor,
                handoff_ticket: fullRes.handoff_ticket,
                evidence: fullRes.evidence,
                claims: fullRes.claims,
                metrics: fullRes.metrics,
              },
            ]);
            setFitTrigger((n) => n + 1);
          } finally {
            resolve();
          }
        });

        es.onerror = () => {
          es.close();
          resolve();
        };
      });
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { id: `err-${Date.now()}`, role: 'assistant', text: `Gagal menghubungi backend: ${err.message}`, blocked: true },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const handleRunScenario = (sc) => {
    setCustomerId(sc.customer_id);
    sendMessage(sc.message, sc.customer_id, true);
  };

  const handleFork = async (payload) => {
    setForking(true);
    try {
      const forked = await api.fork(payload);
      setHasRun(true);
      setActiveConvId(forked.conv_id);
      setActiveSpans(forked.spans || []);
      setActiveMetrics(forked.metrics || null);
      setBlackboardSnapshot(forked.blackboard || null);
      const nextStates = {};
      (forked.spans || []).forEach((s) => {
        nextStates[s.node_id] = {
          status: s.status,
          model: s.model,
          duration_ms: s.duration_ms,
          swap_ms: s.swap_ms,
          tok_prompt: s.tok_prompt,
          tok_output: s.tok_output,
        };
      });
      setNodeStates(nextStates);
      setFitTrigger((n) => n + 1);
      setMessages((prev) => [
        ...prev,
        {
          id: forked.conv_id,
          role: 'assistant',
          text: forked.final_answer,
          auditor: forked.auditor,
          handoff_ticket: forked.handoff_ticket,
          evidence: forked.evidence,
          claims: forked.claims,
          metrics: forked.metrics,
        },
      ]);
    } finally {
      setForking(false);
    }
  };

  const handleCustomerCreated = async (customer, session) => {
    await bootstrap();
    setCustomerId(customer.customer_id);
    setSessionId(session.session_id);
    setSessionContext({ session_id: session.session_id, turn_count: 0, active_order_id: null });
    setMessages([
      {
        id: `sys-${Date.now()}`,
        role: 'assistant',
        text: `Halo ${customer.name}, sesi baru Anda sudah aktif (${customer.customer_id} · ${customer.city}). Silakan tanya rekomendasi produk, lihat katalog, buat pesanan langsung di chat, atau cek pesanan Anda.`,
      },
    ]);
    setHasRun(false);
    setNodeStates({});
    setActiveSpans([]);
    setActiveMetrics(null);
  };

  const handleOrderCreated = (order) => {
    setSessionContext((prev) => ({
      session_id: sessionId || prev?.session_id || 'aktif',
      turn_count: (prev?.turn_count || 0) + 1,
      active_order_id: order.order_id,
      active_product_id: order.product_id,
    }));
    setMessages((prev) => [
      ...prev,
      {
        id: `ord-${order.order_id}`,
        role: 'assistant',
        text: `Pesanan ${order.order_id} (${order.product_name} ×${order.quantity}, total Rp ${new Intl.NumberFormat('id-ID').format(order.grand_total_idr)} via ${order.payment_method.toUpperCase()}) berhasil dicatat. Resi awal: ${order.tracking_number} (${order.courier}), estimasi tiba ${order.estimated_arrival}. Anda bisa langsung menanyakan status atau detail pesanan ini di chat.`,
      },
    ]);
  };

  const handleSelectNode = (nid) => {
    setSelectedNodeId(nid);
    setRightTab('inspector');
  };

  const isLive = Boolean(health?.llama_server?.live);
  const bbCount = Object.keys(blackboardSnapshot?.facts || {}).length || blackboardEvents.length;

  return (
    <div className="app-shell">
      {/* Header 48px: hanya logo + nama, 4 tab utama, satu indikator mode */}
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">OC</span>
          <h1 className="brand-name">Orkestra-CS</h1>
        </div>

        <nav className="nav-tabs" aria-label="Navigasi utama">
          <button
            type="button"
            className={`nav-tab ${mainTab === 'workspace' ? 'active' : ''}`}
            onClick={() => setMainTab('workspace')}
          >
            <MessageSquare size={14} />
            <span>Chat & Graf</span>
          </button>
          <button
            type="button"
            className={`nav-tab ${mainTab === 'compare' ? 'active' : ''}`}
            onClick={() => setMainTab('compare')}
          >
            <Columns size={14} />
            <span>Banding</span>
          </button>
          <button
            type="button"
            className={`nav-tab ${mainTab === 'metrics' ? 'active' : ''}`}
            onClick={() => setMainTab('metrics')}
          >
            <BarChart3 size={14} />
            <span>Evaluasi</span>
          </button>
          <button
            type="button"
            className={`nav-tab ${mainTab === 'studio' ? 'active' : ''}`}
            onClick={() => setMainTab('studio')}
          >
            <Sliders size={14} />
            <span>Studio</span>
          </button>
        </nav>

        <div
          className="mode-indicator"
          title={
            isLive
              ? `Terhubung ke llama-server lokal (${health?.llama_server?.url})`
              : 'Beralih otomatis saat model lokal tersedia'
          }
        >
          <span className={`dot ${isLive ? 'dot-ok' : 'dot-warn'}`} />
          <span>{isLive ? 'Lokal' : 'Simulasi'}</span>
        </div>
      </header>

      <main className="main-content">
        {mainTab === 'workspace' && (
          <div className="split-workspace">
            <ChatPanel
              scenarios={scenarios}
              customers={customers}
              messages={messages}
              loading={loading}
              streamingAnswer={streamingAnswer}
              customerId={customerId}
              setCustomerId={handleCustomerChange}
              mode={mode}
              setMode={setMode}
              tokenBudget={tokenBudget}
              setTokenBudget={setTokenBudget}
              lastTokensUsed={activeMetrics?.tok_total || 0}
              sessionContext={sessionContext}
              onNewConversation={() => handleNewConversation(null)}
              onOpenCommerce={(tab) => setCommerceDrawer({ open: true, tab })}
              onSend={(t) => sendMessage(t, null, false)}
              onRunScenario={handleRunScenario}
              onOpenEvidence={(item) => setDrawerItem(item)}
            />

            <div className="right-workspace">
              <div className="subtabs">
                <div className="subtab-group" role="tablist">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={rightTab === 'graph'}
                    className={`nav-tab ${rightTab === 'graph' ? 'active' : ''}`}
                    onClick={() => setRightTab('graph')}
                  >
                    Graf
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={rightTab === 'blackboard'}
                    className={`nav-tab ${rightTab === 'blackboard' ? 'active' : ''}`}
                    onClick={() => setRightTab('blackboard')}
                  >
                    Blackboard {bbCount > 0 ? bbCount : ''}
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={rightTab === 'inspector'}
                    className={`nav-tab ${rightTab === 'inspector' ? 'active' : ''}`}
                    onClick={() => setRightTab('inspector')}
                  >
                    Inspeksi
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={rightTab === 'timeline'}
                    className={`nav-tab ${rightTab === 'timeline' ? 'active' : ''}`}
                    onClick={() => setRightTab('timeline')}
                  >
                    Timeline
                  </button>
                </div>
              </div>

              {rightTab === 'graph' && (
                <ChainGraph
                  hasRun={hasRun}
                  nodeStates={nodeStates}
                  plannedEdges={plannedEdges}
                  activeEdgeIds={activeEdgeIds}
                  selectedNodeId={selectedNodeId}
                  onSelectNode={handleSelectNode}
                  modelSlots={modelSlots}
                  loadingModel={loadingModel}
                  activeMetrics={activeMetrics}
                  tokenBudget={tokenBudget}
                  fitTrigger={fitTrigger}
                />
              )}
              {rightTab === 'blackboard' && (
                <BlackboardPanel blackboardEvents={blackboardEvents} snapshot={blackboardSnapshot} />
              )}
              {rightTab === 'inspector' && (
                <InspectorPanel
                  spans={activeSpans}
                  selectedNodeId={selectedNodeId}
                  convId={activeConvId}
                  modelsList={modelsList}
                  onFork={handleFork}
                  forking={forking}
                />
              )}
              {rightTab === 'timeline' && (
                <TimelinePanel spans={activeSpans} metrics={activeMetrics} onSelectNode={handleSelectNode} />
              )}

              <EvidenceDrawer item={drawerItem} onClose={() => setDrawerItem(null)} />
              <CommerceDrawer
                open={commerceDrawer.open}
                initialTab={commerceDrawer.tab}
                customerId={customerId}
                customers={customers}
                sessionId={sessionId}
                onClose={() => setCommerceDrawer((prev) => ({ ...prev, open: false }))}
                onCustomerCreated={handleCustomerCreated}
                onOrderCreated={handleOrderCreated}
                onAskInChat={(prompt) => sendMessage(prompt, null, false)}
              />
            </div>
          </div>
        )}

        {mainTab === 'compare' && <ComparePanel scenarios={scenarios} customers={customers} />}
        {mainTab === 'metrics' && <MetricsPanel />}
        {mainTab === 'studio' && (
          <StudioPanel
            onModelsUpdated={(m) => {
              if (m.pool) setModelSlots(m.pool);
              if (m.agent_assignments) setAgentAssignments(m.agent_assignments);
              bootstrap();
            }}
          />
        )}
      </main>
    </div>
  );
}
