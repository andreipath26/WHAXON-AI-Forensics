# Batch 6 — release and package qualification

Batch 6 closes the repository's packaging and release implementation gaps. The
package identity is `whaxon` version `1.0.0`, classified as
`Development Status :: 5 - Production/Stable`, and all canonical project URLs
point to `WHAXON-AI-Forensics`.

## Qualification implemented

- Offline wheel and sdist qualification runs on Python 3.11, 3.12, and 3.13.
- Offline lanes cover the core package, `tui`, `web`, and the `tui,web`
  combination. The wheelhouse is prepared before the install phase and every
  install uses `pip --no-index`.
- Upgrade and rollback qualification downloads the previous release during the
  network preparation phase, then performs every package operation from local
  artifacts with `PIP_NO_INDEX=1`. The candidate, reinstall, rollback, state
  digest, and backup restoration are checked in a fresh virtual environment.
- A tagged release now publishes the exact wheel and sdist to both PyPI and a
  GitHub Release. Re-running the tag workflow updates the existing GitHub
  release assets instead of creating duplicates.

## Boundaries

These workflows qualify package installation and persisted-state behavior. They
do not certify external scanner binaries, production deployment, authorized
real-target testing, accessibility review, or the remaining product roadmap.
Those requirements remain separate release-gate evidence and must be completed
before claiming a production-qualified release.
