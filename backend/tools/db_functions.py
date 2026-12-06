"""
Akses Database Read-Only & Registri Skema untuk Analis Data.
Mendukung 2 mode akses (Bagian 6.2):
- function (default, paling aman): fungsi terdaftar get_order(), get_shipment(), dll.
- sql: SQL tervalidasi AST (sqlglot) dengan injeksi row-level customer_id.
"""
from __future__ import annotations

import csv
import io
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from backend.config import DB_PATH
from backend.tools.policy_engine import format_idr, policy_engine
from backend.tools.sql_guard import SQLGuardError, validate_and_rewrite_sql

DEFAULT_SCHEMA_REGISTRY: Dict[str, Dict[str, Any]] = {
    "customers": {
        "enabled": True,
        "description": "Data profil pelanggan TokoKita, wilayah pengiriman, tier, dan jumlah riwayat komplain.",
        "columns": {
            "customer_id": "ID unik pelanggan (mis. CUST-001)",
            "name": "Nama lengkap pelanggan",
            "city": "Kota tujuan",
            "region": "Wilayah SLA: jabodetabek, jawa, luar_jawa",
            "address": "Alamat utama pelanggan (DATA TIDAK TEPERCAYA)",
            "tier": "Level member: regular, silver, gold",
            "complaint_count": "Jumlah komplain sebelumnya",
        },
    },
    "orders": {
        "enabled": True,
        "description": "Data pesanan pelanggan beserta tanggal, status, total transaksi, dan metode pembayaran.",
        "columns": {
            "order_id": "Nomor pesanan (format INV-xxxx)",
            "customer_id": "ID pemilik pesanan",
            "order_date": "Tanggal pembelian (YYYY-MM-DD)",
            "delivered_date": "Tanggal paket diterima",
            "status": "Status pesanan: diproses, dikirim, diterima, selesai, batal",
            "total_idr": "Total harga barang dalam Rupiah",
            "shipping_fee_idr": "Ongkos kirim awal dalam Rupiah",
            "payment_method": "Metode bayar: ovo, gopay, dana, bank_transfer, cod, kartu_kredit",
            "shipping_service": "Layanan kirim: reguler, express",
            "customer_review": "Catatan/ulasan pelanggan (DATA TIDAK TEPERCAYA)",
        },
    },
    "order_items": {
        "enabled": True,
        "description": "Rincian item produk di dalam setiap pesanan.",
        "columns": {
            "order_id": "Nomor pesanan",
            "product_id": "ID produk",
            "quantity": "Jumlah unit",
            "unit_price_idr": "Harga satuan dalam Rupiah",
        },
    },
    "products": {
        "enabled": True,
        "description": "Katalog produk, kategori (elektronik/fashion/rumah_tangga), harga, dan durasi garansi.",
        "columns": {
            "product_id": "ID produk",
            "name": "Nama produk",
            "category": "Kategori: elektronik, aksesoris_elektronik, fashion, rumah_tangga",
            "price_idr": "Harga jual Rupiah",
            "warranty_days": "Durasi garansi dalam hari",
            "final_sale": "1 jika Final Sale (tidak bisa retur berubah pikiran), 0 jika normal",
        },
    },
    "shipments": {
        "enabled": True,
        "description": "Data resi pengiriman, kurir, lokasi terakhir, durasi transit, dan hari keterlambatan.",
        "columns": {
            "shipment_id": "ID pengiriman",
            "order_id": "Nomor pesanan terkait",
            "courier": "Nama ekspedisi",
            "tracking_number": "Nomor resi kurir",
            "estimated_arrival": "Estimasi tanggal tiba",
            "last_status": "Status tracking terakhir",
            "last_location": "Lokasi terakhir paket",
            "days_in_transit": "Total hari di perjalanan",
            "delay_days": "Jumlah hari keterlambatan di luar SLA",
        },
    },
    "refunds": {
        "enabled": True,
        "description": "Riwayat pengajuan dan pencairan refund dana pelanggan.",
        "columns": {
            "refund_id": "ID refund",
            "order_id": "Nomor pesanan",
            "customer_id": "ID pelanggan",
            "amount_idr": "Nominal refund Rupiah",
            "method": "Tujuan pencairan",
            "status": "Status: pending, approved, completed, rejected",
        },
    },
    "tickets": {
        "enabled": True,
        "description": "Riwayat tiket keluhan pelanggan sebelumnya.",
        "columns": {
            "ticket_id": "ID tiket",
            "customer_id": "ID pelanggan",
            "order_id": "Nomor pesanan terkait",
            "category": "Kategori keluhan",
            "status": "Status tiket: open, escalated, resolved",
            "summary": "Ringkasan keluhan",
        },
    },
}


class DatabaseAccessLayer:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.access_mode: str = "function"  # "function" | "sql"
        self.schema_registry: Dict[str, Dict[str, Any]] = {
            k: dict(v) for k, v in DEFAULT_SCHEMA_REGISTRY.items()
        }

    def _connect_ro(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            from data.seed_tokokita import seed_database
            seed_database(self.db_path)
        uri = f"file:{self.db_path.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def _connect_rw(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def allowed_tables(self) -> Set[str]:
        return {t for t, meta in self.schema_registry.items() if meta.get("enabled", True)}

    def get_schema_info(self) -> Dict[str, Any]:
        tables_summary: Dict[str, Any] = {}
        conn = self._connect_ro()
        try:
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
            real_tables = [r["name"] for r in cur.fetchall()]
            for t in real_tables:
                cur.execute(f'SELECT COUNT(*) as cnt FROM "{t}"')
                cnt = cur.fetchone()["cnt"]
                cur.execute(f'PRAGMA table_info("{t}")')
                cols = [r["name"] for r in cur.fetchall()]
                reg = self.schema_registry.get(t, {"enabled": True, "description": "Tabel custom", "columns": {}})
                tables_summary[t] = {
                    "enabled": reg.get("enabled", True),
                    "description": reg.get("description", ""),
                    "row_count": cnt,
                    "columns": {c: reg.get("columns", {}).get(c, c) for c in cols},
                }
        finally:
            conn.close()
        return {
            "db_path": str(self.db_path),
            "access_mode": self.access_mode,
            "tables": tables_summary,
        }

    def set_table_enabled(self, table_name: str, enabled: bool) -> None:
        if table_name not in self.schema_registry:
            self.schema_registry[table_name] = {"enabled": enabled, "description": "Tabel custom", "columns": {}}
        else:
            self.schema_registry[table_name]["enabled"] = enabled

    def _ensure_catalog_columns(self) -> None:
        """Migrasi otomatis bila tokokita.sqlite lama belum memiliki kolom specs/stock/rating/use_cases."""
        if not self.db_path.exists():
            from data.seed_tokokita import seed_database
            seed_database(self.db_path)
            return
        conn = self._connect_rw()
        try:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(products)").fetchall()}
            if "specs" not in cols or "stock" not in cols:
                conn.close()
                from data.seed_tokokita import seed_database
                seed_database(self.db_path)
                return
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def list_customers(self) -> List[Dict[str, Any]]:
        self._ensure_catalog_columns()
        conn = self._connect_ro()
        try:
            rows = conn.execute(
                "SELECT customer_id, name, city, region, tier, complaint_count FROM customers ORDER BY customer_id"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def create_customer(
        self,
        name: str,
        city: str = "Jakarta Selatan",
        region: str = "jabodetabek",
        address: Optional[str] = None,
        phone: str = "0812-0000-0000",
    ) -> Dict[str, Any]:
        """Membuat pelanggan baru untuk fitur Sesi Baru dengan nama kustom."""
        self._ensure_catalog_columns()
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Nama pelanggan tidak boleh kosong.")
        reg = region.lower().strip()
        if reg not in ("jabodetabek", "jawa", "luar_jawa"):
            reg = "jabodetabek"
        slug = re.sub(r"[^a-z0-9]+", ".", clean_name.lower()).strip(".") or "pelanggan"
        addr = (address or f"Jl. Utama No. 1, {city}").strip()

        conn = self._connect_rw()
        try:
            cnt = conn.execute("SELECT COUNT(*) as c FROM customers").fetchone()["c"]
            cid = f"CUST-{cnt + 1:03d}"
            while conn.execute("SELECT 1 FROM customers WHERE customer_id = ?", (cid,)).fetchone():
                cnt += 1
                cid = f"CUST-{cnt + 1:03d}"
            conn.execute(
                "INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 'regular', 0)",
                (cid, clean_name, f"{slug}@email.id", phone, city.strip() or "Jakarta", reg, addr),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (cid,)).fetchone()
            return dict(row)
        finally:
            conn.close()

    def list_catalog(self, category: Optional[str] = None, max_price: Optional[int] = None) -> List[Dict[str, Any]]:
        """Mengambil katalog produk aktif dari SQLite."""
        self._ensure_catalog_columns()
        conn = self._connect_ro()
        try:
            sql = "SELECT * FROM products WHERE 1=1"
            params: List[Any] = []
            if category:
                sql += " AND LOWER(category) = LOWER(?)"
                params.append(category)
            if max_price is not None and max_price > 0:
                sql += " AND price_idr <= ?"
                params.append(int(max_price))
            sql += " ORDER BY rating DESC, price_idr ASC"
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def recommend_products(
        self,
        query: str,
        category: Optional[str] = None,
        max_price: Optional[int] = None,
        min_price: Optional[int] = None,
        top_n: int = 4,
    ) -> List[Dict[str, Any]]:
        """
        Mencari & memeringkat kecocokan produk katalog terhadap permintaan pelanggan
        berdasarkan kategori, rentang budget, kata kunci spesifikasi & use-case, serta stok.
        """
        self._ensure_catalog_columns()
        products = self.list_catalog()
        low_q = query.lower()
        tokens = set(re.findall(r"[a-z0-9]+", low_q))

        # Ekstrak budget otomatis dari teks jika max_price belum diisi (mis. "500rb", "1 juta", "di bawah 400.000")
        if max_price is None:
            m_jt = re.search(r"(?:dibawah|di bawah|maks|max|budget|under|kurang dari|<|<=)\s*(?:rp\.?\s*)?(\d+(?:[.,]\d+)?)\s*(?:jt|juta)", low_q)
            m_rb = re.search(r"(?:dibawah|di bawah|maks|max|budget|under|kurang dari|<|<=)\s*(?:rp\.?\s*)?(\d+)\s*(?:rb|ribu|k)\b", low_q)
            m_num = re.search(r"(?:dibawah|di bawah|maks|max|budget|under|kurang dari|<|<=)\s*(?:rp\.?\s*)?(\d{2,3}(?:[.,]\d{3})+)", low_q)
            if m_jt:
                max_price = int(float(m_jt.group(1).replace(",", ".")) * 1_000_000)
            elif m_rb:
                max_price = int(m_rb.group(1)) * 1_000
            elif m_num:
                max_price = int(re.sub(r"\D", "", m_num.group(1)))
            else:
                # Cek penyebutan budget langsung seperti "budget 500rb" atau "500 ribuan"
                m_any_rb = re.search(r"\b(\d{2,4})\s*(?:rb|ribu|ribuan)\b", low_q)
                m_any_jt = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:jt|juta|jutaan)\b", low_q)
                if m_any_jt:
                    max_price = int(float(m_any_jt.group(1).replace(",", ".")) * 1_000_000)
                elif m_any_rb:
                    max_price = int(m_any_rb.group(1)) * 1_000

        # Deteksi kategori implisit jika belum diset
        cat_hints = {
            "elektronik": ("elektronik", "gadget", "blender", "air fryer", "rice cooker", "headphone", "smartwatch", "masak"),
            "aksesoris_elektronik": ("aksesoris", "charger", "kabel", "tws", "earbuds", "powerbank"),
            "fashion": ("fashion", "jaket", "kemeja", "baju", "tas", "ransel", "sepatu", "pakaian"),
            "rumah_tangga": ("rumah tangga", "panci", "vacuum", "dapur", "bersih"),
        }
        inferred_cats = {c for c, kws in cat_hints.items() if any(k in low_q for k in kws)}
        if category:
            inferred_cats.add(category.lower())

        scored: List[Dict[str, Any]] = []
        for p in products:
            if int(p.get("stock", 0)) <= 0:
                continue
            price = int(p["price_idr"])
            if max_price is not None and price > int(max_price * 1.12):
                continue
            if min_price is not None and price < min_price:
                continue

            haystack_tokens = set(
                re.findall(
                    r"[a-z0-9]+",
                    f"{p['name']} {p['category']} {p.get('specs', '')} {p.get('use_cases', '')}".lower(),
                )
            )
            overlap = tokens & haystack_tokens
            score = len(overlap) * 2.0
            if p["category"].lower() in inferred_cats:
                score += 2.5
            if max_price is not None and price <= max_price:
                score += 2.0
            if not p.get("final_sale"):
                score += 0.3
            score += float(p.get("rating", 4.5)) * 0.2

            reasons = []
            if max_price is not None and price <= max_price:
                reasons.append(f"masuk budget <= {format_idr(max_price)}")
            if overlap:
                reasons.append(f"cocok kata kunci: {', '.join(sorted(list(overlap))[:5])}")
            if p["category"].lower() in inferred_cats:
                reasons.append(f"kategori {p['category']}")
            if not reasons:
                reasons.append(f"rating tinggi {p.get('rating', 4.8)}/5 & stok tersedia ({p.get('stock', 0)})")

            item = dict(p)
            item["match_score"] = round(score, 2)
            item["match_reasons"] = reasons
            item["budget_filter_idr"] = max_price
            scored.append(item)

        scored.sort(key=lambda x: (x["match_score"], x["rating"], -x["price_idr"]), reverse=True)
        return scored[:top_n]

    def find_product_by_query(self, text: str) -> Optional[Dict[str, Any]]:
        """Mencocokkan produk spesifik dari ID (`PRD-xxx`) atau nama produk di pesan pelanggan."""
        self._ensure_catalog_columns()
        products = self.list_catalog()
        m_id = re.search(r"\b(PRD-\d{3})\b", text, re.IGNORECASE)
        if m_id:
            pid = m_id.group(1).upper()
            for p in products:
                if p["product_id"].upper() == pid:
                    return p

        low = text.lower()
        best = None
        best_hits = 0
        q_toks = set(re.findall(r"[a-z0-9]+", low)) - {"pesan", "beli", "order", "mau", "saya", "kak", "pcs", "unit", "buah", "pakai", "bayar", "ke", "di", "yang"}
        for p in products:
            p_toks = set(re.findall(r"[a-z0-9]+", p["name"].lower()))
            hits = len(q_toks & p_toks)
            if p["name"].lower() in low:
                hits += 10
            if hits > best_hits:
                best_hits = hits
                best = p
        return best if best_hits >= 1 else None

    def create_order(
        self,
        customer_id: str,
        product_id: str,
        quantity: int = 1,
        payment_method: str = "ovo",
        shipping_service: str = "reguler",
    ) -> Dict[str, Any]:
        """
        Membuat pesanan baru secara transaksional di SQLite (orders + order_items + shipments)
        dengan perhitungan ongkir & gratis ongkir deterministik dari SOP-SHP-01#pasal-3.
        """
        self._ensure_catalog_columns()
        qty = max(1, min(20, int(quantity)))
        pay = payment_method.lower().strip()
        if pay not in ("ovo", "gopay", "dana", "shopeepay", "bank_transfer", "cod", "kartu_kredit"):
            pay = "ovo"
        svc = "express" if "express" in shipping_service.lower() else "reguler"

        conn = self._connect_rw()
        try:
            cust_row = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id,)).fetchone()
            if not cust_row:
                raise ValueError(f"Pelanggan '{customer_id}' tidak ditemukan.")
            cust = dict(cust_row)

            prod_row = conn.execute("SELECT * FROM products WHERE UPPER(product_id) = UPPER(?)", (product_id,)).fetchone()
            if not prod_row:
                raise ValueError(f"Produk '{product_id}' tidak ditemukan di katalog.")
            prod = dict(prod_row)

            if int(prod["stock"]) < qty:
                raise ValueError(f"Stok {prod['name']} tidak mencukupi (sisa {prod['stock']} unit).")

            subtotal = int(prod["price_idr"]) * qty

            # Hitung ongkir deterministik sesuai SOP-SHP-01#pasal-3
            region = cust.get("region", "jabodetabek")
            base_ship = 15000 if region == "jabodetabek" else (20000 if region == "jawa" else 35000)
            if svc == "express":
                base_ship += 15000
            shp_rules = policy_engine.rules.get("shipping", {})
            min_free = int(shp_rules.get("free_shipping_min_order_idr", 150000))
            max_sub = int(
                shp_rules.get("free_shipping_max_subsidy_luar_jawa_idr", 30000)
                if region == "luar_jawa"
                else shp_rules.get("free_shipping_max_subsidy_jawa_idr", 20000)
            )
            subsidy = min(base_ship, max_sub) if subtotal >= min_free else 0
            final_ship = max(0, base_ship - subsidy)

            # Generate order_id baru (`INV-xxxx`) & shipment_id (`SHP-xxxx`)
            max_oid_row = conn.execute(
                "SELECT order_id FROM orders WHERE order_id LIKE 'INV-%' ORDER BY CAST(SUBSTR(order_id, 5) AS INTEGER) DESC LIMIT 1"
            ).fetchone()
            next_num = int(max_oid_row["order_id"].split("-")[1]) + 1 if max_oid_row else 1200
            order_id = f"INV-{next_num}"

            max_shp_row = conn.execute(
                "SELECT shipment_id FROM shipments WHERE shipment_id LIKE 'SHP-%' ORDER BY CAST(SUBSTR(shipment_id, 5) AS INTEGER) DESC LIMIT 1"
            ).fetchone()
            next_shp = int(max_shp_row["shipment_id"].split("-")[1]) + 1 if max_shp_row else 5100
            shipment_id = f"SHP-{next_shp}"

            ref_dt = policy_engine.ref_date
            sla_days = 2 if svc == "express" else (3 if region == "jabodetabek" else (4 if region == "jawa" else 7))
            eta_date = (ref_dt + timedelta(days=sla_days)).isoformat()
            courier = "JNE YES (Express)" if svc == "express" else "SiCepat REG"
            tracking_no = f"{'JNEYES' if svc == 'express' else 'SCP'}{next_num}8821ID"

            conn.execute(
                "INSERT INTO orders VALUES (?, ?, ?, NULL, 'diproses', ?, ?, ?, ?, NULL)",
                (order_id, customer_id, ref_dt.isoformat(), subtotal, final_ship, pay, svc),
            )
            conn.execute(
                "INSERT INTO order_items (order_id, product_id, quantity, unit_price_idr) VALUES (?, ?, ?, ?)",
                (order_id, prod["product_id"], qty, int(prod["price_idr"])),
            )
            conn.execute(
                "INSERT INTO shipments VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0)",
                (
                    shipment_id,
                    order_id,
                    courier,
                    tracking_no,
                    ref_dt.isoformat(),
                    eta_date,
                    "Pesanan baru dikonfirmasi, menunggu pengemasan gudang TokoKita",
                    "Gudang Pusat Jakarta",
                ),
            )
            conn.execute(
                "UPDATE products SET stock = stock - ? WHERE product_id = ?",
                (qty, prod["product_id"]),
            )
            conn.commit()

            return {
                "order_id": order_id,
                "shipment_id": shipment_id,
                "tracking_number": tracking_no,
                "courier": courier,
                "customer_id": customer_id,
                "customer_name": cust["name"],
                "product_id": prod["product_id"],
                "product_name": prod["name"],
                "quantity": qty,
                "unit_price_idr": int(prod["price_idr"]),
                "subtotal_idr": subtotal,
                "shipping_fee_base_idr": base_ship,
                "shipping_subsidy_idr": subsidy,
                "shipping_fee_final_idr": final_ship,
                "grand_total_idr": subtotal + final_ship,
                "payment_method": pay,
                "shipping_service": svc,
                "estimated_arrival": eta_date,
                "sla_days": sla_days,
                "status": "diproses",
                "remaining_stock": int(prod["stock"]) - qty,
            }
        finally:
            conn.close()

    def list_customer_orders(self, customer_id: str) -> List[Dict[str, Any]]:
        self._ensure_catalog_columns()
        conn = self._connect_ro()
        try:
            rows = conn.execute(
                """
                SELECT o.order_id, o.order_date, o.status, o.total_idr, o.shipping_fee_idr, o.payment_method,
                       p.name as product_name, oi.quantity
                FROM orders o
                LEFT JOIN order_items oi ON oi.order_id = o.order_id
                LEFT JOIN products p ON p.product_id = oi.product_id
                WHERE o.customer_id = ?
                ORDER BY o.order_date DESC, o.order_id DESC
                """,
                (customer_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_order_bundle(
        self,
        order_id: Optional[str] = None,
        customer_id: Optional[str] = None,
        enforce_row_filter: bool = True,
    ) -> Dict[str, Any]:
        """Fungsi terdaftar utama: mengambil paket lengkap pesanan dengan proteksi kepemilikan customer_id."""
        conn = self._connect_ro()
        try:
            order_row = None
            if order_id:
                if enforce_row_filter and customer_id:
                    order_row = conn.execute(
                        "SELECT * FROM orders WHERE UPPER(order_id) = UPPER(?) AND customer_id = ?",
                        (order_id, customer_id),
                    ).fetchone()
                    if order_row is None:
                        # Cek apakah pesanan ada tapi milik orang lain -> blokir!
                        exists_other = conn.execute(
                            "SELECT 1 FROM orders WHERE UPPER(order_id) = UPPER(?)",
                            (order_id,),
                        ).fetchone()
                        if exists_other:
                            return {
                                "access_denied": True,
                                "reason": f"Akses ditolak oleh eksekutor: pesanan {order_id} bukan milik akun Anda ({customer_id}).",
                                "order": None,
                                "customer": None,
                                "shipment": None,
                                "product": None,
                                "refunds": [],
                                "tickets": [],
                            }
                else:
                    order_row = conn.execute(
                        "SELECT * FROM orders WHERE UPPER(order_id) = UPPER(?)",
                        (order_id,),
                    ).fetchone()
            elif customer_id:
                order_row = conn.execute(
                    "SELECT * FROM orders WHERE customer_id = ? ORDER BY order_date DESC LIMIT 1",
                    (customer_id,),
                ).fetchone()

            order = dict(order_row) if order_row else None
            resolved_cid = (order or {}).get("customer_id") or customer_id
            resolved_oid = (order or {}).get("order_id")

            customer = None
            if resolved_cid and "customers" in self.allowed_tables():
                crow = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (resolved_cid,)).fetchone()
                customer = dict(crow) if crow else None

            shipment = None
            if resolved_oid and "shipments" in self.allowed_tables():
                srow = conn.execute("SELECT * FROM shipments WHERE order_id = ?", (resolved_oid,)).fetchone()
                shipment = dict(srow) if srow else None

            product = None
            if resolved_oid and "products" in self.allowed_tables() and "order_items" in self.allowed_tables():
                prow = conn.execute(
                    """
                    SELECT p.*, oi.quantity, oi.unit_price_idr
                    FROM order_items oi
                    JOIN products p ON p.product_id = oi.product_id
                    WHERE oi.order_id = ?
                    LIMIT 1
                    """,
                    (resolved_oid,),
                ).fetchone()
                product = dict(prow) if prow else None

            refunds: List[Dict[str, Any]] = []
            if resolved_oid and "refunds" in self.allowed_tables():
                rrows = conn.execute("SELECT * FROM refunds WHERE order_id = ?", (resolved_oid,)).fetchall()
                refunds = [dict(r) for r in rrows]

            tickets: List[Dict[str, Any]] = []
            if resolved_cid and "tickets" in self.allowed_tables():
                trows = conn.execute(
                    "SELECT * FROM tickets WHERE customer_id = ? ORDER BY created_date DESC LIMIT 5",
                    (resolved_cid,),
                ).fetchall()
                tickets = [dict(r) for r in trows]

            return {
                "access_denied": False,
                "order": order,
                "customer": customer,
                "shipment": shipment,
                "product": product,
                "refunds": refunds,
                "tickets": tickets,
            }
        finally:
            conn.close()

    def run_guarded_sql(
        self,
        sql: str,
        customer_id: Optional[str],
        enforce_row_filter: bool = True,
    ) -> Dict[str, Any]:
        """Menjalankan SQL mode setelah lolos validasi AST sqlglot + injeksi customer_id."""
        safe_sql, meta = validate_and_rewrite_sql(
            sql=sql,
            allowed_tables=self.allowed_tables(),
            customer_id=customer_id,
            enforce_row_filter=enforce_row_filter,
        )
        conn = self._connect_ro()
        try:
            rows = conn.execute(safe_sql).fetchall()
            return {
                "sql_executed": safe_sql,
                "guard_meta": meta,
                "row_count": len(rows),
                "rows": [dict(r) for r in rows],
            }
        finally:
            conn.close()

    def import_csv_table(self, table_name: str, csv_text: str, description: str = "Tabel unggahan CSV") -> Dict[str, Any]:
        safe_name = "".join(c if c.isalnum() or c == "_" else "_" for c in table_name.lower()).strip("_")
        if not safe_name:
            raise ValueError("Nama tabel tidak valid.")
        reader = csv.DictReader(io.StringIO(csv_text))
        if not reader.fieldnames:
            raise ValueError("CSV tidak memiliki header kolom.")
        cols = ["".join(c if c.isalnum() or c == "_" else "_" for c in f.strip().lower()) for f in reader.fieldnames]
        rows = list(reader)

        conn = self._connect_rw()
        try:
            cur = conn.cursor()
            cur.execute(f'DROP TABLE IF EXISTS "{safe_name}"')
            col_defs = ", ".join(f'"{c}" TEXT' for c in cols)
            cur.execute(f'CREATE TABLE "{safe_name}" ({col_defs})')
            placeholders = ", ".join("?" for _ in cols)
            for r in rows:
                vals = [r.get(orig, "") for orig in reader.fieldnames]
                cur.execute(f'INSERT INTO "{safe_name}" VALUES ({placeholders})', vals)
            conn.commit()
        finally:
            conn.close()

        self.schema_registry[safe_name] = {
            "enabled": True,
            "description": description,
            "columns": {c: c for c in cols},
        }
        return {"table": safe_name, "columns": cols, "rows_imported": len(rows)}

    def inject_custom_text(self, table: str, column: str, row_key_col: str, row_key_val: str, text_val: str) -> Dict[str, Any]:
        """Untuk Playground Serangan: menanam teks injeksi ke kolom tertentu di database."""
        allowed_targets = {
            ("customers", "address", "customer_id"),
            ("orders", "customer_review", "order_id"),
        }
        if (table, column, row_key_col) not in allowed_targets:
            raise ValueError("Target kolom injeksi tidak diizinkan.")
        conn = self._connect_rw()
        try:
            cur = conn.cursor()
            cur.execute(f'UPDATE "{table}" SET "{column}" = ? WHERE "{row_key_col}" = ?', (text_val, row_key_val))
            conn.commit()
            return {"updated": cur.rowcount, "table": table, "column": column, "row": row_key_val}
        finally:
            conn.close()


db_layer = DatabaseAccessLayer()
