import React, { useState, useEffect } from 'react';
import { X } from 'lucide-react';
import { api } from '../api';
import { fmtInt } from '../format';

const fmtRp = (n) => `Rp ${fmtInt(n)}`;

export default function CommerceDrawer({
  open,
  initialTab = 'session',
  customerId,
  customers,
  sessionId,
  onClose,
  onCustomerCreated,
  onOrderCreated,
  onAskInChat,
}) {
  const [tab, setTab] = useState(initialTab);
  const [catalog, setCatalog] = useState([]);
  const [orders, setOrders] = useState([]);
  const [catFilter, setCatFilter] = useState('');
  const [searchQ, setSearchQ] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  // Form Sesi Baru
  const [newName, setNewName] = useState('');
  const [newCity, setNewCity] = useState('Jakarta Selatan');
  const [newRegion, setNewRegion] = useState('jabodetabek');
  const [newAddress, setNewAddress] = useState('');

  // Form Buat Pesanan
  const [orderProdId, setOrderProdId] = useState('PRD-108');
  const [orderQty, setOrderQty] = useState(1);
  const [orderPay, setOrderPay] = useState('ovo');
  const [orderSvc, setOrderSvc] = useState('reguler');

  useEffect(() => {
    if (open) {
      setTab(initialTab);
      setError('');
    }
  }, [open, initialTab]);

  useEffect(() => {
    if (!open) return;
    api.catalog({ category: catFilter || undefined, q: searchQ.trim() || undefined })
      .then((res) => {
        setCatalog(res.products || []);
        if (!orderProdId && res.products?.length) {
          setOrderProdId(res.products[0].product_id);
        }
      })
      .catch(() => {});
  }, [open, catFilter, searchQ]);

  useEffect(() => {
    if (!open || !customerId) return;
    api.customerOrders(customerId)
      .then((res) => setOrders(res.orders || []))
      .catch(() => {});
  }, [open, customerId, tab]);

  if (!open) return null;

  const activeCustomer = (customers || []).find((c) => c.customer_id === customerId);
  const selectedProd = catalog.find((p) => p.product_id === orderProdId);
  const estSubtotal = selectedProd ? Number(selectedProd.price_idr) * Number(orderQty || 1) : 0;

  const handleCreateSession = async (e) => {
    e.preventDefault();
    if (!newName.trim()) {
      setError('Nama pelanggan wajib diisi.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await api.createCustomerSession({
        name: newName.trim(),
        city: newCity.trim() || 'Jakarta',
        region: newRegion,
        address: newAddress.trim() || undefined,
      });
      setNewName('');
      setNewAddress('');
      if (onCustomerCreated) onCustomerCreated(res.customer, res.session);
      onClose();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleCreateOrder = async (e) => {
    e.preventDefault();
    if (!orderProdId) return;
    setBusy(true);
    setError('');
    try {
      const res = await api.createOrder({
        customer_id: customerId,
        product_id: orderProdId,
        quantity: Number(orderQty || 1),
        payment_method: orderPay,
        shipping_service: orderSvc,
        session_id: sessionId || undefined,
      });
      const updated = await api.customerOrders(customerId);
      setOrders(updated.orders || []);
      if (onOrderCreated) onOrderCreated(res.order);
      onClose();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="drawer-backdrop" onClick={onClose} role="dialog" aria-label="Sesi, pesanan, dan katalog">
      <aside className="evidence-drawer" style={{ width: 460 }} onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div style={{ display: 'flex', alignItems: 'stretch', height: '100%', gap: 4 }}>
            <button type="button" className={`nav-tab ${tab === 'session' ? 'active' : ''}`} onClick={() => setTab('session')}>
              Sesi baru
            </button>
            <button type="button" className={`nav-tab ${tab === 'order' ? 'active' : ''}`} onClick={() => setTab('order')}>
              Pesanan
            </button>
            <button type="button" className={`nav-tab ${tab === 'catalog' ? 'active' : ''}`} onClick={() => setTab('catalog')}>
              Katalog ({catalog.length})
            </button>
          </div>
          <button type="button" className="btn btn-sm" onClick={onClose} aria-label="Tutup panel">
            <X size={14} />
          </button>
        </div>

        <div className="drawer-body">
          {error && (
            <div style={{ fontSize: 12.5, color: 'var(--err)', padding: '8px 12px', border: '1px solid var(--err)', borderRadius: 6 }}>
              {error}
            </div>
          )}

          {/* TAB 1: SESI BARU + KASIH NAMA */}
          {tab === 'session' && (
            <form onSubmit={handleCreateSession} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div className="text-2" style={{ fontSize: 13 }}>
                Buat sesi percakapan baru atas nama Anda sendiri. Akun pelanggan otomatis terdaftar di database lokal dan siap membuat pesanan atau konsultasi produk.
              </div>

              <label>
                <div className="meta" style={{ marginBottom: 4 }}>Nama pelanggan</div>
                <input
                  className="input"
                  style={{ width: '100%' }}
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="Contoh: Alim Pratama"
                  required
                />
              </label>

              <div className="grid-2" style={{ gap: 8 }}>
                <label>
                  <div className="meta" style={{ marginBottom: 4 }}>Kota</div>
                  <input
                    className="input"
                    style={{ width: '100%' }}
                    value={newCity}
                    onChange={(e) => setNewCity(e.target.value)}
                    placeholder="Jakarta Selatan"
                  />
                </label>

                <label>
                  <div className="meta" style={{ marginBottom: 4 }}>Wilayah ongkir & SLA</div>
                  <select className="input" style={{ width: '100%' }} value={newRegion} onChange={(e) => setNewRegion(e.target.value)}>
                    <option value="jabodetabek">Jabodetabek (2–3 hr)</option>
                    <option value="jawa">Pulau Jawa (3–4 hr)</option>
                    <option value="luar_jawa">Luar Jawa (4–7 hr)</option>
                  </select>
                </label>
              </div>

              <label>
                <div className="meta" style={{ marginBottom: 4 }}>Alamat pengiriman (opsional)</div>
                <input
                  className="input"
                  style={{ width: '100%' }}
                  value={newAddress}
                  onChange={(e) => setNewAddress(e.target.value)}
                  placeholder="Jl. Merdeka No. 10"
                />
              </label>

              <button type="submit" className="btn btn-primary" disabled={busy}>
                {busy ? 'Membuat sesi…' : 'Mulai sesi baru'}
              </button>
            </form>
          )}

          {/* TAB 2: BUAT PESANAN & DAFTAR PESANAN AKUN AKTIF */}
          {tab === 'order' && (
            <>
              <form onSubmit={handleCreateOrder} className="drawer-section" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div className="section-title">
                  Buat pesanan baru · {activeCustomer?.name || customerId}
                </div>

                <label>
                  <div className="meta" style={{ marginBottom: 4 }}>Pilih produk</div>
                  <select className="input" style={{ width: '100%' }} value={orderProdId} onChange={(e) => setOrderProdId(e.target.value)}>
                    {catalog.map((p) => (
                      <option key={p.product_id} value={p.product_id} disabled={p.stock <= 0}>
                        {p.name} · {fmtRp(p.price_idr)} (stok {p.stock})
                      </option>
                    ))}
                  </select>
                </label>

                <div className="grid-2" style={{ gap: 8 }}>
                  <label>
                    <div className="meta" style={{ marginBottom: 4 }}>Jumlah</div>
                    <input
                      type="number"
                      min="1"
                      max="10"
                      className="input mono"
                      style={{ width: '100%' }}
                      value={orderQty}
                      onChange={(e) => setOrderQty(Number(e.target.value))}
                    />
                  </label>
                  <label>
                    <div className="meta" style={{ marginBottom: 4 }}>Pembayaran</div>
                    <select className="input" style={{ width: '100%' }} value={orderPay} onChange={(e) => setOrderPay(e.target.value)}>
                      <option value="ovo">OVO</option>
                      <option value="gopay">GoPay</option>
                      <option value="dana">DANA</option>
                      <option value="bank_transfer">Transfer Bank</option>
                      <option value="cod">COD</option>
                    </select>
                  </label>
                </div>

                <label>
                  <div className="meta" style={{ marginBottom: 4 }}>Layanan pengiriman</div>
                  <select className="input" style={{ width: '100%' }} value={orderSvc} onChange={(e) => setOrderSvc(e.target.value)}>
                    <option value="reguler">Reguler</option>
                    <option value="express">Express (1–2 hari kerja)</option>
                  </select>
                </label>

                <div className="meta">
                  Perkiraan subtotal: <strong style={{ color: 'var(--text)' }}>{fmtRp(estSubtotal)}</strong>
                  {estSubtotal >= 150000 ? ' · memenuhi subsidi gratis ongkir (SOP-SHP-01)' : ''}
                </div>

                <button type="submit" className="btn btn-primary" disabled={busy || !orderProdId}>
                  {busy ? 'Menyimpan pesanan…' : 'Buat pesanan'}
                </button>
              </form>

              <section>
                <div className="section-title" style={{ marginBottom: 8 }}>
                  Pesanan milik {activeCustomer?.name || customerId} ({orders.length})
                </div>
                {orders.length === 0 ? (
                  <div className="text-3" style={{ fontSize: 13 }}>Belum ada pesanan pada akun ini.</div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {orders.map((o) => (
                      <div
                        key={o.order_id}
                        style={{
                          paddingBottom: 10,
                          borderBottom: '1px solid var(--border)',
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          gap: 8,
                        }}
                      >
                        <div>
                          <div className="mono" style={{ fontSize: 12.5 }}>
                            {o.order_id} · <span className="text-2">{o.status}</span>
                          </div>
                          <div style={{ fontSize: 13 }}>{o.product_name} ×{o.quantity || 1}</div>
                          <div className="meta">{fmtRp(o.total_idr)} · {o.payment_method}</div>
                        </div>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => {
                            onClose();
                            onAskInChat(`Tolong cek status pesanan ${o.order_id} saya kak`);
                          }}
                        >
                          Cek di chat
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </>
          )}

          {/* TAB 3: KATALOG PRODUK */}
          {tab === 'catalog' && (
            <>
              <div style={{ display: 'flex', gap: 8 }}>
                <input
                  className="input"
                  style={{ flex: 1 }}
                  value={searchQ}
                  onChange={(e) => setSearchQ(e.target.value)}
                  placeholder="Cari produk atau kebutuhan (mis. anak kos, 500rb)…"
                />
                <select className="input" value={catFilter} onChange={(e) => setCatFilter(e.target.value)}>
                  <option value="">Semua</option>
                  <option value="elektronik">Elektronik</option>
                  <option value="aksesoris_elektronik">Aksesoris</option>
                  <option value="fashion">Fashion</option>
                  <option value="rumah_tangga">Rumah tangga</option>
                </select>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                {catalog.map((p) => (
                  <div key={p.product_id} style={{ paddingBottom: 12, borderBottom: '1px solid var(--border)' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                      <strong style={{ fontSize: 13 }}>{p.name}</strong>
                      <span className="meta" style={{ color: 'var(--text)' }}>{fmtRp(p.price_idr)}</span>
                    </div>
                    <div className="meta" style={{ color: 'var(--text-3)', marginTop: 2 }}>
                      {p.product_id} · {p.category.replace(/_/g, ' ')} · stok {p.stock} · rating {p.rating}/5
                      {p.warranty_days > 0 ? ` · garansi ${p.warranty_days} hari` : ''}
                    </div>
                    <div className="text-2" style={{ fontSize: 12.5, marginTop: 4 }}>{p.specs}</div>
                    <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => {
                          onClose();
                          onAskInChat(`Kak, apakah ${p.name} (${p.product_id}) cocok untuk pemakaian harian dan bagaimana garansinya?`);
                        }}
                      >
                        Tanya kecocokan
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => {
                          onClose();
                          onAskInChat(`Saya mau pesan 1 unit ${p.name} (${p.product_id}) bayar OVO pengiriman reguler`);
                        }}
                      >
                        Pesan via chat
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </aside>
    </div>
  );
}
