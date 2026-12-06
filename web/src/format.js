/**
 * Utilitas format angka (id-ID) dan ambang warna sesuai UI_GUIDE_Orkestra-CS.md Bagian 7.
 */
const nf1 = new Intl.NumberFormat('id-ID', { maximumFractionDigits: 1 });
const nf2 = new Intl.NumberFormat('id-ID', { maximumFractionDigits: 2 });
const nfInt = new Intl.NumberFormat('id-ID', { maximumFractionDigits: 0 });

export const fmtMs = (ms) => {
  const v = Number(ms || 0);
  if (v < 1000) return `${Math.round(v)} ms`;
  if (v < 60000) return `${nf1.format(v / 1000)} s`;
  const m = Math.floor(v / 60000);
  const s = Math.round((v % 60000) / 1000);
  return `${m} m ${s} s`;
};

export const fmtMsPrecise = (ms) => {
  const v = Number(ms || 0);
  if (v < 1000) return `${Math.round(v)} ms`;
  if (v < 60000) return `${nf2.format(v / 1000)} s`;
  return fmtMs(v);
};

export const fmtInt = (n) => nfInt.format(Math.round(Number(n || 0)));

export const fmtTok = (n) => `${fmtInt(n)} token`;

export const fmtTokPair = (promptTok, outTok) => `${fmtInt(promptTok)}→${fmtInt(outTok)} token`;

export const fmtGB = (mb) => nf1.format(Number(mb || 0) / 1024);

export const fmtPct = (val) => `${nf1.format(Number(val || 0))}%`;

export const fmtModelLabel = (modelId) => {
  if (!modelId || modelId === 'idle') return '';
  if (modelId === 'qwen35-4b') return 'qwen3.5-4b';
  if (modelId === 'qwen35-2b') return 'qwen3.5-2b';
  if (modelId === 'qwen35-0.8b-cpu' || modelId === 'qwen35-0.8b-gpu') return 'qwen3.5-0.8b';
  if (modelId === 'gemma4-e2b') return 'gemma4-e2b';
  if (modelId === 'merak-7b-v4') return 'merak-7b';
  if (modelId === 'python-db') return 'python · db';
  if (modelId === 'fork_cached') return 'cache';
  if (modelId === 'skipped') return 'dilewati';
  return modelId;
};

export const fmtModelShort = (modelId) => {
  if (!modelId || modelId === 'idle') return '';
  if (modelId === 'qwen35-4b') return '4b';
  if (modelId === 'qwen35-2b') return '2b';
  if (modelId === 'qwen35-0.8b-cpu') return '0.8b cpu';
  if (modelId === 'qwen35-0.8b-gpu') return '0.8b';
  if (modelId === 'gemma4-e2b') return 'e2b';
  if (modelId === 'merak-7b-v4') return '7b';
  if (modelId === 'python') return 'python';
  if (modelId === 'python-db') return 'db';
  if (modelId === 'fork_cached') return 'cache';
  if (modelId === 'skipped') return '—';
  return modelId;
};

export const NODE_LABELS = {
  gatekeeper: 'Penjaga Gerbang',
  router: 'Resepsionis',
  planner: 'Perencana',
  librarian: 'Pustakawan SOP',
  analyst: 'Analis Data',
  policy_engine: 'Kalkulator Kebijakan',
  writer: 'Penulis Jawaban',
  auditor: 'Auditor',
  handoff: 'Serah ke Manusia',
  writer_rev1: 'Penulis · revisi 1',
  auditor_rev1: 'Auditor · revisi 1',
  writer_rev2: 'Penulis · revisi 2',
  auditor_rev2: 'Auditor · revisi 2',
  handoff_fallback: 'Serah ke Manusia',
};

export const nodeLabel = (id) => NODE_LABELS[id] || id;

/* Ambang warna Bagian 7.2 */
export const groundingColor = (pct) => {
  const v = Number(pct || 0);
  if (v >= 85) return 'var(--ok)';
  if (v >= 60) return 'var(--warn)';
  return 'var(--err)';
};

export const vramColor = (usedMb, totalMb) => {
  const pct = (Number(usedMb || 0) / Math.max(1, Number(totalMb || 1))) * 100;
  if (pct > 100) return 'var(--err)';
  if (pct >= 85) return 'var(--warn)';
  return 'var(--text-2)';
};

export const budgetColor = (usedTok, maxTok) => {
  const pct = (Number(usedTok || 0) / Math.max(1, Number(maxTok || 1))) * 100;
  if (pct > 100) return 'var(--err)';
  if (pct >= 80) return 'var(--warn)';
  return 'var(--text-2)';
};

export const latencyColor = (ms) => {
  const v = Number(ms || 0);
  if (v > 30000) return 'var(--err)';
  if (v >= 10000) return 'var(--warn)';
  return 'var(--ok)';
};
