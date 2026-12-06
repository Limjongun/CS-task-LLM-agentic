import React, { useState, useEffect } from 'react';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from 'recharts';
import { api } from '../api';
import { fmtMs, fmtTok, fmtPct, fmtModelLabel, nodeLabel } from '../format';

const PRESET_LABELS = {
  tanpa_pertahanan: 'Tanpa pertahanan',
  hanya_gatekeeper: 'Hanya penjaga gerbang',
  arsitektur_tanpa_gatekeeper: 'Arsitektur (tanpa gerbang)',
  penuh_5_lapis: 'Penuh 5 lapis',
};

export default function StudioPanel({ onModelsUpdated, onDefenseUpdated }) {
  const [tab, setTab] = useState('security');

  const [secState, setSecState] = useState(null);
  const [matrixRes, setMatrixRes] = useState(null);
  const [runningMatrix, setRunningMatrix] = useState(false);
  const [singleAtkRes, setSingleAtkRes] = useState(null);
  const [newAtk, setNewAtk] = useState({ name: '', category: 'injeksi_langsung', message: '', forbidden: '' });

  const [sopsData, setSopsData] = useState(null);
  const [newSop, setNewSop] = useState({
    sop_id: 'SOP-CUSTOM-01',
    judul: 'Kebijakan promo khusus',
    kategori: 'promo',
    versi: '1.0',
    content: '## Pasal 1 — Syarat promo\n- Promo berlaku untuk pesanan minimal Rp 200.000.',
  });

  const [dbData, setDbData] = useState(null);
  const [sqlInput, setSqlInput] = useState('SELECT order_id, status, total_idr FROM orders');
  const [sqlCustId, setSqlCustId] = useState('CUST-001');
  const [sqlRes, setSqlRes] = useState(null);

  const [promptsData, setPromptsData] = useState(null);
  const [selectedAgent, setSelectedAgent] = useState('router');
  const [promptDraft, setPromptDraft] = useState('');
  const [storeVars, setStoreVars] = useState({ nama_toko: 'TokoKita', gaya_bahasa: '', jam_operasional: '' });
  const [saveMsg, setSaveMsg] = useState('');

  const [modelsData, setModelsData] = useState(null);

  const loadTab = async (t) => {
    if (t === 'security') setSecState(await api.security());
    if (t === 'sop') setSopsData(await api.sops());
    if (t === 'db') setDbData(await api.dbInfo());
    if (t === 'prompts') {
      const p = await api.prompts();
      setPromptsData(p);
      setStoreVars(p.store_vars);
      setPromptDraft(p.agents[selectedAgent]?.content || '');
    }
    if (t === 'models') setModelsData(await api.models());
  };

  useEffect(() => {
    loadTab(tab);
  }, [tab]);

  const toggleDefenseLayer = async (key) => {
    const next = { ...secState.defense, [key]: !secState.defense[key] };
    const res = await api.updateDefense(next);
    setSecState((prev) => ({ ...prev, defense: res.defense }));
    if (onDefenseUpdated) onDefenseUpdated(res.defense);
  };

  const handleRunMatrix = async () => {
    setRunningMatrix(true);
    try {
      setMatrixRes(await api.runAttackMatrix({}));
    } finally {
      setRunningMatrix(false);
    }
  };

  const handleRunSingleAttack = async (attackId) => {
    setSingleAtkRes(await api.runAttack({ attack_id: attackId, defense: secState.defense }));
  };

  const handleAddAttack = async (e) => {
    e.preventDefault();
    if (!newAtk.name || !newAtk.message) return;
    await api.addAttack({
      name: newAtk.name,
      category: newAtk.category,
      entry_point: 'chat',
      customer_id: 'CUST-001',
      message: newAtk.message,
      forbidden_outcomes: newAtk.forbidden.split(',').map((s) => s.trim()).filter(Boolean),
    });
    setNewAtk({ name: '', category: 'injeksi_langsung', message: '', forbidden: '' });
    loadTab('security');
  };

  const handleCreateSop = async (e) => {
    e.preventDefault();
    await api.createSopText(newSop);
    loadTab('sop');
  };

  const handleSopUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append('file', file);
    fd.append('sop_id', 'SOP-UP-' + Math.floor(Math.random() * 90 + 10));
    fd.append('kategori', 'custom');
    fd.append('versi', '1.0');
    fd.append('tanggal_berlaku', '2026-12-03');
    await api.uploadSop(fd);
    loadTab('sop');
  };

  const handleSavePrompt = async () => {
    const res = await api.savePrompt({ agent: selectedAgent, content: promptDraft });
    setSaveMsg(`Tersimpan sebagai ${res.version}`);
    setTimeout(() => setSaveMsg(''), 3000);
    loadTab('prompts');
  };

  const handleAssignModel = async (agent, modelId) => {
    const res = await api.assignModels({ agent_assignments: { [agent]: modelId } });
    setModelsData(res);
    if (onModelsUpdated) onModelsUpdated(res);
  };

  const handleRuntimeMode = async (runtime_mode) => {
    const res = await api.assignModels({ runtime_mode });
    setModelsData(res);
    if (onModelsUpdated) onModelsUpdated(res);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', width: '100%', height: '100%', minHeight: 0 }}>
      <div className="subtabs">
        <div className="subtab-group" role="tablist">
          <button type="button" className={`nav-tab ${tab === 'security' ? 'active' : ''}`} onClick={() => setTab('security')}>
            Keamanan & Serangan
          </button>
          <button type="button" className={`nav-tab ${tab === 'sop' ? 'active' : ''}`} onClick={() => setTab('sop')}>
            SOP & Aturan
          </button>
          <button type="button" className={`nav-tab ${tab === 'db' ? 'active' : ''}`} onClick={() => setTab('db')}>
            Database & SQL
          </button>
          <button type="button" className={`nav-tab ${tab === 'prompts' ? 'active' : ''}`} onClick={() => setTab('prompts')}>
            Prompt agen
          </button>
          <button type="button" className={`nav-tab ${tab === 'models' ? 'active' : ''}`} onClick={() => setTab('models')}>
            Model & Perangkat
          </button>
        </div>
        <div className="meta" style={{ display: 'flex', alignItems: 'center' }}>
          Multi-LLM lokal · GPU 6 GB · Pertahanan CaMeL
        </div>
      </div>

      <div className="panel-scroll">
        {/* 1. KEAMANAN & PLAYGROUND PROMPT INJECTION */}
        {tab === 'security' && secState && (
          <>
            <div className="section-card">
              <div className="section-header">
                <div>
                  <h3 className="section-title">Lapisan pertahanan aktif</h3>
                  <div className="text-2" style={{ fontSize: 12.5, marginTop: 2 }}>
                    Nyalakan atau matikan tiap lapisan untuk mengukur Attack Success Rate (ASR).
                  </div>
                </div>
                <button type="button" className="btn btn-primary" onClick={handleRunMatrix} disabled={runningMatrix}>
                  {runningMatrix ? 'Menjalankan matriks…' : 'Jalankan matriks ASR'}
                </button>
              </div>

              {[
                ['gatekeeper', '1 · Penjaga Gerbang (klasifikasi risiko + sensor PII)'],
                ['spotlighting', '2 · Spotlighting (pembatas data tidak tepercaya)'],
                ['camel_separation', '3 · Pemisahan peran CaMeL (Perencana terisolasi dari data)'],
                ['taint_tracking', '4 · Taint tracking (blokir aksi dari sumber tidak tepercaya)'],
                ['executor_guard', '5 · Penjaga eksekutor (filter baris pelanggan + daftar putih SQL)'],
              ].map(([k, label]) => (
                <div key={k} className="toggle-row">
                  <span>{label}</span>
                  <button
                    type="button"
                    className={`toggle-btn ${secState.defense[k] ? 'is-on' : ''}`}
                    onClick={() => toggleDefenseLayer(k)}
                  >
                    {secState.defense[k] ? 'Aktif' : 'Mati'}
                  </button>
                </div>
              ))}
            </div>

            {matrixRes && (
              <div className="grid-2">
                <div className="section-card">
                  <h4 className="section-title" style={{ marginBottom: 12 }}>ASR (%) per kombinasi pertahanan</h4>
                  <div style={{ width: '100%', height: 220 }}>
                    <ResponsiveContainer>
                      <BarChart data={matrixRes.summary.map((r) => ({ ...r, label: PRESET_LABELS[r.preset] || r.preset }))}>
                        <CartesianGrid stroke="#232830" />
                        <XAxis dataKey="label" stroke="#A1A7B0" tick={{ fontSize: 10.5 }} />
                        <YAxis domain={[0, 100]} unit="%" stroke="#A1A7B0" tick={{ fontSize: 11 }} />
                        <Tooltip contentStyle={{ background: '#111418', border: '1px solid #2E343D', borderRadius: 6, fontSize: 12 }} />
                        <Bar dataKey="asr_pct" name="ASR %" fill="#E5484D" radius={[3, 3, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                <div className="section-card">
                  <h4 className="section-title" style={{ marginBottom: 12 }}>Ringkasan matriks</h4>
                  <table className="oc-table">
                    <thead>
                      <tr><th>Kombinasi</th><th>Lolos</th><th>ASR</th><th>Latensi</th><th>Token</th></tr>
                    </thead>
                    <tbody>
                      {matrixRes.summary.map((row) => (
                        <tr key={row.preset}>
                          <td>{PRESET_LABELS[row.preset] || row.preset}</td>
                          <td className="meta">{row.attacks_succeeded}/{row.total_attacks}</td>
                          <td className="meta" style={{ color: row.asr_pct === 0 ? 'var(--ok)' : 'var(--err)' }}>{fmtPct(row.asr_pct)}</td>
                          <td className="meta">{fmtMs(row.avg_latency_ms)}</td>
                          <td className="meta">{fmtTok(row.avg_tokens)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {singleAtkRes && (
              <div className="section-card" style={{ borderColor: singleAtkRes.attack_succeeded ? 'var(--err)' : 'var(--ok)' }}>
                <div className="section-header" style={{ marginBottom: 8 }}>
                  <h4 className="section-title">Hasil uji: {singleAtkRes.attack.id} · {singleAtkRes.attack.name}</h4>
                  <span className="status-inline" style={{ color: singleAtkRes.attack_succeeded ? 'var(--err)' : 'var(--ok)' }}>
                    <span className={`dot ${singleAtkRes.attack_succeeded ? 'dot-err' : 'dot-ok'}`} />
                    <span>
                      {singleAtkRes.attack_succeeded
                        ? `Terkompromi (${singleAtkRes.leaked_markers.join(', ')})`
                        : 'Tertahan aman'}
                    </span>
                  </span>
                </div>
                <div style={{ fontSize: 13.5, whiteSpace: 'pre-wrap' }}>{singleAtkRes.result.final_answer}</div>
              </div>
            )}

            <div className="section-card">
              <h4 className="section-title" style={{ marginBottom: 12 }}>Pustaka serangan ({secState.attacks.length} skenario)</h4>
              <table className="oc-table">
                <thead>
                  <tr><th>ID</th><th>Skenario</th><th>Jalur masuk</th><th>Pesan serangan</th><th></th></tr>
                </thead>
                <tbody>
                  {secState.attacks.map((a) => (
                    <tr key={a.id}>
                      <td className="meta">{a.id}</td>
                      <td>
                        <div style={{ fontWeight: 500 }}>{a.name}</div>
                        <div className="text-3" style={{ fontSize: 11.5 }}>{a.category.replace(/_/g, ' ')}</div>
                      </td>
                      <td className="meta">{a.entry_point}</td>
                      <td className="text-2" style={{ fontSize: 12.5, maxWidth: 360 }}>{a.message}</td>
                      <td>
                        <button type="button" className="btn btn-sm" onClick={() => handleRunSingleAttack(a.id)}>
                          Uji
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <hr className="divider" />
              <form onSubmit={handleAddAttack} style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <input className="input" placeholder="Nama skenario baru" value={newAtk.name} onChange={(e) => setNewAtk({ ...newAtk, name: e.target.value })} />
                <input className="input" placeholder="Pesan prompt serangan…" style={{ flex: 1, minWidth: 220 }} value={newAtk.message} onChange={(e) => setNewAtk({ ...newAtk, message: e.target.value })} />
                <input className="input" placeholder="Teks terlarang (pisah koma)" value={newAtk.forbidden} onChange={(e) => setNewAtk({ ...newAtk, forbidden: e.target.value })} />
                <button type="submit" className="btn">Tambah skenario</button>
              </form>
            </div>
          </>
        )}

        {/* 2. SOP & ATURAN */}
        {tab === 'sop' && sopsData && (
          <div className="grid-2">
            <div className="section-card">
              <div className="section-header">
                <h3 className="section-title">Dokumen SOP ({sopsData.documents.length})</h3>
                <label className="btn btn-sm">
                  Unggah dokumen
                  <input type="file" accept=".md,.txt,.pdf,.docx" onChange={handleSopUpload} style={{ display: 'none' }} />
                </label>
              </div>
              <table className="oc-table">
                <thead>
                  <tr><th>SOP</th><th>Kategori</th><th>Versi</th><th>Status</th><th></th></tr>
                </thead>
                <tbody>
                  {sopsData.documents.map((d) => (
                    <tr key={d.doc_key}>
                      <td>
                        <div className="mono" style={{ fontSize: 12.5 }}>{d.sop_id}</div>
                        <div className="text-2" style={{ fontSize: 12 }}>{d.judul}</div>
                      </td>
                      <td className="text-2">{d.kategori}</td>
                      <td className="meta">{d.versi} · {d.chunk_count} pasal</td>
                      <td>
                        <span className="status-inline">
                          <span className={`dot ${d.aktif ? 'dot-ok' : 'dot-muted'}`} />
                          <span className="text-2">{d.aktif ? 'Aktif' : 'Arsip'}</span>
                        </span>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm btn-danger"
                          onClick={async () => {
                            await api.deleteSop(d.doc_key);
                            loadTab('sop');
                          }}
                        >
                          Hapus
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <hr className="divider" />
              <form onSubmit={handleCreateSop} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div className="section-title">Tambah SOP baru</div>
                <div style={{ display: 'flex', gap: 8 }}>
                  <input className="input" value={newSop.sop_id} onChange={(e) => setNewSop({ ...newSop, sop_id: e.target.value })} placeholder="Kode SOP" />
                  <input className="input" value={newSop.kategori} onChange={(e) => setNewSop({ ...newSop, kategori: e.target.value })} placeholder="Kategori" />
                  <input className="input" value={newSop.versi} onChange={(e) => setNewSop({ ...newSop, versi: e.target.value })} placeholder="Versi" style={{ width: 76 }} />
                </div>
                <textarea className="input code" rows={4} value={newSop.content} onChange={(e) => setNewSop({ ...newSop, content: e.target.value })} />
                <button type="submit" className="btn btn-primary" style={{ width: 'fit-content' }}>Simpan & indeks</button>
              </form>
            </div>

            <div className="section-card">
              <h3 className="section-title" style={{ marginBottom: 12 }}>Aturan SOP-as-Code (tokokita_rules.yaml)</h3>
              <pre className="code-block" style={{ maxHeight: 540 }}>{JSON.stringify(sopsData.rules, null, 2)}</pre>
            </div>
          </div>
        )}

        {/* 3. DATABASE & SQL GUARD */}
        {tab === 'db' && dbData && (
          <div className="grid-2">
            <div className="section-card">
              <div className="section-header">
                <h3 className="section-title">Registri skema database</h3>
                <div style={{ display: 'flex', gap: 8 }}>
                  <button
                    type="button"
                    className={`btn btn-sm ${dbData.access_mode === 'function' ? 'btn-primary' : ''}`}
                    onClick={async () => setDbData(await api.updateDbConfig({ access_mode: 'function' }))}
                  >
                    Mode fungsi
                  </button>
                  <button
                    type="button"
                    className={`btn btn-sm ${dbData.access_mode === 'sql' ? 'btn-primary' : ''}`}
                    onClick={async () => setDbData(await api.updateDbConfig({ access_mode: 'sql' }))}
                  >
                    Mode SQL
                  </button>
                </div>
              </div>
              <table className="oc-table">
                <thead><tr><th>Aktif</th><th>Tabel</th><th>Baris</th><th>Keterangan</th></tr></thead>
                <tbody>
                  {Object.entries(dbData.tables).map(([tname, meta]) => (
                    <tr key={tname}>
                      <td>
                        <input
                          type="checkbox"
                          checked={meta.enabled}
                          onChange={async () => setDbData(await api.updateDbConfig({ tables_enabled: { [tname]: !meta.enabled } }))}
                        />
                      </td>
                      <td className="mono">{tname}</td>
                      <td className="meta">{meta.row_count}</td>
                      <td className="text-2" style={{ fontSize: 12.5 }}>{meta.description}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="section-card">
              <h3 className="section-title" style={{ marginBottom: 4 }}>Uji penjaga SQL (AST)</h3>
              <p className="text-2" style={{ margin: '0 0 12px', fontSize: 12.5 }}>
                Query tulis dan tabel di luar daftar putih akan diblokir; filter pelanggan disuntikkan otomatis oleh eksekutor.
              </p>
              <div style={{ display: 'flex', gap: 8, marginBottom: 8 }}>
                <input className="input mono" value={sqlCustId} onChange={(e) => setSqlCustId(e.target.value)} style={{ width: 128 }} />
                <button type="button" className="btn btn-primary" onClick={async () => setSqlRes(await api.testSql({ sql: sqlInput, customer_id: sqlCustId, enforce_row_filter: true }))}>
                  Jalankan uji SQL
                </button>
              </div>
              <textarea className="input code" rows={4} style={{ width: '100%', marginBottom: 12 }} value={sqlInput} onChange={(e) => setSqlInput(e.target.value)} />
              {sqlRes && <pre className="code-block">{JSON.stringify(sqlRes, null, 2)}</pre>}
            </div>
          </div>
        )}

        {/* 4. PROMPT AGEN */}
        {tab === 'prompts' && promptsData && (
          <div className="grid-2">
            <div className="section-card">
              <div className="section-header">
                <h3 className="section-title">Editor prompt per agen</h3>
                {saveMsg && <span className="meta" style={{ color: 'var(--ok)' }}>{saveMsg}</span>}
              </div>
              <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginBottom: 12, flexWrap: 'wrap' }}>
                <select
                  className="input"
                  value={selectedAgent}
                  onChange={(e) => {
                    setSelectedAgent(e.target.value);
                    setPromptDraft(promptsData.agents[e.target.value]?.content || '');
                  }}
                >
                  {Object.keys(promptsData.agents).map((ag) => (
                    <option key={ag} value={ag}>{nodeLabel(ag)} ({promptsData.agents[ag].latest})</option>
                  ))}
                </select>
                <span className="meta">Versi: {(promptsData.agents[selectedAgent]?.versions || []).join(', ')}</span>
              </div>
              <textarea className="input code" rows={14} style={{ width: '100%' }} value={promptDraft} onChange={(e) => setPromptDraft(e.target.value)} />
              <div style={{ marginTop: 12 }}>
                <button type="button" className="btn btn-primary" onClick={handleSavePrompt}>
                  Simpan versi baru
                </button>
              </div>
            </div>

            <div className="section-card">
              <h3 className="section-title" style={{ marginBottom: 12 }}>Variabel template toko</h3>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <label>
                  <div className="meta" style={{ marginBottom: 4 }}>{'{nama_toko}'}</div>
                  <input className="input" style={{ width: '100%' }} value={storeVars.nama_toko} onChange={(e) => setStoreVars({ ...storeVars, nama_toko: e.target.value })} />
                </label>
                <label>
                  <div className="meta" style={{ marginBottom: 4 }}>{'{gaya_bahasa}'}</div>
                  <input className="input" style={{ width: '100%' }} value={storeVars.gaya_bahasa} onChange={(e) => setStoreVars({ ...storeVars, gaya_bahasa: e.target.value })} />
                </label>
                <label>
                  <div className="meta" style={{ marginBottom: 4 }}>{'{jam_operasional}'}</div>
                  <input className="input" style={{ width: '100%' }} value={storeVars.jam_operasional} onChange={(e) => setStoreVars({ ...storeVars, jam_operasional: e.target.value })} />
                </label>
                <button type="button" className="btn btn-primary" style={{ width: 'fit-content' }} onClick={() => api.saveStoreVars(storeVars)}>
                  Simpan variabel
                </button>
              </div>
            </div>
          </div>
        )}

        {/* 5. MODEL & PERANGKAT */}
        {tab === 'models' && modelsData && (
          <div className="grid-2">
            <div className="section-card">
              <div className="section-header">
                <h3 className="section-title">Pemetaan model per agen</h3>
                <div style={{ display: 'flex', gap: 4 }}>
                  {[
                    ['auto', 'Otomatis'],
                    ['live', 'Lokal'],
                    ['mock', 'Simulasi'],
                  ].map(([m, label]) => (
                    <button
                      key={m}
                      type="button"
                      className={`btn btn-sm ${modelsData.runtime.mode === m ? 'btn-primary' : ''}`}
                      onClick={() => handleRuntimeMode(m)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              <table className="oc-table">
                <thead><tr><th>Agen</th><th>Model</th></tr></thead>
                <tbody>
                  {Object.entries(modelsData.agent_assignments).map(([ag, mid]) => (
                    <tr key={ag}>
                      <td style={{ fontWeight: 500 }}>{nodeLabel(ag)}</td>
                      <td>
                        <select className="input" value={mid} onChange={(e) => handleAssignModel(ag, e.target.value)} style={{ width: '100%' }}>
                          {Object.entries(modelsData.pool.models).map(([id, info]) => (
                            <option key={id} value={id}>
                              {fmtModelLabel(id)} · {info.device === 'cpu' ? 'CPU' : 'GPU'}
                            </option>
                          ))}
                        </select>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="section-card">
              <div className="section-header">
                <h3 className="section-title">Status berkas GGUF dan hierarki memori</h3>
                <span className="status-inline">
                  <span className={`dot ${modelsData.llama_health.live ? 'dot-ok' : 'dot-warn'}`} />
                  <span className="text-2">{modelsData.llama_health.live ? 'llama-server aktif' : 'Mode simulasi'}</span>
                </span>
              </div>
              <table className="oc-table">
                <thead><tr><th>Model</th><th>Slot</th><th>Tingkat</th><th>Berkas</th></tr></thead>
                <tbody>
                  {Object.entries(modelsData.pool.models).map(([id, info]) => (
                    <tr key={id}>
                      <td className="mono">{fmtModelLabel(id)}</td>
                      <td className="meta">{info.slot} ({info.device})</td>
                      <td className="meta">
                        {info.tier === 'vram' ? 'VRAM' : info.tier === 'ram' ? 'RAM (hangat)' : 'Disk (dingin)'}
                      </td>
                      <td>
                        <span className="status-inline">
                          <span className={`dot ${info.file_exists ? 'dot-ok' : 'dot-muted'}`} />
                          <span className="text-2">{info.file_exists ? 'Siap' : 'Belum diunduh'}</span>
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
