const API_BASE = '';

async function req(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: options.body instanceof FormData ? {} : { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`HTTP ${res.status}: ${text}`);
  }
  return res.json();
}

export const api = {
  health: () => req('/api/health'),
  scenarios: () => req('/api/scenarios'),
  startChat: (payload) => req('/api/chat/start', { method: 'POST', body: JSON.stringify(payload) }),
  runChatSync: (payload) => req('/api/chat', { method: 'POST', body: JSON.stringify(payload) }),
  getChatResult: (convId) => req(`/api/chat/result/${convId}`),
  resetSession: (sessionId) => req(`/api/sessions/${encodeURIComponent(sessionId)}/reset`, { method: 'POST' }),
  createCustomerSession: (payload) => req('/api/commerce/customers', { method: 'POST', body: JSON.stringify(payload) }),
  catalog: (params = {}) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set('q', params.q);
    if (params.category) qs.set('category', params.category);
    if (params.max_price) qs.set('max_price', String(params.max_price));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return req(`/api/commerce/catalog${suffix}`);
  },
  customerOrders: (customerId) => req(`/api/commerce/orders/${encodeURIComponent(customerId)}`),
  createOrder: (payload) => req('/api/commerce/orders', { method: 'POST', body: JSON.stringify(payload) }),
  conversations: () => req('/api/conversations'),
  replay: (convId) => req(`/api/replay/${convId}`),
  fork: (payload) => req('/api/fork', { method: 'POST', body: JSON.stringify(payload) }),
  compare: (payload) => req('/api/compare', { method: 'POST', body: JSON.stringify(payload) }),
  sessionMetrics: () => req('/api/metrics/session'),

  // Studio
  sops: () => req('/api/studio/sops'),
  sopDetail: (docKey) => req(`/api/studio/sops/${encodeURIComponent(docKey)}`),
  createSopText: (payload) => req('/api/studio/sops/text', { method: 'POST', body: JSON.stringify(payload) }),
  uploadSop: (formData) => req('/api/studio/sops/upload', { method: 'POST', body: formData }),
  deleteSop: (docKey) => req(`/api/studio/sops/${encodeURIComponent(docKey)}`, { method: 'DELETE' }),

  dbInfo: () => req('/api/studio/db'),
  updateDbConfig: (payload) => req('/api/studio/db/config', { method: 'POST', body: JSON.stringify(payload) }),
  testSql: (payload) => req('/api/studio/db/test-sql', { method: 'POST', body: JSON.stringify(payload) }),
  uploadCsv: (formData) => req('/api/studio/db/upload-csv', { method: 'POST', body: formData }),

  prompts: () => req('/api/studio/prompts'),
  promptVersion: (agent, ver) => req(`/api/studio/prompts/${agent}/${encodeURIComponent(ver)}`),
  savePrompt: (payload) => req('/api/studio/prompts/save', { method: 'POST', body: JSON.stringify(payload) }),
  saveStoreVars: (payload) => req('/api/studio/prompts/store-vars', { method: 'POST', body: JSON.stringify(payload) }),

  models: () => req('/api/studio/models'),
  assignModels: (payload) => req('/api/studio/models/assign', { method: 'POST', body: JSON.stringify(payload) }),

  security: () => req('/api/studio/security'),
  updateDefense: (layers) => req('/api/studio/security/defense', { method: 'POST', body: JSON.stringify(layers) }),
  addAttack: (payload) => req('/api/studio/security/attacks', { method: 'POST', body: JSON.stringify(payload) }),
  runAttack: (payload) => req('/api/studio/security/run-attack', { method: 'POST', body: JSON.stringify(payload) }),
  runAttackMatrix: (payload = {}) => req('/api/studio/security/run-matrix', { method: 'POST', body: JSON.stringify(payload) }),

  goldenSetInfo: () => req('/api/studio/eval/golden-set'),
  runBenchmark: (limit = 20) => req('/api/studio/eval/run-benchmark', { method: 'POST', body: JSON.stringify({ limit }) }),
  runSimulator: () => req('/api/studio/eval/run-simulator', { method: 'POST' }),
};
