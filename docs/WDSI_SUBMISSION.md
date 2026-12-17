# Antivirus false positives: prevention and WDSI submission

## Already done in this repository
* **One-dir builds** (`--onedir`): no self-extracting onefile stub, which is the main trigger for heuristic detections.
* **UPX disabled** (`upx=False` in the spec files).
* **Version info + icon** embedded in every exe (Company, Product, Version, Description, Copyright), generated from `shared/constants.py` so every build is consistent.
* **Standard Inno Setup installer** with uninstaller and "Installed apps" entry.
* **Authenticode signing** via SignPath Foundation on tagged releases (apps first, then installers). Reputation builds on the certificate, so keep signing every release with the same publisher.
* **Pinned dependencies** (`requirements-lock.txt`) and pinned SHA-256 for SumatraPDF, so a CI build can be reproduced.
* No admin-hiding tricks: the firewall rule and power changes are announced in the installer and only run on explicit user action.

## If Microsoft Defender (or SmartScreen) still flags a release
1. Sign in at <https://www.microsoft.com/wdsi/filesubmission> (free Microsoft account).
2. Choose **Software developer**, then upload the **signed installer from the GitHub Release** (not a local build).
3. Select *"Incorrectly detected as malware/malicious"* and give: product name DigiPrint, publisher DigiSheba BD, the GitHub release URL, and the SHA-256 from `SHA256SUMS.txt`.
4. Explain: open-source printer-sharing utility; source and reproducible CI build at the repo; signed via SignPath Foundation; the app opens a LAN port (firewall rule shown in README) and talks to the update service described in `PRIVACY.md`.
5. Submit one request per flagged file. Answers usually arrive in 1-3 days; keep the submission ID.

For other vendors use their false-positive forms (VirusTotal "Reanalyse" + vendor links). SmartScreen reputation for a new certificate improves with download volume over a few weeks.

## Tips that keep detections away
* Never add `--onefile`, packers, or obfuscators.
* Keep Python/PyInstaller current; rebuild from a clean venv in CI (the workflow does).
* Do not bundle hacking-style functionality (port scanners, credential tools): SignPath forbids it too.
