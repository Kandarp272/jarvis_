param(
    [switch]$SkipLocalConfig
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "[Veridic Build] Running PyInstaller (--onedir, windowed)..." -ForegroundColor Cyan
python -m PyInstaller --noconfirm --clean "$Root\Veridic.spec"
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE"
}

$Out = Join-Path $Root "dist\Veridic"

Write-Host "[Veridic Build] Copying dynamic actions/, plugins/, core/prompt.txt beside Veridic.exe..." -ForegroundColor Cyan
foreach ($dir in @("actions", "plugins", "locales")) {
    $src = Join-Path $Root $dir
    $dst = Join-Path $Out $dir
    if (Test-Path $src) {
        if (Test-Path $dst) { Remove-Item -Recurse -Force $dst }
        Copy-Item -Recurse -Force $src $dst
    }
}

New-Item -ItemType Directory -Force -Path (Join-Path $Out "core") | Out-Null
Copy-Item -Force (Join-Path $Root "core\prompt.txt") (Join-Path $Out "core\prompt.txt")

foreach ($empty in @("config", "memory", "board_lessons")) {
    New-Item -ItemType Directory -Force -Path (Join-Path $Out $empty) | Out-Null
}

# Keep API keys external next to Veridic.exe (NEVER compiled into the binary).
if (-not $SkipLocalConfig) {
    $srcKeys = Join-Path $Root "config\api_keys.json"
    $dstKeys = Join-Path $Out "config\api_keys.json"
    if (Test-Path $srcKeys) {
        Copy-Item -Force $srcKeys $dstKeys
        Write-Host "[Veridic Build] Copied external config/api_keys.json beside Veridic.exe (not inside binary)." -ForegroundColor Yellow
    }
}

$exe = Join-Path $Out "Veridic.exe"
if (-not (Test-Path $exe)) {
    throw "Expected executable missing: $exe"
}
$sizeMB = [math]::Round(((Get-ChildItem -Recurse $Out | Measure-Object -Property Length -Sum).Sum / 1MB), 1)
Write-Host "[Veridic Build] DONE -> $exe ($sizeMB MB folder)" -ForegroundColor Green
