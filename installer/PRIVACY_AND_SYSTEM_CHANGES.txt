# DigiPrint Privacy Policy

*Applies to DigiPrint Host and DigiPrint Client, a free and open-source product of DigiSheba BD (AGPL-3.0).*

**Your documents never leave your office.** Files are processed only on the Host PC inside your local network, are never uploaded to the internet, and are deleted from temporary storage after printing. By default file names are not written to the print log (they appear as `[REDACTED]`).

## Information sent to DigiSheba BD
When *usage sharing* is on (the default; you can turn it off, see below), each installation sends to the DigiSheba BD service at start-up and about every 10 minutes while running:

| Field | Example | Why |
|---|---|---|
| Random installation ID | `3f9a...` | count installs, not people |
| Role and version | Host, 1.0.0 | know which versions are in use / need an update |
| PC name and local (LAN) IP | HR1, 192.168.1.5 | support and deployment help |
| Windows version | Windows 11 | compatibility |
| Client only: Host address | 192.168.1.5:5050 | support |
| Public IP | seen by the server | rough location, abuse prevention |

**Never sent:** documents, file names, print content, printer names, user names, passwords or print history.

## Things you do on purpose
* **Update check:** the app asks the service whether a newer, digitally signed version exists. It installs only after you confirm (or for a required update when you open the app) and only if the signature is valid.
* **Registration (optional):** name, email, optional organisation and phone. Newsletters are sent **only** if you tick the newsletter box; every email has an unsubscribe link.
* **Feedback / bug reports (optional):** the rating or message you write, plus PC name and version.

## How to turn usage sharing off
* During installation: untick *Share basic usage information*.
* Host app: **Feedback & Support → Privacy**.
* Client: tick box on the **Client Setup** screen.
* Environment variable `DIGIPRINT_TELEMETRY=0` disables it entirely.

Update checks and the features above you choose yourself still work when sharing is off.

## Retention and your rights
Installation records are kept while the installation is active. To have your registration, feedback or installation record deleted, email the address on https://digishebabd.vercel.app/ with your installation ID or email.

## Changes DigiPrint makes to your PC (with your permission)
* Windows Firewall rule `DigiPrint-Host` for the Host port (Host only).
* Optional, only after you press the button in the Host panel: Sleep / USB-suspend power settings, and creation of a Color and a Grayscale print queue.
* Installs Microsoft Edge WebView2 Runtime if missing, and adds the Kalpurush / Noto Sans Bengali fonts if missing (existing fonts are never replaced).
* Uninstall from Windows *Installed apps* removes the program and the firewall rule.

Open source: all of the above is in the public source code.
