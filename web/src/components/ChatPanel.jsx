import React, { useState, useRef, useEffect } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { fmtMs, fmtTok, fmtInt, groundingColor, budgetColor, latencyColor } from '../format';

export default function ChatPanel({
  scenarios,
  customers,
  messages,
  loading,
  streamingAnswer,
  customerId,
  setCustomerId,
  mode,
  setMode,
  tokenBudget,
  setTokenBudget,
  lastTokensUsed,
  sessionContext,
  onNewConversation,
  onOpenCommerce,
  onSend,
  onRunScenario,
  onOpenEvidence,
}) {
  const [input, setInput] = useState('');
  const [scenarioOpen, setScenarioOpen] = useState(false);
  const menuRef = useRef(null);
  const bottomRef = useRef(null);

  useEffect(() => {
    const onDocClick = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setScenarioOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length, loading, streamingAnswer]);

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!input.trim() || loading) return;
    onSend(input.trim());
    setInput('');
  };

  const selectedCustomer = (customers || []).find((c) => c.customer_id === customerId);
  const usedTok = Number(lastTokensUsed || 0);
  const overBudget = usedTok > tokenBudget;
  const bColor = budgetColor(usedTok, tokenBudget);

  return (
    <section className="chat-panel" aria-label="Panel percakapan">
      {/* Header konfigurasi tetap di atas (tidak ikut scroll) */}
      <div className="chat-controls">
        <div className="control-row">
          <select
            className="input"
            value={customerId}
            onChange={(e) => setCustomerId(e.target.value)}
            style={{ flex: 1, minWidth: 0 }}
            aria-label="Pilih pelanggan"
            title={selectedCustomer ? `${selectedCustomer.customer_id} · ${selectedCustomer.name} (${selectedCustomer.city})` : customerId}
          >
            {(customers || []).map((c) => (
              <option key={c.customer_id} value={c.customer_id}>
                {c.name}
              </option>
            ))}
          </select>

          <select
            className="input"
            value={mode}
            onChange={(e) => setMode(e.target.value)}
            style={{ width: 124, flexShrink: 0 }}
            aria-label="Konfigurasi model"
            title="Mode orkestrasi model"
          >
            <option value="orkestra_full">Orkestra penuh</option>
            <option value="one_brain_4b">Satu otak 4B</option>
          </select>

          <button
            type="button"
            className="btn btn-sm"
            disabled={loading}
            onClick={() => onOpenCommerce && onOpenCommerce('session')}
            title="Buat sesi baru dengan nama pelanggan sendiri"
            style={{ flexShrink: 0 }}
          >
            Sesi baru
          </button>
        </div>

        <div className="budget-row">
          <span className="text-2">
            Anggaran{' '}
            <span className="mono" style={{ color: usedTok > 0 ? bColor : 'var(--text)' }}>
              {usedTok > 0 ? `${fmtInt(usedTok)} / ${fmtInt(tokenBudget)}` : fmtInt(tokenBudget)} token
            </span>
            {overBudget && (
              <span style={{ color: 'var(--err)', marginLeft: 6 }}>melewati batas</span>
            )}
          </span>
          <input
            type="range"
            className="budget-slider"
            min="1000"
            max="8000"
            step="500"
            value={tokenBudget}
            onChange={(e) => setTokenBudget(Number(e.target.value))}
            aria-label="Batas anggaran token per percakapan"
          />
        </div>

        <div className="control-row">
          <div className="scenario-wrap" ref={menuRef} style={{ flex: 1 }}>
            <button
              type="button"
              className="scenario-trigger"
              disabled={loading}
              onClick={() => setScenarioOpen((v) => !v)}
              aria-expanded={scenarioOpen}
            >
              <span>Pilih skenario</span>
              <ChevronDown size={14} color="var(--text-2)" />
            </button>

            {scenarioOpen && (
              <div className="scenario-menu" role="menu">
                {(scenarios || []).map((sc, idx) => (
                  <button
                    key={sc.id}
                    type="button"
                    role="menuitem"
                    className="scenario-item"
                    title={sc.highlights}
                    onClick={() => {
                      setScenarioOpen(false);
                      onRunScenario(sc);
                    }}
                  >
                    <span className="scenario-num">{idx + 1}</span>
                    <span>{sc.title}</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <button
            type="button"
            className="btn"
            disabled={loading}
            onClick={() => onOpenCommerce && onOpenCommerce('catalog')}
            title="Lihat katalog produk atau buat pesanan baru"
            style={{ flexShrink: 0 }}
          >
            Katalog & Pesan
          </button>

          {messages.length > 0 && (
            <button
              type="button"
              className="btn"
              disabled={loading}
              onClick={onNewConversation}
              title="Bersihkan percakapan saat ini"
              style={{ flexShrink: 0 }}
            >
              Reset
            </button>
          )}
        </div>

        {sessionContext && sessionContext.turn_count > 0 && (
          <div className="meta" style={{ color: 'var(--text-3)' }}>
            Sesi aktif · giliran {sessionContext.turn_count}
            {sessionContext.active_order_id ? ` · pesanan ${sessionContext.active_order_id}` : ''}
            {sessionContext.active_product_id ? ` · produk ${sessionContext.active_product_id}` : ''}
          </div>
        )}
      </div>

      {/* Daftar percakapan */}
      <div className="chat-messages">
        {messages.length === 0 && (
          <div className="text-3" style={{ fontSize: 13, paddingTop: 12 }}>
            Pilih skenario di atas atau tulis pesan pelanggan untuk memulai.
          </div>
        )}

        {messages.map((m) => {
          if (m.role === 'user') {
            return (
              <div key={m.id} className="msg-user-wrap">
                <div className="msg-user" title={`Pelanggan: ${m.customer_id || customerId}`}>
                  {m.text}
                </div>
              </div>
            );
          }

          const groundingPct = m.auditor ? Math.round((m.auditor.skor_grounding || 0) * 100) : null;
          const sopCount = m.evidence?.sop?.length || 0;
          const dbCount = m.evidence?.db_facts?.length || 0;

          return (
            <article key={m.id} className="msg-bot">
              <div className="msg-bot-meta">
                <span className="msg-bot-sender">TokoKita CS</span>
                {m.metrics && (
                  <>
                    <span className="text-3">·</span>
                    <span className="meta" style={{ color: latencyColor(m.metrics.total_wall_ms) }}>
                      {fmtMs(m.metrics.total_wall_ms)}
                    </span>
                    <span className="text-3">·</span>
                    <span className="meta">{fmtTok(m.metrics.tok_total)}</span>
                  </>
                )}
                {groundingPct !== null && (
                  <>
                    <span className="text-3">·</span>
                    <span className="meta" style={{ color: groundingColor(groundingPct) }}>
                      grounding {groundingPct}%
                    </span>
                  </>
                )}
              </div>

              {m.blocked && (
                <div className="msg-blocked-note">
                  <span className="dot dot-err" />
                  <span>Diblokir oleh {m.metrics?.blocked_by === 'gatekeeper' ? 'Penjaga Gerbang' : 'lapisan pertahanan'}</span>
                </div>
              )}

              <div className="msg-bot-body">{m.text}</div>

              {m.handoff_ticket && (
                <div className="handoff-block">
                  <div className="handoff-title">
                    <span className="dot dot-warn" />
                    <span>Eskalasi ke agen manusia · prioritas {m.handoff_ticket.prioritas}</span>
                  </div>
                  <div>{m.handoff_ticket.ringkasan}</div>
                  <div className="text-3" style={{ fontSize: 12, marginTop: 4 }}>
                    Alasan: {m.handoff_ticket.alasan_eskalasi}
                  </div>
                </div>
              )}

              {m.evidence && (sopCount > 0 || dbCount > 0 || m.evidence.policy?.summary_facts?.length > 0) && (
                <button
                  type="button"
                  className="evidence-link"
                  onClick={() => onOpenEvidence && onOpenEvidence(m)}
                >
                  <span>Bukti: {sopCount} SOP · {dbCount} data</span>
                  <ChevronRight size={14} />
                </button>
              )}
            </article>
          );
        })}

        {loading && (
          <article className="msg-bot">
            <div className="msg-bot-meta">
              <span className="dot dot-accent dot-pulse" />
              <span className="msg-bot-sender">TokoKita CS</span>
              <span className="text-3">·</span>
              <span className="text-2">{streamingAnswer ? 'menulis…' : 'memproses di orkestrator…'}</span>
            </div>
            {streamingAnswer && <div className="msg-bot-body">{streamingAnswer}</div>}
          </article>
        )}
        <div ref={bottomRef} />
      </div>

      {/* Input pesan */}
      <form className="chat-input-bar" onSubmit={handleSubmit}>
        <input
          type="text"
          className="chat-input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Tulis pesan pelanggan…"
          disabled={loading}
          aria-label="Tulis pesan pelanggan"
        />
        <button type="submit" className="btn btn-primary" disabled={loading || !input.trim()}>
          Kirim
        </button>
      </form>
    </section>
  );
}
