"""
SSE Event Bus untuk streaming status real-time graf chain, blackboard, dan slot VRAM ke UI.
Mendukung seluruh event di Bagian 5.1 Blueprint:
`node.queued`, `node.running`, `node.token`, `node.done`, `node.failed`, `node.retry`,
`node.skipped`, `edge.fired`, `blackboard.write`, `model.loading`, `model.loaded`, `model.unloaded`,
ditambah `conv.done`.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator, Dict, List


class SSEEventBus:
    def __init__(self) -> None:
        self._queues: Dict[str, List[asyncio.Queue]] = {}
        self._history: Dict[str, List[Dict[str, Any]]] = {}

    def subscribe(self, conv_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._queues.setdefault(conv_id, []).append(q)
        # Kirim event yang sudah sempat tercatat sebelum klien connect
        for past in self._history.get(conv_id, []):
            q.put_nowait(past)
        return q

    def unsubscribe(self, conv_id: str, q: asyncio.Queue) -> None:
        qs = self._queues.get(conv_id, [])
        if q in qs:
            qs.remove(q)

    async def emit(self, conv_id: str, event_type: str, data: Dict[str, Any]) -> None:
        payload = {
            "event": event_type,
            "ts": round(time.time(), 4),
            "conv_id": conv_id,
            "data": data,
        }
        hist = self._history.setdefault(conv_id, [])
        hist.append(payload)
        # Batasi memori histori per percakapan (hapus token micro-chunks lama jika > 400 event)
        if len(hist) > 400:
            self._history[conv_id] = hist[-300:]

        for q in list(self._queues.get(conv_id, [])):
            await q.put(payload)

    def get_history(self, conv_id: str) -> List[Dict[str, Any]]:
        return list(self._history.get(conv_id, []))

    async def stream(self, conv_id: str) -> AsyncIterator[str]:
        q = self.subscribe(conv_id)
        try:
            while True:
                try:
                    evt = await asyncio.wait_for(q.get(), timeout=20.0)
                    yield f"event: {evt['event']}\ndata: {json.dumps(evt, ensure_ascii=False)}\n\n"
                    if evt["event"] == "conv.done":
                        break
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            self.unsubscribe(conv_id, q)


sse_bus = SSEEventBus()
