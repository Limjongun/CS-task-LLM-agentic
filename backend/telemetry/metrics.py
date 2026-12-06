"""
Kalkulator metrik per percakapan & per sesi (Bagian 8.1 & 8.2):
- Latensi ujung ke ujung & jalur kritis (critical path).
- Jumlah panggilan LLM, putaran revisi Auditor, jumlah swap, overhead swap (%).
- Total token (prompt, cached, output), rasio overhead vs single-LLM, biaya per jawaban benar.
- Prefetch hit rate & ms yang dihemat.
"""
from __future__ import annotations

from typing import Any, Dict, List


def compute_conversation_metrics(
    spans: List[Dict[str, Any]],
    total_wall_ms: float,
    swap_count: int = 0,
    total_swap_ms: float = 0.0,
    auditor_revisions: int = 0,
    prefetch_meta: Dict[str, Any] | None = None,
    single_llm_baseline_tokens: int = 680,
) -> Dict[str, Any]:
    llm_spans = [s for s in spans if s.get("model") not in ("python", "deterministic", None, "")]
    tok_prompt = sum(int(s.get("tok_prompt", 0)) for s in spans)
    tok_cached = sum(int(s.get("tok_cached", 0)) for s in spans)
    tok_output = sum(int(s.get("tok_output", 0)) for s in spans)
    tok_total = tok_prompt + tok_output

    vram_peak_mb = max((float(s.get("vram_peak_mb", 0.0)) for s in spans), default=0.0)
    json_first_hits = sum(1 for s in llm_spans if s.get("json_valid_first", True))
    json_first_rate = round(json_first_hits / max(1, len(llm_spans)), 3)

    # Hitung Critical Path berdasarkan DAG deps & durasi span
    by_node = {s.get("node_id", s["agent"]): s for s in spans}
    memo: Dict[str, tuple[float, List[str]]] = {}

    def longest_path(nid: str) -> tuple[float, List[str]]:
        if nid in memo:
            return memo[nid]
        sp = by_node.get(nid)
        if not sp:
            return 0.0, []
        dur = float(sp.get("duration_ms", 0.0)) + float(sp.get("swap_ms", 0.0))
        deps = sp.get("deps") or sp.get("deps_json") or []
        best_dep_ms = 0.0
        best_dep_path: List[str] = []
        for d in deps:
            dms, dpath = longest_path(d)
            if dms > best_dep_ms:
                best_dep_ms = dms
                best_dep_path = dpath
        res = (best_dep_ms + dur, best_dep_path + [nid])
        memo[nid] = res
        return res

    crit_ms = 0.0
    crit_path: List[str] = []
    for nid in by_node:
        ms, path = longest_path(nid)
        if ms > crit_ms:
            crit_ms = ms
            crit_path = path

    swap_overhead_pct = round((total_swap_ms / max(1.0, total_wall_ms)) * 100.0, 1)
    token_overhead_ratio = round(tok_total / max(1, single_llm_baseline_tokens), 2)
    cache_hit_pct = round((tok_cached / max(1, tok_prompt)) * 100.0, 1)

    return {
        "total_wall_ms": round(total_wall_ms, 1),
        "critical_path_ms": round(crit_ms, 1),
        "critical_path_nodes": crit_path,
        "llm_calls": len(llm_spans),
        "total_nodes": len(spans),
        "auditor_revisions": auditor_revisions,
        "swap_count": swap_count,
        "total_swap_ms": round(total_swap_ms, 1),
        "swap_overhead_pct": swap_overhead_pct,
        "tok_prompt": tok_prompt,
        "tok_cached": tok_cached,
        "tok_output": tok_output,
        "tok_total": tok_total,
        "cache_hit_pct": cache_hit_pct,
        "token_overhead_ratio": token_overhead_ratio,
        "vram_peak_mb": round(vram_peak_mb, 1),
        "json_valid_first_rate": json_first_rate,
        "prefetch": prefetch_meta or {"triggered": False, "hit": False, "saved_ms": 0.0},
    }


def compute_session_summary(conversations: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not conversations:
        return {
            "total_conversations": 0,
            "avg_latency_ms": 0.0,
            "avg_tokens": 0.0,
            "avg_swap_count": 0.0,
            "avg_cache_hit_pct": 0.0,
            "max_vram_mb": 0.0,
            "by_mode": {},
        }

    total = len(conversations)
    latencies = [c.get("metrics", {}).get("total_wall_ms", 0.0) for c in conversations]
    tokens = [c.get("metrics", {}).get("tok_total", 0) for c in conversations]
    swaps = [c.get("metrics", {}).get("swap_count", 0) for c in conversations]
    caches = [c.get("metrics", {}).get("cache_hit_pct", 0.0) for c in conversations]
    vrams = [c.get("metrics", {}).get("vram_peak_mb", 0.0) for c in conversations]

    by_mode: Dict[str, Dict[str, Any]] = {}
    for c in conversations:
        m = c.get("mode", "orkestra_full")
        entry = by_mode.setdefault(m, {"count": 0, "total_tokens": 0, "total_ms": 0.0})
        entry["count"] += 1
        entry["total_tokens"] += int(c.get("metrics", {}).get("tok_total", 0))
        entry["total_ms"] += float(c.get("metrics", {}).get("total_wall_ms", 0.0))

    for m, entry in by_mode.items():
        cnt = max(1, entry["count"])
        entry["avg_tokens"] = round(entry["total_tokens"] / cnt, 1)
        entry["avg_ms"] = round(entry["total_ms"] / cnt, 1)

    return {
        "total_conversations": total,
        "avg_latency_ms": round(sum(latencies) / total, 1),
        "avg_tokens": round(sum(tokens) / total, 1),
        "avg_swap_count": round(sum(swaps) / total, 2),
        "avg_cache_hit_pct": round(sum(caches) / total, 1),
        "max_vram_mb": round(max(vrams, default=0.0), 1),
        "by_mode": by_mode,
    }
