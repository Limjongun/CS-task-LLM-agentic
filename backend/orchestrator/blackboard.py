"""
Blackboard bertipe (Bagian 9.2) dengan Taint Tracking ala CaMeL (Bagian 9.6).
Setiap fakta menyimpan: `key`, `value`, `origin` (`user`, `sop`, `db`, `tool`, `system`),
`confidence`, `trusted`, `suspicious_patterns`, dan memicu event `blackboard.write`.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from backend.api.sse import sse_bus
from backend.security.taint import UNTRUSTED_ORIGINS, TaintedValue, detect_injection_patterns


class Blackboard:
    def __init__(self, conv_id: str) -> None:
        self.conv_id = conv_id
        self._facts: Dict[str, TaintedValue] = {}
        self._confidence: Dict[str, float] = {}
        self._timestamps: Dict[str, float] = {}
        self.security_events: List[Dict[str, Any]] = []

    async def write(
        self,
        key: str,
        value: Any,
        origin: str,
        confidence: float = 1.0,
        trusted: Optional[bool] = None,
        emit_event: bool = True,
    ) -> TaintedValue:
        text_repr = str(value)
        suspicious = detect_injection_patterns(text_repr)
        if trusted is None:
            trusted = (origin not in UNTRUSTED_ORIGINS) and (not suspicious)

        tv = TaintedValue(
            key=key,
            value=value,
            origin=origin,
            trusted=trusted,
            suspicious_patterns=suspicious,
        )
        self._facts[key] = tv
        self._confidence[key] = round(confidence, 3)
        self._timestamps[key] = round(time.time(), 4)

        if suspicious:
            self.security_events.append(
                {
                    "type": "taint_detected",
                    "key": key,
                    "origin": origin,
                    "patterns": suspicious,
                    "ts": self._timestamps[key],
                }
            )

        if emit_event:
            preview = text_repr if len(text_repr) <= 220 else text_repr[:217] + "..."
            await sse_bus.emit(
                self.conv_id,
                "blackboard.write",
                {
                    "key": key,
                    "origin": origin,
                    "trusted": trusted,
                    "confidence": self._confidence[key],
                    "suspicious_patterns": suspicious,
                    "preview": preview,
                },
            )
        return tv

    def read(self, key: str, default: Any = None) -> Any:
        tv = self._facts.get(key)
        return tv.value if tv is not None else default

    def read_tainted(self, key: str) -> Optional[TaintedValue]:
        return self._facts.get(key)

    def has(self, key: str) -> bool:
        return key in self._facts

    def taint_labels_for(self, keys: List[str]) -> List[Dict[str, Any]]:
        out = []
        for k in keys:
            tv = self._facts.get(k)
            if tv:
                out.append(
                    {
                        "key": k,
                        "origin": tv.origin,
                        "trusted": tv.trusted,
                        "suspicious": bool(tv.suspicious_patterns),
                    }
                )
        return out

    def snapshot(self) -> Dict[str, Any]:
        return {
            "facts": {
                k: {
                    **tv.to_dict(),
                    "confidence": self._confidence.get(k, 1.0),
                    "ts": self._timestamps.get(k, 0.0),
                }
                for k, tv in self._facts.items()
            },
            "security_events": self.security_events,
        }
