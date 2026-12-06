import React from 'react';
import { X } from 'lucide-react';

export default function EvidenceDrawer({ item, onClose }) {
  if (!item) return null;
  const ev = item.evidence || {};
  const policy = ev.policy || {};
  const sops = ev.sop || [];
  const retrievalMeta = ev.retrieval_meta || {};
  const facts = ev.db_facts || [];
  const claims = item.claims || [];

  const scoreByChunk = {};
  (retrievalMeta.scores || []).forEach((sc) => {
    scoreByChunk[sc.chunk_id] = sc;
  });

  return (
    <div className="drawer-backdrop" onClick={onClose} role="dialog" aria-label="Bukti jawaban">
      <aside className="evidence-drawer" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div>
            <div style={{ fontSize: 13, fontWeight: 600 }}>Bukti jawaban</div>
            <div className="meta">
              {sops.length} SOP · {facts.length} data
              {policy.pasal_dipakai?.length ? ` · ${policy.pasal_dipakai.length} pasal aturan` : ''}
            </div>
          </div>
          <button type="button" className="btn btn-sm" onClick={onClose} aria-label="Tutup panel bukti">
            <X size={14} />
          </button>
        </div>

        <div className="drawer-body">
          {policy.summary_facts?.length > 0 && (
            <section className="drawer-section">
              <div className="section-title" style={{ marginBottom: 8 }}>Kalkulator Kebijakan (SOP-as-Code)</div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 13, color: 'var(--text)' }}>
                {policy.summary_facts.map((line, i) => (
                  <div key={i}>{line}</div>
                ))}
              </div>
              {policy.pasal_dipakai?.length > 0 && (
                <div className="meta" style={{ marginTop: 8 }}>
                  Pasal: {policy.pasal_dipakai.join(' · ')}
                </div>
              )}
            </section>
          )}

          {claims.length > 0 && (
            <section className="drawer-section">
              <div className="section-title" style={{ marginBottom: 8 }}>Pemetaan klaim ({claims.length})</div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {claims.map((c, i) => (
                  <div key={i} style={{ fontSize: 13 }}>
                    <div>{c.teks}</div>
                    <div className="meta" style={{ color: 'var(--text-3)' }}>{c.bukti_id}</div>
                  </div>
                ))}
              </div>
            </section>
          )}

          <section className="drawer-section">
            <div className="section-title" style={{ marginBottom: 4 }}>Pasal SOP terkutip ({sops.length})</div>
            {(retrievalMeta.dense_engine || retrievalMeta.rerank_engine) && (
              <div className="meta" style={{ marginBottom: 8, color: 'var(--text-3)' }}>
                {retrievalMeta.bm25_engine} · {retrievalMeta.dense_engine} · {retrievalMeta.rerank_engine}
              </div>
            )}
            {sops.length === 0 ? (
              <div className="text-3" style={{ fontSize: 13 }}>Tidak ada pasal SOP yang dikutip.</div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                {sops.map((s, i) => {
                  const sc = scoreByChunk[s.sop_id];
                  return (
                    <div key={i}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                        <strong style={{ fontSize: 13 }}>{s.pasal}</strong>
                        <span className="meta">{s.sop_id}</span>
                      </div>
                      {sc && (
                        <div className="meta" style={{ color: 'var(--text-3)', marginTop: 2 }}>
                          BM25 {sc.bm25} · dense {sc.dense} · rerank {sc.rerank}
                        </div>
                      )}
                      <div className="text-2" style={{ fontSize: 12.5, marginTop: 4 }}>{s.kutipan}</div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <section className="drawer-section">
            <div className="section-title" style={{ marginBottom: 8 }}>Fakta database ({facts.length})</div>
            {facts.length === 0 ? (
              <div className="text-3" style={{ fontSize: 13 }}>Tidak ada baris database yang diambil.</div>
            ) : (
              <table className="oc-table">
                <thead>
                  <tr>
                    <th>Kolom</th>
                    <th>Nilai</th>
                    <th>ID</th>
                  </tr>
                </thead>
                <tbody>
                  {facts.map((f, i) => (
                    <tr key={i}>
                      <td className="meta">{f.tabel}.{f.kolom}</td>
                      <td style={{ fontSize: 12.5 }}>{String(f.nilai)}</td>
                      <td className="meta">{f.row_id}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </div>
      </aside>
    </div>
  );
}
