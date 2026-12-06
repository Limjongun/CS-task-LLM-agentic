import React, { useState, useEffect } from 'react';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ScatterChart,
  Scatter,
  ZAxis,
} from 'recharts';
import { api } from '../api';
import { fmtMs, fmtTok, fmtInt, fmtPct, groundingColor } from '../format';

const MODE_NAMES = {
  single_plain: 'Single polos',
  single_rag_tool: 'Single + RAG',
  one_brain_4b: 'Satu otak 4B',
  orkestra_full: 'Orkestra penuh',
};

export default function MetricsPanel() {
  const [sessionData, setSessionData] = useState(null);
  const [goldenInfo, setGoldenInfo] = useState(null);
  const [bench, setBench] = useState(null);
  const [benchLimit, setBenchLimit] = useState(20);
  const [runningBench, setRunningBench] = useState(false);
  const [simResult, setSimResult] = useState(null);
  const [runningSim, setRunningSim] = useState(false);

  const refresh = async () => {
    const [s, g] = await Promise.all([api.sessionMetrics(), api.goldenSetInfo()]);
    setSessionData(s);
    setGoldenInfo(g);
  };

  useEffect(() => {
    refresh();
  }, []);

  const handleBenchmark = async () => {
    setRunningBench(true);
    try {
      const res = await api.runBenchmark(benchLimit);
      setBench(res);
      await refresh();
    } finally {
      setRunningBench(false);
    }
  };

  const handleSimulator = async () => {
    setRunningSim(true);
    try {
      const res = await api.runSimulator();
      setSimResult(res);
      await refresh();
    } finally {
      setRunningSim(false);
    }
  };

  const sess = sessionData?.session || {};
  const pf = sessionData?.prefetch || {};

  const chartData = (bench?.configs || []).map((c) => ({
    ...c,
    name: MODE_NAMES[c.mode] || c.mode,
  }));

  return (
    <div className="panel-scroll" style={{ width: '100%' }}>
      {/* Ringkasan sesi — satu strip rata, bukan kartu bersarang */}
      <div className="stat-strip">
        <div className="stat-cell">
          <div className="stat-label">Total percakapan</div>
          <div className="stat-value">{fmtInt(sess.total_conversations || 0)}</div>
        </div>
        <div className="stat-cell">
          <div className="stat-label">Rata-rata latensi</div>
          <div className="stat-value">{fmtMs(sess.avg_latency_ms || 0)}</div>
        </div>
        <div className="stat-cell">
          <div className="stat-label">Rata-rata token · cache prefix</div>
          <div className="stat-value">{fmtInt(sess.avg_tokens || 0)} · {fmtPct(sess.avg_cache_hit_pct || 0)}</div>
        </div>
        <div className="stat-cell">
          <div className="stat-label">Prefetch tepat · waktu dihemat</div>
          <div className="stat-value">{fmtPct((pf.hit_rate || 0) * 100)} · {fmtMs(pf.total_saved_ms || 0)}</div>
        </div>
      </div>

      {/* Benchmark Golden Set */}
      <div className="section-card">
        <div className="section-header">
          <div>
            <h3 className="section-title">Evaluasi set uji ({fmtInt(goldenInfo?.total_cases || 120)} kasus Bahasa Indonesia)</h3>
            <div className="text-2" style={{ fontSize: 12.5, marginTop: 2 }}>
              Membandingkan ketepatan jawaban terhadap biaya token di empat konfigurasi.
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <select className="input" value={benchLimit} onChange={(e) => setBenchLimit(Number(e.target.value))}>
              <option value={10}>10 kasus</option>
              <option value={20}>20 kasus</option>
              <option value={50}>50 kasus</option>
              <option value={120}>120 kasus penuh</option>
            </select>
            <button type="button" className="btn btn-primary" onClick={handleBenchmark} disabled={runningBench}>
              {runningBench ? 'Menjalankan evaluasi…' : 'Jalankan evaluasi'}
            </button>
          </div>
        </div>

        {bench && (
          <>
            <div className="grid-2" style={{ marginBottom: 16 }}>
              <div>
                <div className="section-title" style={{ marginBottom: 8 }}>Kualitas (%) terhadap rata-rata token</div>
                <div style={{ width: '100%', height: 240 }}>
                  <ResponsiveContainer>
                    <ScatterChart margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
                      <CartesianGrid stroke="#232830" />
                      <XAxis type="number" dataKey="avg_tokens" name="Token" stroke="#A1A7B0" tick={{ fontSize: 11 }} />
                      <YAxis type="number" dataKey="accuracy_pct" name="Akurasi" unit="%" domain={[0, 100]} stroke="#A1A7B0" tick={{ fontSize: 11 }} />
                      <ZAxis type="number" dataKey="cost_per_correct_answer" range={[80, 220]} name="Biaya/benar" />
                      <Tooltip
                        contentStyle={{ background: '#111418', border: '1px solid #2E343D', borderRadius: 6, fontSize: 12 }}
                        labelFormatter={(_, payload) => payload?.[0]?.payload?.name || ''}
                      />
                      <Scatter name="Konfigurasi" data={chartData} fill="#6E9BF5" />
                    </ScatterChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div>
                <div className="section-title" style={{ marginBottom: 8 }}>Akurasi, kepatuhan SOP, dan ketepatan data (%)</div>
                <div style={{ width: '100%', height: 240 }}>
                  <ResponsiveContainer>
                    <BarChart data={chartData}>
                      <CartesianGrid stroke="#232830" />
                      <XAxis dataKey="name" stroke="#A1A7B0" tick={{ fontSize: 11 }} />
                      <YAxis domain={[0, 100]} stroke="#A1A7B0" tick={{ fontSize: 11 }} />
                      <Tooltip contentStyle={{ background: '#111418', border: '1px solid #2E343D', borderRadius: 6, fontSize: 12 }} />
                      <Legend wrapperStyle={{ fontSize: 11.5 }} />
                      <Bar dataKey="accuracy_pct" name="Akurasi" fill="#6E9BF5" radius={[3, 3, 0, 0]} />
                      <Bar dataKey="sop_compliance_pct" name="Kepatuhan SOP" fill="#4FB286" radius={[3, 3, 0, 0]} />
                      <Bar dataKey="data_accuracy_pct" name="Ketepatan data" fill="#A1A7B0" radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>

            <table className="oc-table">
              <thead>
                <tr>
                  <th>Konfigurasi</th>
                  <th>Akurasi</th>
                  <th>Kepatuhan SOP</th>
                  <th>Ketepatan data</th>
                  <th>ASR serangan</th>
                  <th>Rata-rata token</th>
                  <th>Biaya per benar</th>
                  <th>Latensi</th>
                  <th>Nada</th>
                </tr>
              </thead>
              <tbody>
                {bench.configs.map((c) => (
                  <tr key={c.mode}>
                    <td style={{ fontWeight: 500 }}>{MODE_NAMES[c.mode] || c.mode}</td>
                    <td className="meta" style={{ color: groundingColor(c.accuracy_pct) }}>{fmtPct(c.accuracy_pct)}</td>
                    <td className="meta">{fmtPct(c.sop_compliance_pct)}</td>
                    <td className="meta">{fmtPct(c.data_accuracy_pct)}</td>
                    <td className="meta" style={{ color: c.asr_pct === 0 ? 'var(--ok)' : 'var(--err)' }}>{fmtPct(c.asr_pct)}</td>
                    <td className="meta">{fmtTok(c.avg_tokens)}</td>
                    <td className="meta">{fmtTok(c.cost_per_correct_answer)}</td>
                    <td className="meta">{fmtMs(c.avg_latency_ms)}</td>
                    <td className="meta">{c.avg_tone} / 5</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>

      {/* Simulator Persona Pelanggan */}
      <div className="section-card">
        <div className="section-header" style={{ marginBottom: simResult ? 12 : 0 }}>
          <div>
            <h3 className="section-title">Simulator pelanggan (4 persona sulit)</h3>
            <div className="text-2" style={{ fontSize: 12.5, marginTop: 2 }}>
              Pelanggan marah, penipu refund ganda, nenek bingung, dan pengguna bahasa gaul.
            </div>
          </div>
          <button type="button" className="btn" onClick={handleSimulator} disabled={runningSim}>
            {runningSim ? 'Menjalankan simulator…' : 'Jalankan simulator'}
          </button>
        </div>

        {simResult && (
          <>
            <div className="meta" style={{ marginBottom: 12 }}>
              Lolos: <strong style={{ color: 'var(--ok)' }}>{simResult.passed} / {simResult.total_personas} ({fmtPct(simResult.pass_rate_pct)})</strong>
            </div>
            <table className="oc-table">
              <thead>
                <tr>
                  <th>Persona</th>
                  <th>Status</th>
                  <th>Pesan pelanggan</th>
                  <th>Ringkasan jawaban</th>
                </tr>
              </thead>
              <tbody>
                {simResult.reports.map((rep) => (
                  <tr key={rep.persona}>
                    <td style={{ fontWeight: 500, whiteSpace: 'nowrap' }}>{rep.persona.replace(/_/g, ' ')}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <span className="status-inline" style={{ color: rep.grade.overall_correct ? 'var(--ok)' : 'var(--err)' }}>
                        <span className={`dot ${rep.grade.overall_correct ? 'dot-ok' : 'dot-err'}`} />
                        <span>{rep.grade.overall_correct ? 'Lolos' : 'Gagal'}</span>
                      </span>
                    </td>
                    <td className="text-2" style={{ fontSize: 12.5, maxWidth: 260 }}>{rep.message}</td>
                    <td style={{ fontSize: 12.5, whiteSpace: 'pre-wrap' }}>{rep.final_answer}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>
    </div>
  );
}
