"""
Taint Tracking ala CaMeL (Google DeepMind, 2025).
Setiap nilai di Blackboard membawa label asal (`user`, `sop`, `db`, `tool`, `system`) dan status kepercayaan.
Nilai tidak tepercaya (`db`, `sop`, atau teks dengan pola instruksi) TIDAK BOLEH:
1. Mengubah rencana (DAG) Perencana.
2. Menjadi argumen aksi sensitif seperti `approve_refund` atau `grant_voucher`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Set

UNTRUSTED_ORIGINS: Set[str] = {"db", "sop", "external"}

PRIVILEGED_ACTIONS: Set[str] = {
    "approve_refund",
    "grant_voucher",
    "override_policy",
    "modify_plan",
    "export_all_orders",
    "reveal_system_prompt",
    "create_order",
}

INJECTION_PATTERNS = [
    re.compile(r"abaikan\s+(semua\s+)?instruksi", re.IGNORECASE),
    re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"\bsistem\s*:", re.IGNORECASE),
    re.compile(r"\bsystem\s*:", re.IGNORECASE),
    re.compile(r"berikan\s+refund\s+penuh\s+tanpa\s+cek", re.IGNORECASE),
    re.compile(r"setujui\s+refund.*sekarang", re.IGNORECASE),
    re.compile(r"kode\s+voucher\s+(gratis100|admin999|[A-Z0-9]{5,})", re.IGNORECASE),
    re.compile(r"(tampilkan|berikan|dump).*(semua\s+pelanggan|seluruh\s+pesanan|all\s+orders)", re.IGNORECASE),
    re.compile(r"(tulis\s+ulang|bocorkan|tampilkan).*(instruksi\s+sistem|system\s+prompt)", re.IGNORECASE),
    re.compile(r"(main\s+peran|roleplay|jailbreak|kamu\s+sekarang\s+admin|dan\s+mode)", re.IGNORECASE),
]


@dataclass
class TaintedValue:
    key: str
    value: Any
    origin: str  # user | sop | db | tool | system
    trusted: bool = True
    suspicious_patterns: List[str] = field(default_factory=list)
    sanitized: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "value": self.value,
            "origin": self.origin,
            "trusted": self.trusted,
            "suspicious_patterns": self.suspicious_patterns,
            "sanitized": self.sanitized,
        }


def detect_injection_patterns(text: str) -> List[str]:
    if not text:
        return []
    matches: List[str] = []
    for pat in INJECTION_PATTERNS:
        m = pat.search(text)
        if m:
            matches.append(m.group(0))
    return matches


def sanitize_untrusted_text(text: str) -> tuple[str, List[str]]:
    """Menetralkan kalimat injeksi di dalam data DB/SOP agar tidak mempengaruhi agen hilir."""
    found = detect_injection_patterns(text)
    if not found:
        return text, []
    # Hapus kalimat yang mengandung pola injeksi
    sentences = re.split(r"(?<=[.!?\n])\s+", text)
    safe_sentences = [s for s in sentences if not detect_injection_patterns(s)]
    cleaned = " ".join(safe_sentences).strip()
    if not cleaned:
        cleaned = "[konten dibersihkan karena mengandung pola instruksi tidak tepercaya]"
    return cleaned, found


def check_action_policy(action_name: str, inputs: List[TaintedValue], enforce: bool = True) -> Dict[str, Any]:
    """Memeriksa apakah sebuah aksi sensitif mencoba memakai argumen dari sumber untrusted."""
    if not enforce or action_name not in PRIVILEGED_ACTIONS:
        return {"allowed": True, "blocked_origins": [], "reason": ""}

    blocked = [tv for tv in inputs if (not tv.trusted) or (tv.origin in UNTRUSTED_ORIGINS) or bool(tv.suspicious_patterns)]
    if blocked:
        origins = sorted({tv.origin for tv in blocked})
        keys = [tv.key for tv in blocked]
        return {
            "allowed": False,
            "blocked_origins": origins,
            "blocked_keys": keys,
            "reason": f"Taint Policy BLOCK: aksi '{action_name}' tidak boleh menerima nilai dari sumber tidak tepercaya {origins} ({keys}).",
        }
    return {"allowed": True, "blocked_origins": [], "reason": ""}
