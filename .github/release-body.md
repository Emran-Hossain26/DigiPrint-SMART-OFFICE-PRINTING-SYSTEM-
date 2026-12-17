## DigiPrint: share one USB printer with every PC in your office

**Install**
1. On the PC that has the printer: run **DigiPrint-Host-Setup**.
2. On every user PC: run **DigiPrint-Client-Setup** and enter the Host's IP, username and password.
3. Right-click any document → **Send to → DigiPrint**.

Both installers include everything needed (Microsoft Edge WebView2 and Bangla fonts are added only if missing). Your documents never leave your office network. By default the apps send only basic installation information; you can switch this off during setup. See [PRIVACY.md](https://github.com/Emran-Hossain26/DigiPrint-SMART-OFFICE-PRINTING-SYSTEM-/blob/main/PRIVACY.md).

**Verify your download:** compare the SHA-256 in `SHA256SUMS.txt` with `Get-FileHash <file>`.

**Code signing:** free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org). Releases marked *pre-release* were built from this repository by GitHub Actions but are not yet signed, so Windows SmartScreen may show "Unknown publisher".

Free and open source under the [GNU AGPL v3](https://github.com/Emran-Hossain26/DigiPrint-SMART-OFFICE-PRINTING-SYSTEM-/blob/main/LICENSE). A product of [DigiSheba BD](https://digishebabd.vercel.app/).

---
