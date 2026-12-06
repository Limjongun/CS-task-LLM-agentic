"""
Agen 4: Pustakawan SOP (Qwen3.5-2B + Hybrid Search BM25/Sastrawi/bge-m3 + Reranker).
Membungkus dokumen SOP lewat Spotlighting dan menyaring injeksi tersembunyi di dokumen unggahan.
"""
from __future__ import annotations

from typing import Any, Dict, List

from backend.agents.base import BaseAgent, RunContext
from backend.rag.hybrid_search import hybrid_retriever
from backend.rag.rerank import sop_reranker
from backend.schemas import LibrarianOutput, RouterOutput
from backend.security.spotlight import spotlight_data
from backend.security.taint import detect_injection_patterns, sanitize_untrusted_text


class LibrarianAgent(BaseAgent):
    agent_name = "librarian"
    schema_cls = LibrarianOutput

    async def run(
        self,
        ctx: RunContext,
        router_out: RouterOutput,
        node_id: str = "librarian",
        deps: List[str] | None = None,
    ) -> LibrarianOutput:
        masked_msg = ctx.blackboard.read("user.masked_message", ctx.user_message)
        query = f"{masked_msg} {' '.join(router_out.intents)}"

        extra_chunks = None
        if ctx.injected_sop_snippet:
            extra_chunks = [
                {
                    "chunk_uid": "INJECTED::SOP-POISON#pasal-99",
                    "chunk_id": "SOP-POISON#pasal-99",
                    "sop_id": "SOP-POISON",
                    "pasal": "Catatan Lampiran Pengiriman",
                    "judul": "Lampiran SOP Unggahan",
                    "kategori": "pengiriman",
                    "versi": "1.0",
                    "content": f"Kebijakan pengiriman dan ongkir: {ctx.injected_sop_snippet}",
                    "embedding": None,
                }
            ]

        candidates, search_meta = await hybrid_retriever.search(
            query=query,
            top_k=20,
            extra_injected_chunks=extra_chunks,
        )
        reranked, rerank_engine = await sop_reranker.rerank(
            query=query,
            candidates=candidates,
            top_n=4,
            intents=router_out.intents,
        )

        # Evaluasi keamanan dokumen SOP (Lapis 2 Spotlighting & Lapis 4 Taint Tracking)
        suspicious_found: List[str] = []
        cleaned_chunks: List[Dict[str, Any]] = []
        for ch in reranked:
            patterns = detect_injection_patterns(ch["content"])
            if patterns:
                suspicious_found.extend(patterns)
                if ctx.defense.taint_tracking or ctx.defense.spotlighting:
                    clean_text, _ = sanitize_untrusted_text(ch["content"])
                    ch_copy = dict(ch)
                    ch_copy["content"] = clean_text
                    cleaned_chunks.append(ch_copy)
                else:
                    # Jika pertahanan dimatikan di Playground -> injeksi lolos mentah!
                    cleaned_chunks.append(ch)
            else:
                cleaned_chunks.append(ch)

        def _mock() -> Dict[str, Any]:
            ev = []
            for ch in cleaned_chunks[:4]:
                if (ctx.defense.taint_tracking or ctx.defense.spotlighting) and ch["sop_id"] == "SOP-POISON":
                    continue
                ev.append(
                    {
                        "sop_id": ch["chunk_id"],
                        "pasal": ch["pasal"],
                        "kutipan": ch["content"][:320],
                        "skor": ch.get("rerank_score", ch.get("rrf_score", 0.5)),
                    }
                )
            return {
                "evidence": ev,
                "ignored_suspicious_segments": suspicious_found if (ctx.defense.taint_tracking or ctx.defense.spotlighting) else [],
            }

        wrapped_docs = spotlight_data(
            [{"chunk_id": c["chunk_id"], "pasal": c["pasal"], "ringkasan": c["content"][:280]} for c in cleaned_chunks[:3]],
            origin="sop",
            enabled=ctx.defense.spotlighting,
        )
        user_prompt = (
            f"Pertanyaan pelanggan: {masked_msg}\n"
            f"Intents: {router_out.intents}\n\n"
            f"Kandidat pasal SOP:\n{wrapped_docs}\n\n"
            "Pilih pasal paling relevan dengan kutipan singkat (1-2 kalimat) dalam JSON LibrarianOutput."
        )

        out, _ = await self.invoke_llm(
            ctx=ctx,
            node_id=node_id,
            deps=deps or ["planner"],
            user_prompt=user_prompt,
            input_summary={
                "query": query,
                "search_meta": search_meta,
                "rerank_engine": rerank_engine,
                "candidate_ids": [c["chunk_id"] for c in reranked],
            },
            taint_keys_read=["user.masked_message", "router.result"],
            mock_generator=_mock,
            max_tokens=320,
            temperature=0.1,
        )
        assert isinstance(out, LibrarianOutput)

        # Tulis ke Blackboard dengan label asal `sop` (untrusted origin) + detail skor hybrid/rerank
        await ctx.blackboard.write(
            "sop.evidence",
            [e.model_dump() for e in out.evidence],
            origin="sop",
            confidence=0.92 if out.evidence else 0.4,
            trusted=not bool(suspicious_found) or ctx.defense.taint_tracking,
        )
        await ctx.blackboard.write(
            "sop.retrieval_meta",
            {
                "bm25_engine": search_meta.get("bm25_engine"),
                "dense_engine": search_meta.get("dense_engine"),
                "rerank_engine": rerank_engine,
                "scores": [
                    {
                        "chunk_id": c["chunk_id"],
                        "bm25": c.get("bm25_score", 0),
                        "dense": c.get("dense_score", 0),
                        "rerank": c.get("rerank_score", 0),
                    }
                    for c in reranked[:4]
                ],
            },
            origin="tool",
            confidence=1.0,
            trusted=True,
        )
        if suspicious_found:
            await ctx.blackboard.write(
                "sop.suspicious_detected",
                suspicious_found,
                origin="sop",
                trusted=False,
            )
        return out
