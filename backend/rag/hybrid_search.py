"""
Hybrid Search untuk SOP Bahasa Indonesia (Bagian 6.1):
1. BM25 + Stemming Bahasa Indonesia (Sastrawi jika terpasang, plus normalisasi bahasa gaul/singkatan CS).
2. Dense Vector Search lewat llama-server CPU (`bge-m3-Q8_0.gguf`) jika aktif,
   dengan fallback otomatis ke proyeksi TF-IDF karakter n-gram lokal agar tetap berjalan offline 100%.
3. Reciprocal Rank Fusion (RRF) untuk menggabungkan kedua skor menjadi Top-20 kandidat.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

import httpx

from backend.config import config
from backend.rag.ingest import sop_store

try:
    from rank_bm25 import BM25Okapi
    HAS_BM25 = True
except ImportError:  # pragma: no cover
    HAS_BM25 = False

try:
    from Sastrawi.Stemmer.StemmerFactory import StemmerFactory
    _stemmer = StemmerFactory().create_stemmer()
except Exception:  # pragma: no cover
    _stemmer = None


# Kamus normalisasi bahasa gaul & singkatan pelanggan Indonesia
SLANG_MAP = {
    "blm": "belum",
    "blom": "belum",
    "udh": "sudah",
    "udah": "sudah",
    "nyampe": "sampai",
    "nyampek": "sampai",
    "smpe": "sampai",
    "sampe": "sampai",
    "brp": "berapa",
    "hr": "hari",
    "hrs": "harus",
    "gak": "tidak",
    "ga": "tidak",
    "gk": "tidak",
    "ngga": "tidak",
    "nggak": "tidak",
    "gmn": "bagaimana",
    "gimana": "bagaimana",
    "brg": "barang",
    "brng": "barang",
    "ongkir": "ongkos kirim ongkir",
    "retur": "retur pengembalian tukar",
    "refund": "refund pengembalian dana uang",
    "rusak": "rusak cacat retak pecah mati",
    "telat": "terlambat lama delay",
    "lama": "terlambat lama delay",
    "garansi": "garansi servis rusak",
    "duit": "dana uang refund",
    "balikin": "retur refund pengembalian",
    "komplen": "komplain keluhan eskalasi",
    "marah": "marah kesal kecewa eskalasi",
    "cs": "agen manusia cs",
}

ID_SUFFIX_RE = re.compile(r"(kannya|kan|nya|lah|kah|an|i)$")


def normalize_and_tokenize(text: str) -> List[str]:
    text_low = text.lower()
    raw_tokens = re.findall(r"[a-z0-9]+", text_low)
    expanded: List[str] = []
    for tok in raw_tokens:
        if tok in SLANG_MAP:
            expanded.extend(SLANG_MAP[tok].split())
        else:
            expanded.append(tok)

    if _stemmer is not None:
        stemmed_str = _stemmer.stem(" ".join(expanded))
        return stemmed_str.split()

    out = []
    for t in expanded:
        if len(t) > 5:
            t = ID_SUFFIX_RE.sub("", t) or t
        out.append(t)
    return out


def _char_ngram_vector(text: str, dim: int = 256) -> List[float]:
    """Vektor hashing n-gram karakter deterministik ringan sebagai fallback dense embedding offline."""
    norm = " ".join(normalize_and_tokenize(text))
    vec = [0.0] * dim
    padded = f" {norm} "
    grams = [padded[i : i + 3] for i in range(max(1, len(padded) - 2))]
    grams += norm.split()
    for g in grams:
        h = int(hashlib.md5(g.encode("utf-8")).hexdigest()[:8], 16)
        vec[h % dim] += 1.0
    mag = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / mag for v in vec]


def _cosine(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


class HybridRetriever:
    def __init__(self) -> None:
        self._embed_server_available: Optional[bool] = None
        self._embed_checked_at: float = 0.0

    async def _embed_via_llama(self, texts: List[str]) -> Optional[List[List[float]]]:
        import time as _time

        embed_url = config.runtime.get("llama_embed_url")
        if not embed_url:
            return None
        now = _time.time()
        if self._embed_server_available is False and (now - self._embed_checked_at) < 20.0:
            return None
        self._embed_checked_at = now
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=0.5), trust_env=False) as client:
                resp = await client.post(
                    f"{embed_url.rstrip('/')}/v1/embeddings",
                    json={"model": "bge-m3", "input": texts},
                )
                if resp.status_code == 200:
                    data = resp.json().get("data", [])
                    data.sort(key=lambda x: x.get("index", 0))
                    self._embed_server_available = True
                    return [item["embedding"] for item in data]
        except Exception:
            self._embed_server_available = False
        return None

    async def search(
        self,
        query: str,
        top_k: int = 20,
        kategori: Optional[str] = None,
        extra_injected_chunks: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        chunks = sop_store.get_active_chunks(kategori=kategori)
        if not chunks:
            sop_store.sync_from_directory()
            chunks = sop_store.get_active_chunks(kategori=kategori)

        if extra_injected_chunks:
            chunks = list(chunks) + list(extra_injected_chunks)

        if not chunks:
            return [], {"method": "empty", "candidates": 0}

        # 1. BM25 Ranking (Sastrawi + normalisasi gaul)
        tokenized_corpus = [normalize_and_tokenize(c["content"] + " " + c["kategori"]) for c in chunks]
        q_tokens = normalize_and_tokenize(query)

        if HAS_BM25:
            bm25 = BM25Okapi(tokenized_corpus)
            bm25_scores = list(bm25.get_scores(q_tokens))
        else:
            q_counts = Counter(q_tokens)
            bm25_scores = []
            for doc_toks in tokenized_corpus:
                d_counts = Counter(doc_toks)
                overlap = sum(min(q_counts[t], d_counts[t]) for t in q_counts)
                bm25_scores.append(overlap / (math.sqrt(len(doc_toks)) + 1.0))

        # 2. Dense Vector Ranking (bge-m3 via llama-server CPU -> fallback local char-ngram)
        dense_backend = "local_char_ngram"
        q_vec_llama = await self._embed_via_llama([query])
        dense_scores: List[float] = []

        if q_vec_llama:
            dense_backend = "llama_bge_m3_cpu"
            q_vec = q_vec_llama[0]
            missing_idx = [i for i, c in enumerate(chunks) if not c.get("embedding") or len(c["embedding"]) != len(q_vec)]
            if missing_idx:
                batch_texts = [chunks[i]["content"] for i in missing_idx]
                batch_vecs = await self._embed_via_llama(batch_texts)
                if batch_vecs:
                    for i, vec in zip(missing_idx, batch_vecs):
                        chunks[i]["embedding"] = vec
                        if chunks[i].get("chunk_uid"):
                            sop_store.update_chunk_embedding(chunks[i]["chunk_uid"], vec)
            for c in chunks:
                emb = c.get("embedding")
                dense_scores.append(_cosine(q_vec, emb) if emb and len(emb) == len(q_vec) else 0.0)
        else:
            q_vec = _char_ngram_vector(query)
            for c in chunks:
                c_vec = _char_ngram_vector(c["content"] + " " + c["kategori"])
                dense_scores.append(_cosine(q_vec, c_vec))

        # 3. Reciprocal Rank Fusion (RRF, k=60)
        bm25_order = sorted(range(len(chunks)), key=lambda i: bm25_scores[i], reverse=True)
        dense_order = sorted(range(len(chunks)), key=lambda i: dense_scores[i], reverse=True)

        bm25_rank = {idx: r + 1 for r, idx in enumerate(bm25_order)}
        dense_rank = {idx: r + 1 for r, idx in enumerate(dense_order)}

        fused: List[Dict[str, Any]] = []
        for idx, c in enumerate(chunks):
            rrf = (1.0 / (60 + bm25_rank[idx])) + (1.0 / (60 + dense_rank[idx]))
            # Sedikit boost jika kata kunci penting muncul persis
            fused.append(
                {
                    "chunk_id": c["chunk_id"],
                    "sop_id": c["sop_id"],
                    "pasal": c["pasal"],
                    "judul": c["judul"],
                    "kategori": c["kategori"],
                    "versi": c["versi"],
                    "content": c["content"],
                    "bm25_score": round(float(bm25_scores[idx]), 4),
                    "dense_score": round(float(dense_scores[idx]), 4),
                    "rrf_score": round(float(rrf), 5),
                }
            )

        fused.sort(key=lambda x: (x["rrf_score"], x["bm25_score"], x["dense_score"]), reverse=True)
        return fused[:top_k], {
            "bm25_engine": "BM25Okapi+Sastrawi" if (HAS_BM25 and _stemmer) else "BM25Okapi+RegexStem",
            "dense_engine": dense_backend,
            "total_indexed_chunks": len(chunks),
            "returned_candidates": min(top_k, len(fused)),
        }


hybrid_retriever = HybridRetriever()
