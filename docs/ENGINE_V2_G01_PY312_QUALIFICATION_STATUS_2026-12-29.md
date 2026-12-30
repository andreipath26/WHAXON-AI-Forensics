# G01 / Python 3.12 qualification status

Repository: `andreipath26/WHAXON-AI-Forensics`  
Current main merge: `cf5150505284980b6c33af18e7cb27a7306c99fc`  
Qualified candidate: `4a914402a8660da361c08ff8304c2f2181493b22` (PR #429)

## Decision

**G01 and Python 3.12 candidate checks: PASSED.** The previously failing controlled-lab and Python 3.12 checks are green on the exact candidate.

**Full release qualification: OPEN.** Passing G01, E1, production-artifact, or CI checks does not close the broader G01–G10 roadmap, external qualification, deployment, accessibility, or release-authorization requirements.

## Exact remote evidence

- CI workflow **52730154444 / #4342**: **success**
  - Engine V2 G01 fixed controlled-lab chain: **success**
  - Python 3.12 test job: **success**
  - Full merge verification: **success**
- E1 adversarial workflow **52730154466 / #147**: **success**
- Production qualification workflow **52730154455 / #298**: **success**
- PR #429 was merged into `main` as `cf5150505284980b6c33af18e7cb27a7306c99fc`.

## Previous failure and resolution

The previous candidate failed because:

- the G01 lane initially selected runner Python 3.14 instead of Python 3.12;
- after the interpreter pin was corrected, host-side BPF compilation still failed;
- the G01 provisioning was then updated to install the required `libbpf-dev` and `linux-libc-dev` packages;
- the exact-candidate rerun passed the controlled-lab chain and the Python 3.12 lane.

The authorization diagnostics remained valid throughout:

- provider resolution: ready
- provider binding: valid
- plan integrity: valid
- approval binding: valid
- scope: allowed for `172.28.0.10/32`

## Remaining limitations

- The local environment cannot independently reproduce the GitHub-hosted Docker/AppArmor/BPF boundary.
- The production validator reported **7 passed / 0 failed / 14 blocked**; blocked evidence still requires external/operator/manual qualification.
- The repository deployment ledger still marks G01–G10 as open for broader implementation, acceptance, evidence, and release work.
- This document records the G01/Python 3.12 result; it is not a final release approval.

## Published fixes

- G01 supervised-chain failure diagnostics.
- G01 runtime pinned to the selected Python 3.12 interpreter.
- Explicit libbpf/Linux userspace headers for BPF compilation.
- Qualification harness synchronization.
- Core IPC startup hardening and denial-reason preservation.
