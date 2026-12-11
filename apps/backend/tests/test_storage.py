"""Blob keys and scratch directories (ADR-0012; threat model T-DATA-3, AC-6)."""

import os
import uuid
from pathlib import Path

import pytest

from codeatlas.storage.blobs import BlobNotFoundError, LocalFilesystemBlobStore, upload_key
from codeatlas.storage.scratch import scratch_directory, sweep_stale

ORG = uuid.uuid7()


@pytest.mark.parametrize(
    "key",
    [
        "../etc/passwd",
        "/etc/passwd",
        "orgs/not-a-uuid/uploads/x.zip",
        f"orgs/{ORG}/uploads/../../escape.zip",
        f"orgs/{ORG}/uploads/{uuid.uuid4()}.ZIP",
        f"orgs/{ORG}/blobs/{'a' * 63}",
        f"orgs/{ORG}/other/{uuid.uuid4()}.zip",
        f"orgs\\{ORG}\\uploads\\{uuid.uuid4()}.zip",
    ],
)
def test_keys_not_built_from_ids_are_refused_before_touching_disk(tmp_path: Path, key: str) -> None:
    store = LocalFilesystemBlobStore(tmp_path)

    with pytest.raises(ValueError, match="not a valid blob key"):
        store.exists(key)
    assert list(tmp_path.iterdir()) == []


def test_blobs_round_trip_and_deletes_are_idempotent(tmp_path: Path) -> None:
    store = LocalFilesystemBlobStore(tmp_path / "blobs")
    key = upload_key(ORG, uuid.uuid7())
    source = tmp_path / "upload.zip"
    source.write_bytes(b"archive bytes")
    copy = tmp_path / "copy.zip"

    store.put_file(key, source)
    store.copy_to(key, copy)
    store.delete(key)
    store.delete(key)

    assert copy.read_bytes() == b"archive bytes"
    assert not store.exists(key)
    with pytest.raises(BlobNotFoundError):
        store.copy_to(key, copy)
    assert not [p for p in (tmp_path / "blobs").rglob("*") if p.name.endswith(".tmp")]


def test_scratch_directories_are_removed_after_use_and_swept_after_crashes(
    tmp_path: Path,
) -> None:
    with scratch_directory(tmp_path, "upload-") as scratch:
        (scratch / "upload.zip").write_bytes(b"x")
    stale = tmp_path / "analysis-crashed"
    fresh = tmp_path / "upload-in-use"
    unrelated = tmp_path / "keep-me"
    for path in (stale, fresh, unrelated):
        path.mkdir()
    os.utime(stale, (0, 0))
    os.utime(unrelated, (0, 0))

    removed = sweep_stale(tmp_path, older_than_seconds=3600)

    assert not scratch.exists()
    assert removed == 1
    assert (stale.exists(), fresh.exists(), unrelated.exists()) == (False, True, True)
    with (
        pytest.raises(ValueError, match="unknown scratch prefix"),
        scratch_directory(tmp_path, "../x"),
    ):
        pass
