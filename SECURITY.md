# Security Policy

Please report vulnerabilities **privately** via GitHub's "Report a vulnerability" (Security tab) instead of a public issue.
We aim to reply within 7 days. Supported: the latest release.

Design notes: Host admin endpoints are loopback-only; passwords use scrypt; Client credentials use Windows DPAPI;
updates are accepted only with a valid Ed25519 signature; documents are deleted after printing and never leave the LAN.
