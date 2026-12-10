"""Plan-bound offline NTLM analysis through Hashcat."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import tempfile
import time
from pathlib import Path
from typing import Any

from .capabilities import (
    CapabilityManifest,
    CapabilityRegistry,
    CapabilityRequirements,
    CapabilityResolution,
    CapabilityUnavailable,
)
from .findings import Finding
from .provider_execution import provider_execution_job_id
from .providers import _target_type
from .sensitive_vault import SensitiveEvidenceVault
from .workflow import WorkflowTask

CAPABILITY_ID = "tool.hashcat"
PROVIDER_ID = "whaxon.hashcat"
PROVIDER_VERSION = "v2-hashcat-3"
_WORDLISTS_ENV = "WHAXON_HASHCAT_WORDLISTS_JSON"
_WORDLIST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_JOB_ID_RE = re.compile(r"^(?:[a-f0-9]{12}|[a-f0-9]{32})$")
_NT_HASH_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_MAX_HASHES = 50_000
_MAX_WORDLIST_BYTES = 4 * 1024 * 1024 * 1024
_MAX_RUNTIME_S = 1800
_RULES_ENV = "WHAXON_HASHCAT_RULES_JSON"
_MAX_RULE_BYTES = 16 * 1024 * 1024

def _rule_mapping() -> dict[str, str]:
    raw = os.environ.get(_RULES_ENV, "")
    try:
        value = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    if not isinstance(value, dict):
        return {}
    return {
        key: path for key, path in value.items()
        if isinstance(key, str) and _WORDLIST_ID_RE.fullmatch(key)
        and isinstance(path, str) and os.path.isabs(path) and "\0" not in path
    }


_MAX_MASK_LENGTH = 128
_HASHCAT_MASK_CHARS = frozenset("ludsa")
_HASHCAT_ATTACK_MODES = {
    "dictionary": "0",
    "combinator": "1",
    "mask": "3",
    "hybrid_suffix": "6",
    "hybrid_prefix": "7",
}


def _validate_attack_inputs(inputs: dict[str, Any]) -> str:
    mode = inputs.get("attack_mode")
    if mode is None:
        mode = "mask" if "mask" in inputs else "dictionary"
    if mode not in _HASHCAT_ATTACK_MODES:
        raise ValueError("unsupported Hashcat attack_mode")
    requirements = {
        "dictionary": {"wordlist_id"},
        "combinator": {"wordlist_id", "wordlist_id2"},
        "mask": {"mask"},
        "hybrid_suffix": {"wordlist_id", "mask"},
        "hybrid_prefix": {"wordlist_id", "mask"},
    }[mode]
    optional_rules = {"rule_left_id", "rule_right_id"} if mode == "combinator" else {"rule_id"} if mode in {"dictionary", "hybrid_suffix", "hybrid_prefix"} else set()
    allowed = {"source_job_id", "max_runtime_s", *requirements, *(optional_rules & set(inputs))}
    if "attack_mode" in inputs:
        allowed.add("attack_mode")
    if set(inputs) != allowed:
        raise ValueError(f"{mode} mode requires exactly {sorted(allowed)}")
    if "mask" in requirements:
        _validate_mask(inputs.get("mask"))
    for key in ("wordlist_id", "wordlist_id2"):
        if key in requirements:
            value = inputs.get(key)
            if not isinstance(value, str) or not _WORDLIST_ID_RE.fullmatch(value):
                raise ValueError(f"{key} is invalid")
    for key in optional_rules & set(inputs):
        value = inputs.get(key)
        if not isinstance(value, str) or not _WORDLIST_ID_RE.fullmatch(value):
            raise ValueError(f"{key} is invalid")
    return mode


def _validate_mask(mask: Any) -> str:
    if not isinstance(mask, str) or not 1 <= len(mask) <= _MAX_MASK_LENGTH or not mask.isascii():
        raise ValueError("Hashcat mask must be 1..128 ASCII characters")
    index = 0
    while index < len(mask):
        if mask[index] != "?":
            if not mask[index].isalnum():
                raise ValueError("Hashcat masks accept only alphanumeric literals and built-in ?l/?u/?d/?s/?a/?? tokens")
            index += 1
            continue
        if index + 1 >= len(mask) or mask[index + 1] not in (_HASHCAT_MASK_CHARS | {"?"}):
            raise ValueError("Hashcat mask contains an unsupported or incomplete token")
        index += 2
    return mask


def _safe_identity_text(value: Any, limit: int) -> str:
    text = str(value or "")
    return "".join(
        character for character in text
        if ord(character) >= 32 and ord(character) != 127
    )[:limit]


def _wordlist_mapping() -> dict[str, str]:
    raw = os.environ.get(_WORDLISTS_ENV, "")
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(value, dict):
        return {}
    return {
        key: path
        for key, path in value.items()
        if isinstance(key, str)
        and _WORDLIST_ID_RE.fullmatch(key)
        and isinstance(path, str)
        and os.path.isabs(path)
        and "\0" not in path
    }


def _open_regular_nofollow(path: str) -> tuple[int, os.stat_result]:
    descriptor = os.open(
        path,
        os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0),
    )
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("registered wordlist must be a regular file")
        if metadata.st_size <= 0 or metadata.st_size > _MAX_WORDLIST_BYTES:
            raise ValueError("registered wordlist size is outside the supported bound")
        return descriptor, metadata
    except Exception:
        os.close(descriptor)
        raise


def _wordlist_is_ready(wordlist_id: str) -> bool:
    source = _wordlist_mapping().get(wordlist_id)
    if source is None:
        return False
    try:
        descriptor, _metadata = _open_regular_nofollow(source)
        os.close(descriptor)
        return True
    except (OSError, ValueError):
        return False


def _copy_registered_rule(rule_id: str, destination: Path) -> dict[str, Any]:
    source = _rule_mapping().get(rule_id)
    if source is None:
        raise ValueError("rule ID is not configured by the operator")
    descriptor, before = _open_regular_nofollow(source)
    if before.st_size > _MAX_RULE_BYTES:
        os.close(descriptor)
        raise ValueError("registered Hashcat rule exceeds the 16 MiB limit")
    digest = hashlib.sha256()
    copied = 0
    try:
        with os.fdopen(descriptor, "rb", closefd=False) as reader:
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o400)
            with os.fdopen(fd, "wb") as writer:
                for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                    copied += len(chunk)
                    if copied > _MAX_RULE_BYTES:
                        raise ValueError("registered Hashcat rule exceeds the 16 MiB limit")
                    digest.update(chunk)
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())
        after = os.fstat(descriptor)
        if copied != before.st_size or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns:
            destination.unlink(missing_ok=True)
            raise RuntimeError("registered Hashcat rule changed while it was copied")
        os.chmod(destination, 0o400)
        return {"sha256": digest.hexdigest(), "size_bytes": copied}
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        os.close(descriptor)


def _rule_is_ready(rule_id: str) -> bool:
    source = _rule_mapping().get(rule_id)
    if source is None:
        return False
    try:
        descriptor, metadata = _open_regular_nofollow(source)
        os.close(descriptor)
        return 0 < metadata.st_size <= _MAX_RULE_BYTES
    except (OSError, ValueError):
        return False


def _require_private_tmpfs() -> Path:
    """Require the fixed system tmpfs mount used for all Hashcat scratch data."""
    root = Path("/dev/shm")
    try:
        metadata = root.lstat()
        mountinfo = Path("/proc/self/mountinfo").read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError("Hashcat requires an inspectable /dev/shm tmpfs") from exc
    if not stat.S_ISDIR(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode):
        raise RuntimeError("Hashcat tmpfs root must be a real directory")
    if not (
        (metadata.st_uid == 0 and bool(metadata.st_mode & stat.S_ISVTX)
         and bool(metadata.st_mode & stat.S_IWOTH))
        or (metadata.st_uid == os.geteuid() and metadata.st_mode & 0o077 == 0)
    ):
        raise RuntimeError("Hashcat tmpfs root ownership or permissions are unsafe")
    decoded_mount = None
    for line in mountinfo.splitlines():
        fields = line.split()
        if "-" not in fields:
            continue
        separator = fields.index("-")
        if separator + 1 >= len(fields) or len(fields) <= 4:
            continue
        mount_point = fields[4]
        for encoded, decoded in ((r"\040", " "), (r"\011", "\t"), (r"\134", "\\")):
            mount_point = mount_point.replace(encoded, decoded)
        if os.path.realpath(mount_point) == os.path.realpath(root):
            decoded_mount = fields[separator + 1]
            break
    if decoded_mount != "tmpfs":
        raise RuntimeError("Hashcat scratch storage requires /dev/shm to be a tmpfs mount")
    return root


def _verify_private_scratch(path: Path, root: Path) -> None:
    try:
        metadata = path.lstat()
    except OSError as exc:
        raise RuntimeError("Hashcat private scratch directory is unavailable") from exc
    if (
        path.parent != root
        or stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_uid != os.geteuid()
        or stat.S_IMODE(metadata.st_mode) != 0o700
    ):
        raise RuntimeError("Hashcat scratch directory must be service-owned mode 0700")


def _copy_registered_wordlist(wordlist_id: str, destination: Path) -> dict[str, Any]:
    source = _wordlist_mapping().get(wordlist_id)
    if source is None:
        raise RuntimeError("wordlist ID is not configured by the operator")
    descriptor, before = _open_regular_nofollow(source)
    digest = hashlib.sha256()
    copied = 0
    try:
        with os.fdopen(descriptor, "rb", closefd=False) as reader:
            fd = os.open(
                destination,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL
                | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0),
                0o400,
            )
            try:
                with os.fdopen(fd, "wb", closefd=True) as writer:
                    while True:
                        chunk = reader.read(1024 * 1024)
                        if not chunk:
                            break
                        copied += len(chunk)
                        if copied > _MAX_WORDLIST_BYTES:
                            raise ValueError("registered wordlist exceeds size limit")
                        digest.update(chunk)
                        writer.write(chunk)
                    writer.flush()
                    os.fsync(writer.fileno())
            except Exception:
                try:
                    destination.unlink()
                except OSError:
                    pass
                raise
        after = os.fstat(descriptor)
        if (
            copied != before.st_size
            or before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
        ):
            destination.unlink(missing_ok=True)
            raise RuntimeError("registered wordlist changed while it was copied")
    finally:
        os.close(descriptor)
    os.chmod(destination, 0o400)
    return {
        "sha256": digest.hexdigest(),
        "size_bytes": copied,
    }


class HashcatCapabilityProvider:
    """Fixed NTLM mode with a task-selected evidence source and registered dictionary."""

    def __init__(self, *, store, registry: CapabilityRegistry, scope) -> None:
        self.store = store
        self.registry = registry
        self.scope = scope
        self.manifest = CapabilityManifest(
            capability_id=CAPABILITY_ID,
            provider_id=PROVIDER_ID,
            provider_version=PROVIDER_VERSION,
            transports=("local_process",),
            target_types=("hostname", "ip", "url"),
            permissions=("local.credential_audit",),
            side_effects=("local_cpu", "sensitive_data_access", "sensitive_evidence"),
            impact="critical",
            scope_mode="network",
            readiness="registered",
            timeout_s=float(_MAX_RUNTIME_S),
            input_schema={
                "type": "object",
                "properties": {
                    "source_job_id": {"type": "string", "pattern": _JOB_ID_RE.pattern},
                    "attack_mode": {"type": "string", "enum": sorted(_HASHCAT_ATTACK_MODES)},
                    "wordlist_id": {"type": "string", "pattern": _WORDLIST_ID_RE.pattern},
                    "wordlist_id2": {"type": "string", "pattern": _WORDLIST_ID_RE.pattern},
                    "rule_id": {"type": "string", "pattern": _WORDLIST_ID_RE.pattern},
                    "rule_left_id": {"type": "string", "pattern": _WORDLIST_ID_RE.pattern},
                    "rule_right_id": {"type": "string", "pattern": _WORDLIST_ID_RE.pattern},
                    "mask": {"type": "string", "minLength": 1, "maxLength": _MAX_MASK_LENGTH},
                    "max_runtime_s": {
                        "type": "integer", "minimum": 1, "maximum": _MAX_RUNTIME_S,
                    },
                },
                "required": ["source_job_id", "max_runtime_s"],
                "oneOf": [
                    {"required": ["attack_mode", "wordlist_id"], "properties": {"attack_mode": {"const": "dictionary"}}, "not": {"anyOf": [{"required": ["wordlist_id2"]}, {"required": ["mask"]}]}},
                    {"required": ["attack_mode", "wordlist_id", "wordlist_id2"], "properties": {"attack_mode": {"const": "combinator"}}, "not": {"required": ["mask"]}},
                    {"required": ["attack_mode", "mask"], "properties": {"attack_mode": {"const": "mask"}}, "not": {"anyOf": [{"required": ["wordlist_id"]}, {"required": ["wordlist_id2"]}]}},
                    {"required": ["attack_mode", "wordlist_id", "mask"], "properties": {"attack_mode": {"enum": ["hybrid_suffix", "hybrid_prefix"]}}, "not": {"required": ["wordlist_id2"]}},
                    {"required": ["wordlist_id"], "not": {"anyOf": [{"required": ["attack_mode"]}, {"required": ["mask"]}, {"required": ["wordlist_id2"]}]}},
                    {"required": ["mask"], "not": {"anyOf": [{"required": ["attack_mode"]}, {"required": ["wordlist_id"]}, {"required": ["wordlist_id2"]}]}},
                ],
                "additionalProperties": False,
            },
            output_schema={
                "type": "object",
                "required": [
                    "job_id", "source_job_id", "source_hashes_sha256", "target", "hash_count",
                    "cracked_count", "wordlist_id", "wordlist_sha256",
                    "provider_id", "provider_version", "manifest_fingerprint",
                    "registry_digest", "transport",
                ],
            },
            limitations=(
                "Uses only NTLM hash findings from the explicitly selected finished V2 source job with an intact evidence seal and a target equal to the approved task target.",
                "Only NTLM source findings are accepted. Typed attack modes are dictionary, combinator, mask, hybrid suffix, and hybrid prefix; wordlists and rule files come only from operator registries, and raw argv, custom charsets, and arbitrary paths are rejected.",
                "The dictionary must be registered by the operator in WHAXON_HASHCAT_WORDLISTS_JSON under an ID.",
                "Plaintext recoveries are stored only as task-bound AES-256-GCM ciphertext; all Hashcat scratch files stay in a verified private tmpfs and ordinary job output/findings contain no plaintext password.",
                "Critical-impact exact plan approval is required even though execution is offline.",
            ),
        )
        self.registry.register(self.manifest)

    def bindings(self) -> tuple[CapabilityManifest, ...]:
        return (self.manifest,)

    @staticmethod
    def _hash_selection_digest(hashes: list[dict[str, str]]) -> str:
        encoded = json.dumps(
            hashes, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _selected_hashes(self, task: WorkflowTask) -> list[dict[str, str]]:
        source_id = task.inputs["source_job_id"]
        source = self.store.get(source_id)
        if not isinstance(source, dict) or source.get("id") != source_id:
            raise ValueError("selected Hashcat source job does not exist")
        if source.get("status") != "finished" or source.get("target") != task.target:
            raise ValueError("source job must be finished and match the approved target")
        if not self.store.has_valid_workflow_evidence_seal(source_id):
            raise ValueError("source job must have an intact Engine V2 evidence seal")
        findings = self.store.get_findings(source_id)
        if not isinstance(findings, list):
            raise ValueError("selected source job has no readable findings")
        selected: dict[str, dict[str, str]] = {}
        for finding in findings:
            if not isinstance(finding, dict) or finding.get("kind") != "ntlm_hash":
                continue
            data = finding.get("data")
            if not isinstance(data, dict):
                continue
            nt_hash = data.get("nt_hash")
            if not isinstance(nt_hash, str) or not _NT_HASH_RE.fullmatch(nt_hash):
                continue
            key = nt_hash.lower()
            selected.setdefault(key, {
                "nt_hash": key,
                "user": _safe_identity_text(data.get("user"), 128),
                "uid": _safe_identity_text(data.get("uid"), 32),
            })
        if not selected:
            raise ValueError("selected source job contains no usable NTLM hash findings")
        if len(selected) > _MAX_HASHES:
            raise ValueError(f"source job exceeds the {_MAX_HASHES} hash per task limit")
        return list(selected.values())

    def resolve_task(
        self, task: WorkflowTask, *, require_installed: bool = False,
    ) -> CapabilityResolution:
        if not isinstance(task, WorkflowTask) or task.capability_id != CAPABILITY_ID:
            raise ValueError("task does not select the Hashcat capability")
        target_type = _target_type(task.target)
        if target_type not in self.manifest.target_types:
            raise ValueError("Hashcat source target type is unsupported")
        if not isinstance(task.inputs, dict):
            raise ValueError("Hashcat inputs must be an object")
        mode = _validate_attack_inputs(task.inputs)
        source_job_id = task.inputs.get("source_job_id")
        wordlist_id = task.inputs.get("wordlist_id")
        runtime = task.inputs.get("max_runtime_s")
        if not isinstance(source_job_id, str) or not _JOB_ID_RE.fullmatch(source_job_id):
            raise ValueError("source_job_id is invalid")
        if mode == "dictionary" and (not isinstance(wordlist_id, str) or not _WORDLIST_ID_RE.fullmatch(wordlist_id)):
            raise ValueError("wordlist_id is invalid")
        if type(runtime) is not int or not 1 <= runtime <= _MAX_RUNTIME_S:
            raise ValueError("max_runtime_s must be from 1 to 1800")
        if (
            isinstance(task.timeout_s, bool)
            or not isinstance(task.timeout_s, (int, float))
            or not 1 <= task.timeout_s <= self.manifest.timeout_s
        ):
            raise ValueError("Hashcat task timeout must be from 1 to 1800 seconds")
        if task.impact != self.manifest.impact or set(task.permissions) != set(
            self.manifest.permissions
        ):
            raise CapabilityUnavailable(
                task.capability_id, ("task permissions/impact differ from the bound provider",),
            )
        selected = self._selected_hashes(task)
        for list_id in (wordlist_id, task.inputs.get("wordlist_id2")):
            if list_id is not None and (list_id not in _wordlist_mapping() or not _wordlist_is_ready(list_id)):
                raise RuntimeError("registered Hashcat wordlist is missing or unsafe")
        for rule_id in (task.inputs.get("rule_id"), task.inputs.get("rule_left_id"), task.inputs.get("rule_right_id")):
            if rule_id is not None and not _rule_is_ready(rule_id):
                raise RuntimeError("registered Hashcat rule file is missing or unsafe")
        if require_installed and shutil.which("hashcat") is None:
            raise RuntimeError("Hashcat binary is not installed")
        current = next((
            item for item in self.registry.list(CAPABILITY_ID)
            if item.provider_id == PROVIDER_ID
            and item.provider_version == PROVIDER_VERSION
        ), None)
        if current is None or current.fingerprint != self.manifest.fingerprint:
            raise CapabilityUnavailable(CAPABILITY_ID, ("Hashcat provider binding changed",))
        if self.scope is None:
            raise ValueError("Hashcat requires active target scope authorization")
        self.scope.load()
        decision = self.scope.check_for_execution(task.target)
        if not getattr(decision, "allowed", False):
            raise PermissionError("selected hash source target is outside current scope")
        return self.registry.resolve(
            CAPABILITY_ID,
            CapabilityRequirements(
                transport="local_process",
                target_type=target_type,
                required_permissions=self.manifest.permissions,
                maximum_impact="critical",
                allowed_providers=(PROVIDER_ID,),
                allowed_versions=(PROVIDER_VERSION,),
                allowed_fingerprints=(self.manifest.fingerprint,),
                allowed_side_effects=self.manifest.side_effects,
            ),
        )

    @staticmethod
    async def _stop_process(process) -> None:
        if process.returncode is not None:
            return
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGTERM)
            else:
                process.terminate()
            await asyncio.wait_for(process.wait(), timeout=1.0)
        except (ProcessLookupError, asyncio.TimeoutError):
            if process.returncode is None:
                try:
                    if os.name == "posix":
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()

    async def dispatch(self, task: WorkflowTask) -> dict[str, Any]:
        resolution = self.resolve_task(task, require_installed=True)
        hashes = self._selected_hashes(task)
        source_hashes_sha256 = self._hash_selection_digest(hashes)
        if float(task.timeout_s) < 1:
            raise ValueError("Hashcat task timeout must be at least one second")
        attack_mode = task.inputs.get("attack_mode") or ("mask" if "mask" in task.inputs else "dictionary")
        runtime = min(
            task.inputs["max_runtime_s"],
            int(resolution.manifest.timeout_s),
            int(task.timeout_s),
        )
        job_id = provider_execution_job_id(task)
        if self.store.get(job_id) is not None:
            raise RuntimeError("Hashcat evidence job ID collision")
        self.store.create(job_id)
        if not self.store.set_started(job_id, CAPABILITY_ID, task.target):
            raise RuntimeError("could not start Hashcat evidence job")
        self.store.mark_engine_v2_execution_job(job_id, resolution.manifest)
        started = time.monotonic()
        result_artifact: dict[str, Any] | None = None
        attempt_id = getattr(task, "_attempt_id", None)
        context = self.store.workflow_attempt_context(attempt_id)
        if (
            not isinstance(context, dict)
            or context.get("attempt_id") != attempt_id
            or context.get("capability_id") != CAPABILITY_ID
            or context.get("target") != task.target
            or not context.get("task_id")
            or not context.get("plan_id")
        ):
            self.store.set_failed(job_id, "Hashcat requires an exact active workflow attempt context")
            raise PermissionError("Hashcat requires an exact active workflow attempt context")
        if job_id != attempt_id:
            self.store.set_failed(job_id, "Hashcat execution job does not match active attempt identity")
            raise PermissionError("Hashcat execution job does not match active attempt identity")
        hashcat_exit_code = 0
        try:
            tmpfs_root = _require_private_tmpfs()
            with tempfile.TemporaryDirectory(prefix="whaxon-hashcat-", dir=tmpfs_root) as temp_name:
                work = Path(temp_name)
                _verify_private_scratch(work, tmpfs_root)
                hash_file = work / "hashes.ntlm"
                hash_file.write_text(
                    "\n".join(item["nt_hash"] for item in hashes) + "\n",
                    encoding="ascii",
                )
                os.chmod(hash_file, 0o400)
                wordlist_infos: list[dict[str, Any]] = []
                wordlist_files: list[Path] = []
                for index, list_id in enumerate((task.inputs.get("wordlist_id"), task.inputs.get("wordlist_id2"))):
                    if list_id is None:
                        continue
                    wordlist_file = work / f"wordlist-{index + 1}.txt"
                    wordlist_files.append(wordlist_file)
                    wordlist_infos.append(_copy_registered_wordlist(list_id, wordlist_file))
                wordlist_info = wordlist_infos[0] if wordlist_infos else {}
                rule_infos: list[dict[str, Any]] = []
                rule_files: dict[str, Path] = {}
                for rule_id in ("rule_id", "rule_left_id", "rule_right_id"):
                    configured_id = task.inputs.get(rule_id)
                    if configured_id is None:
                        continue
                    path = work / f"{rule_id}.rule"
                    rule_files[rule_id] = path
                    rule_infos.append(_copy_registered_rule(configured_id, path))
                outfile = work / "cracked.txt"
                binary = shutil.which("hashcat")
                if not binary:
                    raise RuntimeError("Hashcat binary is not installed")
                env = {
                    "PATH": os.defpath,
                    "LANG": os.environ.get("LANG", "C.UTF-8"),
                    "HOME": str(work),
                    "TMPDIR": str(work),
                    "TMP": str(work),
                    "TEMP": str(work),
                }
                command = [
                    binary, "-m", "1000", "-a", _HASHCAT_ATTACK_MODES[attack_mode],
                    "--quiet", "--potfile-disable", "--restore-disable",
                    "--workload-profile", "1",
                    f"--runtime={runtime}",
                    "--outfile-format=1",
                    "--outfile", str(outfile),
                ]
                if "rule_id" in rule_files:
                    command.extend(["-r", str(rule_files["rule_id"])])
                if "rule_left_id" in rule_files:
                    command.extend(["--rule-left", str(rule_files["rule_left_id"])])
                if "rule_right_id" in rule_files:
                    command.extend(["--rule-right", str(rule_files["rule_right_id"])])
                command.append(str(hash_file))
                if attack_mode in {"dictionary", "combinator"}:
                    command.extend(str(path) for path in wordlist_files)
                elif attack_mode == "mask":
                    command.append(_validate_mask(task.inputs["mask"]))
                elif attack_mode == "hybrid_suffix":
                    command.extend((str(wordlist_files[0]), _validate_mask(task.inputs["mask"])))
                elif attack_mode == "hybrid_prefix":
                    command.extend((_validate_mask(task.inputs["mask"]), str(wordlist_files[0])))
                current_hashes = self._selected_hashes(task)
                if self._hash_selection_digest(current_hashes) != source_hashes_sha256:
                    raise RuntimeError("selected source job changed before Hashcat dispatch")
                self.scope.load()
                scope_decision = self.scope.check_for_execution(task.target)
                if not getattr(scope_decision, "allowed", False):
                    raise PermissionError("selected hash source target is no longer in scope")
                process = await asyncio.create_subprocess_exec(
                    *command,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=str(work),
                    env=env,
                    start_new_session=(os.name == "posix"),
                )
                try:
                    stdout, stderr = await asyncio.wait_for(
                        process.communicate(),
                    timeout=min(float(task.timeout_s), runtime + 5.0),
                    )
                except asyncio.TimeoutError:
                    await self._stop_process(process)
                    raise TimeoutError(f"Hashcat exceeded {runtime} seconds")
                except asyncio.CancelledError:
                    await asyncio.shield(self._stop_process(process))
                    raise
                del stdout, stderr
                hashcat_exit_code = int(process.returncode or 0)
                if hashcat_exit_code not in (0, 2):
                    raise RuntimeError(f"Hashcat exited with status {hashcat_exit_code}")
                found_by_hash = {item["nt_hash"]: item for item in hashes}
                cracked: list[dict[str, str]] = []
                if outfile.exists():
                    for line in outfile.read_text(encoding="utf-8", errors="replace").splitlines():
                        digest, sep, password = line.partition(":")
                        record = found_by_hash.get(digest.lower()) if sep else None
                        if record is not None:
                            cracked.append({
                                **record,
                                "password": password,
                            })
                if cracked:
                    payload = "".join(
                        json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n"
                        for item in cracked
                    ).encode("utf-8")
                    vault = SensitiveEvidenceVault(
                        Path(self.store.path).parent / "sensitive-artifacts",
                    )
                    result_artifact = vault.store(
                        payload,
                        job_id=job_id,
                        plan_id=context["plan_id"],
                        task_id=context["task_id"],
                        attempt_id=attempt_id,
                        target=context["target"],
                        purpose="hashcat_recovered_credentials",
                        provider_id=PROVIDER_ID,
                        provider_version=PROVIDER_VERSION,
                        manifest_fingerprint=resolution.manifest.fingerprint,
                    )
                    self.store.add_evidence(
                        job_id, "sensitive_credential_material",
                        "Hashcat encrypted recovery artifact",
                        path=result_artifact["path"],
                        note=(
                            f"artifact_id={result_artifact['artifact_id']}; "
                            f"algorithm={result_artifact['algorithm']}; "
                            f"key_id={result_artifact['key_id']}; "
                            f"envelope_sha256={result_artifact['envelope_sha256']}; "
                            f"ciphertext_sha256={result_artifact['ciphertext_sha256']}; "
                            f"attempt_id={attempt_id}; "
                            f'task_key={context["task_key"]}; '
                            f"source_hashes_sha256={source_hashes_sha256}; "
                            f"attack_mode={attack_mode}; "
                            f"wordlist_sha256s={','.join(item['sha256'] for item in wordlist_infos)}; "
                            f"rule_sha256s={','.join(item['sha256'] for item in rule_infos)}; "
                            "task-bound encrypted evidence; plaintext is not in job output"
                        ),
                    )
                findings: list[Finding] = []
                for item in cracked:
                    findings.append(Finding(
                        kind="hashcat_crack",
                        severity="critical",
                        source="hashcat",
                        data={
                            "nt_hash": item["nt_hash"],
                            "user": item["user"],
                            "uid": item["uid"],
                            "password_recovered": True,
                            "password_artifact_id": (
                                result_artifact["artifact_id"] if result_artifact else ""
                            ),
                        },
                        raw_line=f"Hashcat recovered a password for {item['user'] or 'an account'}; plaintext is stored only in a sensitive artifact.",
                        remediation="Rotate the recovered account credential and review authentication activity.",
                        impact="An NTLM password was recovered from the explicitly selected evidence source.",
                        cvss=9.8,
                        cwe="CWE-521",
                    ))
                if not findings:
                    findings.append(Finding(
                        kind="hashcat_complete",
                        severity="info",
                        source="hashcat",
                        data={
                            "hash_count": len(hashes),
                            "cracked_count": 0,
                            "attack_mode": attack_mode,
                            "wordlist_sha256": wordlist_info.get("sha256", ""),
                            "wordlist_sha256s": [item["sha256"] for item in wordlist_infos],
                            "rule_sha256s": [item["sha256"] for item in rule_infos],
                            "wordlist_sha256s": [item["sha256"] for item in wordlist_infos],
                        },
                        raw_line=f"Hashcat completed with no recovery among {len(hashes)} selected NTLM hashes.",
                    ))
                for sequence, finding in enumerate(findings):
                    self.store.append_finding(job_id, finding, sequence)
                self.store.append_line(
                    job_id, "stdout",
                    f"Hashcat completed: {len(hashes)} selected hashes; {len(cracked)} recovered; plaintext is held only in an encrypted sensitive artifact.",
                )
                duration_s = time.monotonic() - started
                if not self.store.set_finished(job_id, hashcat_exit_code, duration_s):
                    raise RuntimeError("could not finish Hashcat evidence job")
                if not self.store.seal_engine_v2_provider_result(job_id):
                    raise RuntimeError("could not seal complete Hashcat result")
        except asyncio.CancelledError:
            self.store.set_failed(job_id, "Hashcat task cancelled; process group terminated")
            raise
        except Exception as exc:
            self.store.set_failed(
                job_id, f"Hashcat task failed: {type(exc).__name__}: {exc}",
            )
            raise
        return {
            "job_id": job_id,
            "source_job_id": task.inputs["source_job_id"],
            "source_hashes_sha256": source_hashes_sha256,
            "target": task.target,
            "hash_count": len(hashes),
            "cracked_count": len(cracked),
            "attack_mode": attack_mode,
            "wordlist_id": task.inputs.get("wordlist_id", ""),
            "wordlist_id2": task.inputs.get("wordlist_id2", ""),
            "wordlist_sha256": wordlist_info.get("sha256", ""),
            "wordlist_sha256s": [item["sha256"] for item in wordlist_infos],
            "rule_ids": [task.inputs[key] for key in ("rule_id", "rule_left_id", "rule_right_id") if key in task.inputs],
            "rule_sha256s": [item["sha256"] for item in rule_infos],
            "wordlist_size_bytes": wordlist_info.get("size_bytes", 0),
            "sensitive_artifact": result_artifact,
            "exit_code": hashcat_exit_code,
            "duration_s": duration_s,
            "findings": self.store.get_findings(job_id),
            "provider_id": PROVIDER_ID,
            "provider_version": PROVIDER_VERSION,
            "manifest_fingerprint": resolution.manifest.fingerprint,
            "registry_digest": resolution.registry_digest,
            "transport": "local_process",
        }

    def inventory(self) -> list[dict[str, Any]]:
        installed = shutil.which("hashcat") is not None
        wordlists = sorted(
            wordlist_id for wordlist_id in _wordlist_mapping()
            if _wordlist_is_ready(wordlist_id)
        )
        rules = sorted(rule_id for rule_id in _rule_mapping() if _rule_is_ready(rule_id))
        ready = installed
        return [{
            "capability_id": CAPABILITY_ID,
            "catalog_tool_id": "hashcat",
            "provider_id": PROVIDER_ID,
            "provider_version": PROVIDER_VERSION,
            "manifest_fingerprint": self.manifest.fingerprint,
            "transport": "local_process",
            "target_types": list(self.manifest.target_types),
            "registry_digest": self.registry.digest,
            "registered": True,
            "installed": installed,
            "executable": installed,
            "readiness": "installed" if ready else "registered",
            "reason": (
                "supports_typed_ntlm_dictionary_combinator_mask_hybrid_attacks"
                if ready else "hashcat_binary_missing"
            ),
            "supported_attack_modes": sorted(_HASHCAT_ATTACK_MODES),
            "registered_wordlist_ids": wordlists,
            "registered_rule_ids": rules,
            "authorization_required": True,
            "smoke_tested": False,
            "lab_validated": False,
            "end_to_end_verified": False,
            "qualification_status": "not_qualified",
            "readiness_basis": "binary_and_operator_registered_wordlist_presence_only",
        }]
