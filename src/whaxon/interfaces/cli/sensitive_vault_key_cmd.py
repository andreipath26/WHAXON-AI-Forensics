"""Create an operator-managed sensitive-evidence vault key without displaying it."""
from __future__ import annotations

import os
import secrets
import stat
import sys
from pathlib import Path


def main(args: list[str] | None = None) -> int:
    args = list(args or [])
    if not args or args[0] in ("-h", "--help"):
        print("Usage: whaxon sensitive-vault-key create PATH")
        print("       whaxon sensitive-vault-key rotate DATABASE OLD_KEY NEW_KEY")
        print("Creates a key, or transactionally re-encrypts classified database cells and evidence artifacts under a new key.")
        return 0
    if args[0] == "rotate":
        if len(args) != 4:
            print("Usage: whaxon sensitive-vault-key rotate DATABASE OLD_KEY NEW_KEY", file=sys.stderr)
            return 2
        try:
            from whaxon.core.sensitive_rekey import rotate_sensitive_key
            result = rotate_sensitive_key(args[1], args[2], args[3])
        except Exception as exc:
            print(f"sensitive database key rotation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        print(f"Re-encrypted {result['cells_reencrypted']} classified cells.")
        print(f"Database key ID changed from {result['old_key_id']} to {result['new_key_id']}.")
        print(f"Artifacts rotated or recovered: {result.get('artifacts_rotated_or_resumed', 0)}.")
        return 0
    if len(args) != 2 or args[0] != "create":
        print("Usage: whaxon sensitive-vault-key create PATH", file=sys.stderr)
        print("       whaxon sensitive-vault-key rotate DATABASE OLD_KEY NEW_KEY", file=sys.stderr)
        return 2

    path = Path(args[1]).absolute()
    parent = path.parent
    try:
        resolved_parent = parent.resolve(strict=True)
        parent_stat = parent.lstat()
    except OSError as exc:
        print(f"cannot access key parent directory: {exc}", file=sys.stderr)
        return 1
    if resolved_parent != parent or not stat.S_ISDIR(parent_stat.st_mode):
        print("key parent must be an existing real directory with no symlink components", file=sys.stderr)
        return 1
    if parent_stat.st_uid != os.geteuid() or stat.S_IMODE(parent_stat.st_mode) & 0o022:
        print("key parent must be owned by this account and not group/world writable", file=sys.stderr)
        return 1

    directory_fd = -1
    descriptor = -1
    created = False
    key = bytearray(secrets.token_bytes(32))
    try:
        directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        directory_flags |= getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        directory_fd = os.open(parent, directory_flags)
        opened_parent = os.fstat(directory_fd)
        if (opened_parent.st_dev, opened_parent.st_ino) != (parent_stat.st_dev, parent_stat.st_ino):
            raise OSError("key parent directory changed during validation")
        if (
            not stat.S_ISDIR(opened_parent.st_mode)
            or opened_parent.st_uid != os.geteuid()
            or stat.S_IMODE(opened_parent.st_mode) & 0o022
        ):
            raise OSError("key parent directory ownership or permissions changed")

        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        flags |= getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path.name, flags, 0o600, dir_fd=directory_fd)
        created = True
        os.fchmod(descriptor, 0o600)
        view = memoryview(key)
        written = 0
        while written < len(view):
            count = os.write(descriptor, view[written:])
            if count <= 0:
                raise OSError("short write while creating vault key")
            written += count
        os.fsync(descriptor)
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_size != 32
        ):
            raise OSError("created key file did not retain required owner-only properties")
        os.close(descriptor)
        descriptor = -1
        os.fsync(directory_fd)
    except FileExistsError:
        print("refusing to replace an existing key file", file=sys.stderr)
        return 1
    except OSError as exc:
        if descriptor >= 0:
            os.close(descriptor)
            descriptor = -1
        if created and directory_fd >= 0:
            try:
                os.unlink(path.name, dir_fd=directory_fd)
            except OSError:
                pass
        print(f"key creation failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        if directory_fd >= 0:
            os.close(directory_fd)
        for index in range(len(key)):
            key[index] = 0

    print(f"Created owner-only sensitive-evidence key at {path}. Key material was not displayed.")
    return 0
