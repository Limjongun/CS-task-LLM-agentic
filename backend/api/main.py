"""
Entrypoint FastAPI untuk Orkestra-CS.
Menjalankan inisialisasi database TokoKita, sinkronisasi indeks SOP, dan Golden Set saat startup.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.api.routes_chat import router as chat_router
from backend.api.routes_studio import router as studio_router
from backend.config import DB_PATH, GOLDEN_SET_PATH, ROOT_DIR
from backend.eval.generate_golden_set import generate_golden_set
from backend.llm_client import llm_client
from backend.orchestrator.model_manager import model_manager
from backend.rag.ingest import sop_store
from data.seed_tokokita import seed_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not DB_PATH.exists():
        seed_database(DB_PATH)
    sop_store.sync_from_directory()
    if not GOLDEN_SET_PATH.exists():
        generate_golden_set(GOLDEN_SET_PATH)
    yield


app = FastAPI(
    title="Orkestra-CS API",
    description="Orkestrator Multi-LLM Lokal untuk Customer Service (GPU 6 GB, SOP-as-Code, CaMeL Security)",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat_router)
app.include_router(studio_router)


@app.get("/api/health")
async def health() -> Dict[str, Any]:
    llama_h = await llm_client.check_health()
    return {
        "status": "ok",
        "service": "orkestra-cs-backend",
        "llama_server": llama_h,
        "vram": model_manager.get_gpu_vram_info(),
        "sop_docs": len(sop_store.list_documents()),
    }


WEB_DIST_DIR = ROOT_DIR / "web" / "dist"
if WEB_DIST_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIST_DIR), html=True), name="web_ui")
