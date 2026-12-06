import React, { useState, useEffect } from 'react';
import {
  fmtMs,
  fmtInt,
  fmtGB,
  fmtModelLabel,
  nodeLabel,
} from '../format';

export default function InspectorPanel({ spans, selectedNodeId, convId, modelsList, onFork, forking }) {
  const span = (spans || []).find((s) => s.node_id === selectedNodeId || s.agent === selectedNodeId) || (spans || [])[0];
  const [overridePrompt, setOverridePrompt] = useState('');
  const [overrideModel, setOverrideModel] = useState('');

  useEffect(() => {
    setOverridePrompt('');
    setOverrideModel(span?.model || '');
  }, [selectedNodeId, convId]);

  if (!span) {
    return (
      <div className="panel-scroll">
        <div className="text-3" style={{ fontSize: 13 }}>
          Klik salah satu node pada Graf untuk memeriksa masukan, keluaran JSON, waktu, token, atau menjalankan ulang dari titik tersebut.
        </div>
      </div>
    );
  }

  const handleFork = () => {
    if (!convId || !onFork) return;
    const payload = {
      parent_conv_id: convId,
      fork_from_node: span.node_id,
    };
    if (overridePrompt.trim()) {
      payload.prompt_overrides = { [span.agent]: overridePrompt.trim() };
    }
    if (overrideModel && overrideModel !== span.model && overrideModel !== 'python') {
      payload.model_overrides = { [span.agent]: overrideModel };
    }
    onFork(payload);
  };

  return (
    <div className="panel-scroll">
      <div className="section-card">
        <div className="section-header" style={{ marginBottom: 8 }}>
          <div>
            <h3 className="section-title">{nodeLabel(span.node_id)}</h3>
            <div className="meta" style={{ marginTop: 2 }}>
              {fmtModelLabel(span.model)} · {span.prompt_version} ·{' '}
              <span style={{ color: span.json_valid_first ? 'var(--ok)' : 'var(--warn)' }}>
                {span.json_valid_first ? 'JSON valid percobaan pertama' : `ulang ${span.retry_count} kali`}
              </span>
            </div>
          </div>
          <span className="status-inline">
            <span className={`dot ${span.status === 'done' ? 'dot-ok' : span.status === 'failed' ? 'dot-err' : 'dot-muted'}`} />
            <span className="text-2">{span.status === 'done' ? 'Selesai' : span.status}</span>
          </span>
        </div>

        <hr className="divider" />

        <div className="meta" style={{ display: 'flex', flexWrap: 'wrap', gap: 16 }}>
          <span>Durasi: <strong style={{ color: 'var(--text)' }}>{fmtMs(span.duration_ms)}</strong></span>
          <span>Swap: <strong style={{ color: 'var(--text)' }}>{fmtMs(span.swap_ms)}</strong></span>
          <span>Prompt: <strong style={{ color: 'var(--text)' }}>{fmtInt(span.tok_prompt)} token</strong></span>
          <span>Cache prefix: <strong style={{ color: 'var(--text)' }}>{fmtInt(span.tok_cached)} token</strong></span>
          <span>Keluaran: <strong style={{ color: 'var(--text)' }}>{fmtInt(span.tok_output)} token</strong></span>
          <span>Kecepatan: <strong style={{ color: 'var(--text)' }}>{span.tok_per_sec || 0} token/s</strong></span>
          <span>VRAM puncak: <strong style={{ color: 'var(--text)' }}>{fmtGB(span.vram_peak_mb)} GB</strong></span>
        </div>

        {span.taint_labels?.length > 0 && (
          <div className="meta" style={{ marginTop: 8 }}>
            Label asal dibaca:{' '}
            {span.taint_labels.map((tl, i) => (
              <span key={i} style={{ color: tl.trusted ? 'var(--text)' : 'var(--err)', marginRight: 8 }}>
                {tl.key} ({tl.origin})
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Jalankan ulang dari node ini (Time-travel fork) */}
      {span.model !== 'python' && span.status === 'done' && (
        <div className="section-card">
          <div className="section-header" style={{ marginBottom: 4 }}>
            <h4 className="section-title">Jalankan ulang dari titik ini</h4>
          </div>
          <p className="text-2" style={{ margin: '0 0 12px', fontSize: 12.5 }}>
            Node sebelum {nodeLabel(span.node_id)} memakai hasil tersimpan, hanya node ini dan lanjutannya yang dieksekusi ulang.
          </p>
          <div style={{ display: 'flex', gap: 8, marginBottom: 8, flexWrap: 'wrap' }}>
            <select className="input" value={overrideModel} onChange={(e) => setOverrideModel(e.target.value)} style={{ minWidth: 200 }}>
              {(modelsList || ['qwen35-4b', 'qwen35-2b', 'qwen35-0.8b-cpu']).map((m) => (
                <option key={m} value={m}>{fmtModelLabel(m)}</option>
              ))}
            </select>
            <button type="button" className="btn btn-primary" onClick={handleFork} disabled={forking}>
              {forking ? 'Menjalankan ulang…' : 'Jalankan ulang dari sini'}
            </button>
          </div>
          <textarea
            className="input code"
            rows={3}
            style={{ width: '100%' }}
            value={overridePrompt}
            onChange={(e) => setOverridePrompt(e.target.value)}
            placeholder={`Opsional: ubah prompt sistem untuk ${nodeLabel(span.agent)}…`}
          />
        </div>
      )}

      <div className="grid-2">
        <div className="section-card">
          <h4 className="section-title" style={{ marginBottom: 8 }}>Masukan JSON</h4>
          <pre className="code-block">{JSON.stringify(span.input_json, null, 2)}</pre>
        </div>
        <div className="section-card">
          <h4 className="section-title" style={{ marginBottom: 8 }}>Keluaran JSON</h4>
          <pre className="code-block">{JSON.stringify(span.output_json, null, 2)}</pre>
        </div>
      </div>
    </div>
  );
}
