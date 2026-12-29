"""whaxon coverage <job_id> — report what a job skipped."""
from __future__ import annotations

import sys
from pathlib import Path

from whaxon.core import Core
from whaxon.core.async_compat import run_sync

EXIT_OK = 0
EXIT_NOT_FOUND = 1
EXIT_USAGE = 2


def main(args: list[str] | None = None) -> int:
    import json

    args = list(args or [])
    data_dir = Path("data")
    if "--data" in args:
        idx = args.index("--data")
        if idx + 1 < len(args):
            data_dir = Path(args[idx + 1])
            args = args[:idx] + args[idx + 2 :]
    if "--measure" in args:
        from whaxon.core.coverage_measurement import measure_assessment_coverage

        core = Core(data_dir)
        print(json.dumps(measure_assessment_coverage(core.coverage_ledger), indent=2))
        return EXIT_OK

    if len(args) != 1:
        print("Usage: whaxon coverage <job_id> | whaxon coverage --measure [--data DIR]", file=sys.stderr)
        return EXIT_USAGE

    job_id = args[0]
    core = Core(data_dir)
    run_sync(core.initialize(drain=False))

    job = core.store.get(job_id)
    if not job:
        print(f"Job not found: {job_id}", file=sys.stderr)
        return EXIT_NOT_FOUND

    rows = core.store.list_coverage(job_id)
    if not rows:
        print(f"No coverage gaps recorded for {job_id}.")
        return EXIT_OK

    print(f"Coverage gaps for {job_id} ({job['tool']} against {job['target']}):")
    for r in rows:
        print(f"  [{r['kind']:<14}] {r['tool_id']:<10} {r['target']:<20} {r['detail']}")
    return EXIT_OK
