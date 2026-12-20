# Wapiti adapter integration — bounded, incomplete

**Current scope:** adapter implementation and catalog registration only; neither full Wapiti feature parity nor encrypted cookie capture is delivered end to end. Wapiti remains separately installed and versioned. WHAXON does not import or vendor its code.

## What the actual Engine V2 path supports

- `tool.wapiti` (`web.application.scan`) uses the fixed catalog defaults. The provider rejects non-empty dynamic task inputs. The typed option builders in `src/whaxon/adapters/wapiti.py` are not called by provider dispatch. The report parser supports recognizable records from JSON, XML, CSV, HTML, Markdown and text, but those parser branches do not mean the associated output-format options can be selected in Engine V2 today.
- `tool.wapiti_getcookie` (`web.cookies.capture`) is cataloged and registered, but the generic provider does not supply the required output handling callback. The cookie adapter returns no observation without it. `src/whaxon/core/wapiti_security.py` contains a bounded encrypted-artifact callback; it is not connected to the provider. Do not rely on this capability for cookie evidence. Readiness reports it blocked, without changing the existing execution path.
- Target and per-job output path remain runner-managed. Candidate scanner records are not independent verification. The physical scanner process requires a separate installation and authorization.
- The generic catalog manifest currently classifies Wapiti as moderate impact. The original design requires a review of critical-impact active scan behavior. The discrepancy is unresolved; existing authorization contracts are unchanged by this status correction.

## Incomplete mapped builder coverage

The adapter contains validation/building code for scan configuration, module selection, HTTP behavior, reporting formats, crawl settings, local informational operations and an update operation. These are implementation foundations, not usable Engine V2 inputs. The same applies to the separate cookie builder and the encrypted artifact handler.

The builders explicitly gate secret-bearing and caller-path inputs, including authentication, cookie or JWT values, custom headers, body data, proxy URLs, OpenAPI files, scripts, session/config/log directories and browser-login controls. These restrictions must not be bypassed. The current headless runner provides no interactive browser/session handoff and lacks a managed artifact/secret transport for the gated inputs. A successful parser unit test does not constitute operational authorization or proof of readiness.

## Remaining work

- Review and reconcile manifest impact, option schemas, supported modes and actual execution behavior.
- Establish a reliable, fail-closed evidence result contract and independently reviewed sensitive-artifact handling.
- Maintain conservative unsupported/blocked outcomes; verify normalization, evidence provenance, cancellation/confinement and retained exact-candidate evidence.
- Complete exact-version installation, bounded lab and supported-platform qualification before marking the provider qualified.

## Verification and licensing

`tests/test_wapiti_input_safety.py` exercises builder validation; it does not qualify Wapiti execution. Registration, binary presence, or a zero exit code alone is not proof of success. Wapiti is distributed as a separate external tool; review its exact deployed version's GPL-2.0 metadata and notices. No Wapiti source is bundled here.
