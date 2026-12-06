"""
Model Manager untuk GPU 6 GB (Bagian 2.1, 5.3, & 9.11):
- Mengelola Slot A (residen: 4B), Slot B (gantian: 2B / 0.8B), dan CPU slot (`0.8B-cpu`).
- Kunci `asyncio.Lock` ketat untuk load/unload eksplisit (mitigasi llama.cpp issue #20137).
- Hierarki cache 3 tingkat: Disk (dingin) -> RAM OS page cache (hangat) -> VRAM (panas).
- Pra-muat spekulatif ke RAM (`preload_to_ram`) + pembacaan VRAM real via `nvidia-smi`.
"""
from __future__ import annotations

import asyncio
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.api.sse import sse_bus
from backend.config import MODELS_DIR, config
from backend.llm_client import llm_client


class ModelManager:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.slot_a: Optional[str] = None      # Residen GPU (mis. qwen35-4b)
        self.slot_b: Optional[str] = None      # Gantian GPU (mis. qwen35-2b / qwen35-0.8b-gpu)
        self.cpu_loaded: set[str] = set()      # Model di CPU (-ngl 0)
        self.ram_warm: set[str] = set()        # Cache tingkat 2 (file GGUF sudah dibaca ke OS page cache)
        self.preload_stats: Dict[str, Any] = {"guesses": 0, "hits": 0, "cold_swaps_ms": [], "warm_swaps_ms": []}
        self._vram_cache: Optional[Dict[str, Any]] = None
        self._vram_cache_ts: float = 0.0

    def get_gpu_vram_info(self, force: bool = False) -> Dict[str, Any]:
        """Membaca VRAM nyata dari nvidia-smi (cached 2.5 detik agar tidak membebani tiap span)."""
        now = time.time()
        if not force and self._vram_cache is not None and (now - self._vram_cache_ts) < 2.5:
            return dict(self._vram_cache)
        try:
            res = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.total,memory.used,memory.free",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            if res.returncode == 0 and res.stdout.strip():
                parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
                if len(parts) >= 4:
                    info = {
                        "gpu_name": parts[0],
                        "total_mb": float(parts[1]),
                        "used_mb": float(parts[2]),
                        "free_mb": float(parts[3]),
                        "source": "nvidia-smi",
                    }
                    self._vram_cache = info
                    self._vram_cache_ts = now
                    return dict(info)
        except Exception:
            pass

        # Estimasi fallback jika nvidia-smi tidak tersedia
        est_used = 950.0
        for mid in (self.slot_a, self.slot_b):
            if mid:
                est_used += float(config.get_model_info(mid).get("est_vram_mb", 0))
        total = float(config.runtime.get("vram_budget_mb", 6141))
        return {
            "gpu_name": "GPU 6 GB (estimasi)",
            "total_mb": total,
            "used_mb": round(est_used, 1),
            "free_mb": round(max(0.0, total - est_used), 1),
            "source": "estimated",
        }

    def is_loaded(self, model_id: str) -> bool:
        return model_id in (self.slot_a, self.slot_b) or model_id in self.cpu_loaded

    def tier_of(self, model_id: str) -> str:
        if model_id in (self.slot_a, self.slot_b):
            return "vram"
        if model_id in self.cpu_loaded or model_id in self.ram_warm:
            return "ram"
        return "disk"

    def status_snapshot(self) -> Dict[str, Any]:
        vram = self.get_gpu_vram_info()
        models_state: Dict[str, Any] = {}
        for mid, info in config.models.items():
            fpath = MODELS_DIR / info.get("file", "")
            models_state[mid] = {
                "display_name": info.get("display_name", mid),
                "slot": info.get("slot", "B"),
                "device": info.get("device", "gpu"),
                "resident": bool(info.get("resident", False)),
                "est_vram_mb": info.get("est_vram_mb", 0),
                "size_mb": info.get("size_mb", 0),
                "tier": self.tier_of(mid),
                "loaded": self.is_loaded(mid),
                "file_exists": fpath.exists(),
                "file_path": str(fpath),
            }
        return {
            "slot_a": self.slot_a,
            "slot_b": self.slot_b,
            "cpu_loaded": sorted(self.cpu_loaded),
            "ram_warm": sorted(self.ram_warm),
            "vram": vram,
            "preload_stats": self.preload_stats,
            "models": models_state,
        }

    async def preload_to_ram(self, model_id: str) -> None:
        """Pra-muat spekulatif (Bagian 9.11): membaca file GGUF ke OS page cache secara asinkron."""
        if not config.runtime.get("speculative_ram_preload", True):
            return
        if model_id in self.ram_warm or self.is_loaded(model_id):
            return

        self.preload_stats["guesses"] += 1
        info = config.get_model_info(model_id)
        fpath = MODELS_DIR / info.get("file", "")

        def _warm_read(p: Path) -> bool:
            if not p.exists():
                return False
            # Baca sekuensial hingga 256 MB pertama untuk menghangatkan OS page cache tanpa memblokir disk
            chunk_sz = 4 * 1024 * 1024
            read_total = 0
            limit = 256 * 1024 * 1024
            with p.open("rb") as f:
                while read_total < limit:
                    buf = f.read(chunk_sz)
                    if not buf:
                        break
                    read_total += len(buf)
            return True

        await asyncio.to_thread(_warm_read, fpath)
        self.ram_warm.add(model_id)

    async def ensure_loaded(
        self,
        model_id: str,
        conv_id: Optional[str] = None,
        node_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Memastikan `model_id` aktif pada slot yang sesuai dengan kunci eksklusif.
        Mengembalikan `{swapped: bool, swap_ms: float, from_tier: str, vram_peak_mb: float}`.
        """
        async with self._lock:
            if self.is_loaded(model_id):
                vram = self.get_gpu_vram_info()
                return {
                    "swapped": False,
                    "swap_ms": 0.0,
                    "from_tier": "vram" if model_id in (self.slot_a, self.slot_b) else "ram",
                    "vram_peak_mb": vram["used_mb"],
                }

            info = config.get_model_info(model_id)
            slot = info.get("slot", "B")
            device = info.get("device", "gpu")
            from_tier = self.tier_of(model_id)
            if from_tier == "ram":
                self.preload_stats["hits"] += 1

            t0 = time.perf_counter()
            unloaded: List[str] = []

            if conv_id:
                await sse_bus.emit(
                    conv_id,
                    "model.loading",
                    {
                        "model": model_id,
                        "slot": slot,
                        "from_tier": from_tier,
                        "node_id": node_id,
                    },
                )

            # Eviksi slot jika perlu (tetap hormati batas 2 model di GPU!)
            if device == "cpu":
                pass
            elif slot == "SOLO":
                # Mode pembanding model besar (mis. Merak-7B): lepas Slot A dan Slot B dulu
                for old in (self.slot_b, self.slot_a):
                    if old:
                        await llm_client.router_unload_model(old)
                        unloaded.append(old)
                self.slot_a = None
                self.slot_b = None
            elif slot == "A":
                if self.slot_a and self.slot_a != model_id:
                    await llm_client.router_unload_model(self.slot_a)
                    unloaded.append(self.slot_a)
                    self.slot_a = None
            else:  # Slot B
                if self.slot_b and self.slot_b != model_id:
                    await llm_client.router_unload_model(self.slot_b)
                    unloaded.append(self.slot_b)
                    self.slot_b = None

            for old in unloaded:
                if conv_id:
                    await sse_bus.emit(conv_id, "model.unloaded", {"model": old, "slot": slot})

            # Muat model baru
            ok, load_ms, backend = await llm_client.router_load_model(model_id)
            if from_tier == "ram" and backend == "mock":
                # Swap hangat jauh lebih cepat dibanding swap dingin
                load_ms = round(load_ms * 0.45, 1)

            if device == "cpu":
                self.cpu_loaded.add(model_id)
            elif slot in ("A", "SOLO"):
                self.slot_a = model_id
            else:
                self.slot_b = model_id

            self.ram_warm.add(model_id)
            total_swap_ms = round(max(load_ms, (time.perf_counter() - t0) * 1000), 1)
            if from_tier == "ram":
                self.preload_stats["warm_swaps_ms"].append(total_swap_ms)
            else:
                self.preload_stats["cold_swaps_ms"].append(total_swap_ms)

            vram = self.get_gpu_vram_info()
            if conv_id:
                await sse_bus.emit(
                    conv_id,
                    "model.loaded",
                    {
                        "model": model_id,
                        "slot": slot,
                        "device": device,
                        "from_tier": from_tier,
                        "swap_ms": total_swap_ms,
                        "ok": ok,
                        "vram": vram,
                        "slots": {"slot_a": self.slot_a, "slot_b": self.slot_b, "cpu": sorted(self.cpu_loaded)},
                    },
                )

            return {
                "swapped": len(unloaded) > 0 or device == "gpu",
                "swap_ms": total_swap_ms,
                "from_tier": from_tier,
                "vram_peak_mb": vram["used_mb"],
            }


model_manager = ModelManager()
