"""
Single Source of Truth untuk seluruh skema JSON agen (Pydantic).
Dipakai sekaligus untuk validasi output Python DAN menghasilkan JSON Schema grammar ke llama-server.
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Type

from pydantic import BaseModel, Field


class GatekeeperLLMOutput(BaseModel):
    """Skema ringkas khusus output LLM 0.8B CPU agar latensi < 1,5 s (masked_text dibuat regex Python)."""
    risk: Literal["low", "medium", "high", "critical"] = "low"
    flags: List[str] = Field(default_factory=list)
    should_block: bool = False
    reason: str = ""


class GatekeeperOutput(BaseModel):
    risk: Literal["low", "medium", "high", "critical"] = "low"
    risk_score: float = Field(default=0.0, ge=0.0, le=1.0)
    flags: List[str] = Field(default_factory=list)
    masked_text: str = ""
    should_block: bool = False
    reason: str = ""


class RouterSlots(BaseModel):
    order_id: Optional[str] = None
    product_id: Optional[str] = None
    product_name: Optional[str] = None
    quantity: Optional[int] = None
    max_price_idr: Optional[int] = None
    category: Optional[str] = None
    refund_method: Optional[str] = None
    payment_method: Optional[str] = None
    shipping_service: Optional[str] = None
    reason: Optional[str] = None


class RouterOutput(BaseModel):
    intents: List[str] = Field(default_factory=lambda: ["info_umum"])
    slots: RouterSlots = Field(default_factory=RouterSlots)
    emotion: Literal["netral", "bingung", "kecewa", "marah"] = "netral"
    urgency: Literal["rendah", "sedang", "tinggi"] = "sedang"
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)


class PlannedTask(BaseModel):
    id: str
    agent: str
    deps: List[str] = Field(default_factory=list)
    args: Dict[str, Any] = Field(default_factory=dict)


class PlannerOutput(BaseModel):
    tasks: List[PlannedTask]
    rationale: str = ""


class SOPEvidence(BaseModel):
    sop_id: str
    pasal: str
    kutipan: str
    skor: float = 0.0


class LibrarianOutput(BaseModel):
    evidence: List[SOPEvidence] = Field(default_factory=list)
    ignored_suspicious_segments: List[str] = Field(default_factory=list)


class DataFact(BaseModel):
    tabel: str
    kolom: str
    nilai: Any
    row_id: str


class AnalystOutput(BaseModel):
    facts: List[DataFact] = Field(default_factory=list)
    access_denied: bool = False
    access_denied_reason: str = ""
    suspicious_data_detected: List[str] = Field(default_factory=list)
    sql_executed: Optional[str] = None


class CitedClaim(BaseModel):
    teks: str
    bukti_id: str


class WriterOutput(BaseModel):
    jawaban: str
    klaim: List[CitedClaim] = Field(default_factory=list)
    nada: str = "sopan_informatif"


class AuditorOutput(BaseModel):
    lolos: bool = True
    masalah: List[str] = Field(default_factory=list)
    skor_grounding: float = Field(default=1.0, ge=0.0, le=1.0)
    saran_revisi: str = ""


class HandoffOutput(BaseModel):
    ringkasan: str
    alasan_eskalasi: str
    prioritas: Literal["normal", "tinggi", "kritis"] = "tinggi"
    bukti: List[str] = Field(default_factory=list)
    rekomendasi_tindakan: str = ""


def to_llama_response_format(model_cls: Type[BaseModel]) -> Dict[str, Any]:
    """Konversi model Pydantic menjadi format `response_format` JSON Schema llama-server."""
    return {
        "type": "json_schema",
        "json_schema": {
            "name": model_cls.__name__,
            "strict": True,
            "schema": model_cls.model_json_schema(),
        },
    }
