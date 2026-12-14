# Wapiti adapter integration

WHAXON runs Wapiti as an external scanner process through the existing catalog adapter and Engine V2 authorization path. It does not import Wapiti modules or copy upstream implementation code. Wapiti remains separately installed and versioned.

## Mapped Wapiti CLI surface

The typed `tool.wapiti` capability maps the documented scan options through `options` fields:

| Area | Wapiti flags mapped |
| --- | --- |
| Scan definition | `--data`, `--swagger`, `--scope`, `-m/--modules`, `-l/--level`, `--cms` |
| Proxy and browser | `-p/--proxy`, `--tor`, `--mitm-port`, `--headless`, `--wait`; `--browser-login` is represented but gated until an interactive worker is available |
| Authentication | `-a/--credentials`, `--auth-user`, `--auth-password`, `--auth-method`, `--form-cred`, `--form-user`, `--form-password`, `--form-url`, `--form-data`, `--form-enctype`, `--form-script` |
| Cookies and JWT | `-c/--cookie-file`, `-sf/--side-file`, `-C/--cookie-value`, `--jwt`, `--drop-set-cookie` |
| Session | `--skip-crawl`, `--resume-crawl`, `--flush-attacks`, `--flush-session`, `--store-session`, `--store-config` |
| Crawl and exclusions | `-s/--start`, `-x/--exclude`, `-r/--remove`, `--skip`, `-d/--depth`, `--max-links-per-page`, `--max-files-per-dir`, `--max-scan-time`, `--max-attack-time`, `--max-parameters` |
| Performance and callback endpoints | `-S/--scan-force`, `--tasks`, `--external-endpoint`, `--internal-endpoint`, `--endpoint`, `--dns-endpoint` |
| HTTP behavior | `-t/--timeout`, repeatable `-H/--header`, `-A/--user-agent`, `--verify-ssl` |
| Output | `--color`, `-v/--verbose`, `--log`, `-f/--format`, `-dr/--detailed-report`, `--no-bugreport` |
| Local utility | `--list-modules` and `--version` operations; `--help` output; target-bound `--update` |
| Cookie capture | Separate `wapiti-getcookie` command with HTTP auth, login form data, proxy/Tor, headless mode, headers and user agent; cookie JSON is encrypted as WHAXON sensitive evidence |

The task target is the sole WHAXON-authorized `-u/--url` target. WHAXON owns `-o/--output` and writes it into the runner's private per-job output directory; target and output-path overrides are not user inputs. Module selection (`-m`) passes through to Wapiti, so the operator can select any module supported by the installed Wapiti version. No fixed module allowlist narrows Wapiti's scanner capabilities.

## WHAXON execution contract

- Target type is URL. The capability is pinned to the approved target's resolved network address and requires explicit workflow scope and approval.
- The provider is critical impact because Wapiti's active modules send attack payloads and may exercise state-changing application behavior.
- WHAXON process timeout, plan runtime budgets, cancellation, process-group termination, per-task egress confinement, and durable job identity remain in force.
- Reports are normalized from JSON, XML, CSV, HTML, Markdown and text when the exported structure exposes recognizable records. The Markdown and text parsers are deliberately conservative: unrecognized report layouts produce no findings.
- Report normalization intentionally discards full HTTP requests/responses and curl commands to reduce credential/session leakage. It retains bounded finding metadata and does not treat Wapiti output as independent verification.

## Deliberate integration gaps

`--update` is exposed only as a target-bound operation: its Wappalyzer source URL must be the approved task URL and writes go to the operator-configured private `WHAXON_WAPITI_DATA_DIR`. `wapiti-getcookie` is separately cataloged; its output is encrypted as sensitive evidence rather than exposed in job logs or findings. Browser-visible login requires Wapiti's supported `headless` setting; use the browser-assisted option only on an interactive worker.

The generic runner currently receives Wapiti credential values as process arguments. Avoid passing production secrets until WHAXON has a secret-file/stdin integration for Wapiti; this provider does not claim that argv secrets are protected from same-host process inspection. Form scripts, cookie files, side files, session/config paths, logs, and Wappalyzer paths must be readable/writable by the scanner service account and are not yet materialized from WHAXON-managed artifact references.

## Installation and license boundary

Install Wapiti separately; WHAXON does not add it as a Python dependency. This avoids forcing Wapiti's newer Python runtime requirements into WHAXON's Python 3.11+ environment. Wapiti is distributed under GPL-2.0 according to upstream metadata; WHAXON invokes it as a separate process and this adapter contains no copied Wapiti code. Review upstream license notices for the exact release deployed.

## Qualification

Registration means only that WHAXON can resolve the provider contract. The provider remains `not_qualified` until exact-version execution, controlled-lab egress/cancellation, report parsing, supported-platform installation, and retained evidence have been reviewed.


## Current explicit gates

WHAXON currently disables scan inputs that carry secret material or caller-selected local paths. This includes legacy auth credentials, authentication/form passwords, cookie and JWT values, custom headers, request body data, proxy URLs, OpenAPI files, auth scripts, cookie/side files, session/config/log paths, and Wappalyzer data locations. The same credential-bearing options are gated for `wapiti-getcookie`. The upstream `--browser-login [URL]` option is also represented and explicitly gated because it requires interactive browser/session handoff that the current headless runner does not provide. The Wapiti CLI accepts these values directly as argv or filesystem paths and has no documented secret-reference, stdin, or file-descriptor transport. Passing them through the generic runner would expose secrets in process inspection and permit arbitrary worker-local file access.

Safe scan controls, module selection, local informational operations, and target-bound update remain available. No caller-supplied output path is accepted: report output stays WHAXON-owned. Re-enable gated options only when Engine V2 supplies pinned, task-scoped secret references and bounded artifact references with private materialization and cleanup. This gate intentionally does not claim that argv or path exposure has been solved.
