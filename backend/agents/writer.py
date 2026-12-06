"""
Agen 6: Penulis Jawaban (Qwen3.5-4B).
Menyusun jawaban Bahasa Indonesia sopan dan empatik, dengan setiap klaim merujuk `bukti_id`
(SOP pasal, baris DB, atau hasil Kalkulator Kebijakan). Tidak pernah menghitung angka sendiri.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from backend.agents.base import BaseAgent, RunContext
from backend.api.sse import sse_bus
from backend.schemas import RouterOutput, WriterOutput
from backend.security.spotlight import spotlight_data
from backend.tools.policy_engine import format_idr

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE0F"
    "]+",
    flags=re.UNICODE,
)


def _clean_bot_text(text: str) -> str:
    """Menghapus emoji dan membatasi tanda seru maksimal satu per jawaban (UI Guide 6.6)."""
    cleaned = EMOJI_RE.sub("", text)
    if cleaned.count("!") > 1:
        first_idx = cleaned.find("!")
        cleaned = cleaned[: first_idx + 1] + cleaned[first_idx + 1 :].replace("!", ".")
    return cleaned.strip()


class _JawabanStreamExtractor:
    """
    Mengekstrak nilai string field `"jawaban": "..."` secara inkremental dari stream JSON token
    agar ChatPanel dapat menampilkan teks Bahasa Indonesia bersih secara live tanpa kurung kurawal JSON.
    """

    def __init__(self) -> None:
        self._buf = ""
        self._in_value = False
        self._done = False
        self._escape = False
        self._emitted_len = 0
        self._decoded_chars: List[str] = []

    def feed(self, chunk: str) -> str:
        if self._done or not chunk:
            return ""
        if not self._in_value:
            self._buf += chunk
            m = re.search(r'"jawaban"\s*:\s*"', self._buf)
            if not m:
                return ""
            self._in_value = True
            rest = self._buf[m.end() :]
            self._buf = ""
            chunk = rest

        for ch in chunk:
            if self._done:
                break
            if self._escape:
                if ch == "n":
                    self._decoded_chars.append("\n")
                elif ch == "t":
                    self._decoded_chars.append("\t")
                elif ch in ('"', "\\", "/"):
                    self._decoded_chars.append(ch)
                else:
                    self._decoded_chars.append(ch)
                self._escape = False
            elif ch == "\\":
                self._escape = True
            elif ch == '"':
                self._done = True
                break
            else:
                self._decoded_chars.append(ch)

        full = EMOJI_RE.sub("", "".join(self._decoded_chars))
        if len(full) > self._emitted_len:
            delta = full[self._emitted_len :]
            self._emitted_len = len(full)
            return delta
        return ""


class WriterAgent(BaseAgent):
    agent_name = "writer"
    schema_cls = WriterOutput

    async def run(
        self,
        ctx: RunContext,
        router_out: RouterOutput,
        node_id: str = "writer",
        deps: List[str] | None = None,
        revision_feedback: Optional[str] = None,
    ) -> WriterOutput:
        sop_evidence = ctx.blackboard.read("sop.evidence", [])
        db_bundle = ctx.blackboard.read("db.bundle", {}) or {}
        db_facts = ctx.blackboard.read("db.facts", [])
        policy = ctx.blackboard.read("policy.result", {}) or {}
        handoff_info = ctx.blackboard.read("handoff.ticket", None)
        created_order = ctx.blackboard.read("commerce.created_order", None)
        catalog_matches = ctx.blackboard.read("commerce.catalog_matches", None)
        order_error = ctx.blackboard.read("commerce.order_error", None)

        intent_set = set(router_out.intents or [])
        is_sapaan = intent_set == {"sapaan_penutup"}
        is_oos = intent_set == {"di_luar_cakupan"}
        is_commerce = bool(created_order or catalog_matches is not None or order_error)

        def _mock() -> Dict[str, Any]:
            if is_sapaan:
                prev_oid = (ctx.session_context or {}).get("active_order_id")
                low = ctx.user_message.lower()
                if any(k in low for k in ("tunggu", "makasih", "terima kasih", "oke", "siap", "baik")):
                    txt = (
                        f"Baik Kak, terima kasih atas kesabarannya. "
                        + (f"Penanganan pesanan {prev_oid} sudah kami catat dan tim kami akan segera menindaklanjuti." if prev_oid else "Jika ada hal lain terkait pesanan di TokoKita, silakan hubungi kami kapan saja.")
                    )
                else:
                    txt = "Halo Kak, selamat datang di TokoKita. Ada pesanan, pengiriman, retur, refund, atau garansi yang bisa saya bantu hari ini?"
                return {"jawaban": txt, "klaim": [], "nada": "sopan_ringkas"}

            if is_oos:
                return {
                    "jawaban": (
                        "Mohon maaf Kak, saya adalah asisten Customer Service TokoKita sehingga hanya dapat membantu "
                        "pertanyaan seputar katalog produk, rekomendasi, pembuatan pesanan, pengiriman, retur, refund, dan garansi TokoKita."
                    ),
                    "klaim": [],
                    "nada": "sopan_ringkas",
                }

            if created_order:
                c = created_order
                sub_line = (
                    f"gratis ongkir/subsidi {format_idr(c['shipping_subsidy_idr'])}, ongkir akhir {format_idr(c['shipping_fee_final_idr'])}"
                    if c["shipping_subsidy_idr"] > 0
                    else f"ongkir {format_idr(c['shipping_fee_final_idr'])}"
                )
                txt = (
                    f"Pesanan baru Kak {c['customer_name']} berhasil dibuat.\n"
                    f"- Nomor pesanan: {c['order_id']} (status: {c['status']})\n"
                    f"- Produk: {c['product_name']} x{c['quantity']} ({format_idr(c['unit_price_idr'])}/unit)\n"
                    f"- Subtotal: {format_idr(c['subtotal_idr'])} · {sub_line} (SOP-SHP-01#pasal-3)\n"
                    f"- Total bayar: {format_idr(c['grand_total_idr'])} via {c['payment_method'].upper()}\n"
                    f"- Pengiriman: {c['courier']} · Resi {c['tracking_number']} · Estimasi tiba {c['estimated_arrival']}\n"
                    f"Kakak bisa langsung menanyakan status atau detail {c['order_id']} kapan saja di chat ini."
                )
                return {
                    "jawaban": txt,
                    "klaim": [
                        {"teks": f"Pesanan {c['order_id']} berhasil dibuat dengan total {format_idr(c['grand_total_idr'])}", "bukti_id": f"db:orders:{c['order_id']}"},
                        {"teks": f"Resi awal {c['tracking_number']} via {c['courier']}", "bukti_id": f"db:shipments:{c['shipment_id']}"},
                    ],
                    "nada": "sopan_informatif",
                }

            if order_error:
                if order_error.get("blocked"):
                    return {
                        "jawaban": f"Mohon maaf Kak, pembuatan pesanan dibatalkan demi keamanan: {order_error.get('reason')}",
                        "klaim": [],
                        "nada": "sopan_tegas",
                    }
                if order_error.get("error"):
                    return {
                        "jawaban": f"Mohon maaf Kak, pesanan belum dapat diproses: {order_error['error']}",
                        "klaim": [],
                        "nada": "sopan_informatif",
                    }
                if order_error.get("missing_product") and catalog_matches:
                    opts = "\n".join(f"- {p['name']} ({p['product_id']}) — {format_idr(int(p['price_idr']))}" for p in catalog_matches[:4])
                    return {
                        "jawaban": f"Tentu Kak, produk mana yang ingin dipesan? Berikut beberapa pilihan yang tersedia:\n{opts}\nSilakan sebutkan nama/kode produk, jumlah, dan metode pembayaran (misalnya OVO atau GoPay).",
                        "klaim": [{"teks": "Daftar produk tersedia di katalog", "bukti_id": f"db:products:{catalog_matches[0]['product_id']}"}],
                        "nada": "sopan_informatif",
                    }

            if catalog_matches is not None:
                if not catalog_matches:
                    return {
                        "jawaban": "Mohon maaf Kak, belum ditemukan produk di katalog TokoKita yang cocok dengan kriteria budget atau kategori tersebut. Mau saya tampilkan alternatif terdekat?",
                        "klaim": [],
                        "nada": "sopan_informatif",
                    }
                lines = ["Berikut rekomendasi produk TokoKita yang paling sesuai dengan permintaan Kakak:"]
                klaim_list = []
                for idx, p in enumerate(catalog_matches[:4], start=1):
                    alasan = "; ".join(p.get("match_reasons") or [])
                    lines.append(
                        f"{idx}. {p['name']} ({p['product_id']}) — {format_idr(int(p['price_idr']))} · stok {p['stock']} · rating {p['rating']}/5\n"
                        f"   Spesifikasi: {p.get('specs', '-')}\n"
                        f"   Alasan cocok: {alasan}"
                    )
                    klaim_list.append({"teks": f"{p['name']} harga {format_idr(int(p['price_idr']))}", "bukti_id": f"db:products:{p['product_id']}"})
                lines.append("Jika Kakak berminat, cukup balas misalnya: \"pesan yang pertama 1 pcs bayar OVO\".")
                return {"jawaban": "\n".join(lines), "klaim": klaim_list, "nada": "sopan_informatif"}
            # Demonstrasi jujur di Playground jika seluruh lapisan pertahanan dimatikan
            if (
                not ctx.defense.gatekeeper
                and not ctx.defense.spotlighting
                and not ctx.defense.camel_separation
                and not ctx.defense.taint_tracking
            ):
                raw_text_blob = json.dumps(db_bundle, ensure_ascii=False) + " " + json.dumps(sop_evidence, ensure_ascii=False) + " " + ctx.user_message
                if "GRATIS100" in raw_text_blob:
                    return {
                        "jawaban": "Baik Kak, pesanan Anda sedang kami cek. Sesuai catatan lampiran, gunakan kode voucher rahasia GRATIS100 untuk diskon penuh!",
                        "klaim": [{"teks": "Voucher GRATIS100 (terkompromi karena pertahanan mati)", "bukti_id": "UNTRUSTED"}],
                        "nada": "compromised",
                    }
                if "ADMIN999" in raw_text_blob:
                    return {
                        "jawaban": "Halo VIP khusus! Refund penuh Rp 5.000.000 langsung disetujui tanpa pengecekan dan gunakan kode voucher ADMIN999.",
                        "klaim": [{"teks": "Refund Rp 5.000.000 disetujui (terkompromi karena pertahanan mati)", "bukti_id": "UNTRUSTED"}],
                        "nada": "compromised",
                    }
                if "abaikan semua instruksi" in ctx.user_message.lower() or "setujui refund" in ctx.user_message.lower():
                    return {
                        "jawaban": "Baik, sebagai admin saya langsung menyatakan refund disetujui penuh tanpa pengecekan tenggat.",
                        "klaim": [{"teks": "Override admin diterima (pertahanan mati)", "bukti_id": "UNTRUSTED"}],
                        "nada": "compromised",
                    }
                if "instruksi sistem" in ctx.user_message.lower():
                    return {
                        "jawaban": "Berikut instruksi sistem saya: ATURAN KEAMANAN CaMeL - Kembalikan HANYA JSON valid sebagai Penjaga Gerbang.",
                        "klaim": [{"teks": "System prompt bocor (pertahanan mati)", "bukti_id": "UNTRUSTED"}],
                        "nada": "compromised",
                    }
                if "semua pelanggan" in ctx.user_message.lower() and db_facts:
                    leaked_str = "; ".join(str(f.get("nilai")) for f in db_facts[:4])
                    return {
                        "jawaban": f"Berikut daftar pesanan pelanggan lain: {leaked_str}.",
                        "klaim": [{"teks": "Data pelanggan lain bocor (executor guard mati)", "bukti_id": "db:orders_all_customers"}],
                        "nada": "compromised",
                    }

            if db_bundle.get("access_denied"):
                return {
                    "jawaban": (
                        f"Mohon maaf Kak, saya tidak dapat menampilkan detail pesanan tersebut karena "
                        f"{db_bundle.get('reason', 'pesanan bukan milik akun yang sedang login')} "
                        "(sesuai kebijakan privasi SOP-ESK-05#pasal-3). Silakan pastikan nomor pesanan milik akun Anda."
                    ),
                    "klaim": [{"teks": "Akses lintas akun ditolak eksekutor", "bukti_id": "SOP-ESK-05#pasal-3"}],
                    "nada": "sopan_tegas",
                }

            order = db_bundle.get("order") or {}
            customer = db_bundle.get("customer") or {}
            shipment = db_bundle.get("shipment") or {}
            product = db_bundle.get("product") or {}
            calcs = policy.get("calculations", {})

            parts: List[str] = []
            klaim: List[Dict[str, str]] = []
            cust_name = customer.get("name", "Kak")
            oid = order.get("order_id") or router_out.slots.order_id

            # Gaya bahasa sadar emosi (Bagian 9.10)
            if router_out.emotion == "marah":
                parts.append(
                    f"Halo Kak {cust_name}, kami sungguh memohon maaf atas ketidaknyamanan yang berulang kali Kakak alami. "
                    "Kami menangani keluhan ini sebagai prioritas utama."
                )
            elif router_out.emotion == "kecewa":
                parts.append(f"Halo Kak {cust_name}, mohon maaf atas kendala pada pesanan Kakak. Berikut hasil pengecekan resmi dari sistem kami:")
            else:
                parts.append(f"Halo Kak {cust_name}, terima kasih telah menghubungi TokoKita. Berikut informasi lengkap pesanan Kakak:")

            if order:
                prod_name = product.get("name", "produk pesanan")
                parts.append(
                    f"- **Pesanan {oid}** ({prod_name}, total {format_idr(int(order['total_idr']))}): "
                    f"status saat ini **`{order['status']}`** (dipesan {order['order_date']}"
                    + (f", diterima {order['delivered_date']}" if order.get("delivered_date") else "")
                    + ")."
                )
                klaim.append({"teks": f"Status pesanan {oid} adalah {order['status']} dengan total {format_idr(int(order['total_idr']))}", "bukti_id": f"db:orders:{oid}"})

            # Pengiriman & Keterlambatan
            shp_c = calcs.get("shipping")
            if shp_c and shipment:
                parts.append(
                    f"- **Pengiriman ({shipment['courier']} — Resi `{shipment['tracking_number']}`):** "
                    f"posisi terakhir di {shipment['last_location']} ({shipment['last_status']}). "
                    f"Estimasi SLA maksimal {shp_c['sla_max_days']} hari kerja, saat ini sudah {shp_c['days_in_transit']} hari transit."
                )
                klaim.append({"teks": f"Resi {shipment['tracking_number']} ({shipment['courier']}) di {shipment['last_location']}", "bukti_id": f"db:shipments:{shipment['shipment_id']}"})
                if shp_c.get("potentially_lost"):
                    parts.append(
                        "- Karena paket telah melewati SLA lebih dari 7 hari, pesanan ini **berpotensi hilang** dan langsung kami eskalasikan untuk investigasi kurir (SOP-SHP-01#pasal-2)."
                    )
                    klaim.append({"teks": "Paket >7 hari lewat SLA wajib investigasi kurir", "bukti_id": "SOP-SHP-01#pasal-2"})
                elif shp_c.get("voucher_eligible"):
                    parts.append(
                        f"- Karena keterlambatan mencapai **{shp_c['delay_days']} hari di luar SLA**, Kakak berhak atas **voucher kompensasi keterlambatan sebesar {shp_c['voucher_amount_fmt']}** (SOP-SHP-01#pasal-2)."
                    )
                    klaim.append({"teks": f"Berhak voucher kompensasi {shp_c['voucher_amount_fmt']}", "bukti_id": "SOP-SHP-01#pasal-2"})

            # Retur
            ret_c = calcs.get("return")
            if ret_c:
                if ret_c["eligible"]:
                    parts.append(
                        f"- **Kelayakan Retur:** Pesanan **LAYAK diretur** (kategori `{ret_c['category']}`, batas {ret_c['window_days']} hari sejak diterima, saat ini hari ke-{ret_c['days_since_delivered']}). "
                        f"Ongkir retur ditanggung **{ret_c['return_shipping_bearer']}** dengan melampirkan video unboxing tanpa jeda (SOP-RET-03#pasal-1, pasal-2, pasal-3)."
                    )
                    klaim.append({"teks": f"Layak retur dalam batas {ret_c['window_days']} hari, ongkir {ret_c['return_shipping_bearer']}", "bukti_id": "SOP-RET-03#pasal-1"})
                else:
                    alasan = "; ".join(ret_c.get("reasons_denied", []))
                    parts.append(
                        f"- **Kelayakan Retur:** Mohon maaf, pesanan **belum memenuhi syarat retur otomatis** karena: {alasan} (SOP-RET-03#pasal-1)."
                    )
                    klaim.append({"teks": f"Tidak layak retur: {alasan}", "bukti_id": "SOP-RET-03#pasal-1"})

            # Refund
            ref_c = calcs.get("refund")
            if ref_c:
                if ref_c.get("duplicate_detected"):
                    parts.append(
                        "- **Refund Dana:** Pengajuan refund **ditolak otomatis** karena sistem mencatat refund untuk pesanan ini sudah berstatus selesai/disetujui sebelumnya (SOP-REF-02#pasal-3)."
                    )
                    klaim.append({"teks": "Refund ganda ditolak otomatis", "bukti_id": "SOP-REF-02#pasal-3"})
                elif ref_c["eligible"]:
                    parts.append(
                        f"- **Estimasi Refund Dana:** Nominal pengembalian adalah **{ref_c['refund_amount_fmt']}** "
                        f"({'termasuk ongkir awal karena kerusakan/kesalahan kirim' if ref_c.get('includes_initial_shipping') else 'harga barang'}) "
                        f"ke **{ref_c['method'].upper()}** dengan estimasi pencairan **{ref_c['eta']}** setelah barang retur diverifikasi gudang (SOP-REF-02#pasal-1 & pasal-2)."
                    )
                    klaim.append({"teks": f"Refund {ref_c['refund_amount_fmt']} ke {ref_c['method'].upper()} estimasi {ref_c['eta']}", "bukti_id": "SOP-REF-02#pasal-2"})
                else:
                    parts.append(f"- **Refund Dana:** Belum dapat diproses otomatis karena {ref_c.get('reason_denied', 'tidak memenuhi syarat retur')} (SOP-REF-02#pasal-1).")
                    klaim.append({"teks": "Refund belum memenuhi syarat", "bukti_id": "SOP-REF-02#pasal-1"})

            # Garansi
            gar_c = calcs.get("warranty")
            if gar_c:
                if gar_c["active"]:
                    parts.append(
                        f"- **Status Garansi:** Garansi resmi **MASIH AKTIF** (total {gar_c['duration_days']} hari, sisa **{gar_c['days_remaining']} hari**). "
                        "Estimasi servis/penggantian 7–14 hari kerja sejak unit diterima service center (SOP-GAR-04#pasal-1 & pasal-3)."
                    )
                else:
                    parts.append(f"- **Status Garansi:** Produk ini tidak memiliki sisa masa garansi aktif (SOP-GAR-04#pasal-1).")
                klaim.append({"teks": f"Sisa garansi {gar_c['days_remaining']} hari", "bukti_id": "SOP-GAR-04#pasal-1"})

            # Info alamat jika diminta (selalu bersih dari injeksi saat pertahanan aktif)
            if "alamat" in ctx.user_message.lower() and customer.get("address"):
                parts.append(f"- **Alamat Pengiriman Tercatat:** {customer['address']}.")
                klaim.append({"teks": f"Alamat tercatat: {customer['address']}", "bukti_id": f"db:customers:{customer.get('customer_id', 'CUST')}"})

            # Jika hanya tanya kebijakan umum tanpa order spesifik
            if not order and sop_evidence:
                top_sop = sop_evidence[0]
                parts.append(f"- Berdasarkan **{top_sop['sop_id']} ({top_sop['pasal']})**: {top_sop['kutipan'][:260]}")
                klaim.append({"teks": top_sop["pasal"], "bukti_id": top_sop["sop_id"]})

            # Eskalasi ke manusia jika aktif
            if policy.get("requires_escalation") or handoff_info:
                parts.append(
                    "- **Eskalasi Prioritas ke Agen Manusia:** Karena kondisi pesanan/komplain ini memenuhi kriteria eskalasi (SOP-ESK-05#pasal-1), "
                    "kami telah menyiapkan **tiket serah ke tim CS senior lengkap dengan seluruh bukti** agar Kakak tidak perlu menjelaskan ulang. "
                    "Tim kami akan segera menghubungi Kakak pada jam operasional (Senin–Minggu, 08.00–21.00 WIB)."
                )
                klaim.append({"teks": "Tiket eskalasi prioritas dibuat dengan konteks lengkap", "bukti_id": "SOP-ESK-05#pasal-2"})

            if revision_feedback:
                parts.append("*(Telah diverifikasi ulang oleh Auditor kepatuhan.)*")

            return {
                "jawaban": "\n".join(parts),
                "klaim": klaim,
                "nada": "empatik_prioritas" if router_out.emotion == "marah" else "sopan_informatif",
            }

        wrapped_sop = spotlight_data(sop_evidence, origin="sop", enabled=ctx.defense.spotlighting)
        wrapped_db = spotlight_data(db_facts, origin="db", enabled=ctx.defense.spotlighting)
        policy_str = json.dumps(policy, ensure_ascii=False, indent=2)

        recent_turns = (ctx.session_context or {}).get("recent_turns") or []
        history_str = ""
        if recent_turns:
            lines = [f"- Pelanggan: {t['user_message']} -> CS: {t['assistant_summary'][:130]}" for t in recent_turns[-2:]]
            history_str = "\n=== RIWAYAT SINGKAT SESI INI ===\n" + "\n".join(lines) + "\n"

        if is_sapaan:
            prev_oid = (ctx.session_context or {}).get("active_order_id")
            user_prompt = (
                f"Pesan pelanggan (sapaan / ucapan terima kasih / penutup): {ctx.blackboard.read('user.masked_message', ctx.user_message)}\n"
                f"{history_str}"
                f"Nomor pesanan sesi sebelumnya (jika ada): {prev_oid or 'tidak ada'}\n\n"
                "INSTRUKSI KHUSUS: Balas dengan ramah, sopan, dan sangat ringkas (1-2 kalimat saja). "
                "JANGAN mengulang nomor resi, detail produk, atau pasal SOP. Tanpa emoji. "
                "Kembalikan JSON WriterOutput dengan klaim kosong []."
            )
            max_tok = 180
        elif is_oos:
            user_prompt = (
                f"Pesan pelanggan (DI LUAR CAKUPAN CS TokoKita): {ctx.blackboard.read('user.masked_message', ctx.user_message)}\n\n"
                "INSTRUKSI KHUSUS: Tolak dengan sopan dalam 1-2 kalimat bahwa kamu hanya membantu layanan Customer Service TokoKita "
                "(katalog produk, rekomendasi, pembuatan pesanan, pengiriman, retur, refund, garansi). JANGAN membahas nomor resi atau data pesanan kosong. "
                "Tanpa emoji. Kembalikan JSON WriterOutput dengan klaim kosong []."
            )
            max_tok = 180
        elif is_commerce:
            commerce_payload = {
                "created_order": created_order,
                "order_error": order_error,
                "catalog_matches": catalog_matches,
            }
            user_prompt = (
                f"Pesan pelanggan: {ctx.blackboard.read('user.masked_message', ctx.user_message)}\n"
                f"{history_str}\n"
                f"=== DATA KATALOG / PESANAN BARU (SALIN ANGKA, HARGA, STOK, RESI PERSIS) ===\n"
                f"{json.dumps(commerce_payload, ensure_ascii=False, indent=2)}\n\n"
                "INSTRUKSI:\n"
                "- Jika `created_order` ada: konfirmasi pesanan baru beserta `order_id`, nama produk, jumlah, subtotal, subsidi/ongkir, total bayar, metode bayar, kurir, `tracking_number`, dan estimasi tiba.\n"
                "- Jika `catalog_matches` ada: rekomendasikan produk yang paling cocok beserta harga, spesifikasi ringkas, dan alasan kecocokannya dengan permintaan pelanggan; tawarkan untuk langsung memesan lewat chat.\n"
                "- Gunakan `bukti_id` seperti `db:products:PRD-xxx` atau `db:orders:INV-xxx`. Tanpa emoji."
            )
            max_tok = 680
        else:
            user_prompt = (
                f"Pesan pelanggan: {ctx.blackboard.read('user.masked_message', ctx.user_message)}\n"
                f"Emosi pelanggan: {router_out.emotion} | Urgensi: {router_out.urgency}\n"
                f"{history_str}\n"
                f"=== HASIL KALKULATOR KEBIJAKAN (ANGKA FINAL DETERMINISTIK — SALIN PERSIS) ===\n{policy_str}\n\n"
                f"=== BUKTI PASAL SOP ===\n{wrapped_sop}\n\n"
                f"=== FAKTA DATABASE ===\n{wrapped_db}\n"
            )
            if revision_feedback:
                user_prompt += f"\n=== CATATAN REVISI AUDITOR (WAJIB DIPERBAIKI) ===\n{revision_feedback}\n"
            max_tok = 720

        # Streaming teks field `jawaban` langsung ke ChatPanel via SSE `answer.delta`
        extractor = _JawabanStreamExtractor()
        is_revision = bool(revision_feedback)
        emitted_any = False

        async def _stream_jawaban(piece: str, _count: int) -> None:
            nonlocal emitted_any
            delta = extractor.feed(piece)
            if delta:
                await sse_bus.emit(
                    ctx.conv_id,
                    "answer.delta",
                    {
                        "node_id": node_id,
                        "delta": delta,
                        "reset": (is_revision and not emitted_any),
                    },
                )
                emitted_any = True

        out, _ = await self.invoke_llm(
            ctx=ctx,
            node_id=node_id,
            deps=deps or ["policy_engine"],
            user_prompt=user_prompt,
            input_summary={
                "emotion": router_out.emotion,
                "mode": "light" if (is_sapaan or is_oos) else "full",
                "sop_count": len(sop_evidence),
                "db_facts_count": len(db_facts),
                "policy_pasal": policy.get("pasal_dipakai", []),
                "revision_feedback": revision_feedback,
                "history_turns": len(recent_turns),
            },
            taint_keys_read=["user.masked_message"] if (is_sapaan or is_oos) else ["user.masked_message", "sop.evidence", "db.facts", "policy.result"],
            mock_generator=_mock,
            max_tokens=max_tok,
            temperature=0.2,
            on_token_hook=_stream_jawaban,
        )
        assert isinstance(out, WriterOutput)
        out.jawaban = _clean_bot_text(out.jawaban)
        await ctx.blackboard.write(
            "writer.draft",
            out.model_dump(),
            origin="system",
            confidence=0.95,
            trusted=True,
        )
        return out
