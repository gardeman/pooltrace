# Security policy

## Supported versions

pooltrace is a prototype without releases. Security fixes go into `main` only; use the
latest `main`.

## Reporting a vulnerability

Please do not report security problems in public issues. Report them privately through
GitHub's private vulnerability reporting:

1. Open the repository's **Security** tab.
2. Choose **Report a vulnerability**
   (<https://github.com/gardeman/pooltrace/security/advisories/new>).
3. Describe the problem, how to reproduce it, and what an attacker could do with it.

You will get an answer on the report. Once a fix is on `main`, the advisory is
published with credit to you, unless you prefer otherwise.

## Scope

The most exposed part is `pooltrace serve` ([ADR-0011](doc/adr/0011-m7-server-mode-design.md)).
It listens on the local network and protects every request with an access token, but
it uses plain HTTP. Anyone who can watch the network traffic can read the token. Run it
only on networks you trust. Reports about the token check, the data-directory
confinement or the API are especially welcome.
