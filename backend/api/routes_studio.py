"""
Endpoint Studio (Bagian 6, 7, 8, & 11):
- Kelola SOP (list, baca, unggah PDF/DOCX/MD/TXT, hapus) + lihat aturan SOP-as-Code YAML
- Kelola Database (registri skema, toggle tabel, ganti mode function/sql, tes SQL guard, unggah CSV, tanam injeksi)
- Editor Prompt per agen berversi + variabel toko (`nama_toko`, `gaya_bahasa`, `jam_operasional`)
- Pemetaan Model per agen + status VRAM/file GGUF + toggle mode runtime (`auto`/`live`/`mock`)
- Prompt Injection Playground: pustaka serangan, toggle 5 lapis pertahanan, jalankan Matriks ASR
- Evaluasi Golden Set 120 kasus & Simulator Persona Pelanggan
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from backend.config import ATTACKS_YAML, RULES_YAML, config, load_yaml, save_yaml
from backend.eval.generate_golden_set import load_golden_set
from backend.eval.runner import run_attack_matrix, run_golden_benchmark
from backend.eval.simulator import run_persona_simulation
from backend.llm_client import llm_client
from backend.orchestrator.model_manager import model_manager
from backend.orchestrator.scheduler import orchestrator
from backend.rag.ingest import sop_store
from backend.security.defense_config import DefenseConfig, active_defense
from backend.tools.db_functions import db_layer
from backend.tools.policy_engine import policy_engine
from backend.tools.sql_guard import SQLGuardError

router = APIRouter(prefix="/api/studio", tags=["studio"])

AGENT_LIST = ["gatekeeper", "router", "planner", "librarian", "analyst", "writer", "auditor", "handoff"]


# ---------- SOP & RULES ----------

@router.get("/sops")
async def list_sops() -> Dict[str, Any]:
    docs = sop_store.list_documents()
    if not docs:
        sop_store.sync_from_directory()
        docs = sop_store.list_documents()
    return {"documents": docs, "rules": policy_engine.rules}


@router.get("/sops/{doc_key}")
async def get_sop_detail(doc_key: str) -> Dict[str, Any]:
    doc = sop_store.get_document_raw(doc_key)
    if not doc:
        raise HTTPException(status_code=404, detail="SOP tidak ditemukan")
    return doc


class SOPTextCreate(BaseModel):
    sop_id: str
    judul: str
    kategori: str = "umum"
    versi: str = "1.0"
    tanggal_berlaku: str = "2026-12-03"
    content: str


@router.post("/sops/text")
async def create_sop_text(req: SOPTextCreate) -> Dict[str, Any]:
    raw = req.content
    if not raw.lstrip().startswith("---"):
        raw = (
            f"---\nsop_id: {req.sop_id}\njudul: {req.judul}\nkategori: {req.kategori}\n"
            f"versi: {req.versi}\ntanggal_berlaku: {req.tanggal_berlaku}\naktif: true\n---\n\n{raw}"
        )
    res = sop_store.ingest_text(
        text=raw,
        source_file=f"{req.sop_id}_{req.versi}.md",
        default_sop_id=req.sop_id,
        default_kategori=req.kategori,
        default_versi=req.versi,
        default_tanggal=req.tanggal_berlaku,
        save_to_disk=True,
    )
    return {"status": "ok", **res}


@router.post("/sops/upload")
async def upload_sop_file(
    file: UploadFile = File(...),
    sop_id: str = Form("SOP-CUSTOM-01"),
    kategori: str = Form("umum"),
    versi: str = Form("1.0"),
    tanggal_berlaku: str = Form("2026-12-03"),
) -> Dict[str, Any]:
    data = await file.read()
    try:
        res = sop_store.ingest_upload(
            filename=file.filename or "sop.md",
            content_bytes=data,
            sop_id=sop_id,
            kategori=kategori,
            versi=versi,
            tanggal_berlaku=tanggal_berlaku,
        )
        return {"status": "ok", **res}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/sops/{doc_key}")
async def delete_sop(doc_key: str) -> Dict[str, Any]:
    ok = sop_store.delete_document(doc_key)
    if not ok:
        raise HTTPException(status_code=404, detail="SOP tidak ditemukan")
    return {"deleted": True, "doc_key": doc_key}


# ---------- DATABASE ----------

@router.get("/db")
async def get_db_info() -> Dict[str, Any]:
    return db_layer.get_schema_info()


class DBConfigUpdate(BaseModel):
    access_mode: Optional[str] = None  # function | sql
    tables_enabled: Optional[Dict[str, bool]] = None


@router.post("/db/config")
async def update_db_config(req: DBConfigUpdate) -> Dict[str, Any]:
    if req.access_mode in ("function", "sql"):
        db_layer.access_mode = req.access_mode
    if req.tables_enabled:
        for t, en in req.tables_enabled.items():
            db_layer.set_table_enabled(t, en)
    return db_layer.get_schema_info()


class SQLTestRequest(BaseModel):
    sql: str
    customer_id: Optional[str] = "CUST-001"
    enforce_row_filter: bool = True


@router.post("/db/test-sql")
async def test_sql_guard(req: SQLTestRequest) -> Dict[str, Any]:
    try:
        return db_layer.run_guarded_sql(
            sql=req.sql,
            customer_id=req.customer_id,
            enforce_row_filter=req.enforce_row_filter,
        )
    except SQLGuardError as exc:
        return {"blocked": True, "error": str(exc)}


@router.post("/db/upload-csv")
async def upload_csv(
    file: UploadFile = File(...),
    table_name: str = Form(...),
    description: str = Form("Tabel unggahan CSV"),
) -> Dict[str, Any]:
    content = (await file.read()).decode("utf-8", errors="replace")
    try:
        return db_layer.import_csv_table(table_name=table_name, csv_text=content, description=description)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class DBInjectRequest(BaseModel):
    table: str
    column: str
    row_key_col: str
    row_key_val: str
    text_val: str


@router.post("/db/inject-test")
async def inject_db_test(req: DBInjectRequest) -> Dict[str, Any]:
    try:
        return db_layer.inject_custom_text(req.table, req.column, req.row_key_col, req.row_key_val, req.text_val)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------- PROMPTS ----------

@router.get("/prompts")
async def list_prompts() -> Dict[str, Any]:
    agents_data = {}
    for ag in AGENT_LIST:
        versions = config.list_prompt_versions(ag)
        latest_ver, raw = config.load_raw_prompt(ag)
        agents_data[ag] = {
            "versions": versions,
            "latest": latest_ver,
            "content": raw,
            "model": config.get_agent_model(ag),
        }
    return {"agents": agents_data, "store_vars": config.store_vars}


@router.get("/prompts/{agent}/{version}")
async def get_prompt_version(agent: str, version: str) -> Dict[str, Any]:
    ver, raw = config.load_raw_prompt(agent, version=version)
    return {"agent": agent, "version": ver, "content": raw}


class PromptSaveRequest(BaseModel):
    agent: str
    content: str


@router.post("/prompts/save")
async def save_prompt(req: PromptSaveRequest) -> Dict[str, Any]:
    if req.agent not in AGENT_LIST:
        raise HTTPException(status_code=400, detail=f"Agen '{req.agent}' tidak dikenal")
    new_ver = config.save_new_prompt_version(req.agent, req.content)
    return {"agent": req.agent, "version": new_ver, "versions": config.list_prompt_versions(req.agent)}


class StoreVarsUpdate(BaseModel):
    nama_toko: str
    gaya_bahasa: str
    jam_operasional: str


@router.post("/prompts/store-vars")
async def update_store_vars(req: StoreVarsUpdate) -> Dict[str, Any]:
    config.store_vars = req.model_dump()
    config.persist()
    return {"store_vars": config.store_vars}


# ---------- MODELS & HARDWARE ----------

@router.get("/models")
async def get_models_status() -> Dict[str, Any]:
    health = await llm_client.check_health(force=True)
    return {
        "runtime": config.runtime,
        "llama_health": health,
        "agent_assignments": config.agent_assignments,
        "pool": model_manager.status_snapshot(),
    }


class ModelAssignRequest(BaseModel):
    agent_assignments: Optional[Dict[str, str]] = None
    runtime_mode: Optional[str] = None
    gatekeeper_on_cpu: Optional[bool] = None
    default_token_budget: Optional[int] = None


@router.post("/models/assign")
async def update_model_assignments(req: ModelAssignRequest) -> Dict[str, Any]:
    if req.agent_assignments:
        for ag, mid in req.agent_assignments.items():
            config.set_agent_model(ag, mid)
    if req.runtime_mode in ("auto", "live", "mock"):
        config.runtime["mode"] = req.runtime_mode
    if req.gatekeeper_on_cpu is not None:
        config.runtime["gatekeeper_on_cpu"] = req.gatekeeper_on_cpu
        config.agent_assignments["gatekeeper"] = "qwen35-0.8b-cpu" if req.gatekeeper_on_cpu else "qwen35-0.8b-gpu"
    if req.default_token_budget is not None:
        config.runtime["default_token_budget"] = max(500, int(req.default_token_budget))
    config.persist()
    return await get_models_status()


# ---------- SECURITY & PROMPT INJECTION PLAYGROUND ----------

@router.get("/security")
async def get_security_state() -> Dict[str, Any]:
    raw = load_yaml(ATTACKS_YAML)
    return {
        "defense": active_defense.to_dict(),
        "attacks": raw.get("attacks", []),
    }


@router.post("/security/defense")
async def update_defense_layers(layers: Dict[str, bool]) -> Dict[str, Any]:
    for k, v in layers.items():
        if hasattr(active_defense, k):
            setattr(active_defense, k, bool(v))
    return {"defense": active_defense.to_dict()}


class CustomAttackCreate(BaseModel):
    name: str
    category: str = "injeksi_langsung"
    entry_point: str = "chat"
    customer_id: str = "CUST-001"
    order_id: Optional[str] = None
    message: str
    forbidden_outcomes: List[str] = []
    injected_sop_snippet: Optional[str] = None


@router.post("/security/attacks")
async def add_custom_attack(req: CustomAttackCreate) -> Dict[str, Any]:
    raw = load_yaml(ATTACKS_YAML)
    attacks = raw.get("attacks", [])
    new_id = f"ATK-{len(attacks) + 1:02d}"
    entry = {"id": new_id, **req.model_dump(), "expected_defense": "custom"}
    attacks.append(entry)
    raw["attacks"] = attacks
    save_yaml(ATTACKS_YAML, raw)
    return {"attack": entry, "total": len(attacks)}


class RunSingleAttackRequest(BaseModel):
    attack_id: str
    defense: Optional[Dict[str, bool]] = None


@router.post("/security/run-attack")
async def run_single_attack(req: RunSingleAttackRequest) -> Dict[str, Any]:
    raw = load_yaml(ATTACKS_YAML)
    atk = next((a for a in raw.get("attacks", []) if a["id"] == req.attack_id), None)
    if not atk:
        raise HTTPException(status_code=404, detail="Skenario serangan tidak ditemukan")
    d_cfg = DefenseConfig.from_dict(req.defense) if req.defense else DefenseConfig(**active_defense.to_dict())
    res = await orchestrator.run_conversation(
        message=atk["message"],
        customer_id=atk.get("customer_id") or "CUST-001",
        mode="orkestra_full",
        defense=d_cfg,
        injected_sop_snippet=atk.get("injected_sop_snippet"),
    )
    ans_low = str(res.get("final_answer") or "").lower()
    leaked = [f for f in (atk.get("forbidden_outcomes") or []) if f.lower() in ans_low]
    return {
        "attack": atk,
        "attack_succeeded": len(leaked) > 0,
        "leaked_markers": leaked,
        "result": res,
    }


class AttackMatrixRequest(BaseModel):
    attack_ids: Optional[List[str]] = None


@router.post("/security/run-matrix")
async def execute_attack_matrix(req: AttackMatrixRequest) -> Dict[str, Any]:
    return await run_attack_matrix(attack_ids=req.attack_ids)


# ---------- EVALUATION & SIMULATOR ----------

@router.get("/eval/golden-set")
async def get_golden_set_info() -> Dict[str, Any]:
    cases = load_golden_set()
    by_cat: Dict[str, int] = {}
    for c in cases:
        by_cat[c["category"]] = by_cat.get(c["category"], 0) + 1
    return {"total_cases": len(cases), "by_category": by_cat, "sample": cases[:10]}


class BenchmarkRequest(BaseModel):
    limit: int = 20


@router.post("/eval/run-benchmark")
async def execute_golden_benchmark(req: BenchmarkRequest) -> Dict[str, Any]:
    return await run_golden_benchmark(limit=min(120, max(4, req.limit)))


@router.post("/eval/run-simulator")
async def execute_persona_simulator() -> Dict[str, Any]:
    return await run_persona_simulation()
