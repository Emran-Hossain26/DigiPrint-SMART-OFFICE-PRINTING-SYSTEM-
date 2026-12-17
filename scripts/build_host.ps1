# Build DigiPrint-Host (one-dir, no UPX, version info). Run from anywhere.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path "host\bin\SumatraPDF.exe")) { Write-Error "host\bin\SumatraPDF.exe missing. Run scripts\fetch_deps.ps1 first."; exit 1 }
python packaging\make_versioninfo.py
python -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\DigiPrint-Host.spec
if ($LASTEXITCODE -ne 0 -or -not (Test-Path "dist\DigiPrint-Host\DigiPrint-Host.exe")) { Write-Error "Host build failed"; exit 1 }
Write-Host "Built dist\DigiPrint-Host\DigiPrint-Host.exe"
