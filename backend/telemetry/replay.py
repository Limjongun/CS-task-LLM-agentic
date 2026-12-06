"""
Time-Travel Debugger & Replay (Bagian 9.8).
Memungkinkan memutar ulang percakapan node demi node (timeline scrubber)
serta melakukan "fork dari node X": node hulu memakai hasil tersimpan, hanya node hilir
yang dijalankan ulang dengan prompt atau model yang dimodifikasi.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.telemetry.spans import telemetry_store


def build_replay_timeline(conv_id: str) -> Optional[Dict[str, Any]]:
    conv = telemetry_store.get_conversation(conv_id)
    if not conv:
        return None
    spans = conv.get("spans", [])
    if not spans:
        return {"conv_id": conv_id, "origin_t": 0.0, "total_ms": 0.0, "entries": [], "conversation": conv}

    origin_t = min(s["t_queued"] for s in spans)
    max_t = max((s.get("t_end") or s.get("t_start") or s["t_queued"]) for s in spans)
    total_ms = max(1.0, round((max_t - origin_t) * 1000, 1))

    entries: List[Dict[str, Any]] = []
    for s in spans:
        t_q = round((s["t_queued"] - origin_t) * 1000, 1)
        t_s = round(((s.get("t_start") or s["t_queued"]) - origin_t) * 1000, 1)
        t_ft = round(((s.get("t_first_token") or s.get("t_start") or s["t_queued"]) - origin_t) * 1000, 1)
        t_e = round(((s.get("t_end") or s.get("t_start") or s["t_queued"]) - origin_t) * 1000, 1)
        entries.append(
            {
                "span_id": s["span_id"],
                "node_id": s["node_id"],
                "agent": s["agent"],
                "model": s["model"],
                "prompt_version": s["prompt_version"],
                "status": s["status"],
                "deps": s.get("deps_json") or [],
                "start_ms": t_s,
                "queued_ms": t_q,
                "first_token_ms": t_ft,
                "end_ms": t_e,
                "duration_ms": s["duration_ms"],
                "swap_ms": s["swap_ms"],
                "tok_prompt": s["tok_prompt"],
                "tok_cached": s["tok_cached"],
                "tok_output": s["tok_output"],
                "input_json": s["input_json"],
                "output_json": s["output_json"],
                "taint_labels": s["taint_labels"],
            }
        )

    return {
        "conv_id": conv_id,
        "origin_t": origin_t,
        "total_ms": total_ms,
        "entries": entries,
        "conversation": conv,
    }


def extract_upstream_cache(conv_id: str, fork_node_id: str) -> Dict[str, Dict[str, Any]]:
    """
    Mengambil hasil tersimpan dari semua node HULU sebelum `fork_node_id`
    agar tidak dijalankan ulang saat Time-Travel Fork.
    """
    conv = telemetry_store.get_conversation(conv_id)
    if not conv:
        raise ValueError(f"Percakapan '{conv_id}' tidak ditemukan.")

    spans = conv.get("spans", [])
    cached_outputs: Dict[str, Dict[str, Any]] = {}
    for sp in spans:
        nid = sp.get("node_id") or sp.get("agent")
        if nid == fork_node_id or sp.get("agent") == fork_node_id:
            break
        if sp.get("status") == "done" and isinstance(sp.get("output_json"), dict):
            cached_outputs[nid] = sp["output_json"]
            cached_outputs[sp["agent"]] = sp["output_json"]
    return cached_outputs
