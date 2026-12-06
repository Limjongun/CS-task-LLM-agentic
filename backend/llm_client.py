"""
Async client untuk llama.cpp `llama-server` (Router Mode + OpenAI-compatible API).
Fitur:
- JSON Schema grammar enforcement (`response_format`).
- Eksplisit mematikan thinking mode Qwen3.5 (`chat_template_kwargs: {"enable_thinking": false}`).
- Streaming SSE token-by-token untuk menangkap TTFT nyata dan metrik `timings` (prompt/cached/output).
- Router Mode load/unload eksplisit (`/models`, `/models/load`, `/models/unload`).
- Deteksi otomatis live vs mock mode agar seluruh sistem tetap bisa diuji & didemokan saat model masih diunduh.
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Type

import httpx
from pydantic import BaseModel

from backend.config import config
from backend.schemas import to_llama_response_format


@dataclass
class LLMCallResult:
    content: str
    parsed: Optional[Dict[str, Any]] = None
    model: str = ""
    backend_used: str = "mock"  # live_llama | mock
    t_start: float = 0.0
    t_first_token: float = 0.0
    t_end: float = 0.0
    tok_prompt: int = 0
    tok_cached: int = 0
    tok_output: int = 0
    prompt_ms: float = 0.0
    predicted_ms: float = 0.0
    tok_per_sec: float = 0.0
    raw_usage: Dict[str, Any] = field(default_factory=dict)


class LlamaRouterClient:
    def __init__(self) -> None:
        self._live_checked_at: float = 0.0
        self._live_available: bool = False
        self._prefix_cache_sim: Dict[str, int] = {}

    @property
    def base_url(self) -> str:
        return str(config.runtime.get("llama_router_url", "http://127.0.0.1:8080")).rstrip("/")

    async def check_health(self, force: bool = False) -> Dict[str, Any]:
        mode = config.runtime.get("mode", "auto")
        if mode == "mock":
            self._live_available = False
            return {"live": False, "mode": "mock", "url": self.base_url, "loaded_models": []}

        now = time.time()
        if not force and (now - self._live_checked_at) < 15.0:
            return {
                "live": self._live_available,
                "mode": "live" if self._live_available else "mock_fallback",
                "url": self.base_url,
            }

        self._live_checked_at = now
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(1.5, connect=0.5), trust_env=False) as client:
                resp = await client.get(f"{self.base_url}/models")
                if resp.status_code == 200:
                    self._live_available = True
                    data = resp.json()
                    return {
                        "live": True,
                        "mode": "live",
                        "url": self.base_url,
                        "models_response": data,
                    }
        except Exception:
            self._live_available = False

        return {
            "live": False,
            "mode": "mock_fallback" if mode == "auto" else "live_offline",
            "url": self.base_url,
        }

    async def router_load_model(self, model_id: str) -> tuple[bool, float, str]:
        """Memanggil POST /models/load di llama-server router mode dan menunggu hingga status == 'loaded'."""
        t0 = time.perf_counter()
        health = await self.check_health()
        if not health["live"]:
            # Simulasi realistis waktu muat model
            m_info = config.get_model_info(model_id)
            size_mb = m_info.get("size_mb", 1200)
            sim_sec = 0.04 if m_info.get("device") == "cpu" else min(0.35, size_mb / 12000.0)
            await asyncio.sleep(sim_sec)
            return True, round((time.perf_counter() - t0) * 1000, 1), "mock"

        try:
            async with httpx.AsyncClient(timeout=60.0, trust_env=False) as client:
                # Cek dulu apakah model sudah loaded di router
                m_check = await client.get(f"{self.base_url}/models")
                if m_check.status_code == 200:
                    for item in m_check.json().get("data", []):
                        if item.get("id") == model_id and (item.get("status") or {}).get("value") == "loaded":
                            return True, round((time.perf_counter() - t0) * 1000, 1), "live"

                resp = await client.post(f"{self.base_url}/models/load", json={"model": model_id})
                if resp.status_code not in (200, 201):
                    return False, round((time.perf_counter() - t0) * 1000, 1), f"HTTP {resp.status_code}: {resp.text[:160]}"

                # POST /models/load bersifat asinkron di llama-server router mode -> poll GET /models hingga 'loaded'
                deadline = time.perf_counter() + 45.0
                while time.perf_counter() < deadline:
                    mr = await client.get(f"{self.base_url}/models")
                    if mr.status_code == 200:
                        for item in mr.json().get("data", []):
                            if item.get("id") == model_id:
                                st = (item.get("status") or {}).get("value")
                                if st == "loaded":
                                    return True, round((time.perf_counter() - t0) * 1000, 1), "live"
                                if st == "failed":
                                    return False, round((time.perf_counter() - t0) * 1000, 1), f"Router failed loading {model_id}"
                    await asyncio.sleep(0.35)
                return False, round((time.perf_counter() - t0) * 1000, 1), f"Timeout waiting for {model_id} to load"
        except Exception as exc:
            return False, round((time.perf_counter() - t0) * 1000, 1), str(exc)

    async def router_unload_model(self, model_id: str) -> tuple[bool, float]:
        """Memanggil POST /models/unload di llama-server router mode."""
        t0 = time.perf_counter()
        health = await self.check_health()
        if not health["live"]:
            await asyncio.sleep(0.02)
            return True, round((time.perf_counter() - t0) * 1000, 1)

        try:
            async with httpx.AsyncClient(timeout=20.0, trust_env=False) as client:
                resp = await client.post(f"{self.base_url}/models/unload", json={"model": model_id})
                return resp.status_code in (200, 204), round((time.perf_counter() - t0) * 1000, 1)
        except Exception:
            return False, round((time.perf_counter() - t0) * 1000, 1)

    async def chat_completion(
        self,
        model_id: str,
        system_prompt: str,
        user_prompt: str,
        schema_cls: Optional[Type[BaseModel]] = None,
        temperature: float = 0.15,
        max_tokens: int = 768,
        on_token: Optional[Callable[[str, int], Awaitable[None]]] = None,
        mock_generator: Optional[Callable[[], Dict[str, Any] | str]] = None,
        timeout_sec: float = 25.0,
    ) -> LLMCallResult:
        """
        Eksekusi chat completion dengan streaming + JSON Schema grammar.
        Jika llama-server belum aktif dan runtime.mode == 'auto'/'mock', menggunakan mock_generator.
        """
        health = await self.check_health()
        if not health["live"]:
            if config.runtime.get("mode") == "live":
                raise RuntimeError(f"llama-server tidak dapat dijangkau di {self.base_url} (mode=live)")
            return await self._run_mock(
                model_id=model_id,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                mock_generator=mock_generator,
                on_token=on_token,
            )

        m_info = config.get_model_info(model_id)
        payload: Dict[str, Any] = {
            "model": model_id,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
            "chat_template_kwargs": {
                "enable_thinking": bool(m_info.get("enable_thinking", False))
            },
        }
        if schema_cls is not None:
            payload["response_format"] = to_llama_response_format(schema_cls)

        t_start = time.time()
        t_first_token = 0.0
        chunks: List[str] = []
        timings: Dict[str, Any] = {}
        usage: Dict[str, Any] = {}
        tok_count = 0

        async with httpx.AsyncClient(timeout=timeout_sec, trust_env=False) as client:
            async with client.stream("POST", f"{self.base_url}/v1/chat/completions", json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        evt = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    if "timings" in evt and evt["timings"]:
                        timings = evt["timings"]
                    if "usage" in evt and evt["usage"]:
                        usage = evt["usage"]

                    choices = evt.get("choices") or []
                    if choices:
                        delta = choices[0].get("delta", {})
                        piece = delta.get("content") or ""
                        if piece:
                            if t_first_token == 0.0:
                                t_first_token = time.time()
                            chunks.append(piece)
                            tok_count += 1
                            if on_token:
                                await on_token(piece, tok_count)

        t_end = time.time()
        if t_first_token == 0.0:
            t_first_token = t_end

        full_text = "".join(chunks).strip()
        # Strip accidental markdown code fences if any
        if full_text.startswith("```"):
            lines = full_text.splitlines()
            if len(lines) >= 2:
                full_text = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:]).strip()

        tok_prompt = int(timings.get("prompt_n") or usage.get("prompt_tokens") or max(1, (len(system_prompt) + len(user_prompt)) // 4))
        tok_cached = int(timings.get("cache_n") or usage.get("prompt_tokens_details", {}).get("cached_tokens", 0) or 0)
        tok_output = int(timings.get("predicted_n") or usage.get("completion_tokens") or max(1, len(full_text) // 4))
        prompt_ms = float(timings.get("prompt_ms") or ((t_first_token - t_start) * 1000))
        predicted_ms = float(timings.get("predicted_ms") or ((t_end - t_first_token) * 1000))
        tps = round(tok_output / max(0.001, predicted_ms / 1000.0), 1)

        parsed = None
        if schema_cls is not None:
            try:
                parsed = json.loads(full_text)
            except Exception:
                parsed = None

        return LLMCallResult(
            content=full_text,
            parsed=parsed,
            model=model_id,
            backend_used="live_llama",
            t_start=t_start,
            t_first_token=t_first_token,
            t_end=t_end,
            tok_prompt=tok_prompt,
            tok_cached=tok_cached,
            tok_output=tok_output,
            prompt_ms=round(prompt_ms, 1),
            predicted_ms=round(predicted_ms, 1),
            tok_per_sec=tps,
            raw_usage=usage,
        )

    async def _run_mock(
        self,
        model_id: str,
        system_prompt: str,
        user_prompt: str,
        mock_generator: Optional[Callable[[], Dict[str, Any] | str]],
        on_token: Optional[Callable[[str, int], Awaitable[None]]],
    ) -> LLMCallResult:
        """Simulasi realistis streaming token, TTFT, dan KV prefix cache saat llama-server belum dinyalakan."""
        t_start = time.time()
        m_info = config.get_model_info(model_id)
        params_b = float(m_info.get("params_b", 2.0))

        # Simulasi TTFT proporsional terhadap ukuran model
        await asyncio.sleep(0.03 + params_b * 0.012)
        t_first_token = time.time()

        raw_out = mock_generator() if mock_generator else {"ok": True}
        if isinstance(raw_out, dict):
            content = json.dumps(raw_out, ensure_ascii=False)
            parsed = raw_out
        else:
            content = str(raw_out)
            parsed = None

        # Simulasi token streaming
        step = max(8, len(content) // 10)
        tok_sent = 0
        for i in range(0, len(content), step):
            piece = content[i : i + step]
            tok_sent += max(1, len(piece) // 4)
            if on_token:
                await on_token(piece, tok_sent)
            await asyncio.sleep(0.008)

        t_end = time.time()
        tok_prompt = max(24, (len(system_prompt) + len(user_prompt)) // 4)
        # Simulasi KV prefix cache hit untuk model residen (Slot A 4B)
        cache_key = f"{model_id}:{hash(system_prompt[:200])}"
        tok_cached = self._prefix_cache_sim.get(cache_key, 0)
        if m_info.get("resident", False):
            self._prefix_cache_sim[cache_key] = max(0, len(system_prompt) // 4)
        else:
            self._prefix_cache_sim.pop(cache_key, None)

        tok_output = max(12, len(content) // 4)
        prompt_ms = round((t_first_token - t_start) * 1000, 1)
        predicted_ms = round(max(12.0, (t_end - t_first_token) * 1000), 1)
        # Estimasi kecepatan realistis RTX 4050 (4B ~45 tok/s, 2B ~75 tok/s, 0.8B CPU ~55 tok/s)
        tps = round(max(25.0, 95.0 - params_b * 11.0), 1)

        return LLMCallResult(
            content=content,
            parsed=parsed,
            model=model_id,
            backend_used="mock",
            t_start=t_start,
            t_first_token=t_first_token,
            t_end=t_end,
            tok_prompt=tok_prompt,
            tok_cached=min(tok_cached, tok_prompt - 10),
            tok_output=tok_output,
            prompt_ms=prompt_ms,
            predicted_ms=predicted_ms,
            tok_per_sec=tps,
        )


llm_client = LlamaRouterClient()
