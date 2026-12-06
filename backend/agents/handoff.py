"""
Agen 8: Serah ke Manusia / Handoff (Python Template + Qwen3.5-2B).
Menyusun ringkasan tiket internal dengan bukti lengkap agar agen CS manusia tidak bertanya ulang.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from backend.agents.base import BaseAgent, RunContext
from backend.schemas import HandoffOutput, RouterOutput
from backend.tools.policy_engine import format_idr


class HandoffAgent(BaseAgent):
    agent_name = "handoff"
    schema_cls = HandoffOutput

    async def run(
        self,
        ctx: RunContext,
        router_out: RouterOutput,
        node_id: str = "handoff",
        deps: List[str] | None = None,
        extra_reason: str = "",
    ) -> HandoffOutput:
        db_bundle = ctx.blackboard.read("db.bundle", {}) or {}
        policy = ctx.blackboard.read("policy.result", {}) or {}
        order = db_bundle.get("order") or {}
        customer = db_bundle.get("customer") or {}
        product = db_bundle.get("product") or {}

        reasons = list(policy.get("escalation_reasons", []))
        if extra_reason:
            reasons.append(extra_reason)
        if not reasons:
            reasons.append(f"Routing sadar emosi/eskalasi (emosi={router_out.emotion}, urgensi={router_out.urgency})")

        bukti = list(policy.get("pasal_dipakai", []))
        if order.get("order_id"):
            bukti.append(f"db:orders:{order['order_id']}")
        if customer.get("customer_id"):
            bukti.append(f"db:customers:{customer['customer_id']} (komplain={customer.get('complaint_count', 0)}x)")
        if order.get("total_idr"):
            bukti.append(f"nilai_pesanan={format_idr(int(order['total_idr']))}")

        prioritas = "kritis" if (
            router_out.emotion == "marah"
            and (int(order.get("total_idr") or 0) >= 1000000 or int(customer.get("complaint_count") or 0) >= 2)
        ) else "tinggi"

        def _mock() -> Dict[str, Any]:
            oid = order.get("order_id") or router_out.slots.order_id or "tidak disebutkan"
            cname = customer.get("name", "Pelanggan")
            pname = product.get("name", "produk terkait")
            return {
                "ringkasan": (
                    f"Pelanggan {cname} ({customer.get('tier', 'regular')}, riwayat {customer.get('complaint_count', 0)} komplain) "
                    f"mengajukan keluhan terkait pesanan {oid} ({pname}) dengan emosi '{router_out.emotion}'. "
                    f"Pesan: \"{ctx.blackboard.read('user.masked_message', ctx.user_message)[:160]}\""
                ),
                "alasan_eskalasi": "; ".join(reasons),
                "prioritas": prioritas,
                "bukti": bukti,
                "rekomendasi_tindakan": (
                    "Hubungi pelanggan secara proaktif dalam <30 menit, verifikasi kelayakan penggantian unit/refund prioritas "
                    "tanpa menanyakan ulang nomor pesanan, dan catat resolusi pada tiket."
                ),
            }

        user_prompt = (
            f"Buat tiket serah ke manusia berdasarkan konteks terverifikasi:\n"
            f"- Pelanggan: {customer.get('name')} (komplain={customer.get('complaint_count', 0)}x)\n"
            f"- Pesanan: {order.get('order_id')} ({order.get('total_idr')} IDR, status={order.get('status')})\n"
            f"- Alasan eskalasi: {reasons}\n"
            f"- Bukti: {json.dumps(bukti, ensure_ascii=False)}\n"
            "Kembalikan JSON HandoffOutput."
        )

        out, _ = await self.invoke_llm(
            ctx=ctx,
            node_id=node_id,
            deps=deps or ["policy_engine"],
            user_prompt=user_prompt,
            input_summary={"reasons": reasons, "prioritas": prioritas, "bukti": bukti},
            taint_keys_read=["user.masked_message", "policy.result", "db.bundle"],
            mock_generator=_mock,
            max_tokens=380,
            temperature=0.1,
        )
        assert isinstance(out, HandoffOutput)
        await ctx.blackboard.write(
            "handoff.ticket",
            out.model_dump(),
            origin="system",
            confidence=1.0,
            trusted=True,
        )
        return out
