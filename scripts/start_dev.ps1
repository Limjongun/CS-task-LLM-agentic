# Menjalankan Backend FastAPI (port 8000) + Frontend Vite (port 5173) secara paralel di Windows
$Root = Split-Path -Parent $PSScriptRoot
$VenvPy = Join-Path $Root ".venv\Scripts\python.exe"
$WebDir = Join-Path $Root "web"

Write-Host "=== Memulai Orkestra-CS Dev Stack ===" -ForegroundColor Cyan
Write-Host "Backend API : http://127.0.0.1:8000 (Swagger: /docs)" -ForegroundColor Green
Write-Host "Frontend UI : http://127.0.0.1:5173" -ForegroundColor Green

$apiProc = Start-Process -FilePath $VenvPy -ArgumentList "-m", "uvicorn", "backend.api.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" -WorkingDirectory $Root -PassThru
$webProc = Start-Process -FilePath "npm.cmd" -ArgumentList "run", "dev" -WorkingDirectory $WebDir -PassThru

Write-Host "Tekan Ctrl+C untuk menghentikan keduanya." -ForegroundColor Yellow
try {
    Wait-Process -Id $apiProc.Id, $webProc.Id
} finally {
    Stop-Process -Id $apiProc.Id, $webProc.Id -Force -ErrorAction SilentlyContinue
}
