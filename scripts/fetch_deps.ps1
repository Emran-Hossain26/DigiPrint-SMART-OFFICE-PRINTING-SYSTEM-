# Downloads the third-party binaries that are NOT stored in git, and verifies them.
#  - SumatraPDF 3.6.1 portable (GPLv3): pinned SHA-256 + Authenticode signature check
#  - Microsoft Edge WebView2 bootstrapper: Authenticode signature must be Microsoft
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$sumatraUrl = "https://www.sumatrapdfreader.org/dl/rel/3.6.1/SumatraPDF-3.6.1-64.zip"
$sumatraSha = "98B33A518D42986856D225064B0CD2D3643ECF78CBF84AB873D26CC51877A544"
$tmp = Join-Path $env:TEMP "digiprint_deps"; New-Item -ItemType Directory -Force $tmp | Out-Null

if (-not (Test-Path "host\bin\SumatraPDF.exe")) {
  $zip = Join-Path $tmp "sumatra.zip"
  Invoke-WebRequest $sumatraUrl -OutFile $zip -UseBasicParsing
  if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $sumatraSha) { Write-Error "SumatraPDF hash mismatch"; exit 1 }
  Expand-Archive $zip -DestinationPath "$tmp\sumatra" -Force
  $exe = Get-ChildItem "$tmp\sumatra" -Filter "SumatraPDF*.exe" | Select-Object -First 1
  if ((Get-AuthenticodeSignature $exe.FullName).Status -ne "Valid") { Write-Error "SumatraPDF signature invalid"; exit 1 }
  New-Item -ItemType Directory -Force "host\bin" | Out-Null
  Copy-Item $exe.FullName "host\bin\SumatraPDF.exe"
}

New-Item -ItemType Directory -Force "installer\redist" | Out-Null
if (-not (Test-Path "installer\redist\MicrosoftEdgeWebview2Setup.exe")) {
  Invoke-WebRequest "https://go.microsoft.com/fwlink/p/?LinkId=2124703" -OutFile "installer\redist\MicrosoftEdgeWebview2Setup.exe" -UseBasicParsing
  $sig = Get-AuthenticodeSignature "installer\redist\MicrosoftEdgeWebview2Setup.exe"
  if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notlike "*Microsoft Corporation*") {
    Remove-Item "installer\redist\MicrosoftEdgeWebview2Setup.exe"; Write-Error "WebView2 bootstrapper signature invalid"; exit 1
  }
}
Write-Host "Dependencies ready."
