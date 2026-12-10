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
        print("Creates a new owner-only 32-byte key; an existing path is never replaced.")
        return 0
    if len(args) != 2 or args[0] != "create":
        print("Usage: whaxon sensitive-vault-key create PATH", file=sys.stderr)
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

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = -1
    created = False
    key = bytearray(secrets.token_bytes(32))
    try:
        descriptor = os.open(path, flags, 0o600)
        created = True
        os.fchmod(descriptor, 0o600)
        view = memoryview(key)
        written = 0
        while written < len(view):
            written += os.write(descriptor, view[written:])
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
        directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except FileExistsError:
        print("refusing to replace an existing key file", file=sys.stderr)
        return 1
    except OSError as exc:
        if descriptor >= 0:
            os.close(descriptor)
            descriptor = -1
        if created:
            try:
                os.unlink(path)
            except OSError:
                pass
        print(f"key creation failed: {exc}", file=sys.stderr)
        return 1
    finally:
        for index in range(len(key)):
            key[index] = 0

    print(f"Created owner-only sensitive-evidence key at {path}. Key material was not displayed.")
    return 0
