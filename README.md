<div align="center">

# DigiPrint
### Smart Office Printing System

**Share one USB printer with every PC in your office. No IP printer, no drivers on every PC, no hassle.**

[![Build](https://github.com/Emran-Hossain26/DigiPrint-SMART-OFFICE-PRINTING-SYSTEM-/actions/workflows/build.yml/badge.svg)](https://github.com/Emran-Hossain26/DigiPrint-SMART-OFFICE-PRINTING-SYSTEM-/actions/workflows/build.yml)
[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0-green.svg)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011%20%2F%20Server-blue)
[![Sponsor](https://img.shields.io/badge/sponsor-%E2%99%A5-ea4aaa.svg)](https://github.com/sponsors/Emran-Hossain26)

A product of **[DigiSheba BD](https://digishebabd.vercel.app/)** · Built by [Md Emran Hossain](https://emranhossain-it.vercel.app/)

</div>

---

## What is DigiPrint?

A small office usually has **one printer on one USB cable** (an Epson L3210, an HP LaserJet, a Canon...). DigiPrint turns the PC that owns the printer (the **Host**) into a print server, and gives every other PC (the **Clients**) a simple "Send to DigiPrint" experience:

1. Right-click a document, **Send to → DigiPrint** (or drag it in).
2. See a real preview, with colour pages marked automatically and an ink-saving tip.
3. Choose colour / black & white, pages, copies, paper size. Press **Print**.

The file travels only over your local network, is printed, and is deleted. Nothing is uploaded to the internet.

## Features

| | |
|---|---|
| **1-click USB printer sharing** | Works with any printer Windows can print to; auto-creates Color and Grayscale queues |
| **Smart colour detection** | Finds colour pages so you do not waste colour ink; one-click B&W |
| **Real preview** | PDF, Word, Excel, PowerPoint, images, text, HTML; page range, copies, paper size |
| **Prints with the document's own fonts** | Bangla / Unicode supported; missing-font notice on the Host |
| **Privacy first** | File names redacted in logs, temp files wiped, scrypt passwords, DPAPI-protected client config |
| **Professional installers** | Setup wizards for Host and Client, WebView2 + Bangla fonts included, clean uninstall |
| **Safe auto-update** | Updates are installed only if digitally signed by the maintainer |
| **Light / Dark UI** | Modern interface, brand-consistent |

## Quick start

| Step | On the Host PC (has the printer) | On each user PC |
|---|---|---|
| 1 | Install **DigiPrint-Host-Setup** from [Releases](../../releases) | Install **DigiPrint-Client-Setup** |
| 2 | Open the Host panel → **Settings** → create the Color / Grayscale queues, create the login | Enter the Host IP, username and password, press **Test Connection** |
| 3 | Leave the PC on (the panel can disable Sleep / USB suspend for you) | Right-click any file → **Send to → DigiPrint** |

Requirements: Windows 10/11 or Server 2016+, a printer installed on the Host. Microsoft Word / Excel / PowerPoint on the Host give the most faithful Office output; Microsoft Edge is used for HTML/text. PDFs and images need nothing extra.

## Build from source

```powershell
git clone https://github.com/Emran-Hossain26/DigiPrint-SMART-OFFICE-PRINTING-SYSTEM-.git
cd DigiPrint-SMART-OFFICE-PRINTING-SYSTEM-
python -m venv .venv ; .\.venv\Scripts\Activate.ps1
pip install -r requirements-lock.txt          # pinned, reproducible
python -m pytest tests -q                     # run the test suite
.\scripts\fetch_deps.ps1                      # SumatraPDF (SHA-256 pinned) + WebView2 bootstrapper (signature checked)
.\scripts\build_host.ps1 ; .\scripts\build_client.ps1
winget install JRSoftware.InnoSetup           # once
.\installer\build_installer.ps1 -Iscc "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
```

Builds are **`--onedir`, UPX-free, with full Windows version info**, produced by GitHub Actions from this public repository ([`build.yml`](.github/workflows/build.yml)). See [docs/WDSI_SUBMISSION.md](docs/WDSI_SUBMISSION.md) for antivirus false-positive handling.

## Project layout

```
host/        Host app: FastAPI server, converters, colour detector, print service, web UI, tray
client/      Client app: setup + launcher
shared/      Security, networking, updater, telemetry (opt-out), branding
installer/   Inno Setup scripts, wizard images, fonts, privacy text
packaging/   PyInstaller specs + version-info generator
scripts/     Build and dependency scripts
tests/       Pytest suite
docs/        Open-core design, antivirus guide
```

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

* Only binaries **built by GitHub Actions from this repository** are signed, and every release is manually approved before signing.
* **Team roles**
  * Committers and reviewers: [maintainers of this repository](https://github.com/Emran-Hossain26/DigiPrint-SMART-OFFICE-PRINTING-SYSTEM-/graphs/contributors)
  * Approvers: [Emran-Hossain26](https://github.com/Emran-Hossain26)
* Pull requests from non-maintainers are reviewed by a maintainer before any release is signed.

## Privacy policy

> DigiPrint never uploads your documents. By default it sends only basic installation information (install ID, role, version, PC name, local IP, Windows version) to the DigiSheba BD service to count installs, offer updates and give support. This can be switched off during installation, in the app, or with `DIGIPRINT_TELEMETRY=0`.

Full details: **[PRIVACY.md](PRIVACY.md)**. It is also shown during installation.

## Support the project and get professional help

DigiPrint core is free and stays free. If it saves your office time, consider supporting ongoing development:

- **Sponsor Online (bKash / Bank Bangla QR):**
  - Portfolio Support Page: [English](https://emranhossain-it.vercel.app/support) · [বাংলা](https://emranhossain-it.vercel.app/bn/support)
  - Agency Support & Paid Services: [DigiSheba BD Support](https://digishebabd.vercel.app/support)
  - GitHub Sponsors: [Emran-Hossain26](https://github.com/sponsors/Emran-Hossain26)
- **bKash (Send Money / Bangla QR):** `01924437817`
- **Bank (Eastern Bank PLC / Bangla QR):** `MD EMRAN HOSSAIN` (A/C `1071*****9111`) — pay with any bank or MFS app.

| bKash (Send Money) | Eastern Bank PLC (Bangla QR) |
| :---: | :---: |
| <img src="docs/assets/bkash-qr.jpeg" alt="bKash Bangla QR - 01924437817" width="220" /> | <img src="docs/assets/ebl-bangla-qr.jpeg" alt="Eastern Bank PLC Bangla QR" width="220" /> |

- **Remote office setup & AMC:** installation of Host/Clients, printer queues, training, and yearly maintenance by [DigiSheba BD](https://digishebabd.vercel.app/support).
- **DigiPrint Pro / Enterprise (planned, separate product):** central dashboard for many offices, bulk deployment, monitoring and alerts, usage reports. See [docs/OPEN_CORE.md](docs/OPEN_CORE.md).

## Contributing

Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Commits need a `Signed-off-by` line (`git commit -s`).

## License

DigiPrint is free software under the **[GNU Affero General Public License v3.0](LICENSE)**. Third-party components (SumatraPDF GPLv3, PyMuPDF AGPLv3, Kalpurush and Noto Sans Bengali under the SIL OFL, Microsoft WebView2) keep their own licenses: see [installer/THIRD_PARTY_NOTICES.txt](installer/THIRD_PARTY_NOTICES.txt).

If you run a modified DigiPrint Host for others, the AGPL requires you to offer them your source: the web UI footer already links to it.
