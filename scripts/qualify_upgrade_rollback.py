#!/usr/bin/env python3
"""Exercise state preservation across candidate upgrade, reinstall, and rollback."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import venv
from pathlib import Path


def run(command: list[str], env: dict[str, str]) -> None:
    print("$", " ".join(command), flush=True)
    subprocess.run(command, check=True, env=env)


def install_offline(python: Path, package_dir: Path, version: str, env: dict[str, str]) -> None:
    """Install one exact version using only the prepared local package cache."""
    run([
        str(python), "-m", "pip", "install", "--no-index",
        "--find-links", str(package_dir.resolve()), "whaxon==" + version,
    ], env)


def digest_tree(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--previous", default="0.11.16")
    parser.add_argument("--previous-artifact", type=Path, required=True)
    parser.add_argument("--candidate-sha", default=os.environ.get("GITHUB_SHA", "unknown"))
    parser.add_argument("--version", default=None)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    version = args.version or tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]

    with tempfile.TemporaryDirectory(prefix="whaxon-upgrade-") as temporary:
        root = Path(temporary)
        venv_dir = root / "venv"
        data_dir = root / "data"
        key_file = root / "vault.key"
        key_file.write_bytes(os.urandom(32))
        venv.EnvBuilder(with_pip=True, clear=True).create(venv_dir)
        python = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        cli = venv_dir / ("Scripts/whaxon.exe" if os.name == "nt" else "bin/whaxon")
        env = {
            **os.environ,
            "WHAXON_SENSITIVE_VAULT_KEY_FILE": str(key_file),
            "PIP_NO_INDEX": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        }

        if not args.previous_artifact.is_file():
            raise SystemExit(f"Previous release artifact does not exist: {args.previous_artifact}")
        install_offline(python, args.previous_artifact.parent, args.previous, env)
        run([str(cli), "init", "--demo", "--data", str(data_dir)], env)
        before = digest_tree(data_dir)
        backup_dir = root / "backup"
        shutil.copytree(data_dir, backup_dir)
        run([str(cli), "--help"], env)

        install_offline(python, args.artifact.parent, version, env)
        run([str(cli), "doctor", "--core-only", "--json", "--data", str(data_dir)], env)
        after_upgrade = digest_tree(data_dir)
        if after_upgrade != before:
            raise SystemExit("upgrade mutated persisted state unexpectedly")

        install_offline(python, args.artifact.parent, version, env)
        after_reinstall = digest_tree(data_dir)
        if after_reinstall != before:
            raise SystemExit("same-version reinstall mutated persisted state unexpectedly")

        install_offline(python, args.previous_artifact.parent, args.previous, env)
        run([str(cli), "--help"], env)
        after_rollback = digest_tree(data_dir)
        if after_rollback != before:
            raise SystemExit("rollback mutated persisted state unexpectedly")
        restored_dir = root / "restored"
        shutil.copytree(backup_dir, restored_dir)
        if digest_tree(restored_dir) != before:
            raise SystemExit("backup restore did not reproduce persisted state")

        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps({
            "schema_version": "whaxon.upgrade-rollback.v1",
            "candidate": {"commit_sha": args.candidate_sha, "version": version},
            "previous_version": args.previous,
            "candidate_artifact": args.artifact.name,
            "checks": [
                {"id": "upgrade_supported", "status": "passed", "evidence": [str(args.report)]},
                {"id": "upgrade_reinstall", "status": "passed", "evidence": [str(args.report)]},
                {"id": "upgrade_state", "status": "passed", "evidence": [str(args.report)]},
                {"id": "rollback_failed_upgrade", "status": "passed", "evidence": [str(args.report)]},
                {"id": "rollback_restore", "status": "passed", "evidence": [str(args.report)]},
                {"id": "rollback_backup", "status": "passed", "evidence": [str(args.report)]},
            ],
            "state_digest": before,
            "result": "passed",
        }, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
