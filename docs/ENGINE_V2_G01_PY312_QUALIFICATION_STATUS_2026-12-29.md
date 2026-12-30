# G01 / Python 3.12 qualification status — 2026-12-29

Repository: `andreipath26/WHAXON-AI-Forensics`  
Working branch: `codex/post-merge-g01-ipc-hardening`

## Decision

**NOT QUALIFIED.** The G01 controlled lab remains red. E1 and production-artifact qualification passed on the last completed candidate, but that does not close the full CL/G01 gate.

## Exact evidence

- Focused Python 3.12 G01 contract suite: **31 passed** locally.
- Local non-browser CL-equivalent suites: **183 passed**.
- Local E1 adversarial suite: **271 passed**.
- Local Ruff, compile, release/documentation checks: **27 passed**.
- Local wheel/sdist dashboard asset verification: passed.
- Remote E1 workflow run **52533046082 / #138**: **success**.
- Remote production qualification run **52533046081 / #289**: **success**.
- Remote CI run **52533046138 / #4333**: G01 failed during the controlled-lab execution step.

## G01 failure

The authorization and approval diagnostics were valid:

- provider resolution: ready
- provider binding: valid
- plan integrity: valid
- approval binding: valid
- scope: allowed for `172.28.0.10/32`

The remaining failure was host-side BPF compilation:

`network confinement denied task: RuntimeError: clang failed`

The job was initially using the runner system Python 3.14 despite the Python 3.12 lane. That was corrected by pinning the G01 virtual environment to `$pythonLocation/bin/python`. The next run confirmed Python 3.12 was used, but clang still failed while compiling the packet-boundary BPF source. Explicit `libbpf-dev` and `linux-libc-dev` packages were then added to the G01 host provisioning step.

The final result of that last rerun must be rechecked on the newly triggered candidate; no green G01 result is being asserted here.

## Known limitations

- The local environment does not have the GitHub-hosted Docker/AppArmor/BPF lab host, so it cannot independently reproduce the production G01 kernel boundary.
- The production validator reported **7 passed / 0 failed / 14 blocked** because the remaining production evidence requires external/operator/manual qualification; blocked is not treated as pass.
- A green E1 or production-artifact workflow does not imply G01 or the full current-main qualification gate is green.

## Changes published in this batch

- G01 supervised-chain failure diagnostics, including systemd/journal/application logs.
- G01 lab runtime pinned to the selected Python 3.12 interpreter.
- Explicit libbpf/Linux userspace headers for the BPF build.
- Qualification test-harness synchronization.

Next action is to inspect the new exact-candidate G01 log and fix only the concrete compiler error if it remains.
