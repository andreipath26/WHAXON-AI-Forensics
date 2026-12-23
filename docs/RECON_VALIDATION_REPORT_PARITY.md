# Recon, validation, retest and report parity

Current Engine V2 completion slice:

- The recon proposal surface admits DNS, full DNS posture, TLS, HTTPS,
  headers, redirects, robots, `security.txt`, technology, cookies and WAF
  observations. The CLI exposes the same list and no longer labels the three
  bundled HTTPS observations as legacy-only.
- Generic capability plans carry a versioned coverage contract. Reports can
  therefore distinguish a declared plan from runtime coverage evidence instead
  of treating an unclassified capability run as fully covered.
- Verification and retest remain separate typed workflow capabilities. The
  web client can query `/api/v2/verification/<job>/<seq>` for eligibility,
  selected operation and the exact blocking reason before proposing a plan.
  The endpoint never approves, queues or executes work.
- Coverage disclosure is present in aggregate CLI/API reports even when no
  runtime gap row exists. “No gaps recorded” is explicitly not an exhaustive
  assessment claim.
- CLI removal of operator-supplied attachments now removes the physical file
  through the hardened attachment boundary as well as the metadata row, while
  sealed evidence remains immutable.

These are reporting and client-parity contracts. They do not turn a declared
plan into proof of execution, and they do not infer that a failed, inaccessible,
unsupported or unrequested check was performed.
