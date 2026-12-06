"""
Agen 3: Perencana / Supervisor (Qwen3.5-4B).
Menyusun DAG tugas secara ADAPTIF berdasarkan intent Router:
- `sapaan_penutup` / `di_luar_cakupan` -> HANYA `writer` (skip RAG, DB, Policy, Auditor, Handoff!).
- Kebijakan umum tanpa nomor pesanan -> `librarian` -> `writer` -> `auditor` (skip DB & Policy!).
- Kasus pesanan lengkap -> cabang paralel `librarian` || `analyst` -> `policy_engine` -> `writer` -> `auditor` (+ `handoff` bila perlu).
ATURAN KEAMANAN CaMeL: Perencana TIDAK PERNAH membaca data mentah DB atau SOP.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from backend.agents.base import BaseAgent, RunContext
from backend.schemas import PlannerOutput, RouterOutput

LIGHT_INTENTS = {"sapaan_penutup", "di_luar_cakupan"}
COMMERCE_INTENTS = {"katalog_rekomendasi", "buat_pesanan"}
ORDER_DB_INTENTS = {"cek_pesanan", "paket_terlambat", "retur_barang", "refund_dana", "cek_garansi", "komplain_eskalasi"}
SOP_INTENTS = {"paket_terlambat", "retur_barang", "refund_dana", "cek_garansi", "tanya_ongkir", "komplain_eskalasi", "cek_pesanan", "info_umum"}


def build_deterministic_plan(router_out: RouterOutput, customer_id: str | None) -> Dict[str, Any]:
    intents = router_out.intents or ["info_umum"]
    intent_set = set(intents)

    # 1. Jalur ringan: sapaan, penutup, atau di luar cakupan CS -> HANYA writer
    if intent_set.issubset(LIGHT_INTENTS):
        return {
            "tasks": [
                {
                    "id": "writer",
                    "agent": "writer",
                    "deps": ["planner"],
                    "args": {"mode": "light", "intent": intents[0], "emotion": router_out.emotion},
                }
            ],
            "rationale": f"Jalur ringan untuk intent={intents}: melewati RAG SOP, Analis Data, Kalkulator Kebijakan, dan Auditor.",
        }

    # 2. Jalur belanja (Katalog / Rekomendasi kecocokan / Buat pesanan baru)
    if intent_set.issubset(COMMERCE_INTENTS) or ("buat_pesanan" in intent_set):
        commerce_mode = "create_order" if "buat_pesanan" in intent_set else "catalog"
        return {
            "tasks": [
                {
                    "id": "analyst",
                    "agent": "analyst",
                    "deps": ["planner"],
                    "args": {"commerce_mode": commerce_mode, "customer_id": customer_id},
                },
                {
                    "id": "writer",
                    "agent": "writer",
                    "deps": ["analyst"],
                    "args": {"mode": commerce_mode, "emotion": router_out.emotion},
                },
                {
                    "id": "auditor",
                    "agent": "auditor",
                    "deps": ["writer"],
                    "args": {"max_revisions": 1},
                },
            ],
            "rationale": f"Jalur commerce ({commerce_mode}) untuk intent={intents}: Analis katalog/pesanan deterministik -> Penulis -> Auditor.",
        }

    has_order_context = bool(router_out.slots.order_id)
    needs_db = has_order_context or (
        bool(customer_id) and ("cek_pesanan" in intent_set or "komplain_eskalasi" in intent_set)
    )
    needs_sop = bool(intent_set & SOP_INTENTS)
    needs_policy = needs_db

    tasks: List[Dict[str, Any]] = []
    evidence_deps: List[str] = []

    if needs_sop:
        tasks.append(
            {
                "id": "librarian",
                "agent": "librarian",
                "deps": ["planner"],
                "args": {"intents": intents},
            }
        )
        evidence_deps.append("librarian")

    if needs_db:
        tasks.append(
            {
                "id": "analyst",
                "agent": "analyst",
                "deps": ["planner"],
                "args": {"order_id": router_out.slots.order_id, "customer_id": customer_id},
            }
        )
        evidence_deps.append("analyst")

    writer_deps = list(evidence_deps) if evidence_deps else ["planner"]
    if needs_policy:
        tasks.append(
            {
                "id": "policy_engine",
                "agent": "policy_engine",
                "deps": list(evidence_deps) if evidence_deps else ["planner"],
                "args": {"intents": intents},
            }
        )
        writer_deps = ["policy_engine"] + [d for d in evidence_deps if d != "policy_engine"]

    tasks.append(
        {
            "id": "writer",
            "agent": "writer",
            "deps": writer_deps,
            "args": {"emotion": router_out.emotion, "urgency": router_out.urgency},
        }
    )
    tasks.append(
        {
            "id": "auditor",
            "agent": "auditor",
            "deps": ["writer"],
            "args": {"max_revisions": 2},
        }
    )

    if router_out.emotion == "marah" or "komplain_eskalasi" in intent_set or router_out.confidence < 0.55:
        tasks.append(
            {
                "id": "handoff",
                "agent": "handoff",
                "deps": ["policy_engine"] if needs_policy else writer_deps,
                "args": {"trigger": "emotion_or_escalation"},
            }
        )

    return {
        "tasks": tasks,
        "rationale": (
            f"DAG adaptif untuk intents={intents} (has_order={has_order_context}, needs_db={needs_db}, needs_sop={needs_sop})."
        ),
    }


class PlannerAgent(BaseAgent):
    agent_name = "planner"
    schema_cls = PlannerOutput

    async def run(self, ctx: RunContext, router_out: RouterOutput, node_id: str = "planner", deps: List[str] | None = None) -> PlannerOutput:
        masked_msg = ctx.blackboard.read("user.masked_message", ctx.user_message)
        default_plan = build_deterministic_plan(router_out, ctx.customer_id)
        intent_set = set(router_out.intents or [])
        is_fastpath = intent_set.issubset(LIGHT_INTENTS) or intent_set.issubset(COMMERCE_INTENTS) or ("buat_pesanan" in intent_set)

        # Untuk jalur ringan & jalur commerce, DAG adaptif sudah deterministik -> hemat 4B LLM call!
        if is_fastpath and "planner" not in ctx.prompt_overrides:
            import time, uuid
            from backend.api.sse import sse_bus
            from backend.orchestrator.model_manager import model_manager
            from backend.telemetry.spans import telemetry_store

            t0 = time.time()
            await sse_bus.emit(ctx.conv_id, "node.queued", {"node_id": node_id, "agent": self.agent_name, "model": "python", "deps": deps or ["router"]})
            await sse_bus.emit(ctx.conv_id, "node.running", {"node_id": node_id, "agent": self.agent_name, "model": "python", "prompt_version": "adaptive-fastpath"})
            out = PlannerOutput.model_validate(default_plan)
            t1 = time.time()
            dur = round((t1 - t0) * 1000, 1)
            span = {
                "span_id": f"sp-{uuid.uuid4().hex[:10]}",
                "parent_id": (deps or ["router"])[-1],
                "conv_id": ctx.conv_id,
                "node_id": node_id,
                "agent": self.agent_name,
                "model": "python",
                "prompt_version": "adaptive-fastpath",
                "status": "done",
                "t_queued": t0,
                "t_start": t0,
                "t_first_token": t1,
                "t_end": t1,
                "duration_ms": dur,
                "swap_ms": 0.0,
                "tok_prompt": 0,
                "tok_cached": 0,
                "tok_output": 0,
                "tok_per_sec": 0.0,
                "vram_peak_mb": model_manager.get_gpu_vram_info()["used_mb"],
                "input_json": {"intents": router_out.intents, "fastpath": True},
                "output_json": out.model_dump(),
                "taint_labels": ctx.blackboard.taint_labels_for(["router.result"]),
                "deps": deps or ["router"],
                "retry_count": 0,
                "json_valid_first": True,
            }
            telemetry_store.record_span(span)
            ctx.spans.append(span)
            await sse_bus.emit(ctx.conv_id, "node.done", {"node_id": node_id, "agent": self.agent_name, "model": "python", "duration_ms": dur, "tok_prompt": 0, "tok_output": 0})
            await ctx.blackboard.write("planner.dag", out.model_dump(), origin="system", confidence=1.0, trusted=True)
            return out

        camel_inputs = {
            "masked_message": masked_msg,
            "intents": router_out.intents,
            "slots": router_out.slots.model_dump(),
            "emotion": router_out.emotion,
            "urgency": router_out.urgency,
            "confidence": router_out.confidence,
        }
        user_prompt = (
            f"Input Perencana (CaMeL isolated — tanpa data mentah DB/SOP):\n"
            f"{json.dumps(camel_inputs, ensure_ascii=False, indent=2)}\n\n"
            "Susun DAG tugas secara adaptif sesuai intent."
        )
        out, _ = await self.invoke_llm(
            ctx=ctx,
            node_id=node_id,
            deps=deps or ["router"],
            user_prompt=user_prompt,
            input_summary=camel_inputs,
            taint_keys_read=["user.masked_message", "router.result"],
            mock_generator=lambda: default_plan,
            max_tokens=360,
            temperature=0.1,
        )
        assert isinstance(out, PlannerOutput)

        # Selaraskan jika LLM memasukkan analyst padahal tidak ada order_id pada pertanyaan kebijakan umum
        agents_present = {t.agent for t in out.tasks}
        if not out.tasks or "writer" not in agents_present:
            out = PlannerOutput.model_validate(default_plan)
        elif (not router_out.slots.order_id) and set(router_out.intents).issubset({"tanya_ongkir", "info_umum", "retur_barang", "refund_dana", "cek_garansi"}):
            # Kebijakan umum tanpa nomor pesanan: jamin analyst & policy_engine tidak dipaksa jalan
            out = PlannerOutput.model_validate(default_plan)

        await ctx.blackboard.write(
            "planner.dag",
            out.model_dump(),
            origin="system",
            confidence=1.0,
            trusted=True,
        )
        return out
