import React, { useState } from 'react';
import { fmtMs, fmtTok, fmtModelLabel, nodeLabel } from '../format';

export default function TimelinePanel({ spans, metrics, onSelectNode }) {
  const [stepIdx, setStepIdx] = useState(null);

  if (!spans || spans.length === 0) {
    return (
      <div className="panel-scroll">
        <div className="text-3" style={{ fontSize: 13 }}>
          Belum ada data timeline. Kirim pesan untuk melihat cabang paralel dan jalur kritis.
        </div>
      </div>
    );
  }

  const originT = Math.min(...spans.map((s) => s.t_queued || s.t_start || 0));
  const maxT = Math.max(...spans.map((s) => s.t_end || s.t_start || s.t_queued || originT + 0.01));
  const totalMs = Math.max(10, (maxT - originT) * 1000);
  const critNodes = new Set(metrics?.critical_path_nodes || []);
  const activeStep = stepIdx === null ? spans.length : Math.min(stepIdx, spans.length);

  return (
    <div className="panel-scroll">
      <div className="section-card">
        <div className="section-header" style={{ marginBottom: 8 }}>
          <h3 className="section-title">Timeline eksekusi dan jalur kritis</h3>
          <div className="meta">
            Total {fmtMs(metrics?.total_wall_ms || totalMs)} · jalur kritis {fmtMs(metrics?.critical_path_ms || 0)} · porsi swap {metrics?.swap_overhead_pct || 0}%
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <button type="button" className="btn btn-sm" onClick={() => setStepIdx(1)}>
            Awal
          </button>
          <input
            type="range"
            className="budget-slider"
            style={{ flex: 1 }}
            min="1"
            max={spans.length}
            value={activeStep}
            onChange={(e) => setStepIdx(Number(e.target.value))}
            aria-label="Putar ulang langkah demi langkah"
          />
          <span className="meta" style={{ minWidth: 96, textAlign: 'right' }}>
            Langkah {activeStep} / {spans.length}
          </span>
          <button type="button" className="btn btn-sm" onClick={() => setStepIdx(spans.length)}>
            Semua
          </button>
        </div>
      </div>

      <div className="section-card">
        <div style={{ display: 'flex', gap: 16, marginBottom: 12, fontSize: 12 }} className="text-2">
          <span className="status-inline"><span className="dot dot-accent" /> Jalur kritis</span>
          <span className="status-inline"><span className="dot dot-ok" /> Node deterministik</span>
          <span className="status-inline"><span className="dot dot-warn" /> Waktu muat model</span>
          <span className="status-inline"><span className="dot dot-muted" /> Cabang paralel</span>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {spans.slice(0, activeStep).map((sp) => {
            const startMs = Math.max(0, ((sp.t_start || sp.t_queued) - originT) * 1000);
            const durMs = Math.max(4, sp.duration_ms || ((sp.t_end || sp.t_start) - sp.t_start) * 1000);
            const swapMs = sp.swap_ms || 0;
            const leftPct = Math.min(96, (startMs / totalMs) * 100);
            const widthPct = Math.max(1.5, Math.min(100 - leftPct, (durMs / totalMs) * 100));
            const swapWidthPct = Math.min(leftPct, (swapMs / totalMs) * 100);
            const isCrit = critNodes.has(sp.node_id);

            return (
              <div
                key={sp.span_id}
                onClick={() => onSelectNode && onSelectNode(sp.node_id)}
                style={{
                  display: 'grid',
                  gridTemplateColumns: '176px 1fr 140px',
                  alignItems: 'center',
                  gap: 12,
                  padding: '6px 8px',
                  borderRadius: 6,
                  cursor: 'pointer',
                  background: isCrit ? 'var(--surface-2)' : 'transparent',
                }}
              >
                <div>
                  <div style={{ fontSize: 13, fontWeight: 500, color: 'var(--text)' }}>
                    {nodeLabel(sp.node_id)}
                  </div>
                  <div className="meta" style={{ color: 'var(--text-3)' }}>
                    {fmtModelLabel(sp.model)}{isCrit ? ' · kritis' : ''}
                  </div>
                </div>

                <div style={{ position: 'relative', height: 20, background: 'var(--bg)', borderRadius: 4, border: '1px solid var(--border)' }}>
                  {swapWidthPct > 0 && (
                    <div
                      title={`Muat model: ${fmtMs(swapMs)}`}
                      style={{
                        position: 'absolute',
                        left: `${Math.max(0, leftPct - swapWidthPct)}%`,
                        width: `${swapWidthPct}%`,
                        top: 3,
                        bottom: 3,
                        background: 'var(--warn)',
                        borderRadius: 2,
                      }}
                    />
                  )}
                  <div
                    title={`Durasi: ${fmtMs(sp.duration_ms)} · ${fmtTok(sp.tok_prompt + sp.tok_output)}`}
                    style={{
                      position: 'absolute',
                      left: `${leftPct}%`,
                      width: `${widthPct}%`,
                      top: 3,
                      bottom: 3,
                      background:
                        sp.status === 'skipped'
                          ? 'var(--text-3)'
                          : sp.model === 'python'
                            ? 'var(--ok)'
                            : isCrit
                              ? 'var(--accent)'
                              : 'var(--border-strong)',
                      borderRadius: 2,
                    }}
                  />
                </div>

                <div className="meta" style={{ textAlign: 'right' }}>
                  {fmtMs(sp.duration_ms)} · {fmtTok(sp.tok_prompt + sp.tok_output)}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {activeStep > 0 && spans[activeStep - 1] && (
        <div className="section-card">
          <div className="section-header" style={{ marginBottom: 8 }}>
            <h4 className="section-title">Keluaran langkah {activeStep}: {nodeLabel(spans[activeStep - 1].node_id)}</h4>
            <span className="meta">{fmtMs(spans[activeStep - 1].duration_ms)}</span>
          </div>
          <pre className="code-block">{JSON.stringify(spans[activeStep - 1].output_json, null, 2)}</pre>
        </div>
      )}
    </div>
  );
}
