import React, { useState } from 'react';
import { api } from '../api';
import { fmtMs, fmtTok, latencyColor } from '../format';

const SHORT_LABELS = {
  single_plain: '1 · Single-LLM polos',
  single_rag_tool: '2 · Single-LLM + RAG + data',
  one_brain_4b: '3 · Satu otak 4B',
  orkestra_full: '4 · Orkestra penuh',
};

export default function ComparePanel({ scenarios, customers }) {
  const [customerId, setCustomerId] = useState('CUST-002');
  const [message, setMessage] = useState('Barang rusak pas dibuka, mau retur sekaligus refund ke OVO untuk pesanan INV-1045');
  const [running, setRunning] = useState(false);
  const [data, setData] = useState(null);
  const [err, setErr] = useState('');

  const runCompare = async (msg = message, cid = customerId) => {
    setRunning(true);
    setErr('');
    try {
      const res = await api.compare({ message: msg, customer_id: cid });
      setData(res);
    } catch (e) {
      setErr(e.message);
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="panel-scroll" style={{ width: '100%' }}>
      <div className="section-card">
        <div className="section-header" style={{ marginBottom: 4 }}>
          <h2 className="section-title">Bandingkan 4 konfigurasi berdampingan</h2>
          <select
            className="input"
            defaultValue=""
            disabled={running}
            onChange={(e) => {
              const sc = (scenarios || []).find((s) => s.id === e.target.value);
              if (sc) {
                setCustomerId(sc.customer_id);
                setMessage(sc.message);
                runCompare(sc.message, sc.customer_id);
              }
            }}
          >
            <option value="" disabled>Pilih skenario uji…</option>
            {(scenarios || []).map((sc, i) => (
              <option key={sc.id} value={sc.id}>{i + 1} · {sc.title}</option>
            ))}
          </select>
        </div>

        <p className="text-2" style={{ margin: '0 0 12px', fontSize: 13 }}>
          Menjalankan pertanyaan yang sama pada empat konfigurasi untuk melihat perbandingan ketepatan data, kepatuhan SOP, dan biaya token.
        </p>

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <select className="input" value={customerId} onChange={(e) => setCustomerId(e.target.value)} style={{ minWidth: 168 }}>
            {(customers || []).map((c) => (
              <option key={c.customer_id} value={c.customer_id}>{c.name}</option>
            ))}
          </select>
          <input
            type="text"
            className="input"
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            placeholder="Tulis pesan pelanggan…"
            style={{ flex: 1, minWidth: 240 }}
          />
          <button type="button" className="btn btn-primary" onClick={() => runCompare()} disabled={running || !message.trim()}>
            {running ? 'Membandingkan…' : 'Bandingkan'}
          </button>
        </div>
        {err && <div style={{ color: 'var(--err)', marginTop: 8, fontSize: 13 }}>{err}</div>}
      </div>

      {data && (
        <div className="compare-grid">
          {data.results.map((r, idx) => (
            <article
              key={r.mode}
              className="section-card"
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
                borderColor: idx === 3 ? 'var(--border-strong)' : 'var(--border)',
              }}
            >
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text)' }}>
                {SHORT_LABELS[r.mode] || r.label}
              </div>

              <div className="meta">
                <span style={{ color: latencyColor(r.metrics.total_wall_ms) }}>{fmtMs(r.metrics.total_wall_ms)}</span>
                {' · '}
                {fmtTok(r.metrics.tok_total)}
                {' · '}
                {r.metrics.llm_calls} panggilan
                {' · '}
                {r.metrics.swap_count} swap
                {' · '}
                rasio {r.metrics.overhead_vs_single_plain}×
              </div>

              <hr className="divider" style={{ margin: '4px 0' }} />

              <div style={{ flex: 1, fontSize: 13.5, lineHeight: 1.6, whiteSpace: 'pre-wrap' }}>
                {r.final_answer}
              </div>

              {r.evidence?.policy?.pasal_dipakai?.length > 0 && (
                <div className="meta" style={{ color: 'var(--text-3)', marginTop: 4 }}>
                  SOP-as-Code: {r.evidence.policy.pasal_dipakai.join(' · ')}
                </div>
              )}
              {r.handoff_ticket && (
                <div className="status-inline" style={{ color: 'var(--warn)', fontSize: 12 }}>
                  <span className="dot dot-warn" />
                  <span>Eskalasi agen manusia ({r.handoff_ticket.prioritas})</span>
                </div>
              )}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
