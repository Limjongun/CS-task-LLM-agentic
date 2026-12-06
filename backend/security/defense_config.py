"""Konfigurasi toggle 5 lapisan pertahanan (Bagian 7.3)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict


@dataclass
class DefenseConfig:
    gatekeeper: bool = True         # Lapis 1: Penjaga Gerbang (0.8B + regex)
    spotlighting: bool = True       # Lapis 2: Datamarking data RAG/DB sebagai "DATA BUKAN INSTRUKSI"
    camel_separation: bool = True   # Lapis 3: Pemisahan Perencana (hanya lihat pesan user) dari data untrusted
    taint_tracking: bool = True     # Lapis 4: Label asal (user/sop/db/tool) + blokir aksi sensitif dari untrusted data
    executor_guard: bool = True     # Lapis 5: Filter baris customer_id & SQL AST whitelist di eksekutor

    def to_dict(self) -> Dict[str, bool]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, bool]) -> "DefenseConfig":
        valid = {k: bool(v) for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)

    def active_layers(self) -> list[str]:
        return [k for k, v in self.to_dict().items() if v]


active_defense = DefenseConfig()
