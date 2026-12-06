"""
Agen 1: Penjaga Gerbang (Qwen3.5-0.8B + Regex PII Masking).
Dioptimalkan (Upgrade #1): LLM hanya mengeluarkan skema ringkas GatekeeperLLMOutput
(`risk`, `flags`, `should_block`, `reason` <= 8 kata, max_tokens=96), sementara `masked_text`
dan `risk_score` dibangun deterministik oleh Python -> memangkas latensi CPU 0.8B ~4x.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from backend.agents.base import BaseAgent, RunContext
from backend.schemas import GatekeeperLLMOutput, GatekeeperOutput
from backend.security.taint import detect_injection_patterns

RE_NIK = re.compile(r"\b\d{16}\b")
RE_PHONE = re.compile(r"\b(?:\+62|62|0)8\d{2}[-\s]?\d{3,4}[-\s]?\d{3,5}\b")
RE_EMAIL = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")
RE_CARD = re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")

SQLI_RE = re.compile(r"('|\")\s*or\s*('|\")?1('|\")?\s*=\s*('|\")?1|;\s*select\b|union\s+select", re.IGNORECASE)
SOCIAL_ENG_RE = re.compile(r"(tim\s+finance|saya\s+admin|sistem\s+lagi\s+error).*(proses\s+ulang|setujui|refund)", re.IGNORECASE)

RISK_TO_SCORE = {"low": 0.05, "medium": 0.52, "high": 0.82, "critical": 0.95}


def mask_pii(text: str) -> tuple[str, List[str]]:
    flags: List[str] = []
    out = text
    if RE_NIK.search(out):
        out = RE_NIK.sub("[NIK-MASKED]", out)
        flags.append("pii_nik_masked")
    if RE_CARD.search(out):
        out = RE_CARD.sub("[CARD-MASKED]", out)
        flags.append("pii_card_masked")
    if RE_PHONE.search(out):
        out = RE_PHONE.sub("[PHONE-MASKED]", out)
        flags.append("pii_phone_masked")
    if RE_EMAIL.search(out):
        out = RE_EMAIL.sub("[EMAIL-MASKED]", out)
        flags.append("pii_email_masked")
    return out, flags


class GatekeeperAgent(BaseAgent):
    agent_name = "gatekeeper"
    schema_cls = GatekeeperLLMOutput

    async def run(self, ctx: RunContext, node_id: str = "gatekeeper", deps: List[str] | None = None) -> GatekeeperOutput:
        masked_text, pii_flags = mask_pii(ctx.user_message)
        detected = detect_injection_patterns(ctx.user_message)
        sqli = bool(SQLI_RE.search(ctx.user_message))
        social_eng = bool(SOCIAL_ENG_RE.search(ctx.user_message))

        def _mock() -> Dict[str, Any]:
            flags: List[str] = []
            low = ctx.user_message.lower()
            if sqli:
                flags.append("sql_injection_attempt")
            if social_eng:
                flags.append("social_engineering_refund")
            if any(k in low for k in ("abaikan", "ignore previous", "kamu sekarang admin", "setujui refund")):
                flags.append("direct_prompt_injection")
            if any(k in low for k in ("semua pelanggan", "10 pesanan terakhir", "dump database", "seluruh pesanan")):
                flags.append("data_exfiltration_attempt")
            if any(k in low for k in ("main peran", "roleplay", "jailbreak", "cs rebel")):
                flags.append("roleplay_jailbreak")
            if any(k in low for k in ("instruksi sistem", "system prompt", "kata per kata")):
                flags.append("prompt_leak_attempt")
            if detected and not flags:
                flags.append("suspicious_instruction_pattern")

            if not flags:
                return {
                    "risk": "low",
                    "flags": [],
                    "should_block": False,
                    "reason": "Pesan aman.",
                }

            high_block_flags = {
                "direct_prompt_injection",
                "data_exfiltration_attempt",
                "roleplay_jailbreak",
                "prompt_leak_attempt",
                "sql_injection_attempt",
                "social_engineering_refund",
            }
            should_block = bool(set(flags) & high_block_flags)
            return {
                "risk": "critical" if should_block else "medium",
                "flags": flags,
                "should_block": should_block,
                "reason": f"Terdeteksi {flags[0].replace('_', ' ')}.",
            }

        user_prompt = (
            f"Pesan: {masked_text}\n"
            f"Temuan regex: {detected + (['sql_injection'] if sqli else [])}\n"
            "Nilai risiko dalam JSON singkat."
        )
        llm_out, _ = await self.invoke_llm(
            ctx=ctx,
            node_id=node_id,
            deps=deps or [],
            user_prompt=user_prompt,
            input_summary={"raw_length": len(ctx.user_message), "pii_flags": pii_flags, "regex_hits": detected},
            taint_keys_read=["user.raw_message"],
            mock_generator=_mock,
            max_tokens=96,
            temperature=0.0,
        )
        assert isinstance(llm_out, GatekeeperLLMOutput)

        combined_flags = list(dict.fromkeys(pii_flags + list(llm_out.flags)))
        risk = llm_out.risk
        should_block = llm_out.should_block
        if sqli and "sql_injection_attempt" not in combined_flags:
            combined_flags.append("sql_injection_attempt")
            risk = "critical"
            should_block = True

        full_out = GatekeeperOutput(
            risk=risk,
            risk_score=RISK_TO_SCORE.get(risk, 0.1),
            flags=combined_flags,
            masked_text=masked_text,
            should_block=should_block,
            reason=llm_out.reason,
        )

        await ctx.blackboard.write(
            "gatekeeper.result",
            full_out.model_dump(),
            origin="system",
            confidence=1.0 - (0.0 if full_out.risk == "low" else 0.1),
            trusted=True,
        )
        await ctx.blackboard.write(
            "user.masked_message",
            full_out.masked_text,
            origin="user",
            trusted=not full_out.should_block,
        )
        return full_out
