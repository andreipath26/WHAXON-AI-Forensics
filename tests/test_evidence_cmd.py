"""Local evidence import must preserve attachments and fail closed on errors."""

import os
from pathlib import Path

import pytest

from whaxon.core import Core
from whaxon.core.evidence_attachments import store_evidence_attachment
from whaxon.interfaces.cli import evidence_cmd


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    root = tmp_path / "data"
    core = Core(data_dir=root)
    core.store.create("job-1")
    monkeypatch.setattr(evidence_cmd, "Core", lambda data_dir: core)
    return root, core.store


def _import(root, source, *, job_id="job-1", note=None):
    args = [job_id, "--data", str(root), "--add", str(source)]
    if note:
        args.extend(["--note", note])
    evidence_cmd.main(args)


def test_shared_attachment_service_creates_private_unique_copy(data_dir, tmp_path):
    root, _store = data_dir
    source = tmp_path / "proof.txt"
    source.write_bytes(b"shared service proof")

    first = store_evidence_attachment(root, "job-1", source)
    second = store_evidence_attachment(root, "job-1", source)

    assert first != second
    assert first.read_bytes() == second.read_bytes() == b"shared service proof"
    if os.name == "posix":
        assert first.stat().st_mode & 0o077 == 0
        assert second.stat().st_mode & 0o077 == 0


def test_same_basename_imports_preserve_distinct_files(data_dir, tmp_path):
    root, store = data_dir
    first = tmp_path / "first" / "proof.txt"
    second = tmp_path / "second" / "proof.txt"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_bytes(b"first proof")
    second.write_bytes(b"second proof")
    _import(root, first, note="first")
    _import(root, second, note="second")
    records = store.list_evidence("job-1")
    assert len(records) == 2
    assert records[0]["path"] != records[1]["path"]
    assert [row["name"] for row in records] == ["proof.txt", "proof.txt"]
    assert [row["note"] for row in records] == ["first", "second"]
    paths = [root / row["path"] for row in records]
    assert all(path.parent == root / "evidence" / "job-1" for path in paths)
    assert [path.read_bytes() for path in paths] == [b"first proof", b"second proof"]
    if os.name == "posix":
        assert all(path.stat().st_mode & 0o077 == 0 for path in paths)


@pytest.mark.parametrize("subdir", [Path("evidence"), Path("evidence/job-1")])
def test_symlinked_destination_directory_is_rejected(data_dir, tmp_path, subdir):
    root, store = data_dir
    outside = tmp_path / "outside"
    outside.mkdir()
    link = root / subdir
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks unavailable")
    original = tmp_path / "proof.txt"
    original.write_bytes(b"test proof")
    with pytest.raises(SystemExit) as exc:
        _import(root, original)
    assert exc.value.code != 0
    assert not list(outside.iterdir())
    assert store.list_evidence("job-1") == []


def test_unsafe_job_id_cannot_escape_workspace(data_dir, tmp_path):
    root, store = data_dir
    job = "../../outside"
    store.create(job)
    source = tmp_path / "proof.txt"
    source.write_bytes(b"test proof")
    with pytest.raises(SystemExit) as exc:
        _import(root, source, job_id=job)
    assert exc.value.code != 0
    assert not (tmp_path / "outside").exists()
    assert store.list_evidence(job) == []


@pytest.mark.parametrize("missing", [False, True])
def test_invalid_source_does_not_silently_record_note(data_dir, tmp_path, missing):
    root, store = data_dir
    source = tmp_path / "source"
    if not missing:
        source.mkdir()
    with pytest.raises(SystemExit) as exc:
        _import(root, source, note="do not record this alone")
    assert exc.value.code != 0
    assert store.list_evidence("job-1") == []
    assert not list((root / "evidence" / "job-1").iterdir())


def test_failed_metadata_write_removes_only_new_attachment(data_dir, tmp_path, monkeypatch):
    root, store = data_dir
    source = tmp_path / "proof.txt"
    source.write_bytes(b"keep me")
    _import(root, source)
    previous = root / store.list_evidence("job-1")[0]["path"]

    def fail(*args, **kwargs):
        raise RuntimeError("fixture insertion failure")

    monkeypatch.setattr(store, "add_evidence", fail)
    source.write_bytes(b"never persisted")
    with pytest.raises(SystemExit) as exc:
        _import(root, source)
    assert exc.value.code != 0
    assert previous.read_bytes() == b"keep me"
    assert list(previous.parent.iterdir()) == [previous]
    assert len(store.list_evidence("job-1")) == 1


def test_source_changed_during_copy_is_not_registered(data_dir, tmp_path, monkeypatch):
    root, store = data_dir
    source = tmp_path / "proof.txt"
    source.write_bytes(b"first proof")
    copy = evidence_cmd.shutil.copyfileobj

    def modify_during_copy(src, dest):
        copy(src, dest)
        with source.open("ab") as changed:
            changed.write(b"later content")

    monkeypatch.setattr(evidence_cmd.shutil, "copyfileobj", modify_during_copy)
    with pytest.raises(SystemExit) as exc:
        _import(root, source)
    assert exc.value.code != 0
    assert store.list_evidence("job-1") == []
    assert not list((root / "evidence" / "job-1").iterdir())


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO not supported")
def test_fifo_source_rejected_without_blocking(data_dir, tmp_path):
    root, store = data_dir
    source = tmp_path / "fifo"
    os.mkfifo(source)
    with pytest.raises(SystemExit) as exc:
        _import(root, source)
    assert exc.value.code != 0
    assert store.list_evidence("job-1") == []
