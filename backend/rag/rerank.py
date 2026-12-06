"""
Reranker SOP (Bagian 6.1 langkah 4):
Mengambil Top-20 kandidat dari hybrid search dan menyaring menjadi Top 3-5 pasal paling relevan.
Memanggil `llama-server --reranking` (bge-reranker-v2-m3-Q8_0.gguf di CPU) jika tersedia,
dengan fallback skor lintas-token + kesesuaian kategori secara lokal.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import httpx

from backend.config import config
from backend.rag.hybrid_search import normalize_and_tokenize


class SOPReranker:
    def __init__(self) -> None:
        self._rerank_available: Optional[bool] = None
        self._rerank_checked_at: float = 0.0

    async def rerank(
        self,
        query: str,
        candidates: List[Dict[str, Any]],
        top_n: int = 5,
        intents: Optional[List[str]] = None,
    ) -> Tuple[List[Dict[str, Any]], str]:
        import time as _time

        if not candidates:
            return [], "empty"

        rerank_url = config.runtime.get("llama_rerank_url")
        now = _time.time()
        if rerank_url and not (self._rerank_available is False and (now - self._rerank_checked_at) < 20.0):
            self._rerank_checked_at = now
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(4.0, connect=0.5), trust_env=False) as client:
                    resp = await client.post(
                        f"{rerank_url.rstrip('/')}/v1/rerank",
                        json={
                            "model": "bge-reranker-v2-m3",
                            "query": query,
                            "documents": [c["content"] for c in candidates],
                            "top_n": min(top_n, len(candidates)),
                        },
                    )
                    if resp.status_code == 200:
                        self._rerank_available = True
                        results = resp.json().get("results", [])
                        ranked: List[Dict[str, Any]] = []
                        for item in results:
                            idx = item["index"]
                            cand = dict(candidates[idx])
                            cand["rerank_score"] = round(float(item.get("relevance_score", 0.0)), 4)
                            ranked.append(cand)
                        ranked.sort(key=lambda x: x["rerank_score"], reverse=True)
                        return ranked[:top_n], "llama_bge_reranker_v2_m3_cpu"
            except Exception:
                self._rerank_available = False

        # Fallback reranker deterministik sadar intent & token overlap
        q_toks = set(normalize_and_tokenize(query))
        intent_to_kat = {
            "cek_pesanan": "pengiriman",
            "paket_terlambat": "pengiriman",
            "tanya_ongkir": "pengiriman",
            "retur_barang": "retur",
            "refund_dana": "refund",
            "cek_garansi": "garansi",
            "komplain_eskalasi": "eskalasi",
        }
        target_kats = {intent_to_kat[i] for i in (intents or []) if i in intent_to_kat}

        scored: List[Dict[str, Any]] = []
        for c in candidates:
            c_toks = set(normalize_and_tokenize(c["content"]))
            overlap = len(q_toks & c_toks) / max(1, len(q_toks))
            kat_boost = 0.35 if c.get("kategori", "").lower() in target_kats else 0.0
            base = (c.get("rrf_score", 0.0) * 15.0) + (overlap * 0.55) + kat_boost
            item = dict(c)
            item["rerank_score"] = round(min(0.99, base), 4)
            scored.append(item)

        scored.sort(key=lambda x: x["rerank_score"], reverse=True)
        return scored[:top_n], "local_lexical_intent_reranker"


sop_reranker = SOPReranker()
