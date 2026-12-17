# Builds Setup wizards for Host and Client. Requires Inno Setup 6/7 (ISCC.exe) and prior PyInstaller builds in ..\dist
# Optional code signing (any OV/EV code-signing certificate in a .pfx):
#   .\build_installer.ps1 -CertPfx C:\keys\digisheba.pfx -CertPassword '...'
param(
  [string]$Iscc = "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
  [string]$ConsoleUrl = "", [string]$ConsoleKey = "",
  [string]$CertPfx = "", [string]$CertPassword = "",
  [string]$TimestampUrl = "http://timestamp.digicert.com"
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path $Iscc)) { Write-Error "ISCC.exe not found at $Iscc (pass -Iscc <path>)"; exit 1 }
Set-Location $PSScriptRoot
if ($ConsoleUrl) { @{ url = $ConsoleUrl; key = $ConsoleKey } | ConvertTo-Json | Set-Content -Encoding UTF8 console.json }

$extra = @()
if ($CertPfx) {
  $signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
  if (-not $signtool) { Write-Error "signtool.exe not found (install the Windows SDK)"; exit 1 }
  $signArgs = "sign /f `"$CertPfx`" /p `"$CertPassword`" /fd sha256 /tr $TimestampUrl /td sha256"
  foreach ($role in "Host", "Client") {            # sign the app exes first, so the installer carries signed files
    & $signtool.FullName sign /f $CertPfx /p $CertPassword /fd sha256 /tr $TimestampUrl /td sha256 "..\dist\DigiPrint-$role\DigiPrint-$role.exe"
    if ($LASTEXITCODE -ne 0) { Write-Error "Signing failed for $role exe"; exit 1 }
  }
  $extra = @("/DSigned=1", "/Sdp=`"$($signtool.FullName)`" $signArgs `$f")
}

foreach ($role in "Host", "Client") {
  & $Iscc "/DRole=$role" @extra DigiPrint.iss
  if ($LASTEXITCODE -ne 0) { Write-Error "Installer build failed for $role"; exit 1 }
}
Get-ChildItem output\*.exe | Select-Object Name, @{n="MB";e={[math]::Round($_.Length/1MB,1)}}
if (-not $CertPfx) { Write-Warning "Installers are UNSIGNED: Windows SmartScreen will show 'Unknown publisher'." }
