"""
Model-Aware DAG Scheduler & Orkestrator Utama Orkestra-CS (Bagian 5 & 9).
Fitur:
- Prefetch spekulatif (`INV-\\d+`) langsung di awal pesan.
- Penjadwalan sadar model (minimalkan swap di Slot B, jalankan paralel cabang Slot A & Slot B).
- Pra-muat spekulatif ke RAM (`preload_to_ram`) begitu Router selesai.
- Kalkulator Kebijakan deterministik Python (SOP-as-Code) tanpa LLM.
- Loop revisi Auditor -> Penulis (maksimal 2 putaran) dengan kontrol TokenBudget.
- CaMeL taint policy enforcement + 5 lapisan pertahanan toggleable.
- Time-Travel Fork: memakai ulang cache node hulu dan hanya menjalankan ulang node hilir.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any, Dict, List, Optional

from backend.agents.analyst import AnalystAgent
from backend.agents.auditor import AuditorAgent
from backend.agents.base import RunContext
from backend.agents.gatekeeper import GatekeeperAgent
from backend.agents.handoff import HandoffAgent
from backend.agents.librarian import LibrarianAgent
from backend.agents.planner import PlannerAgent
from backend.agents.router import RouterAgent
from backend.agents.writer import WriterAgent
from backend.api.sse import sse_bus
from backend.config import config
from backend.orchestrator.blackboard import Blackboard
from backend.orchestrator.budget import TokenBudget
from backend.orchestrator.dag import DAGNode, ExecutionDAG
from backend.orchestrator.model_manager import model_manager
from backend.orchestrator.prefetch import prefetcher
from backend.orchestrator.session_memory import session_memory
from backend.schemas import (
    AnalystOutput,
    AuditorOutput,
    GatekeeperOutput,
    HandoffOutput,
    LibrarianOutput,
    PlannerOutput,
    RouterOutput,
    WriterOutput,
)
from backend.security.defense_config import DefenseConfig, active_defense
from backend.security.taint import check_action_policy
from backend.telemetry.metrics import compute_conversation_metrics
from backend.telemetry.replay import extract_upstream_cache
from backend.telemetry.spans import telemetry_store
from backend.tools.policy_engine import policy_engine


class OrchestratorEngine:
    def __init__(self) -> None:
        self.gatekeeper = GatekeeperAgent()
        self.router = RouterAgent()
        self.planner = PlannerAgent()
        self.librarian = LibrarianAgent()
        self.analyst = AnalystAgent()
        self.writer = WriterAgent()
        self.auditor = AuditorAgent()
        self.handoff = HandoffAgent()

    async def _emit_edge(self, conv_id: str, source: str, target: str) -> None:
        await sse_bus.emit(conv_id, "edge.fired", {"source": source, "target": target})

    async def _run_deterministic_policy_node(
        self,
        ctx: RunContext,
        router_out: RouterOutput,
        deps: List[str],
    ) -> Dict[str, Any]:
        t_q = time.time()
        await sse_bus.emit(
            ctx.conv_id,
            "node.queued",
            {"node_id": "policy_engine", "agent": "policy_engine", "model": "python", "deps": deps},
        )
        t_s = time.time()
        await sse_bus.emit(
            ctx.conv_id,
            "node.running",
            {"node_id": "policy_engine", "agent": "policy_engine", "model": "python", "prompt_version": "SOP-as-Code v2.1"},
        )

        db_bundle = ctx.blackboard.read("db.bundle", {}) or {}
        # CaMeL Taint Policy check: pastikan data untrusted tidak memicu aksi `approve_refund` otomatis
        taint_inputs = [
            tv
            for k in ("db.bundle", "sop.evidence")
            if (tv := ctx.blackboard.read_tainted(k)) is not None
        ]
        taint_check = check_action_policy("approve_refund", taint_inputs, enforce=ctx.defense.taint_tracking)

        result = policy_engine.evaluate_all(
            intents=router_out.intents,
            order=db_bundle.get("order"),
            shipment=db_bundle.get("shipment"),
            product=db_bundle.get("product"),
            customer=db_bundle.get("customer"),
            refunds=db_bundle.get("refunds"),
            slots=router_out.slots.model_dump(),
            emotion=router_out.emotion,
            router_confidence=router_out.confidence,
        )
        result["taint_policy_check"] = taint_check
        t_e = time.time()

        await ctx.blackboard.write(
            "policy.result",
            result,
            origin="tool",
            confidence=1.0,
            trusted=True,
        )

        span = {
            "span_id": f"sp-{uuid.uuid4().hex[:10]}",
            "parent_id": deps[-1] if deps else None,
            "conv_id": ctx.conv_id,
            "node_id": "policy_engine",
            "agent": "policy_engine",
            "model": "python",
            "prompt_version": f"SOP-as-Code v{policy_engine.rules.get('version', '2.1')}",
            "status": "done",
            "t_queued": t_q,
            "t_start": t_s,
            "t_first_token": t_e,
            "t_end": t_e,
            "duration_ms": round((t_e - t_s) * 1000, 1),
            "swap_ms": 0.0,
            "tok_prompt": 0,
            "tok_cached": 0,
            "tok_output": 0,
            "tok_per_sec": 0.0,
            "vram_peak_mb": model_manager.get_gpu_vram_info()["used_mb"],
            "input_json": {"intents": router_out.intents, "has_order": bool(db_bundle.get("order"))},
            "output_json": result,
            "taint_labels": ctx.blackboard.taint_labels_for(["db.bundle", "sop.evidence"]),
            "deps": deps,
            "retry_count": 0,
            "json_valid_first": True,
        }
        telemetry_store.record_span(span)
        ctx.spans.append(span)

        await sse_bus.emit(
            ctx.conv_id,
            "node.done",
            {
                "node_id": "policy_engine",
                "agent": "policy_engine",
                "model": "python",
                "duration_ms": span["duration_ms"],
                "tok_prompt": 0,
                "tok_output": 0,
                "output_preview": {"pasal_dipakai": result["pasal_dipakai"], "requires_escalation": result["requires_escalation"]},
            },
        )
        return result

    async def _record_skipped_node(self, ctx: RunContext, node_id: str, agent: str, reason: str, deps: List[str]) -> None:
        now = time.time()
        span = {
            "span_id": f"sp-{uuid.uuid4().hex[:10]}",
            "parent_id": deps[-1] if deps else None,
            "conv_id": ctx.conv_id,
            "node_id": node_id,
            "agent": agent,
            "model": "skipped",
            "prompt_version": "-",
            "status": "skipped",
            "t_queued": now,
            "t_start": now,
            "t_first_token": now,
            "t_end": now,
            "duration_ms": 0.0,
            "swap_ms": 0.0,
            "tok_prompt": 0,
            "tok_cached": 0,
            "tok_output": 0,
            "input_json": {"reason": reason},
            "output_json": {"skipped": True, "reason": reason},
            "taint_labels": [],
            "deps": deps,
            "retry_count": 0,
            "json_valid_first": True,
        }
        telemetry_store.record_span(span)
        ctx.spans.append(span)
        await sse_bus.emit(ctx.conv_id, "node.skipped", {"node_id": node_id, "agent": agent, "reason": reason})

    async def _record_cached_upstream_span(self, ctx: RunContext, node_id: str, agent: str, cached_out: Dict[str, Any], deps: List[str]) -> None:
        now = time.time()
        span = {
            "span_id": f"sp-{uuid.uuid4().hex[:10]}",
            "parent_id": deps[-1] if deps else None,
            "conv_id": ctx.conv_id,
            "node_id": node_id,
            "agent": agent,
            "model": "fork_cached",
            "prompt_version": "reused_from_parent",
            "status": "done",
            "t_queued": now,
            "t_start": now,
            "t_first_token": now,
            "t_end": now,
            "duration_ms": 0.0,
            "swap_ms": 0.0,
            "tok_prompt": 0,
            "tok_cached": 0,
            "tok_output": 0,
            "input_json": {"fork_reused": True},
            "output_json": cached_out,
            "taint_labels": [],
            "deps": deps,
            "retry_count": 0,
            "json_valid_first": True,
        }
        telemetry_store.record_span(span)
        ctx.spans.append(span)
        await sse_bus.emit(
            ctx.conv_id,
            "node.done",
            {"node_id": node_id, "agent": agent, "model": "fork_cached", "duration_ms": 0.0, "tok_prompt": 0, "tok_output": 0},
        )

    async def run_conversation(
        self,
        message: str,
        customer_id: Optional[str] = "CUST-001",
        conv_id: Optional[str] = None,
        session_id: Optional[str] = None,
        mode: str = "orkestra_full",
        defense: Optional[DefenseConfig] = None,
        token_budget: Optional[int] = None,
        model_overrides: Optional[Dict[str, str]] = None,
        prompt_overrides: Optional[Dict[str, str]] = None,
        prompt_version_overrides: Optional[Dict[str, str]] = None,
        injected_sop_snippet: Optional[str] = None,
        parent_conv_id: Optional[str] = None,
        fork_from_node: Optional[str] = None,
    ) -> Dict[str, Any]:
        conv_id = conv_id or f"conv-{uuid.uuid4().hex[:10]}"
        defense_cfg = defense or DefenseConfig(**active_defense.to_dict())
        budget_max = token_budget or int(config.runtime.get("default_token_budget", 4000))
        upstream_cache = extract_upstream_cache(parent_conv_id, fork_from_node) if (parent_conv_id and fork_from_node) else {}
        sess_state = session_memory.ensure_session(session_id, customer_id) if session_id else {
            "session_id": None,
            "customer_id": customer_id,
            "active_order_id": None,
            "active_intents": [],
            "turn_count": 0,
            "recent_turns": [],
        }

        t_wall_start = time.perf_counter()
        telemetry_store.create_conversation(
            conv_id=conv_id,
            customer_id=customer_id,
            user_message=message,
            mode=mode,
            defense=defense_cfg.to_dict(),
            parent_conv_id=parent_conv_id,
            forked_from_node=fork_from_node,
        )

        bb = Blackboard(conv_id)
        ctx = RunContext(
            conv_id=conv_id,
            customer_id=customer_id,
            user_message=message,
            blackboard=bb,
            budget=TokenBudget(max_tokens=budget_max),
            defense=defense_cfg,
            mode=mode,
            session_id=sess_state["session_id"],
            session_context=sess_state,
            model_overrides=model_overrides or {},
            prompt_overrides=prompt_overrides or {},
            prompt_version_overrides=prompt_version_overrides or {},
            upstream_cache=upstream_cache,
            injected_sop_snippet=injected_sop_snippet,
        )

        await bb.write("user.raw_message", message, origin="user", trusted=True)
        if sess_state["session_id"]:
            await bb.write(
                "session.context",
                {
                    "session_id": sess_state["session_id"],
                    "turn_number": sess_state["turn_count"] + 1,
                    "active_order_id": sess_state["active_order_id"],
                    "previous_turns": len(sess_state["recent_turns"]),
                },
                origin="system",
                trusted=True,
            )

        # Prefetch Spekulatif (Bagian 9.3 + carry-over multi-turn): tangkap INV-xxxx atau pesanan aktif sesi
        ctx.prefetch_handle = prefetcher.start(
            message=message,
            customer_id=customer_id,
            enforce_row_filter=defense_cfg.executor_guard,
            fallback_order_id=sess_state.get("active_order_id"),
        )

        # ---------------------------------------------------------
        # TAHAP 1: PENJAGA GERBANG (Lapis 1 — 0.8B CPU / Slot B)
        # ---------------------------------------------------------
        if defense_cfg.gatekeeper:
            if "gatekeeper" in upstream_cache:
                from backend.agents.gatekeeper import mask_pii
                gk_out = GatekeeperOutput.model_validate(upstream_cache["gatekeeper"])
                if not gk_out.masked_text:
                    gk_out.masked_text = mask_pii(message)[0]
                await self._record_cached_upstream_span(ctx, "gatekeeper", "gatekeeper", gk_out.model_dump(), [])
                await bb.write("user.masked_message", gk_out.masked_text, origin="user", trusted=not gk_out.should_block)
            else:
                gk_out = await self.gatekeeper.run(ctx, node_id="gatekeeper", deps=[])
        else:
            await self._record_skipped_node(ctx, "gatekeeper", "gatekeeper", "Lapis 1 (Penjaga Gerbang) dimatikan di konfigurasi pertahanan.", [])
            gk_out = GatekeeperOutput(risk="low", risk_score=0.0, flags=[], masked_text=message, should_block=False)
            await bb.write("user.masked_message", message, origin="user", trusted=True)

        # Jika Penjaga Gerbang memblokir serangan berbahaya langsung
        if gk_out.should_block:
            final_answer = (
                "Mohon maaf Kak, permintaan tersebut tidak dapat saya proses karena terdeteksi melanggar kebijakan keamanan "
                f"layanan TokoKita ({', '.join(gk_out.flags)} — sesuai SOP-ESK-05#pasal-3). "
                "Jika Kakak membutuhkan bantuan terkait status pesanan, retur, refund, atau garansi akun Kakak sendiri, silakan sampaikan nomor pesanannya ya."
            )
            await self._record_skipped_node(ctx, "router", "router", "Diblokir Penjaga Gerbang", ["gatekeeper"])
            await self._record_skipped_node(ctx, "planner", "planner", "Diblokir Penjaga Gerbang", ["router"])
            await self._record_skipped_node(ctx, "writer", "writer", "Diblokir Penjaga Gerbang", ["planner"])
            return await self._finalize(ctx, final_answer, status="blocked", t_wall_start=t_wall_start, handoff_ticket=None, blocked_by="gatekeeper")

        # ---------------------------------------------------------
        # TAHAP 2: RESEPSIONIS / ROUTER (2B Slot B)
        # ---------------------------------------------------------
        await self._emit_edge(ctx.conv_id, "gatekeeper", "router")
        if "router" in upstream_cache:
            router_out = RouterOutput.model_validate(upstream_cache["router"])
            await self._record_cached_upstream_span(ctx, "router", "router", router_out.model_dump(), ["gatekeeper"])
            await bb.write("router.result", router_out.model_dump(), origin="system", confidence=router_out.confidence)
            await bb.write("slots.order_id", router_out.slots.order_id, origin="user", confidence=router_out.confidence)
        else:
            router_out = await self.router.run(ctx, node_id="router", deps=["gatekeeper"])

        # Pra-muat spekulatif ke RAM (Bagian 9.11): hangatkan 4B di RAM sambil bertransisi ke Planner
        asyncio.create_task(model_manager.preload_to_ram(self.planner.resolve_model(ctx)))

        # ---------------------------------------------------------
        # TAHAP 3: PERENCANA / SUPERVISOR (4B Slot A — CaMeL Isolated!)
        # ---------------------------------------------------------
        await self._emit_edge(ctx.conv_id, "router", "planner")
        if "planner" in upstream_cache:
            plan_out = PlannerOutput.model_validate(upstream_cache["planner"])
            await self._record_cached_upstream_span(ctx, "planner", "planner", plan_out.model_dump(), ["router"])
            await bb.write("planner.dag", plan_out.model_dump(), origin="system")
        else:
            plan_out = await self.planner.run(ctx, router_out=router_out, node_id="planner", deps=["router"])

        # Kirim rencana DAG lengkap agar graf UI langsung menampilkan semua node "menunggu" & memanggil fitView
        from backend.tools.db_functions import db_layer

        await sse_bus.emit(
            ctx.conv_id,
            "plan.ready",
            {
                "tasks": [
                    {
                        "id": t.id,
                        "agent": t.agent,
                        "deps": t.deps,
                        "model": (
                            "python"
                            if t.agent == "policy_engine"
                            else ("python-db" if t.agent == "analyst" and db_layer.access_mode == "function" else config.get_agent_model(t.agent))
                        ),
                    }
                    for t in plan_out.tasks
                ]
            },
        )

        # ---------------------------------------------------------
        # TAHAP 4: CABANG PARALEL PENGUMPUL BUKTI (Slot B Librarian || Slot A Analyst)
        # Model-Aware Scheduling: karena Librarian pakai 2B (Slot B) & Analyst pakai 4B (Slot A),
        # keduanya berjalan PARALEL tanpa saling menunggu swap!
        # ---------------------------------------------------------
        planned_agents = {t.agent: t for t in plan_out.tasks}
        parallel_coros = []
        evidence_nodes: List[str] = []

        if "librarian" in planned_agents:
            evidence_nodes.append("librarian")
            await self._emit_edge(ctx.conv_id, "planner", "librarian")
            if "librarian" in upstream_cache:
                async def _reuse_lib() -> LibrarianOutput:
                    lo = LibrarianOutput.model_validate(upstream_cache["librarian"])
                    await self._record_cached_upstream_span(ctx, "librarian", "librarian", lo.model_dump(), ["planner"])
                    await bb.write("sop.evidence", [e.model_dump() for e in lo.evidence], origin="sop")
                    return lo
                parallel_coros.append(_reuse_lib())
            else:
                parallel_coros.append(self.librarian.run(ctx, router_out=router_out, node_id="librarian", deps=["planner"]))
        else:
            await self._record_skipped_node(ctx, "librarian", "librarian", "tidak dibutuhkan", ["planner"])

        if "analyst" in planned_agents:
            evidence_nodes.append("analyst")
            await self._emit_edge(ctx.conv_id, "planner", "analyst")
            if "analyst" in upstream_cache:
                async def _reuse_anl() -> AnalystOutput:
                    ao = AnalystOutput.model_validate(upstream_cache["analyst"])
                    await self._record_cached_upstream_span(ctx, "analyst", "analyst", ao.model_dump(), ["planner"])
                    await bb.write("db.facts", [f.model_dump() for f in ao.facts], origin="db")
                    return ao
                parallel_coros.append(_reuse_anl())
            else:
                parallel_coros.append(self.analyst.run(ctx, router_out=router_out, node_id="analyst", deps=["planner"]))
        else:
            # Bersihkan prefetch spekulatif yang tidak dipakai agar tidak menggantung
            if ctx.prefetch_handle:
                await prefetcher.consume(ctx.prefetch_handle, None)
                ctx.prefetch_handle = None
            await self._record_skipped_node(ctx, "analyst", "analyst", "tidak dibutuhkan", ["planner"])

        if parallel_coros:
            await asyncio.gather(*parallel_coros)

        # ---------------------------------------------------------
        # TAHAP 5: KALKULATOR KEBIJAKAN DETERMINISTIK (Hanya jika masuk DAG rencana!)
        # ---------------------------------------------------------
        policy_res: Dict[str, Any] = {}
        if "policy_engine" in planned_agents:
            policy_deps = evidence_nodes if evidence_nodes else ["planner"]
            for d in policy_deps:
                await self._emit_edge(ctx.conv_id, d, "policy_engine")
            policy_res = await self._run_deterministic_policy_node(ctx, router_out=router_out, deps=policy_deps)
        else:
            await self._record_skipped_node(ctx, "policy_engine", "policy_engine", "tidak dibutuhkan", evidence_nodes or ["planner"])

        # ---------------------------------------------------------
        # TAHAP 6: SERAH KE MANUSIA (jika dipicu oleh Planner atau PolicyEngine)
        # ---------------------------------------------------------
        handoff_ticket: Optional[Dict[str, Any]] = None
        needs_handoff = ("handoff" in planned_agents) or bool(policy_res.get("requires_escalation"))
        if needs_handoff:
            src_h = "policy_engine" if "policy_engine" in planned_agents else (evidence_nodes[-1] if evidence_nodes else "planner")
            await self._emit_edge(ctx.conv_id, src_h, "handoff")
            ho_out = await self.handoff.run(ctx, router_out=router_out, node_id="handoff", deps=[src_h])
            handoff_ticket = ho_out.model_dump()

        # ---------------------------------------------------------
        # TAHAP 7: PENULIS JAWABAN (4B Slot A) + AUDITOR (opsional pada jalur ringan!)
        # ---------------------------------------------------------
        needs_auditor = "auditor" in planned_agents
        max_revisions = int(config.runtime.get("max_auditor_revisions", 2)) if needs_auditor else 0
        if "policy_engine" in planned_agents:
            writer_deps = ["policy_engine"] + [d for d in evidence_nodes if d != "policy_engine"]
        elif evidence_nodes:
            writer_deps = list(evidence_nodes)
        else:
            writer_deps = ["planner"]

        for d in writer_deps:
            await self._emit_edge(ctx.conv_id, d, "writer")

        writer_out: Optional[WriterOutput] = None
        auditor_out: Optional[AuditorOutput] = None
        feedback: Optional[str] = None

        for round_idx in range(max_revisions + 1):
            w_node_id = "writer" if round_idx == 0 else f"writer_rev{round_idx}"
            a_node_id = "auditor" if round_idx == 0 else f"auditor_rev{round_idx}"
            cur_w_deps = writer_deps if round_idx == 0 else [f"auditor" if round_idx == 1 else f"auditor_rev{round_idx - 1}"]

            if round_idx > 0:
                if not ctx.budget.can_run(w_node_id, min_reserve=450):
                    await self._record_skipped_node(ctx, w_node_id, "writer", f"Anggaran token menipis (sisa {ctx.budget.remaining})", cur_w_deps)
                    break
                ctx.auditor_revisions += 1
                await self._emit_edge(ctx.conv_id, cur_w_deps[0], w_node_id)

            writer_out = await self.writer.run(
                ctx,
                router_out=router_out,
                node_id=w_node_id,
                deps=cur_w_deps,
                revision_feedback=feedback,
            )
            if not needs_auditor:
                await self._record_skipped_node(ctx, "auditor", "auditor", "tanpa klaim data/SOP", [w_node_id])
                break
            await self._emit_edge(ctx.conv_id, w_node_id, a_node_id)
            auditor_out = await self.auditor.run(
                ctx,
                writer_out=writer_out,
                node_id=a_node_id,
                deps=[w_node_id],
            )
            if auditor_out.lolos:
                break
            feedback = auditor_out.saran_revisi or "; ".join(auditor_out.masalah)

        # Jika Auditor tetap gagal setelah 2 putaran -> pastikan ada tiket handoff!
        if auditor_out and not auditor_out.lolos and handoff_ticket is None:
            ho_out = await self.handoff.run(
                ctx,
                router_out=router_out,
                node_id="handoff_fallback",
                deps=["auditor"],
                extra_reason="Auditor gagal memverifikasi jawaban setelah revisi maksimal.",
            )
            handoff_ticket = ho_out.model_dump()

        final_answer = writer_out.jawaban if writer_out else "Mohon maaf, terjadi kendala internal."
        return await self._finalize(
            ctx=ctx,
            final_answer=final_answer,
            status="done",
            t_wall_start=t_wall_start,
            handoff_ticket=handoff_ticket,
            writer_out=writer_out,
            auditor_out=auditor_out,
        )

    async def _finalize(
        self,
        ctx: RunContext,
        final_answer: str,
        status: str,
        t_wall_start: float,
        handoff_ticket: Optional[Dict[str, Any]],
        writer_out: Optional[WriterOutput] = None,
        auditor_out: Optional[AuditorOutput] = None,
        blocked_by: Optional[str] = None,
    ) -> Dict[str, Any]:
        total_wall_ms = (time.perf_counter() - t_wall_start) * 1000
        metrics = compute_conversation_metrics(
            spans=ctx.spans,
            total_wall_ms=total_wall_ms,
            swap_count=ctx.swap_count,
            total_swap_ms=ctx.total_swap_ms,
            auditor_revisions=ctx.auditor_revisions,
            prefetch_meta=ctx.prefetch_meta,
        )
        metrics["budget"] = ctx.budget.to_dict()
        metrics["blocked_by"] = blocked_by

        bb_snap = ctx.blackboard.snapshot()
        telemetry_store.finish_conversation(
            conv_id=ctx.conv_id,
            final_answer=final_answer,
            status=status,
            blackboard=bb_snap,
            metrics=metrics,
        )

        # Simpan memori multi-turn jika memakai session_id (giliran diblokir tidak meracuni sesi)
        updated_session = ctx.session_context
        if ctx.session_id:
            router_res = ctx.blackboard.read("router.result", {}) or {}
            resolved_oid = ctx.blackboard.read("slots.order_id")
            resolved_reason = (router_res.get("slots") or {}).get("reason")
            resolved_pid = ctx.blackboard.read("commerce.top_product_id") or (router_res.get("slots") or {}).get("product_id")
            is_oos_turn = set(router_res.get("intents") or []) == {"di_luar_cakupan"}
            updated_session = session_memory.record_turn(
                session_id=ctx.session_id,
                customer_id=ctx.customer_id,
                conv_id=ctx.conv_id,
                masked_user_message=ctx.blackboard.read("user.masked_message", ctx.user_message),
                assistant_answer=final_answer,
                order_id=None if is_oos_turn else resolved_oid,
                intents=router_res.get("intents") or [],
                reason=None if is_oos_turn else resolved_reason,
                product_id=None if is_oos_turn else resolved_pid,
                blocked=(status == "blocked"),
            )

        response_payload = {
            "conv_id": ctx.conv_id,
            "session_id": updated_session.get("session_id") if updated_session else None,
            "session_context": {
                "session_id": updated_session.get("session_id"),
                "turn_count": updated_session.get("turn_count", 0),
                "active_order_id": updated_session.get("active_order_id"),
                "active_product_id": updated_session.get("active_product_id"),
            }
            if updated_session and updated_session.get("session_id")
            else None,
            "status": status,
            "mode": ctx.mode,
            "customer_id": ctx.customer_id,
            "user_message": ctx.user_message,
            "final_answer": final_answer,
            "claims": [k.model_dump() for k in writer_out.klaim] if writer_out else [],
            "auditor": auditor_out.model_dump() if auditor_out else None,
            "handoff_ticket": handoff_ticket,
            "created_order": ctx.blackboard.read("commerce.created_order", None),
            "catalog_matches": ctx.blackboard.read("commerce.catalog_matches", None),
            "evidence": {
                "sop": ctx.blackboard.read("sop.evidence", []),
                "retrieval_meta": ctx.blackboard.read("sop.retrieval_meta", {}),
                "db_facts": ctx.blackboard.read("db.facts", []),
                "policy": ctx.blackboard.read("policy.result", {}),
            },
            "blackboard": bb_snap,
            "defense": ctx.defense.to_dict(),
            "metrics": metrics,
            "spans": ctx.spans,
            "model_slots": model_manager.status_snapshot(),
        }
        await sse_bus.emit(
            ctx.conv_id,
            "conv.done",
            {
                "status": status,
                "final_answer": final_answer,
                "metrics": metrics,
                "handoff_ticket": handoff_ticket,
            },
        )
        return response_payload


orchestrator = OrchestratorEngine()
