# Security Policy

## Supported versions

Only the latest release receives security fixes.

## Reporting a vulnerability

Please do not open a public issue. Report it privately through
[GitHub security advisories](https://github.com/svalsemey/hassio-pws-wslink/security/advisories/new),
with the steps to reproduce it and its impact.

## How the integration handles your data

- The station credentials are stored by Home Assistant in the config entry, and
  compared in constant time with those of every payload.
- The integration never logs the station credentials. The IP ban protection of
  Home Assistant logs the full URL of rejected requests, which holds the
  password the station sent: keep your logs private.
- Diagnostics redact the station ID, the password, the entry title and its
  unique ID. Review the file before attaching it to a public issue.
- Weather stations send their credentials in clear text over plain HTTP: prefer
  HTTPS when the station supports it, and keep the endpoints within your local
  network.
