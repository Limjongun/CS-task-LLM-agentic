# Orkestra-CS: Multi-LLM Lokal untuk Customer Service (GPU 6 GB)

Sistem demo lokal multi-agen Customer Service & Personal Shopper toko online (**TokoKita**) berbasis LLM kecil (`≤7B`, GGUF `Q4_K_M`, Bahasa Indonesia) yang berjalan 100% offline pada satu PC konsumen (diuji live di **RTX 4050 Laptop 6 GB VRAM**).

## Fitur Utama

1. **Orkestrator Buatan Sendiri (`backend/orchestrator/`)**:
   - **Adaptive Model-Aware DAG Scheduler**: menjalankan cabang Slot A (`Qwen3.5-4B` residen) & Slot B (`Qwen3.5-2B`) secara paralel, serta otomatis melewati (`skipped`) RAG/DB/Policy/Auditor untuk sapaan, penutup, atau topik di luar cakupan.
   - **Model Manager 3-Tingkat**: kunci `asyncio.Lock` untuk `llama-server` router mode, polling kesiapan `/models`, pra-muat spekulatif ke RAM, opsi `Qwen3.5-0.8B` di CPU (`-ngl 0`), dan pembacaan VRAM nyata via `nvidia-smi`.
   - **Memori Multi-Turn Persisten (`session_memory.py`)**: carry-over `active_order_id`, `active_reason`, dan `active_product_id` per sesi + isolasi lintas akun pelanggan.
   - **Typed Blackboard + CaMeL Taint Tracking**, **Prefetch Spekulatif (`INV-\d+`)**, **Anggaran Token**, **Streaming Jawaban Live (`answer.delta`)**, dan **Time-Travel Fork**.

2. **CS Toko Online Kompleks & Deterministik (`backend/agents/` & `backend/tools/`)**:
   - **Sesi Baru + Nama Pelanggan Kustom**: buat akun pelanggan baru di SQLite dan langsung konsultasi atau berbelanja.
   - **Katalog 14 Produk + Rekomendasi Kecocokan**: filter budget otomatis (`500rb`, `1 juta`), kategori, spesifikasi, stok, dan alasan kecocokan terverifikasi terhadap SQLite.
   - **Buat Pesanan Baru (via Chat atau Form)**: dilindungi CaMeL Taint Policy (`create_order`), otomatis menghitung subsidi gratis ongkir `SOP-SHP-01#pasal-3`, menerbitkan `INV-xxxx` & resi baru.
   - **SOP-as-Code (`policy_engine.py`)**: seluruh hitungan tenggat retur, nominal refund, sisa garansi, keterlambatan SLA, dan eskalasi dijalankan Python deterministik (nol halusinasi aritmetika).
   - **Hybrid RAG CPU (`bge-m3-Q8_0.gguf` + `bge-reranker-v2-m3-Q8_0.gguf` + BM25 Sastrawi)** & **SQL Guard AST (`sqlglot`)**.

3. **Evaluasi & Prompt Injection Playground (`backend/eval/` & `backend/security/`)**:
   - **Mode Banding 4 Konfigurasi**: Single-LLM Polos vs Single+RAG+Tool vs Satu Otak 4B vs Orkestra-CS Penuh.
   - **Golden Set 120 Kasus Bahasa Indonesia** (`backend/eval/golden_set.jsonl`) + grafik **Kualitas vs Token**.
   - **Matriks Pertahanan ASR**: 5 lapisan CaMeL toggleable + 10 skenario serangan (injeksi langsung, DB, RAG, IDOR, SQLi, jailbreak, bocor prompt).

4. **UI Mission Control Anti-Slop (`web/`)**:
   - React + Vite + **React Flow** + **Dagre** (layout kiri-ke-kanan otomatis + `fitView`) + **Recharts** + **IBM Plex Sans/Mono** + Drawer Bukti & Drawer Sesi/Katalog/Pesanan.

---

## Setup Cepat (Windows + GPU 6 GB)

### 1. Unduh Model GGUF Lokal
```powershell
pip install -U "huggingface_hub[cli]"
New-Item -ItemType Directory -Force -Path "models\llm", "models\rag", "models\optional" | Out-Null

# Core Pool LLM (~4,55 GB)
hf download unsloth/Qwen3.5-4B-GGUF Qwen3.5-4B-Q4_K_M.gguf --local-dir "models\llm"
hf download unsloth/Qwen3.5-2B-GGUF Qwen3.5-2B-Q4_K_M.gguf --local-dir "models\llm"
hf download unsloth/Qwen3.5-0.8B-GGUF Qwen3.5-0.8B-Q4_K_M.gguf --local-dir "models\llm"

# RAG CPU Models (~1,27 GB)
hf download gpustack/bge-m3-GGUF bge-m3-Q8_0.gguf --local-dir "models\rag"
hf download gpustack/bge-reranker-v2-m3-GGUF bge-reranker-v2-m3-Q8_0.gguf --local-dir "models\rag"
```

### 2. Pasang Binary `llama-server` CUDA & Dependensi
```powershell
# Pasang llama.cpp CUDA 12.x ke bin\llama\
.\scripts\install_llama_cuda.ps1

# Pasang backend Python 3.11 & frontend React
python -m venv .venv
.\.venv\Scripts\pip.exe install -r backend\requirements.txt
npm --prefix web install
```

### 3. Jalankan Aplikasi
- **Terminal 1 (Model Server GPU + RAG CPU):**
  ```powershell
  .\scripts\start_llama_servers.ps1 -StartRagServers
  ```
- **Terminal 2 (Backend FastAPI + Frontend React):**
  ```powershell
  .\scripts\start_dev.ps1
  ```
Buka **http://127.0.0.1:5173** *(Swagger API: http://127.0.0.1:8000/docs)*.

### 4. Jalankan Pengujian Otomatis & Benchmark Fase 0
```powershell
.\.venv\Scripts\pytest.exe scripts\test_e2e.py -v
.\.venv\Scripts\python.exe -m backend.eval.phase0_benchmark --count 30
```
