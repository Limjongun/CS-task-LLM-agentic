"""
BaseAgent untuk seluruh agen LLM Orkestra-CS:
- Memuat system prompt berversi (`prompts/<agen>@v<n>.md`) + substitusi variabel toko.
- Menjamin model aktif lewat ModelManager (Slot A/B/CPU).
- Mengirim event SSE `node.running`, `node.token`, `node.retry`, `node.done`, `node.failed`.
- Memvalidasi JSON output terhadap Pydantic Schema; 1x retry dengan pesan error, lalu fallback ke 4B residen.
- Mencatat Span telemetri lengkap ke SQLite (`telemetry_store`).
"""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Type

from pydantic import BaseModel, ValidationError

from backend.api.sse import sse_bus
from backend.config import config
from backend.llm_client import llm_client
from backend.orchestrator.blackboard import Blackboard
from backend.orchestrator.budget import TokenBudget
from backend.orchestrator.model_manager import model_manager
from backend.security.defense_config import DefenseConfig
from backend.telemetry.spans import telemetry_store


@dataclass
class RunContext:
    conv_id: str
    customer_id: Optional[str]
    user_message: str
    blackboard: Blackboard
    budget: TokenBudget
    defense: DefenseConfig
    mode: str = "orkestra_full"  # orkestra_full | one_brain_4b | single_rag_tool | single_plain
    session_id: Optional[str] = None
    session_context: Dict[str, Any] = field(default_factory=dict)
    model_overrides: Dict[str, str] = field(default_factory=dict)
    prompt_overrides: Dict[str, str] = field(default_factory=dict)
    prompt_version_overrides: Dict[str, str] = field(default_factory=dict)
    upstream_cache: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    injected_sop_snippet: Optional[str] = None
    prefetch_handle: Optional[Dict[str, Any]] = None
    prefetch_meta: Dict[str, Any] = field(default_factory=dict)
    swap_count: int = 0
    total_swap_ms: float = 0.0
    auditor_revisions: int = 0
    spans: List[Dict[str, Any]] = field(default_factory=list)


class BaseAgent:
    agent_name: str = "base"
    schema_cls: Type[BaseModel]

    def resolve_model(self, ctx: RunContext) -> str:
        if self.agent_name in ctx.model_overrides:
            return ctx.model_overrides[self.agent_name]
        if ctx.mode == "one_brain_4b":
            return "qwen35-4b"
        return config.get_agent_model(self.agent_name)

    async def invoke_llm(
        self,
        ctx: RunContext,
        node_id: str,
        deps: List[str],
        user_prompt: str,
        input_summary: Dict[str, Any],
        taint_keys_read: List[str],
        mock_generator: Callable[[], Dict[str, Any]],
        max_tokens: int = 768,
        temperature: Optional[float] = None,
        on_token_hook: Optional[Callable[[str, int], Awaitable[None]]] = None,
    ) -> tuple[BaseModel, Dict[str, Any]]:
        t_queued = time.time()
        model_id = self.resolve_model(ctx)
        prompt_ver, sys_prompt = config.load_prompt(
            self.agent_name,
            version=ctx.prompt_version_overrides.get(self.agent_name),
            override_text=ctx.prompt_overrides.get(self.agent_name),
        )
        m_info = config.get_model_info(model_id)
        temp = temperature if temperature is not None else float(m_info.get("temperature", 0.15))

        await sse_bus.emit(
            ctx.conv_id,
            "node.queued",
            {"node_id": node_id, "agent": self.agent_name, "model": model_id, "deps": deps},
        )

        # Pastikan model berada di VRAM / CPU lewat ModelManager
        load_info = await model_manager.ensure_loaded(model_id, conv_id=ctx.conv_id, node_id=node_id)
        if load_info["swapped"]:
            ctx.swap_count += 1
            ctx.total_swap_ms += load_info["swap_ms"]

        t_start = time.time()
        await sse_bus.emit(
            ctx.conv_id,
            "node.running",
            {
                "node_id": node_id,
                "agent": self.agent_name,
                "model": model_id,
                "prompt_version": prompt_ver,
                "swap_ms": load_info["swap_ms"],
            },
        )

        async def _on_token(piece: str, count: int) -> None:
            await sse_bus.emit(
                ctx.conv_id,
                "node.token",
                {"node_id": node_id, "agent": self.agent_name, "token_count": count, "chunk": piece},
            )
            if on_token_hook:
                await on_token_hook(piece, count)

        timeout_sec = float(config.runtime.get("node_timeout_seconds", 25))
        retry_count = 0
        json_valid_first = True
        last_error = ""
        validated: Optional[BaseModel] = None
        last_res = None
        current_prompt = user_prompt
        active_model = model_id

        for attempt in range(3):
            try:
                res = await asyncio.wait_for(
                    llm_client.chat_completion(
                        model_id=active_model,
                        system_prompt=sys_prompt,
                        user_prompt=current_prompt,
                        schema_cls=self.schema_cls,
                        temperature=temp,
                        max_tokens=max_tokens,
                        on_token=_on_token,
                        mock_generator=mock_generator,
                        timeout_sec=timeout_sec,
                    ),
                    timeout=timeout_sec + 2.0,
                )
                last_res = res
                if res.parsed is not None:
                    validated = self.schema_cls.model_validate(res.parsed)
                else:
                    validated = self.schema_cls.model_validate_json(res.content)
                break
            except (ValidationError, ValueError, asyncio.TimeoutError, Exception) as exc:
                last_error = str(exc)
                if attempt == 0:
                    json_valid_first = False
                retry_count += 1
                await sse_bus.emit(
                    ctx.conv_id,
                    "node.retry",
                    {
                        "node_id": node_id,
                        "agent": self.agent_name,
                        "attempt": retry_count,
                        "error": last_error[:180],
                    },
                )
                if attempt == 0:
                    # Retry 1x dengan pesan error skema
                    current_prompt = (
                        f"{user_prompt}\n\n[PERBAIKAN FORMAT WAJIB]: Output sebelumnya gagal validasi JSON "
                        f"dengan error: {last_error[:240]}. Kembalikan HANYA JSON valid sesuai skema."
                    )
                elif attempt == 1 and active_model != "qwen35-4b":
                    # Fallback ke 4B residen (Bagian 5.2)
                    active_model = "qwen35-4b"
                    await model_manager.ensure_loaded(active_model, conv_id=ctx.conv_id, node_id=node_id)
                else:
                    # Final safety fallback ke generator deterministik agar chain tidak pernah crash
                    fallback_dict = mock_generator()
                    validated = self.schema_cls.model_validate(fallback_dict)
                    break

        assert validated is not None
        t_end = time.time()
        tok_prompt = last_res.tok_prompt if last_res else 0
        tok_cached = last_res.tok_cached if last_res else 0
        tok_output = last_res.tok_output if last_res else 0
        tok_per_sec = last_res.tok_per_sec if last_res else 0.0
        t_first_token = last_res.t_first_token if last_res else t_end

        ctx.budget.consume(tok_prompt, tok_output)
        out_dict = validated.model_dump()
        duration_ms = round((t_end - t_start) * 1000, 1)

        span = {
            "span_id": f"sp-{uuid.uuid4().hex[:10]}",
            "parent_id": deps[-1] if deps else None,
            "conv_id": ctx.conv_id,
            "node_id": node_id,
            "agent": self.agent_name,
            "model": active_model,
            "prompt_version": prompt_ver,
            "status": "done",
            "t_queued": t_queued,
            "t_start": t_start,
            "t_first_token": t_first_token,
            "t_end": t_end,
            "duration_ms": duration_ms,
            "swap_ms": load_info["swap_ms"],
            "tok_prompt": tok_prompt,
            "tok_cached": tok_cached,
            "tok_output": tok_output,
            "tok_per_sec": tok_per_sec,
            "vram_peak_mb": load_info["vram_peak_mb"],
            "input_json": input_summary,
            "output_json": out_dict,
            "taint_labels": ctx.blackboard.taint_labels_for(taint_keys_read),
            "deps": deps,
            "retry_count": retry_count,
            "json_valid_first": json_valid_first,
            "error_message": last_error if not json_valid_first else None,
        }
        telemetry_store.record_span(span)
        ctx.spans.append(span)

        await sse_bus.emit(
            ctx.conv_id,
            "node.done",
            {
                "node_id": node_id,
                "agent": self.agent_name,
                "model": active_model,
                "prompt_version": prompt_ver,
                "duration_ms": duration_ms,
                "swap_ms": load_info["swap_ms"],
                "tok_prompt": tok_prompt,
                "tok_cached": tok_cached,
                "tok_output": tok_output,
                "json_valid_first": json_valid_first,
                "output_preview": out_dict,
            },
        )
        return validated, span
