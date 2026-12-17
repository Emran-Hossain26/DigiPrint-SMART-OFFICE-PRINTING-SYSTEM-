# Build DigiPrint-Client (one-dir, no UPX, version info). Run from anywhere.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
python packaging\make_versioninfo.py
python -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\DigiPrint-Client.spec
if ($LASTEXITCODE -ne 0 -or -not (Test-Path "dist\DigiPrint-Client\DigiPrint-Client.exe")) { Write-Error "Client build failed"; exit 1 }
Write-Host "Built dist\DigiPrint-Client\DigiPrint-Client.exe"
