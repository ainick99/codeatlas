"""Shared helpers for the analysis tests.

- Builders for the adversarial archive corpus (PRD AC-6): every archive is built in memory by the
  tests and written to a temporary directory; none is committed to the repository.
- Golden files (PRD AC-7): expected results live next to the fixtures as readable JSON. Run the
  tests with ``CODEATLAS_UPDATE_GOLDEN=1`` to rewrite them after a deliberate change, then review
  the diff line by line before committing it.
"""

import io
import json
import os
import struct
import warnings
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
UPDATE_GOLDEN = os.environ.get("CODEATLAS_UPDATE_GOLDEN") == "1"


def check_golden(path: Path, actual: Any) -> None:
    rendered = json.dumps(actual, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if UPDATE_GOLDEN:
        path.write_text(rendered, encoding="utf-8", newline="\n")
        return
    assert path.is_file(), (
        f"{path.name} is missing: run with CODEATLAS_UPDATE_GOLDEN=1, then review"
    )
    assert json.loads(path.read_text(encoding="utf-8")) == json.loads(rendered)


def compact(value: Any) -> Any:
    """Drop empty and false fields so golden files show what matters."""
    if isinstance(value, dict):
        return {
            key: compact(item)
            for key, item in value.items()
            if item is not None and item is not False and item != [] and item != ()
        }
    if isinstance(value, list | tuple):
        return [compact(item) for item in value]
    return value


def zip_directory(root: Path, extra: dict[str, bytes] | None = None) -> bytes:
    """A fixture folder as a ZIP archive (sorted, fixed timestamps), plus extra entries for
    content that can't be committed, such as folders the repository's .gitignore excludes."""
    files = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }
    files.update(extra or {})
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, files[name])
    return buffer.getvalue()


UNIX = 3
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


@dataclass(frozen=True)
class ZipEntry:
    name: str
    data: bytes = b""
    method: int = zipfile.ZIP_DEFLATED
    mode: int | None = None  # Unix mode bits, for links and devices


class ZipKit:
    """Builds and damages ZIP archives byte by byte."""

    Entry = ZipEntry

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    @staticmethod
    def build(entries: list[ZipEntry]) -> bytes:
        buffer = io.BytesIO()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # duplicate names are part of the corpus
            with zipfile.ZipFile(buffer, "w") as archive:
                for entry in entries:
                    info = zipfile.ZipInfo(entry.name, date_time=FIXED_TIME)
                    info.compress_type = entry.method
                    if entry.mode is not None:
                        info.create_system = UNIX
                        info.external_attr = entry.mode << 16
                    archive.writestr(info, entry.data)
        return buffer.getvalue()

    @staticmethod
    def records(data: bytes) -> list[int]:
        """Offsets of the central-directory records."""
        end = data.rfind(b"PK\x05\x06")
        count, _size, offset = struct.unpack_from("<HLL", data, end + 10)
        positions = []
        position = offset
        for _ in range(count):
            positions.append(position)
            name, extra, comment = struct.unpack_from("<3H", data, position + 28)
            position += 46 + name + extra + comment
        return positions

    @staticmethod
    def patch(data: bytes, offset: int, layout: str, *values: int) -> bytes:
        buffer = bytearray(data)
        struct.pack_into(layout, buffer, offset, *values)
        return bytes(buffer)

    def write(self, data: bytes, name: str = "upload.zip") -> Path:
        path = self.directory / name
        path.write_bytes(data)
        return path


@pytest.fixture
def zips(tmp_path: Path) -> ZipKit:
    return ZipKit(tmp_path)


class GoldenKit:
    """The golden-file helpers, as a fixture (tests can't import conftest)."""

    fixtures = FIXTURES
    check = staticmethod(check_golden)
    compact = staticmethod(compact)
    zip_directory = staticmethod(zip_directory)


@pytest.fixture
def golden() -> type[GoldenKit]:
    return GoldenKit
