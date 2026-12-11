"""Builders for the adversarial archive corpus (PRD AC-6). Every archive is built in memory by the
tests and written to a temporary directory; none is committed to the repository."""

import io
import struct
import warnings
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest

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
