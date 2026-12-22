# Offline installation qualification

`offline-install-qualification.yml` verifies the core package can be installed
from locally prepared artifacts when an index is unavailable. It runs wheel and
sdist lanes on Python 3.11, 3.12, and 3.13.

Each job has two distinct phases:

1. While network access is available, CI builds the candidate wheel and sdist,
   then prepares a wheelhouse containing the core runtime dependencies and the
   Hatchling build dependency required by an sdist install.
2. `scripts/qualify_offline_install.py` creates a fresh virtual environment and
   installs the selected artifact with `pip --no-index --find-links`. The same
   offline environment then runs:

   - `whaxon --help` (console-script startup);
   - `whaxon init --demo` (core startup and packaged-data bootstrap); and
   - `whaxon doctor --core-only --json`, asserting schema version 1 and zero
     required blockers.

The retained JSON and doctor report are CI evidence for the exact artifact and
Python version. This is a core-install qualification: optional extras, external
scanner binaries, Docker, and the web/TUI/GUI interfaces are intentionally out
of scope. The existing G07 workflow remains the broader installation and
deployment matrix.
