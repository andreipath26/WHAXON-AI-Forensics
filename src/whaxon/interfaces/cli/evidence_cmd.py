"""whaxon evidence <job_id> [--add FILE] [--note TEXT] [--list] [--rm SEQ] [--decrypt SEQ --stdout] [--key-file PATH]."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import uuid
from pathlib import Path

from whaxon.core import Core


def _copy_manual_file(data_dir: Path, job_id: str, source: Path) -> Path:
    """Copy evidence into a private, uniquely named file without overwriting it.

    The configured workspace is trusted local storage. Do not follow symlinked
    evidence directories or use an operator-controlled name as a disk path.
    """
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", job_id):
        raise ValueError("invalid job id for evidence storage")
    root = data_dir.resolve(strict=True)
    job_dir = root / "evidence" / job_id
    for directory in (job_dir.parent, job_dir):
        if directory.is_symlink():
            raise ValueError("symlinked evidence directory is not supported")
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.resolve(strict=True) != directory:
            raise ValueError("evidence directory is outside its expected location")

    # Open with non-blocking mode where available so special files such as
    # FIFOs cannot make the import wait indefinitely before the regular-file
    # check. On Windows, binary mode avoids newline transformations.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    src_fd = os.open(source, flags)
    destination = None
    try:
        with os.fdopen(src_fd, "rb") as src:
            initial = os.fstat(src.fileno())
            if not stat.S_ISREG(initial.st_mode):
                raise ValueError("evidence source must be a regular file")
            dest_fd, disk_name = tempfile.mkstemp(prefix="attachment-", dir=job_dir)
            destination = Path(disk_name)
            with os.fdopen(dest_fd, "wb") as dest:
                shutil.copyfileobj(src, dest)
                dest.flush()
                final = os.fstat(src.fileno())
                # Reject ordinary concurrent edits rather than registering a
                # partial or internally inconsistent copy as evidence.
                if (
                    initial.st_size != final.st_size
                    or initial.st_mtime_ns != final.st_mtime_ns
                    or initial.st_ctime_ns != final.st_ctime_ns
                    or os.fstat(dest.fileno()).st_size != initial.st_size
                ):
                    raise ValueError("evidence source changed during import")
                os.fsync(dest.fileno())
        return destination
    except BaseException:
        if destination is not None:
            destination.unlink(missing_ok=True)
        raise


def main(args: list[str] | None = None) -> None:
    args = list(args or [])
    if not args or args[0] in ("-h", "--help"):
        print("Usage: whaxon evidence <job_id> [--add FILE] [--note TEXT] [--list] [--rm SEQ] [--decrypt SEQ --stdout]")
        return
    job_id = args[0]
    data_dir = Path("data")
    key_file = None
    action, add_file, note, rm_seq, decrypt_seq, decrypt_stdout = "list", None, None, None, None, False
    i = 1
    while i < len(args):
        a = args[i]
        if a == "--data" and i + 1 < len(args): data_dir = Path(args[i + 1]); i += 2
        elif a == "--key-file" and i + 1 < len(args): key_file = Path(args[i + 1]); i += 2
        elif a == "--add" and i + 1 < len(args): action, add_file = "add", Path(args[i + 1]); i += 2
        elif a == "--note" and i + 1 < len(args): note = args[i + 1]; i += 2
        elif a == "--list": action = "list"; i += 1
        elif a == "--rm" and i + 1 < len(args): action, rm_seq = "rm", int(args[i + 1]); i += 2
        elif a == "--decrypt" and i + 1 < len(args): action, decrypt_seq = "decrypt", int(args[i + 1]); i += 2
        elif a == "--stdout": decrypt_stdout = True; i += 1
        else: print(f"Unknown arg: {a}"); sys.exit(2)
    core = Core(data_dir=data_dir)
    if core.store.get(job_id) is None:
        print(f"No job with id {job_id}"); sys.exit(1)
    if action == "decrypt":
        # Ordinary evidence imports work without the Unix account database;
        # decryption retains its existing POSIX actor-identification boundary.
        if os.name != "posix":
            print("decrypt requires POSIX local actor identification"); sys.exit(2)
        if not decrypt_stdout:
            print("decrypt requires explicit --stdout output"); sys.exit(2)
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            print("decrypt requires an interactive local terminal"); sys.exit(2)
        item = next((x for x in core.store.list_evidence(job_id) if x.get("seq") == decrypt_seq), None)
        if not item or item.get("kind") not in {"sensitive_evidence", "sensitive_credential_material"}:
            print("no supported encrypted sensitive artifact at that evidence sequence"); sys.exit(1)
        try:
            note = item.get("note") or ""
            if item.get("kind") == "sensitive_evidence":
                metadata = json.loads(note)
                artifact = metadata["artifact"]
            else:
                fields = {}
                for part in note.split(";"):
                    key, separator, value = part.strip().partition("=")
                    if separator:
                        fields[key] = value
                artifact = {
                    "artifact_id": fields.get("artifact_id"),
                    "path": item.get("path"),
                    "envelope_sha256": fields.get("envelope_sha256"),
                    "ciphertext_sha256": fields.get("ciphertext_sha256"),
                    "attempt_id": fields.get("attempt_id"),
                }
            if not isinstance(artifact, dict) or item.get("path") != artifact.get("path"):
                raise ValueError("artifact does not match the selected evidence row")
            attempt_id = artifact.get("attempt_id")
            if not isinstance(attempt_id, str) or not attempt_id:
                raise ValueError("artifact attempt identity is missing")
            context = core.store.workflow_attempt_evidence_context(attempt_id)
            if not isinstance(context, dict) or context.get("job_id") != job_id:
                raise ValueError("no trusted sealed attempt context matches this artifact")
            purpose_by_capability = {
                "session.smb.secretsdump": "impacket-secretsdump",
                "tool.hashcat": "hashcat_recovered_credentials",
                "tool.hydra": "hydra-credential-audit",
                "tool.wapiti_getcookie": "wapiti-cookie-jar",
            }
            capability_id = context.get("capability_id")
            if not isinstance(capability_id, str) or not capability_id:
                raise ValueError("artifact is not bound to a supported sensitive-evidence capability")
            purpose = purpose_by_capability.get(capability_id)
            if not purpose:
                raise ValueError("artifact is not bound to a supported sensitive-evidence capability")
            if item.get("kind") == "sensitive_evidence" and capability_id not in {"session.smb.secretsdump", "tool.hydra", "tool.wapiti_getcookie"}:
                raise ValueError("sensitive evidence capability mismatch")
            if item.get("kind") == "sensitive_credential_material" and capability_id != "tool.hashcat":
                raise ValueError("Hashcat artifact capability mismatch")
            outcome_status = context.get("outcome_status")
            seal_status = context.get("seal_status")
            if seal_status not in {"success", "partial_terminal"}:
                raise ValueError("artifact has no supported terminal evidence seal")
            if (seal_status == "success") != (outcome_status == "succeeded"):
                raise ValueError("provider outcome and evidence seal status disagree")
            if seal_status == "partial_terminal":
                if (
                    context.get("partial_artifact_id") != artifact.get("artifact_id")
                    or context.get("partial_envelope_sha256") != artifact.get("envelope_sha256")
                    or context.get("partial_artifact_path") != artifact.get("path")
                    or context.get("capability_id") not in {"session.smb.secretsdump", "tool.hydra", "tool.wapiti_getcookie"}
                ):
                    raise ValueError("partial evidence seal does not match the selected artifact")
                seal_context = {
                    key: context[key]
                    for key in (
                        "attempt_id", "job_id", "plan_id", "task_id", "task_key",
                        "target", "capability_id", "provider_id", "provider_version",
                        "manifest_fingerprint",
                    )
                }
                seal_digest = hashlib.sha256(json.dumps(
                    seal_context, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                ).encode("utf-8")).hexdigest()
                if context.get("partial_context_digest") != seal_digest:
                    raise ValueError("partial evidence seal context digest mismatch")
            context = {
                "job_id": context["job_id"],
                "plan_id": context["plan_id"],
                "task_id": context["task_id"],
                "attempt_id": context["attempt_id"],
                "target": context["target"],
                "purpose": purpose,
                "provider_id": context["provider_id"],
                "provider_version": context["provider_version"],
                "manifest_fingerprint": context["manifest_fingerprint"],
            }
            if any(artifact.get(key) != value for key, value in context.items()):
                raise ValueError("artifact reference does not match the trusted attempt context")
            print(
                f"Decrypt encrypted evidence {artifact['artifact_id']} for "
                f"{context['target']} / {context['purpose']} "
                f"(outcome={outcome_status}, seal={seal_status})? "
                f"Type the artifact ID to continue: ",
                end="", flush=True,
            )
            if input().strip() != artifact["artifact_id"]:
                print("decryption cancelled"); sys.exit(2)
            import pwd

            actor = f"uid:{os.getuid()} ({pwd.getpwuid(os.getuid()).pw_name})"
            from whaxon.core.sensitive_vault import SensitiveEvidenceVault

            vault = SensitiveEvidenceVault(data_dir / ("sensitive-artifacts" if purpose == "hashcat_recovered_credentials" else "sensitive-evidence"), key_file=key_file)

            def audit(event):
                event.update({
                    "event_type": "sensitive_evidence_decrypted",
                    "access_id": uuid.uuid4().hex,
                    "plan_id": context["plan_id"],
                    "attempt_id": context["attempt_id"],
                    "task_id": context["task_id"],
                    "provider_id": context["provider_id"],
                    "provider_version": context["provider_version"],
                    "manifest_fingerprint": context["manifest_fingerprint"],
                    "outcome_status": outcome_status,
                    "seal_status": seal_status,
                })
                from whaxon.core.installer import record_sensitive_evidence_access_event

                # The hash-linked local audit chain is authoritative. Record the
                # mission-scoped workflow event too; fail closed if either write fails.
                record_sensitive_evidence_access_event(event)
                recorder = getattr(core.store, "record_workflow_event", None)
                if not callable(recorder):
                    raise RuntimeError("durable workflow event API is unavailable")
                recorder(context["plan_id"], "sensitive_evidence_decrypted", event)

            plaintext = vault.decrypt(
                artifact, expected_context=context, actor=actor, audit_callback=audit,
            )
            sys.stdout.buffer.write(plaintext)
            if plaintext and not plaintext.endswith(b"\n"):
                sys.stdout.buffer.write(b"\n")
            sys.stdout.buffer.flush()
        except Exception as exc:
            print(f"decryption failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            sys.exit(1)
    elif action == "list":
        items = core.store.list_evidence(job_id)
        if not items: print("(no evidence)"); return
        for x in items: print(f"{x['seq']:>4}  {x['kind']:>10}  {x['name']:<40}  {x.get('note') or ''}")
    elif action == "add":
        if add_file is not None:
            dest = None
            try:
                dest = _copy_manual_file(data_dir, job_id, add_file)
                seq = core.store.add_evidence(
                    job_id, "file", add_file.name,
                    path=str(dest.relative_to(data_dir.resolve())), note=note,
                )
            except Exception as exc:
                if dest is not None:
                    dest.unlink(missing_ok=True)
                print(f"evidence import failed: {exc}", file=sys.stderr)
                sys.exit(1)
            print(f"added file seq={seq}: {add_file.name}")
        elif note:
            print(f"added note seq={core.store.add_evidence(job_id, 'note', 'note', note=note)}")
        else: print("provide --add FILE or --note TEXT"); sys.exit(2)
    elif action == "rm":
        print("removed" if core.store.remove_evidence(job_id, rm_seq) else "not found")
