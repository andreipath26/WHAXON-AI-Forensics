"""whaxon sarif-import <file.sarif> [--data DIR] [--target LABEL]."""
from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from whaxon.core import Core
from whaxon.core.sarif import MAX_SARIF_BYTES, parse_sarif_document


def main(args: list[str] | None = None) -> int:
    args = list(args or [])
    if not args or args[0] in ("-h", "--help"):
        print("Usage: whaxon sarif-import <file.sarif> [--data DIR] [--target LABEL]")
        print("Imports bounded SARIF 2.1.0 as unverified, offline observations.")
        return 0

    source_path = Path(args[0])
    data_dir = Path("data")
    target_label = ""
    dedup = False
    index = 1
    while index < len(args):
        arg = args[index]
        if arg == "--dedup":
            dedup = True
            index += 1
        elif arg in {"--data", "--target"} and index + 1 < len(args):
            value = args[index + 1]
            if arg == "--data":
                data_dir = Path(value)
            else:
                target_label = value
            index += 2
        else:
            print(f"Unknown or incomplete argument: {arg}")
            return 2

    if target_label and (
        len(target_label) > 256
        or any(ord(char) < 32 or ord(char) == 127 for char in target_label)
    ):
        print("Target label must be at most 256 characters and contain no control characters.")
        return 2

    try:
        with source_path.open("rb") as stream:
            raw = stream.read(MAX_SARIF_BYTES + 1)
    except OSError as exc:
        print(f"Cannot read SARIF input: {type(exc).__name__}")
        return 1
    if len(raw) > MAX_SARIF_BYTES:
        print("SARIF input exceeds the 32 MiB import limit.")
        return 1

    digest = hashlib.sha256(raw).hexdigest()
    try:
        findings = parse_sarif_document(raw, deduplicate=dedup)
    except (ValueError, TypeError) as exc:
        print(f"SARIF input rejected: {exc}")
        return 1
    if not findings:
        print("No SARIF results were imported.")
        return 1
    for finding in findings:
        finding.data["imported_artifact_sha256"] = digest
        finding.data["imported_artifact_size_bytes"] = len(raw)
    target = target_label or f"imported:sarif:sha256:{digest[:16]}"
    job_id = uuid.uuid4().hex[:12]
    core = Core(data_dir=data_dir)
    core.store.create(job_id)
    core.store.set_started(job_id, "sarif", target)
    core.store.append_line(
        job_id,
        "stdout",
        f"Imported {len(findings)} SARIF result(s); artifact SHA-256 {digest}. All are unverified observations.",
    )
    for finding in findings:
        core.store.append_line(
            job_id,
            "stdout",
            f"  [{finding.severity}] {finding.data['external_tool']}:{finding.data['rule_id']}",
        )
    for sequence, finding in enumerate(findings):
        core.store.append_finding(job_id, finding.to_dict(), sequence)
    core.store.set_finished(job_id, 0, 0.0)

    print(f"job:      {job_id}")
    print(f"target:   {target}")
    print(f"sha256:   {digest}")
    print(f"findings: {len(findings)} (unverified)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
