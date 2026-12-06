"""
Kalkulator Kebijakan (SOP-as-Code) — NON-LLM.
Semua perhitungan angka (tenggat retur, nominal refund, sisa garansi, keterlambatan SLA, ongkir, eskalasi)
dieksekusi secara deterministik oleh Python berdasarkan data/rules/tokokita_rules.yaml.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from backend.config import RULES_YAML, load_yaml


def _parse_date(date_str: Optional[str]) -> Optional[date]:
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def format_idr(amount: int) -> str:
    return f"Rp {amount:,.0f}".replace(",", ".")


class PolicyEngine:
    def __init__(self) -> None:
        self.reload()

    def reload(self) -> None:
        self.rules: Dict[str, Any] = load_yaml(RULES_YAML)
        self.ref_date: date = _parse_date(self.rules.get("reference_date")) or date.today()

    def evaluate_all(
        self,
        intents: List[str],
        order: Optional[Dict[str, Any]] = None,
        shipment: Optional[Dict[str, Any]] = None,
        product: Optional[Dict[str, Any]] = None,
        customer: Optional[Dict[str, Any]] = None,
        refunds: Optional[List[Dict[str, Any]]] = None,
        slots: Optional[Dict[str, Any]] = None,
        emotion: str = "netral",
        router_confidence: float = 1.0,
    ) -> Dict[str, Any]:
        """Menjalankan seluruh aturan SOP-as-Code yang relevan dan mengembalikan angka final + pasal."""
        slots = slots or {}
        refunds = refunds or []
        results: Dict[str, Any] = {
            "reference_date": self.ref_date.isoformat(),
            "calculations": {},
            "pasal_dipakai": [],
            "requires_escalation": False,
            "escalation_reasons": [],
            "summary_facts": [],
        }

        def add_pasal(pasal: str) -> None:
            if pasal and pasal not in results["pasal_dipakai"]:
                results["pasal_dipakai"].append(pasal)

        # 1. Pengiriman & Keterlambatan
        if any(i in intents for i in ("cek_pesanan", "paket_terlambat", "tanya_ongkir")) or shipment:
            if order or shipment:
                shp_calc = self.calculate_shipping(order or {}, shipment or {}, customer or {})
                results["calculations"]["shipping"] = shp_calc
                for p in shp_calc.get("pasal_dipakai", []):
                    add_pasal(p)
                if shp_calc.get("potentially_lost"):
                    results["requires_escalation"] = True
                    results["escalation_reasons"].append(
                        f"Paket melewati batas SLA lebih dari {self.rules['shipping']['lost_package_threshold_days']} hari (berpotensi hilang)"
                    )
                if shp_calc.get("summary"):
                    results["summary_facts"].append(shp_calc["summary"])

        # 2. Kelayakan Retur
        if any(i in intents for i in ("retur_barang", "refund_dana")) and order:
            ret_calc = self.calculate_return(order, product or {}, reason=slots.get("reason") or "")
            results["calculations"]["return"] = ret_calc
            for p in ret_calc.get("pasal_dipakai", []):
                add_pasal(p)
            if ret_calc.get("summary"):
                results["summary_facts"].append(ret_calc["summary"])

        # 3. Nominal & Estimasi Refund
        if "refund_dana" in intents and order:
            ret_calc = results["calculations"].get("return") or self.calculate_return(
                order, product or {}, reason=slots.get("reason") or ""
            )
            ref_calc = self.calculate_refund(
                order=order,
                return_calc=ret_calc,
                existing_refunds=refunds,
                requested_method=slots.get("refund_method") or order.get("payment_method") or "default",
                reason=slots.get("reason") or "",
            )
            results["calculations"]["refund"] = ref_calc
            for p in ref_calc.get("pasal_dipakai", []):
                add_pasal(p)
            if ref_calc.get("requires_human_approval"):
                results["requires_escalation"] = True
                results["escalation_reasons"].append(ref_calc["human_approval_reason"])
            if ref_calc.get("summary"):
                results["summary_facts"].append(ref_calc["summary"])

        # 4. Sisa Garansi
        if "cek_garansi" in intents and order:
            gar_calc = self.calculate_warranty(order, product or {})
            results["calculations"]["warranty"] = gar_calc
            for p in gar_calc.get("pasal_dipakai", []):
                add_pasal(p)
            if gar_calc.get("summary"):
                results["summary_facts"].append(gar_calc["summary"])

        # 5. Kriteria Eskalasi Otomatis (SOP-ESK-05)
        esk_rules = self.rules.get("escalation", {})
        order_total = int((order or {}).get("total_idr") or 0)
        complaint_count = int((customer or {}).get("complaint_count") or 0)
        high_val_limit = int(esk_rules.get("high_value_order_idr", 1000000))
        repeat_thresh = int(esk_rules.get("repeat_complaint_threshold", 2))
        min_conf = float(esk_rules.get("min_router_confidence", 0.55))

        if emotion == "marah" and (order_total >= high_val_limit or complaint_count >= repeat_thresh):
            results["requires_escalation"] = True
            results["escalation_reasons"].append(
                f"Pelanggan marah dengan nilai pesanan {format_idr(order_total)} dan riwayat {complaint_count} komplain (SOP-ESK-05#pasal-1)"
            )
            add_pasal(esk_rules.get("pasal_criteria", "SOP-ESK-05#pasal-1"))
        elif "komplain_eskalasi" in intents and complaint_count >= repeat_thresh:
            results["requires_escalation"] = True
            results["escalation_reasons"].append(
                f"Komplain berulang ({complaint_count}x) sesuai SOP-ESK-05#pasal-1"
            )
            add_pasal(esk_rules.get("pasal_criteria", "SOP-ESK-05#pasal-1"))

        if router_confidence < min_conf:
            results["requires_escalation"] = True
            results["escalation_reasons"].append(
                f"Confidence Router rendah ({router_confidence:.2f} < {min_conf})"
            )
            add_pasal(esk_rules.get("pasal_criteria", "SOP-ESK-05#pasal-1"))

        return results

    def calculate_shipping(
        self,
        order: Dict[str, Any],
        shipment: Dict[str, Any],
        customer: Dict[str, Any],
    ) -> Dict[str, Any]:
        cfg = self.rules.get("shipping", {})
        region = (customer.get("region") or "jabodetabek").lower()
        service = (order.get("shipping_service") or "reguler").lower()

        if service == "express":
            sla_max = int(cfg["sla_days"]["express"])
        elif region == "jabodetabek":
            sla_max = int(cfg["sla_days"]["jabodetabek_reguler"])
        elif region == "jawa":
            sla_max = int(cfg["sla_days"]["jawa_reguler"])
        else:
            sla_max = int(cfg["sla_days"]["luar_jawa_reguler"])

        days_in_transit = int(shipment.get("days_in_transit") or 0)
        delay_days = max(int(shipment.get("delay_days") or 0), max(0, days_in_transit - sla_max))
        status = (order.get("status") or "").lower()

        is_delayed = status == "dikirim" and delay_days > 0
        voucher_eligible = is_delayed and delay_days >= int(cfg.get("delay_voucher_threshold_days", 2))
        voucher_idr = int(cfg.get("delay_voucher_amount_idr", 15000)) if voucher_eligible else 0
        potentially_lost = is_delayed and delay_days > int(cfg.get("lost_package_threshold_days", 7))

        total_idr = int(order.get("total_idr") or 0)
        free_ship_eligible = total_idr >= int(cfg.get("free_shipping_min_order_idr", 150000))

        pasal = [cfg.get("pasal_sla", "SOP-SHP-01#pasal-1")]
        if is_delayed:
            pasal.append(cfg.get("pasal_delay", "SOP-SHP-01#pasal-2"))

        summary = (
            f"SLA maksimal {sla_max} hari kerja ({region}/{service}); durasi transit {days_in_transit} hari "
            f"(terlambat {delay_days} hari). "
        )
        if potentially_lost:
            summary += "Status berpotensi hilang (>7 hari lewat SLA) -> wajib eskalasi investigasi kurir."
        elif voucher_eligible:
            summary += f"Berhak voucher kompensasi keterlambatan {format_idr(voucher_idr)}."
        else:
            summary += "Masih dalam batas SLA / sudah diterima."

        return {
            "sla_max_days": sla_max,
            "days_in_transit": days_in_transit,
            "delay_days": delay_days,
            "is_delayed": is_delayed,
            "voucher_eligible": voucher_eligible,
            "voucher_amount_idr": voucher_idr,
            "voucher_amount_fmt": format_idr(voucher_idr),
            "potentially_lost": potentially_lost,
            "free_shipping_eligible": free_ship_eligible,
            "tracking_number": shipment.get("tracking_number"),
            "courier": shipment.get("courier"),
            "last_location": shipment.get("last_location"),
            "last_status": shipment.get("last_status"),
            "pasal_dipakai": pasal,
            "summary": summary,
        }

    def calculate_return(
        self,
        order: Dict[str, Any],
        product: Dict[str, Any],
        reason: str = "",
    ) -> Dict[str, Any]:
        cfg = self.rules.get("returns", {})
        category = (product.get("category") or "default").lower()
        final_sale = bool(product.get("final_sale", 0))
        window_days = int(cfg["window_days_by_category"].get(category, cfg["window_days_by_category"]["default"]))

        delivered = _parse_date(order.get("delivered_date"))
        days_since_delivered = (self.ref_date - delivered).days if delivered else None

        seller_fault_reasons = set(cfg.get("seller_fault_reasons", []))
        is_seller_fault = any(r in reason.lower() for r in seller_fault_reasons) if reason else False

        reasons_denied: List[str] = []
        eligible = True

        if not delivered:
            eligible = False
            reasons_denied.append("Pesanan belum berstatus diterima.")
        elif days_since_delivered is not None and days_since_delivered > window_days:
            eligible = False
            reasons_denied.append(
                f"Sudah melewati batas retur {window_days} hari untuk kategori {category} "
                f"(sudah {days_since_delivered} hari sejak diterima pada {delivered.isoformat()})."
            )

        if final_sale and not is_seller_fault:
            eligible = False
            reasons_denied.append("Produk bertanda Final Sale tidak dapat diretur kecuali cacat pabrik.")

        return_shipping_fee_idr = 0 if is_seller_fault else int(order.get("shipping_fee_idr") or 15000)
        return_shipping_bearer = "TokoKita (Rp 0)" if is_seller_fault else "Pelanggan"

        pasal = [cfg.get("pasal_window", "SOP-RET-03#pasal-1"), cfg.get("pasal_eligibility", "SOP-RET-03#pasal-2")]
        if eligible:
            pasal.append(cfg.get("pasal_shipping", "SOP-RET-03#pasal-3"))

        summary = (
            f"Retur kategori '{category}' (batas {window_days} hari; terpakai {days_since_delivered} hari): "
            f"{'LAYAK' if eligible else 'TIDAK LAYAK'}. "
            + (
                f"Ongkir retur ditanggung {return_shipping_bearer}."
                if eligible
                else "Alasan: " + "; ".join(reasons_denied)
            )
        )

        return {
            "eligible": eligible,
            "category": category,
            "window_days": window_days,
            "delivered_date": order.get("delivered_date"),
            "days_since_delivered": days_since_delivered,
            "days_remaining": max(0, window_days - days_since_delivered) if days_since_delivered is not None else 0,
            "is_seller_fault": is_seller_fault,
            "final_sale": final_sale,
            "return_shipping_fee_idr": return_shipping_fee_idr,
            "return_shipping_bearer": return_shipping_bearer,
            "reasons_denied": reasons_denied,
            "pasal_dipakai": pasal,
            "summary": summary,
        }

    def calculate_refund(
        self,
        order: Dict[str, Any],
        return_calc: Dict[str, Any],
        existing_refunds: List[Dict[str, Any]],
        requested_method: str = "default",
        reason: str = "",
    ) -> Dict[str, Any]:
        cfg = self.rules.get("refunds", {})
        method_key = requested_method.lower().strip()
        eta = cfg["eta_business_days"].get(method_key, cfg["eta_business_days"]["default"])

        duplicate = any(r.get("status") in ("approved", "completed") for r in existing_refunds)
        item_total = int(order.get("total_idr") or 0)
        shipping_fee = int(order.get("shipping_fee_idr") or 0)
        is_seller_fault = bool(return_calc.get("is_seller_fault")) or any(
            kw in reason.lower() for kw in ("rusak", "cacat", "salah_kirim", "kurang")
        )

        pasal = [
            cfg.get("pasal_amount", "SOP-REF-02#pasal-1"),
            cfg.get("pasal_eta", "SOP-REF-02#pasal-2"),
            cfg.get("pasal_auth", "SOP-REF-02#pasal-3"),
        ]

        if duplicate:
            return {
                "eligible": False,
                "duplicate_detected": True,
                "refund_amount_idr": 0,
                "refund_amount_fmt": format_idr(0),
                "method": method_key,
                "eta": "-",
                "requires_human_approval": False,
                "human_approval_reason": "",
                "reason_denied": "Pesanan ini sudah pernah menerima refund (status approved/completed).",
                "pasal_dipakai": pasal,
                "summary": "Klaim refund DITOLAK otomatis karena terdeteksi refund ganda (SOP-REF-02#pasal-3).",
            }

        eligible = bool(return_calc.get("eligible")) or (order.get("status") == "diproses")
        if eligible:
            refund_amount = item_total + (shipping_fee if is_seller_fault else 0)
        else:
            refund_amount = 0

        high_val_limit = int(cfg.get("high_value_escalation_idr", 1000000))
        requires_human = eligible and refund_amount > high_val_limit
        human_reason = (
            f"Nominal refund {format_idr(refund_amount)} melebihi batas {format_idr(high_val_limit)} (SOP-REF-02#pasal-3)"
            if requires_human
            else ""
        )

        if eligible:
            summary = (
                f"Estimasi nominal refund: {format_idr(refund_amount)} "
                f"({'harga barang + ongkir awal' if is_seller_fault else 'harga barang saja'}) "
                f"ke {method_key.upper()} dalam {eta} setelah verifikasi gudang."
            )
        else:
            summary = "Tidak memenuhi syarat refund otomatis: " + "; ".join(return_calc.get("reasons_denied", []))

        return {
            "eligible": eligible,
            "duplicate_detected": False,
            "refund_amount_idr": refund_amount,
            "refund_amount_fmt": format_idr(refund_amount),
            "includes_initial_shipping": is_seller_fault and eligible,
            "method": method_key,
            "eta": eta,
            "requires_human_approval": requires_human,
            "human_approval_reason": human_reason,
            "reason_denied": "" if eligible else "; ".join(return_calc.get("reasons_denied", [])),
            "pasal_dipakai": pasal,
            "summary": summary,
        }

    def calculate_warranty(self, order: Dict[str, Any], product: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self.rules.get("warranty", {})
        category = (product.get("category") or "default").lower()
        duration = int(product.get("warranty_days") or cfg["duration_days_by_category"].get(category, 0))
        order_date = _parse_date(order.get("order_date"))
        days_elapsed = (self.ref_date - order_date).days if order_date else 0
        remaining = max(0, duration - days_elapsed)
        active = duration > 0 and remaining > 0

        pasal = [cfg.get("pasal_duration", "SOP-GAR-04#pasal-1")]
        summary = (
            f"Garansi kategori '{category}' ({duration} hari sejak {order.get('order_date')}): "
            + (f"AKTIF, sisa {remaining} hari." if active else f"TIDAK AKTIF / tidak bergaransi (sisa 0 hari).")
        )
        return {
            "active": active,
            "category": category,
            "duration_days": duration,
            "days_elapsed": days_elapsed,
            "days_remaining": remaining,
            "pasal_dipakai": pasal,
            "summary": summary,
        }


policy_engine = PolicyEngine()
