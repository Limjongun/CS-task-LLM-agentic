import React from 'react';

const ORIGIN_LABEL = {
  user: 'pengguna',
  sop: 'SOP (tidak tepercaya)',
  db: 'database (tidak tepercaya)',
  tool: 'alat deterministik',
  system: 'sistem',
};

export default function BlackboardPanel({ blackboardEvents, snapshot }) {
  const factsMap = snapshot?.facts || {};
  const entries =
    Object.keys(factsMap).length > 0
      ? Object.values(factsMap)
      : (blackboardEvents || []).map((ev, idx) => ({
          key: ev.key || `fakta-${idx}`,
          origin: ev.origin || 'system',
          trusted: ev.trusted ?? true,
          confidence: ev.confidence ?? 1.0,
          suspicious_patterns: ev.suspicious_patterns || [],
          value: ev.preview,
        }));

  const secEvents = snapshot?.security_events || [];

  return (
    <div className="panel-scroll">
      <div className="section-card">
        <div className="section-header" style={{ marginBottom: 4 }}>
          <h3 className="section-title">Blackboard fakta bertipe</h3>
          <span className="meta">{entries.length} fakta</span>
        </div>
        <div className="text-2" style={{ fontSize: 12.5 }}>
          Setiap fakta membawa label asal dan tingkat kepercayaan. Data dari SOP dan database tidak boleh mengubah rencana atau memicu aksi tulis.
        </div>
      </div>

      {secEvents.length > 0 && (
        <div className="section-card" style={{ borderColor: 'var(--err)' }}>
          <div className="section-header" style={{ marginBottom: 8 }}>
            <span className="status-inline" style={{ color: 'var(--err)' }}>
              <span className="dot dot-err" />
              <span>Pola injeksi tertahan ({secEvents.length})</span>
            </span>
          </div>
          {secEvents.map((ev, idx) => (
            <div key={idx} className="meta" style={{ marginTop: 4, color: 'var(--text)' }}>
              {ev.origin} · {ev.key} · pola: <span style={{ color: 'var(--err)' }}>{ev.patterns.join(', ')}</span>
            </div>
          ))}
        </div>
      )}

      {entries.length === 0 ? (
        <div className="text-3" style={{ fontSize: 13, padding: '8px 0' }}>
          Belum ada fakta ditulis ke Blackboard. Kirim pesan untuk melihat fakta masuk satu per satu.
        </div>
      ) : (
        <div className="section-card" style={{ padding: 0 }}>
          {entries.map((item, idx) => (
            <div
              key={`${item.key}-${idx}`}
              style={{
                padding: 16,
                borderBottom: idx < entries.length - 1 ? '1px solid var(--border)' : 'none',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 8, flexWrap: 'wrap' }}>
                <span className="mono" style={{ fontSize: 12.5, fontWeight: 500 }}>{item.key}</span>
                <div className="meta" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span>asal: {ORIGIN_LABEL[item.origin] || item.origin}</span>
                  <span className="text-3">·</span>
                  <span className="status-inline" style={{ color: item.trusted ? 'var(--ok)' : 'var(--err)', fontSize: 11.5 }}>
                    <span className={`dot ${item.trusted ? 'dot-ok' : 'dot-err'}`} />
                    <span>{item.trusted ? 'tepercaya' : 'tidak tepercaya'}</span>
                  </span>
                  <span className="text-3">·</span>
                  <span>keyakinan {Math.round((item.confidence ?? 1) * 100)}%</span>
                </div>
              </div>

              {item.suspicious_patterns?.length > 0 && (
                <div style={{ marginBottom: 8, fontSize: 12, color: 'var(--err)' }}>
                  Pola mencurigakan terdeteksi: {item.suspicious_patterns.join(', ')}
                </div>
              )}

              <pre className="code-block">
                {typeof item.value === 'string' ? item.value : JSON.stringify(item.value, null, 2)}
              </pre>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
