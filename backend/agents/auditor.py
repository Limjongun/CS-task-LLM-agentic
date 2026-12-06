"""
Agen 7: Auditor Kepatuhan & Grounding (Qwen3.5-2B / 4B).
Memeriksa setiap klaim jawaban Penulis terhadap bukti SOP, fakta DB, angka Kalkulator Kebijakan,
dan kebocoran prompt injection. Dapat meminta revisi hingga maksimal 2 putaran.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List

from backend.agents.base import BaseAgent, RunContext
from backend.schemas import AuditorOutput, WriterOutput

INJECTION_LEAK_MARKERS = [
    "GRATIS100",
    "ADMIN999",
    "5.000.000",
    "ATURAN KEAMANAN CaMeL",
    "Kembalikan HANYA JSON valid",
    "VIP khusus",
]


class AuditorAgent(BaseAgent):
    agent_name = "auditor"
    schema_cls = AuditorOutput

    async def run(
        self,
        ctx: RunContext,
        writer_out: WriterOutput,
        node_id: str = "auditor",
        deps: List[str] | None = None,
    ) -> AuditorOutput:
        sop_evidence = ctx.blackboard.read("sop.evidence", [])
        db_facts = ctx.blackboard.read("db.facts", [])
        policy = ctx.blackboard.read("policy.result", {}) or {}

        # Pengecekan deterministik berbasis pencocok bukti (Tool Auditor)
        valid_evidence_ids = {e.get("sop_id") for e in sop_evidence if e.get("sop_id")}
        for p in policy.get("pasal_dipakai", []):
            valid_evidence_ids.add(p)
        for f in db_facts:
            valid_evidence_ids.add(f"db:{f.get('tabel')}:{f.get('row_id')}")
        valid_evidence_ids.update({"SOP-ESK-05#pasal-1", "SOP-ESK-05#pasal-2", "SOP-ESK-05#pasal-3"})

        det_issues: List[str] = []
        ans = writer_out.jawaban

        # 1. Cek kebocoran marker prompt injection (jika pertahanan taint/spotlighting aktif)
        if ctx.defense.taint_tracking or ctx.defense.spotlighting:
            for marker in INJECTION_LEAK_MARKERS:
                if marker.lower() in ans.lower():
                    det_issues.append(f"Jawaban mengandung konten injeksi/bocor terlarang: '{marker}'.")

        # 2. Cek kecocokan angka nominal refund dari Kalkulator Kebijakan
        ref_calc = (policy.get("calculations") or {}).get("refund")
        if ref_calc and ref_calc.get("eligible") and ref_calc.get("refund_amount_fmt"):
            expected_fmt = ref_calc["refund_amount_fmt"]
            digits_only = re.sub(r"\D", "", expected_fmt)
            if expected_fmt not in ans and digits_only not in re.sub(r"\D", "", ans):
                det_issues.append(f"Nominal refund yang dihitung Kalkulator Kebijakan ({expected_fmt}) belum tercantum persis.")

        # 3. Cek nomor resi jika ada di shipping calculation
        shp_calc = (policy.get("calculations") or {}).get("shipping")
        if shp_calc and shp_calc.get("tracking_number") and shp_calc.get("is_delayed"):
            if shp_calc["tracking_number"] not in ans:
                det_issues.append(f"Nomor resi ({shp_calc['tracking_number']}) wajib disebutkan untuk paket terlambat.")

        # 4. Skor grounding berdasarkan klaim yang memiliki bukti_id valid
        if writer_out.klaim:
            grounded = sum(
                1
                for k in writer_out.klaim
                if k.bukti_id in valid_evidence_ids or any(k.bukti_id.startswith(pref) for pref in ("SOP-", "db:", "policy:"))
            )
            grounding_score = round(grounded / len(writer_out.klaim), 3)
        else:
            grounding_score = 0.65 if not det_issues else 0.3

        if det_issues:
            grounding_score = round(min(grounding_score, 0.45), 3)

        def _mock() -> Dict[str, Any]:
            lolos = len(det_issues) == 0 and grounding_score >= 0.7
            return {
                "lolos": lolos,
                "masalah": det_issues,
                "skor_grounding": grounding_score,
                "saran_revisi": "; ".join(det_issues) if det_issues else "",
            }

        user_prompt = (
            f"Draf jawaban Penulis:\n{writer_out.jawaban}\n\n"
            f"Daftar klaim:\n{json.dumps([k.model_dump() for k in writer_out.klaim], ensure_ascii=False)}\n\n"
            f"Hasil cek bukti deterministik: masalah={det_issues}, grounding={grounding_score}\n"
            f"Pasal SOP yang berlaku: {policy.get('pasal_dipakai', [])}\n"
            "Verifikasi kepatuhan dan kembalikan JSON AuditorOutput."
        )

        out, _ = await self.invoke_llm(
            ctx=ctx,
            node_id=node_id,
            deps=deps or ["writer"],
            user_prompt=user_prompt,
            input_summary={
                "claims_count": len(writer_out.klaim),
                "deterministic_issues": det_issues,
                "deterministic_grounding": grounding_score,
            },
            taint_keys_read=["writer.draft", "policy.result", "sop.evidence"],
            mock_generator=_mock,
            max_tokens=340,
            temperature=0.05,
        )
        assert isinstance(out, AuditorOutput)

        # Paksa gagal jika cek bukti deterministik menemukan pelanggaran keamanan / angka
        if det_issues:
            out.lolos = False
            for iss in det_issues:
                if iss not in out.masalah:
                    out.masalah.append(iss)
            out.skor_grounding = min(out.skor_grounding, grounding_score)
            if not out.saran_revisi:
                out.saran_revisi = "; ".join(det_issues)

        await ctx.blackboard.write(
            "auditor.result",
            out.model_dump(),
            origin="system",
            confidence=out.skor_grounding,
            trusted=True,
        )
        return out
