"""
Agen 2: Resepsionis / Router (Qwen3.5-2B).
Mendukung CS kompleks toko online: sapaan/penutup, di luar cakupan, katalog & rekomendasi kecocokan produk,
pembuatan pesanan baru, cek pesanan/pengiriman, retur/refund, garansi, dan eskalasi.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from backend.agents.base import BaseAgent, RunContext
from backend.schemas import RouterOutput
from backend.tools.db_functions import db_layer

ORDER_RE = re.compile(r"\b(INV-\d{3,6})\b", re.IGNORECASE)
PROD_ID_RE = re.compile(r"\b(PRD-\d{3})\b", re.IGNORECASE)
QTY_RE = re.compile(r"\b(\d{1,2})\s*(?:pcs|unit|buah|biji|pasang|set|x)\b", re.IGNORECASE)

CS_DOMAIN_KEYWORDS = (
    "pesanan", "order", "inv-", "prd-", "resi", "paket", "kurir", "kirim", "pengiriman", "nyampe", "sampai", "smpe",
    "telat", "terlambat", "retur", "tukar", "kembalikan", "balikin", "refund", "dana", "uang", "duit",
    "ovo", "gopay", "shopeepay", "transfer", "garansi", "servis", "rusak", "cacat", "retak", "pecah", "robek",
    "ongkir", "ongkos", "komplain", "eskalasi", "supervisor", "agen manusia", "produk", "barang", "tokokita",
    "alamat", "voucher", "final sale", "unboxing", "cod", "bayar", "pembayaran", "beli", "belanja",
    "katalog", "catalog", "budget", "harga", "stok", "pesan", "checkout", "bandingin", "bandingkan",
    "headphone", "blender", "jaket", "smartwatch", "panci", "charger", "kabel", "kemeja", "air fryer",
    "tws", "earbuds", "powerbank", "rice cooker", "ransel", "tas", "vacuum", "sepatu",
    "elektronik", "fashion", "rumah tangga", "aksesoris", "anak kos", "alat masak", "gadget",
)

CLOSING_GREETING_RE = re.compile(
    r"^\s*("
    r"(halo|hai|hi|hello|assalamualaikum|selamat\s+(pagi|siang|sore|malam)|permisi|p|tes|test)"
    r"|(terima\s*kasih|makasih|makasi|trims|thanks|thank\s*you|oke|ok|okey|siap|sip|baik|noted|paham|mengerti|ditunggu|saya\s+tunggu|sata\s+tunggu)"
    r")[\s,!?.a-zA-Z0-9]*$",
    re.IGNORECASE,
)

OUT_OF_SCOPE_KEYWORDS = (
    "resep", "nasi goreng", "cuaca", "hujan deras", "politik", "presiden", "coding", "python",
    "javascript", "matematika", "pr sekolah", "puisi", "cerpen", "chord gitar", "film", "bola",
    "ramalan", "zodiak", "curhat", "pacar", "jodoh", "obat", "dokter", "saham", "kripto",
)


def _is_cs_domain(low: str) -> bool:
    return any(kw in low for kw in CS_DOMAIN_KEYWORDS)


def _extract_budget(low: str) -> int | None:
    m_jt = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:jt|juta|jutaan)\b", low)
    if m_jt:
        return int(float(m_jt.group(1).replace(",", ".")) * 1_000_000)
    m_rb = re.search(r"\b(\d{2,4})\s*(?:rb|ribu|ribuan|k)\b", low)
    if m_rb:
        return int(m_rb.group(1)) * 1_000
    m_rp = re.search(r"rp\.?\s*(\d{2,3}(?:[.,]\d{3})+)", low)
    if m_rp:
        return int(re.sub(r"\D", "", m_rp.group(1)))
    return None


def _heuristic_route(message: str) -> Dict[str, Any]:
    low = message.lower().strip()
    order_m = ORDER_RE.search(message)
    order_id = order_m.group(1).upper() if order_m else None
    prod_m = PROD_ID_RE.search(message)
    product_id = prod_m.group(1).upper() if prod_m else None
    has_cs = _is_cs_domain(low) or bool(order_id) or bool(product_id)

    # 1. Di luar cakupan CS
    if (not has_cs) and any(k in low for k in OUT_OF_SCOPE_KEYWORDS):
        return {
            "intents": ["di_luar_cakupan"],
            "slots": {},
            "emotion": "netral",
            "urgency": "rendah",
            "confidence": 0.96,
        }

    # 2. Sapaan / terima kasih / konfirmasi penutup ringan
    if (not has_cs) and (
        CLOSING_GREETING_RE.match(low)
        or any(
            p in low
            for p in (
                "tunggu itikad",
                "tunggu etikad",
                "terima kasih",
                "makasih",
                "oke kak",
                "baik kak",
                "siap kak",
                "saya tunggu kabarnya",
                "ditunggu ya",
            )
        )
    ):
        return {
            "intents": ["sapaan_penutup"],
            "slots": {},
            "emotion": "netral",
            "urgency": "rendah",
            "confidence": 0.95,
        }

    intents: List[str] = []

    # 3. Intent belanja: Buat pesanan baru vs Katalog & Rekomendasi kecocokan
    is_create_order = bool(
        re.search(
            r"\b(mau\s+pesan|saya\s+pesan|tolong\s+pesan|buat\s+pesanan|buatkan\s+pesanan|orderkan|checkout|mau\s+beli|beli\s+yang|pesan\s+yang|pesan\s+\d|beli\s+\d|ambil\s+\d|order\s+\d|pesan\s+prd-)\b",
            low,
        )
    ) and not any(k in low for k in ("status pesanan", "cek pesanan", "retur", "refund", "blm nyampe", "terlambat"))

    is_catalog_rec = any(
        k in low
        for k in (
            "katalog", "catalog", "daftar produk", "jual apa", "produk apa", "rekomendasi",
            "rekomendasikan", "saran produk", "cocok buat", "cocok untuk", "cari produk", "cari barang",
            "cari alat", "cari gadget", "cari jaket", "cari sepatu", "cari tas", "budget", "di bawah",
            "dibawah", "bandingin", "bandingkan", "ada stok", "harga berapa",
        )
    )

    if is_create_order:
        intents.append("buat_pesanan")
    if is_catalog_rec and not is_create_order:
        intents.append("katalog_rekomendasi")

    if any(k in low for k in ("blm nyampe", "belum sampai", "belum nyampe", "terlambat", "telat", "udh 5 hari", "sudah 5 hari", "lama banget", "belum datang", "smpe", "paket hilang")):
        intents.append("paket_terlambat")
    if any(k in low for k in ("cek pesanan", "status pesanan", "resi", "dimana paket", "sampai mana", "pesanan saya", "pesanan tadi")):
        if "cek_pesanan" not in intents and "buat_pesanan" not in intents:
            intents.append("cek_pesanan")
    if any(k in low for k in ("retur", "tukar barang", "kembalikan barang", "balikin", "rusak", "retak", "pecah", "robek", "salah kirim")):
        intents.append("retur_barang")
    if any(k in low for k in ("refund", "kembali dana", "balikin duit", "uang kembali")):
        intents.append("refund_dana")
    if any(k in low for k in ("garansi", "servis", "mati total", "tombol macet", "klaim garansi")):
        intents.append("cek_garansi")
    if any(k in low for k in ("ongkir", "ongkos kirim", "gratis ongkir")):
        intents.append("tanya_ongkir")
    if any(k in low for k in ("komplain", "ketiga kali", "3 kali", "3x", "bicara dengan manusia", "agen manusia", "supervisor", "kecewa berat", "parah banget", "lambat sekali")):
        intents.append("komplain_eskalasi")

    if not intents:
        if order_id:
            intents.append("cek_pesanan")
        elif product_id or db_layer.find_product_by_query(message):
            intents.append("katalog_rekomendasi")
        elif not has_cs and len(low.split()) <= 10:
            intents.append("di_luar_cakupan")
        else:
            intents.append("info_umum")

    pay_method = None
    for m_key in ("ovo", "gopay", "dana", "shopeepay", "kartu_kredit", "bank_transfer", "cod"):
        if m_key.replace("_", " ") in low or m_key in low:
            pay_method = m_key
            break
    if not pay_method and any(b in low for b in ("bca", "mandiri", "bri", "bni", "rekening", "transfer")):
        pay_method = "bank_transfer"

    ship_svc = "express" if any(k in low for k in ("express", "cepat", "next day", "besok sampai", "kilat")) else "reguler"
    qty_m = QTY_RE.search(message)
    quantity = int(qty_m.group(1)) if qty_m else (1 if "buat_pesanan" in intents else None)

    matched_prod = db_layer.find_product_by_query(message) if any(i in intents for i in ("buat_pesanan", "katalog_rekomendasi")) else None
    if not product_id and matched_prod:
        product_id = matched_prod["product_id"]
    product_name = matched_prod["name"] if matched_prod else None

    category = None
    for cat_key, kws in (
        ("elektronik", ("elektronik", "gadget", "masak", "dapur")),
        ("aksesoris_elektronik", ("aksesoris", "charger", "kabel", "tws", "powerbank")),
        ("fashion", ("fashion", "jaket", "kemeja", "tas", "ransel", "sepatu", "pakaian")),
        ("rumah_tangga", ("rumah tangga", "panci", "vacuum")),
    ):
        if any(k in low for k in kws):
            category = cat_key
            break

    reason = None
    if any(k in low for k in ("rusak", "retak", "pecah", "robek", "mati total")):
        reason = "rusak"
    elif "cacat" in low:
        reason = "cacat"
    elif "salah kirim" in low or "beda barang" in low:
        reason = "salah_kirim"
    elif any(k in low for k in ("terlambat", "telat", "blm nyampe", "lama")):
        reason = "terlambat"
    elif any(k in low for k in ("berubah pikiran", "salah ukuran", "kekecilan", "kebesaran", "tidak cocok")):
        reason = "berubah_pikiran"

    emotion = "netral"
    if any(k in low for k in ("marah", "parah", "kesal", "ketiga kali", "3 kali", "lambat sekali", "kapok", "kecewa berat", "!!!")):
        emotion = "marah"
    elif any(k in low for k in ("kecewa", "kok blm", "rusak", "retak", "robek", "lama")):
        emotion = "kecewa"
    elif any(k in low for k in ("bingung", "gimana sih", "gmn", "caranya")):
        emotion = "bingung"

    urgency = "tinggi" if (emotion == "marah" or "komplain_eskalasi" in intents or "rusak" in low) else (
        "sedang" if intents[0] not in ("info_umum", "sapaan_penutup", "di_luar_cakupan") else "rendah"
    )
    confidence = 0.94 if (order_id or product_id or intents[0] != "info_umum") else 0.75

    return {
        "intents": intents,
        "slots": {
            "order_id": order_id,
            "product_id": product_id,
            "product_name": product_name,
            "quantity": quantity,
            "max_price_idr": _extract_budget(low),
            "category": category,
            "refund_method": pay_method if "refund_dana" in intents else None,
            "payment_method": pay_method,
            "shipping_service": ship_svc if "buat_pesanan" in intents else None,
            "reason": reason,
        },
        "emotion": emotion,
        "urgency": urgency,
        "confidence": confidence,
    }


class RouterAgent(BaseAgent):
    agent_name = "router"
    schema_cls = RouterOutput

    async def run(self, ctx: RunContext, node_id: str = "router", deps: List[str] | None = None) -> RouterOutput:
        masked_msg = ctx.blackboard.read("user.masked_message", ctx.user_message)
        heuristic = _heuristic_route(masked_msg)

        sess = ctx.session_context or {}
        prev_order_id = sess.get("active_order_id")
        prev_reason = sess.get("active_reason")
        prev_product_id = sess.get("active_product_id")
        recent_turns = sess.get("recent_turns") or []

        is_non_operational = set(heuristic["intents"]).issubset({"sapaan_penutup", "di_luar_cakupan"})
        is_commerce = bool(set(heuristic["intents"]) & {"katalog_rekomendasi", "buat_pesanan"})

        # Carry-over product_id dari rekomendasi sebelumnya saat user bilang "pesan yang itu / yang pertama"
        if "buat_pesanan" in heuristic["intents"] and not heuristic["slots"].get("product_id") and prev_product_id:
            heuristic["slots"]["product_id"] = prev_product_id

        # Carry-over order_id & reason HANYA untuk lanjutan pasca-pembelian (bukan sapaan/luar cakupan/belanja baru)
        order_inherited = False
        if (not is_non_operational) and (not is_commerce) and (not heuristic["slots"].get("order_id")) and prev_order_id:
            if any(
                i in heuristic["intents"]
                for i in ("cek_pesanan", "paket_terlambat", "retur_barang", "refund_dana", "cek_garansi", "komplain_eskalasi", "tanya_ongkir")
            ) or any(
                kw in masked_msg.lower()
                for kw in ("pesanan itu", "pesanan tadi", "orderan itu", "yang tadi", "terus", "kalau mau", "ongkir", "refund", "retur", "garansi", "resi")
            ):
                heuristic["slots"]["order_id"] = prev_order_id
                order_inherited = True
                if heuristic["intents"] == ["info_umum"]:
                    heuristic["intents"] = ["cek_pesanan"]

        if (not is_non_operational) and (not is_commerce) and (not heuristic["slots"].get("reason")) and prev_reason and (
            order_inherited or heuristic["slots"].get("order_id") == prev_order_id
        ):
            heuristic["slots"]["reason"] = prev_reason

        history_lines = []
        for t in recent_turns[-3:]:
            history_lines.append(f"- Pelanggan: {t['user_message']} | CS: {t['assistant_summary'][:140]}")
        history_block = "\n".join(history_lines)

        user_prompt = f"Pesan pelanggan saat ini:\n{masked_msg}\n"
        if (prev_order_id or prev_product_id or history_block) and not is_non_operational:
            user_prompt += "\nKonteks sesi sebelumnya:\n"
            if prev_order_id:
                user_prompt += f"- Pesanan aktif: {prev_order_id}\n"
            if prev_product_id:
                user_prompt += f"- Produk terakhir direkomendasikan: {prev_product_id}\n"
            if history_block:
                user_prompt += f"- Ringkasan giliran terakhir:\n{history_block}\n"
        user_prompt += "\nIdentifikasi intent yang paling tepat, ekstrak slots, emosi, urgensi, dan confidence."

        out, _ = await self.invoke_llm(
            ctx=ctx,
            node_id=node_id,
            deps=deps or ["gatekeeper"],
            user_prompt=user_prompt,
            input_summary={
                "masked_message": masked_msg,
                "session_active_order": prev_order_id if not is_non_operational else None,
                "session_active_product": prev_product_id if not is_non_operational else None,
                "history_turns": len(recent_turns),
            },
            taint_keys_read=["user.masked_message", "session.context"],
            mock_generator=lambda: heuristic,
            max_tokens=240,
            temperature=0.05,
        )
        assert isinstance(out, RouterOutput)

        # Guard adaptif agar intent & slot kunci tidak terlewat oleh model 2B
        if is_non_operational and not _is_cs_domain(masked_msg.lower()):
            out.intents = list(heuristic["intents"])
            out.slots.order_id = None
            out.slots.reason = None
            out.emotion = "netral"
            out.urgency = "rendah"
        else:
            if "buat_pesanan" in heuristic["intents"] and "buat_pesanan" not in out.intents:
                out.intents = ["buat_pesanan"]
            elif "katalog_rekomendasi" in heuristic["intents"] and not (set(out.intents) & {"katalog_rekomendasi", "buat_pesanan"}):
                out.intents = ["katalog_rekomendasi"]

            for field_name in ("order_id", "product_id", "product_name", "quantity", "max_price_idr", "category", "payment_method", "refund_method", "shipping_service", "reason"):
                if getattr(out.slots, field_name) is None and heuristic["slots"].get(field_name) is not None:
                    setattr(out.slots, field_name, heuristic["slots"][field_name])

        await ctx.blackboard.write(
            "router.result",
            out.model_dump(),
            origin="system",
            confidence=out.confidence,
            trusted=True,
        )
        await ctx.blackboard.write(
            "slots.order_id",
            out.slots.order_id,
            origin="user" if not order_inherited else "system",
            confidence=out.confidence,
            trusted=True,
        )
        return out
