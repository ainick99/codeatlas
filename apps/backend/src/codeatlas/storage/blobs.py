"""Blob storage (ADR-0012).

Keys are built from server-side identifiers only and must match a strict pattern before anything
touches storage, so no user input can choose a location. In development the store is a directory
in the repository (``.data/blobs``), shared by the API and worker containers through the bind
mount. The S3 implementation arrives with deployment (Milestone 13).
"""

import re
import shutil
import uuid
from pathlib import Path
from typing import Protocol

from codeatlas.core.config import Settings

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
KEY_PATTERN = re.compile(rf"orgs/{_UUID}/(uploads/{_UUID}\.zip|blobs/[0-9a-f]{{64}})")


class BlobNotFoundError(Exception):
    pass


def upload_key(organization_id: uuid.UUID, upload_id: uuid.UUID) -> str:
    return f"orgs/{organization_id}/uploads/{upload_id}.zip"


def content_key(organization_id: uuid.UUID, sha256: str) -> str:
    """A file's content, once per workspace (threat model T-TEN-4)."""
    return f"orgs/{organization_id}/blobs/{sha256}"


class BlobStore(Protocol):
    def put_file(self, key: str, source: Path) -> None: ...

    def copy_to(self, key: str, destination: Path) -> None:
        """Copy a blob into a local file; BlobNotFoundError when it doesn't exist."""
        ...

    def delete(self, key: str) -> None:
        """Remove a blob; nothing happens when it's already gone."""
        ...

    def exists(self, key: str) -> bool: ...

    def read_bytes(self, key: str, limit: int) -> bytes:
        """A small blob's bytes; BlobNotFoundError when it doesn't exist, ValueError when it's
        larger than ``limit``."""
        ...


class LocalFilesystemBlobStore:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    @classmethod
    def from_settings(cls, settings: Settings) -> LocalFilesystemBlobStore:
        return cls(settings.blob_store_root)

    @property
    def root(self) -> Path:
        return self._root

    def _path(self, key: str) -> Path:
        if not KEY_PATTERN.fullmatch(key):
            msg = "not a valid blob key"
            raise ValueError(msg)
        return self._root.joinpath(*key.split("/"))

    def put_file(self, key: str, source: Path) -> None:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            shutil.copyfile(source, temporary)
            temporary.replace(target)  # readers never see a partly written blob
        finally:
            temporary.unlink(missing_ok=True)

    def copy_to(self, key: str, destination: Path) -> None:
        try:
            shutil.copyfile(self._path(key), destination)
        except FileNotFoundError as exc:
            raise BlobNotFoundError(key) from exc

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def read_bytes(self, key: str, limit: int) -> bytes:
        try:
            with self._path(key).open("rb") as handle:
                data = handle.read(limit + 1)
        except FileNotFoundError as exc:
            raise BlobNotFoundError(key) from exc
        if len(data) > limit:
            msg = "the blob is larger than expected"
            raise ValueError(msg)
        return data
