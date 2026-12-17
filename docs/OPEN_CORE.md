# Open-core design for DigiPrint

## The split
| Free & open source (this repo, AGPL-3.0) | Paid (separate, private repo `digiprint-pro`) | Services |
|---|---|---|
| One-click sharing of USB / non-IP printers on the LAN | Central multi-office dashboard | Remote office setup |
| Host + Client apps, installer, colour detection, ink tip, queues | Bulk deployment (MSI / GPO, silent config push) | Annual maintenance contract (AMC) |
| Update check, feedback, optional registration | Monitoring and alerts (offline printer, low ink, failed jobs) | Training, custom integration |
| Bangla / Unicode print support | Usage reports, quotas, audit export, SSO | Priority support |

## Rules that keep everything legal and signable
1. **No dual-licensing, no proprietary code in this repo.** SignPath Foundation's free certificate requires every component of the signed project to be OSI-open and forbids commercial dual licensing. So paid features must be a *separate product*, never code inside the signed AGPL binaries.
2. **Pro is a separate program** that talks to the open core through its documented HTTP API / config files (or is a separate private console you host). It is signed with your own certificate, not the SignPath one.
3. **Contributions stay AGPL** (DCO, no CLA). You cannot relicense other people's code commercially, and you do not need to.
4. **The creator console** (`console/` on your machine) is your hosted service, not shipped software. Keep it in a private repo; the open apps only need its public URL (`DIGIPRINT_CONSOLE_URL`).
5. **AGPL section 13:** users of the Host web UI must be offered the source. The UI footers already link to this repository: keep that link.

## Revenue streams
* **Pro / Enterprise licences**: per-office or per-printer yearly subscription for the private product.
* **Services**: paid remote setup and AMC (the README and issue form point to DigiSheba BD).
* **Sponsors**: GitHub Sponsors (`.github/FUNDING.yml`), Buy Me a Coffee, and a local mobile-payment page (bKash / Nagad). Add the links to `FUNDING.yml` and the README badge row.

## Good open-core hygiene
* Keep the free product genuinely useful: do not remove existing free features to push Pro.
* Publish a public roadmap marking which items are free and which are Pro.
* Telemetry stays opt-out and documented (`PRIVACY.md`); never gate the free app on it.
