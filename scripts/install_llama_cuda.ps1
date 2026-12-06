# Auto-installer binary resmi llama.cpp CUDA 12.x untuk Windows (RTX 4050)
# Mengunduh llama-server.exe (CUDA 12.4) + cudart DLL ke D:\CS LLM\orkestra-cs\bin\llama\
# Auto-installer binary resmi llama.cpp CUDA Windows x64 (RTX 4050)
# Memindai 20 rilis terbaru ggml-org/llama.cpp untuk menemukan build CUDA Windows x64 terbaru
# dan mengekstraknya ke D:\CS LLM\orkestra-cs\bin\llama\

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$Root = Split-Path -Parent $PSScriptRoot
$BinDir = Join-Path $Root "bin\llama"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null

Write-Host "Mengambil informasi rilis terbaru ggml-org/llama.cpp dari GitHub..." -ForegroundColor Cyan
$release = Invoke-RestMethod -Uri "https://api.github.com/repos/ggml-org/llama.cpp/releases/latest" -Headers @{ "User-Agent" = "orkestra-cs" }
$tag = $release.tag_name
Write-Host "Rilis ditemukan: $tag" -ForegroundColor Green
Write-Host "Memindai rilis terbaru ggml-org/llama.cpp dari GitHub..." -ForegroundColor Cyan
$releases = Invoke-RestMethod -Uri "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=20" -Headers @{ "User-Agent" = "orkestra-cs" }

$mainAsset = $release.assets | Where-Object { $_.name -match "^llama-.*-bin-win-cuda-12\.\d+-x64\.zip$" } | Select-Object -First 1
if (-not $mainAsset) {
    $mainAsset = $release.assets | Where-Object { $_.name -match "^llama-.*-bin-win-cuda-.*-x64\.zip$" } | Select-Object -First 1
$chosenRelease = $null
$mainAsset = $null
$cudartAsset = $null

foreach ($rel in $releases) {
    $assets = @($rel.assets)
    if ($assets.Count -eq 0) { continue }

    # Prioritaskan CUDA 12.x (cocok dengan CUDA 12.8 Toolkit), lalu CUDA versi lain
    $candMain = $assets | Where-Object { $_.name -match "win.*cuda.*12.*x64\.(zip|tar\.gz)$" -and $_.name -notmatch "^cudart" } | Select-Object -First 1
    if (-not $candMain) {
        $candMain = $assets | Where-Object { $_.name -match "win.*cuda.*x64\.(zip|tar\.gz)$" -and $_.name -notmatch "^cudart" } | Select-Object -First 1
    }
    if ($candMain) {
        $chosenRelease = $rel
        $mainAsset = $candMain
        # Cari cudart pendamping dengan versi CUDA yang sama jika tersedia
        if ($candMain.name -match "(cuda[-_a-z0-9\.]+)-x64") {
            $cudaPart = [regex]::Escape($Matches[1])
            $cudartAsset = $assets | Where-Object { $_.name -match "^cudart.*$cudaPart.*x64\.(zip|tar\.gz)$" } | Select-Object -First 1
        }
        if (-not $cudartAsset) {
            $cudartAsset = $assets | Where-Object { $_.name -match "^cudart.*win.*cuda.*12.*x64\.(zip|tar\.gz)$" } | Select-Object -First 1
        }
        if (-not $cudartAsset) {
            $cudartAsset = $assets | Where-Object { $_.name -match "^cudart.*win.*cuda.*x64\.(zip|tar\.gz)$" } | Select-Object -First 1
        }
        break
    }
}
$cudartAsset = $release.assets | Where-Object { $_.name -match "^cudart-llama-bin-win-cuda-12\.\d+-x64\.zip$" } | Select-Object -First 1
if (-not $cudartAsset) {
    $cudartAsset = $release.assets | Where-Object { $_.name -match "^cudart-llama-bin-win-cuda-.*-x64\.zip$" } | Select-Object -First 1
}

if (-not $mainAsset) {
    throw "Asset CUDA Windows x64 tidak ditemukan di rilis $tag. Unduh manual dari https://github.com/ggml-org/llama.cpp/releases"
    Write-Host "Daftar asset dari rilis paling baru ($($releases[0].tag_name)):" -ForegroundColor Yellow
    $releases[0].assets | Select-Object -ExpandProperty name | ForEach-Object { Write-Host "  - $_" }
    throw "Asset Windows CUDA x64 tidak ditemukan di 20 rilis terakhir. Unduh manual dari https://github.com/ggml-org/llama.cpp/releases"
}

Write-Host "Rilis CUDA ditemukan: $($chosenRelease.tag_name)" -ForegroundColor Green
Write-Host "  Main   : $($mainAsset.name) ($([math]::Round($mainAsset.size / 1MB, 1)) MB)"
if ($cudartAsset) {
    Write-Host "  CUDART : $($cudartAsset.name) ($([math]::Round($cudartAsset.size / 1MB, 1)) MB)"
}

foreach ($asset in @($mainAsset, $cudartAsset)) {
    if (-not $asset) { continue }
    $zipPath = Join-Path $BinDir $asset.name
    Write-Host "Mengunduh $($asset.name) ($([math]::Round($asset.size / 1MB, 1)) MB)..." -ForegroundColor Yellow
    Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zipPath
    $archivePath = Join-Path $BinDir $asset.name
    Write-Host "Mengunduh $($asset.name)..." -ForegroundColor Yellow
    Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $archivePath
    Write-Host "Mengekstrak $($asset.name)..." -ForegroundColor Cyan
    Expand-Archive -Path $zipPath -DestinationPath $BinDir -Force
    Remove-Item $zipPath -Force
    if ($archivePath.EndsWith(".zip")) {
        Expand-Archive -Path $archivePath -DestinationPath $BinDir -Force
    } else {
        tar -xzf $archivePath -C $BinDir
    }
    Remove-Item $archivePath -Force
}

# Jika file terekstrak di subfolder, cari llama-server.exe
$foundExe = Get-ChildItem -Path $BinDir -Filter "llama-server.exe" -Recurse -File | Select-Object -First 1
if ($foundExe -and ($foundExe.DirectoryName -ne $BinDir)) {
    Write-Host "Memindahkan file binary dari $($foundExe.DirectoryName) ke $BinDir..." -ForegroundColor Cyan
    Get-ChildItem -Path $foundExe.DirectoryName -File | Move-Item -Destination $BinDir -Force
}

$exe = Join-Path $BinDir "llama-server.exe"
if (Test-Path $exe) {
    Write-Host "`nBerhasil! llama-server.exe siap di: $exe" -ForegroundColor Green
    & $exe --version
} else {
    Write-Host "Ekstraksi selesai, periksa isi folder: $BinDir" -ForegroundColor Yellow
}
