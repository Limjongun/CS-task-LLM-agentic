# Menjalankan llama-server Router Mode (GPU 6 GB) + Optional CPU RAG Servers (bge-m3 & reranker)
param(
    [string]$LlamaBin = "",
    [switch]$StartRagServers
)

$Root = Split-Path -Parent $PSScriptRoot
$LocalExe = Join-Path $Root "bin\llama\llama-server.exe"

if (-not $LlamaBin) {
    if (Test-Path $LocalExe) {
        $LlamaBin = $LocalExe
    } else {
        $LlamaBin = "llama-server"
    }
}

$Presets = Join-Path $Root "models\presets.ini"
$EmbedModel = Join-Path $Root "models\rag\bge-m3-Q8_0.gguf"
$RerankModel = Join-Path $Root "models\rag\bge-reranker-v2-m3-Q8_0.gguf"

Write-Host "=== Orkestra-CS: Menjalankan llama-server Router Mode (RTX 4050 6 GB) ===" -ForegroundColor Cyan
Write-Host "Binary  : $LlamaBin"
Write-Host "Presets : $Presets"
Write-Host "Endpoint: http://127.0.0.1:8080 (--models-max 3: 4B GPU + 2B GPU + 0.8B CPU)"

if ($StartRagServers) {
    if (Test-Path $EmbedModel) {
        Write-Host "Menjalankan Embedding Server CPU (bge-m3) di http://127.0.0.1:8081..." -ForegroundColor Green
        Start-Process -FilePath $LlamaBin -ArgumentList @(
            "-m", "`"$EmbedModel`"",
            "-ngl", "0",
            "--embedding",
            "--pooling", "cls",
            "--host", "127.0.0.1",
            "--port", "8081"
        ) -NoNewWindow
    } else {
        Write-Host "Info: $EmbedModel belum ada -> RAG memakai BM25+Sastrawi+fallback lokal." -ForegroundColor Yellow
    }

    if (Test-Path $RerankModel) {
        Write-Host "Menjalankan Reranker Server CPU (bge-reranker-v2-m3) di http://127.0.0.1:8082..." -ForegroundColor Green
        Start-Process -FilePath $LlamaBin -ArgumentList @(
            "-m", "`"$RerankModel`"",
            "-ngl", "0",
            "--reranking",
            "--host", "127.0.0.1",
            "--port", "8082"
        ) -NoNewWindow
    } else {
        Write-Host "Info: $RerankModel belum ada -> Reranker memakai fallback lokal." -ForegroundColor Yellow
    }
}

& $LlamaBin --models-preset $Presets --models-max 3 --no-models-autoload --host 127.0.0.1 --port 8080
