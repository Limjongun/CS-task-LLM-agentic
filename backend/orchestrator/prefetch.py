"""
Prefetch Spekulatif (Bagian 9.3).
Seperti branch prediction di CPU: saat Gatekeeper/Router masih berjalan, regex murah menangkap
pola nomor pesanan (`INV-\\d+`) dan langsung mengambil bundel datanya dari SQLite secara paralel.
Jika Analis Data ternyata butuh pesanan tersebut, data sudah siap di memori dan menghemat milidetik.
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import Any, Dict, Optional

from backend.tools.db_functions import db_layer

ORDER_ID_RE = re.compile(r"\b(INV-\d{3,6})\b", re.IGNORECASE)


class SpeculativePrefetcher:
    def __init__(self) -> None:
        self.total_triggered: int = 0
        self.total_hits: int = 0
        self.total_saved_ms: float = 0.0

    def start(
        self,
        message: str,
        customer_id: Optional[str],
        enforce_row_filter: bool = True,
        fallback_order_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        m = ORDER_ID_RE.search(message)
        if m:
            order_id = m.group(1).upper()
            source = "regex"
        elif fallback_order_id:
            order_id = fallback_order_id.upper()
            source = "session_carryover"
        else:
            return None
        self.total_triggered += 1
        t0 = time.perf_counter()

        async def _fetch() -> Dict[str, Any]:
            bundle = await asyncio.to_thread(
                db_layer.get_order_bundle,
                order_id,
                customer_id,
                enforce_row_filter,
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            return {"order_id": order_id, "bundle": bundle, "fetch_ms": elapsed_ms, "source": source}

        task = asyncio.create_task(_fetch())
        return {"order_id": order_id, "task": task, "started_at": t0, "source": source}

    async def consume(
        self,
        handle: Optional[Dict[str, Any]],
        requested_order_id: Optional[str],
    ) -> tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
        if not handle:
            return None, {"triggered": False, "hit": False, "order_id": None, "saved_ms": 0.0}

        res = await handle["task"]
        prefetched_oid = res["order_id"]
        if requested_order_id and requested_order_id.upper() == prefetched_oid:
            self.total_hits += 1
            # Perkiraan hemat waktu query + deserialisasi
            saved = max(res["fetch_ms"], 12.0)
            self.total_saved_ms += saved
            return res["bundle"], {
                "triggered": True,
                "hit": True,
                "order_id": prefetched_oid,
                "saved_ms": round(saved, 1),
            }

        return None, {
            "triggered": True,
            "hit": False,
            "order_id": prefetched_oid,
            "saved_ms": 0.0,
        }

    def stats(self) -> Dict[str, Any]:
        hit_rate = round(self.total_hits / max(1, self.total_triggered), 3)
        return {
            "triggered": self.total_triggered,
            "hits": self.total_hits,
            "hit_rate": hit_rate,
            "total_saved_ms": round(self.total_saved_ms, 1),
        }


prefetcher = SpeculativePrefetcher()
