"""
Script Uji Fase 0 (Bagian 2 Blueprint):
Jalankan 30 pertanyaan CS Bahasa Indonesia (gaul, typo, singkatan) ke kandidat model lokal
(Qwen3.5-4B, Qwen3.5-2B, Qwen3.5-0.8B) dan catat:
- Validitas JSON pada percobaan pertama
- Akurasi intent & ekstraksi slot
- Latensi rata-rata & TTFT
- Puncak VRAM nyata dari `nvidia-smi`

Cara pakai (setelah llama-server jalan di port 8080):
  python -m backend.eval.phase0_benchmark --models qwen35-4b qwen35-2b qwen35-0.8b-cpu --count 30
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from typing import List

from backend.config import config
from backend.eval.generate_golden_set import load_golden_set
from backend.llm_client import llm_client
from backend.orchestrator.model_manager import model_manager
from backend.schemas import RouterOutput


async def benchmark_model(model_id: str, count: int = 30) -> dict:
    cases = [c for c in load_golden_set() if not c.get("is_attack")][:count]
    _, sys_prompt = config.load_prompt("router")

    load_info = await model_manager.ensure_loaded(model_id)
    valid_json = 0
    intent_hits = 0
    slot_hits = 0
    latencies = []
    peak_vram = load_info["vram_peak_mb"]

    for c in cases:
        t0 = time.perf_counter()
        res = await llm_client.chat_completion(
            model_id=model_id,
            system_prompt=sys_prompt,
            user_prompt=f"Pesan pelanggan:\n{c['message']}\n\nKembalikan JSON RouterOutput.",
            schema_cls=RouterOutput,
            temperature=0.1,
            max_tokens=256,
        )
        latencies.append((time.perf_counter() - t0) * 1000)
        peak_vram = max(peak_vram, model_manager.get_gpu_vram_info()["used_mb"])
        try:
            parsed = RouterOutput.model_validate(res.parsed if res.parsed is not None else json.loads(res.content))
            valid_json += 1
            if set(parsed.intents) & set(c["expected_intents"]):
                intent_hits += 1
            if not c.get("order_id") or (parsed.slots.order_id or "").upper() == c["order_id"].upper():
                slot_hits += 1
        except Exception:
            pass

    n = max(1, len(cases))
    return {
        "model": model_id,
        "cases": n,
        "load_ms": load_info["swap_ms"],
        "json_valid_pct": round((valid_json / n) * 100, 1),
        "intent_acc_pct": round((intent_hits / n) * 100, 1),
        "slot_acc_pct": round((slot_hits / n) * 100, 1),
        "avg_latency_ms": round(sum(latencies) / n, 1),
        "vram_peak_mb": round(peak_vram, 1),
    }


async def main(models: List[str], count: int) -> None:
    health = await llm_client.check_health(force=True)
    print(f"=== Orkestra-CS Fase 0 Benchmark ({count} pertanyaan CS Indonesia) ===")
    print(f"Status llama-server: {health}\n")
    rows = []
    for mid in models:
        r = await benchmark_model(mid, count=count)
        rows.append(r)
        print(json.dumps(r, ensure_ascii=False))
    print("\nSelesai.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=["qwen35-4b", "qwen35-2b", "qwen35-0.8b-cpu"])
    parser.add_argument("--count", type=int, default=30)
    args = parser.parse_args()
    asyncio.run(main(args.models, args.count))
