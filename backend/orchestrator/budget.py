"""
Anggaran Token per Percakapan (Bagian 9.9).
Memberi jatah token (default 4.000). Agen opsional (mis. putaran revisi Auditor ke-2)
dilewati jika jatah menipis; Penjaga Gerbang dan Auditor pertama TIDAK PERNAH dilewati.
"""
from __future__ import annotations

from dataclasses import dataclass

NON_SKIPPABLE_AGENTS = {"gatekeeper", "router", "planner", "policy_engine", "writer", "auditor_1"}


@dataclass
class TokenBudget:
    max_tokens: int = 4000
    used_tokens: int = 0

    def consume(self, prompt_tokens: int, output_tokens: int) -> None:
        self.used_tokens += max(0, int(prompt_tokens) + int(output_tokens))

    @property
    def remaining(self) -> int:
        return max(0, self.max_tokens - self.used_tokens)

    @property
    def utilization_pct(self) -> float:
        return round((self.used_tokens / max(1, self.max_tokens)) * 100.0, 1)

    def can_run(self, node_id: str, min_reserve: int = 350) -> bool:
        if node_id in NON_SKIPPABLE_AGENTS or node_id in ("auditor", "gatekeeper", "writer"):
            return True
        return self.remaining >= min_reserve

    def to_dict(self) -> dict:
        return {
            "max_tokens": self.max_tokens,
            "used_tokens": self.used_tokens,
            "remaining": self.remaining,
            "utilization_pct": self.utilization_pct,
        }
