"""Safe reading of untrusted ZIP archives (ADR-0010; limits in PRD §9).

Two lines of defense share this module:

- ``prevalidate`` is the API's cheap first line. It reads the end-of-central-directory records
  itself and enforces the entry-count and directory-size limits *before* ``zipfile`` builds one
  ``ZipInfo`` per entry, then checks every entry's name, flags, compression method, declared sizes
  and position. Only archives that pass are stored.
- ``read_archive`` is the sandbox's authoritative second line. It repeats those checks, then reads
  every regular entry into memory with bounded reads, counting the bytes it actually gets, because
  headers can lie. It never creates a file, let alone one named by the archive.

Nothing here opens nested archives, follows links or executes anything. Error messages name
entries by their position, never by their (untrusted) name.
"""

import hashlib
import stat
import struct
import unicodedata
import zipfile
import zlib
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields, replace
from enum import StrEnum
from pathlib import Path
from typing import BinaryIO

MIB = 1024 * 1024


class ArchiveError(StrEnum):
    """Rejection codes: the whole archive is refused (PRD §9)."""

    INVALID = "archive_invalid"
    TOO_MANY_ENTRIES = "archive_too_many_entries"
    DIRECTORY_TOO_LARGE = "archive_directory_too_large"
    TOO_LARGE_UNCOMPRESSED = "archive_too_large_uncompressed"
    SUSPICIOUS_RATIO = "archive_suspicious_ratio"
    UNSAFE_PATH = "archive_unsafe_path"
    DUPLICATE_ENTRY = "archive_duplicate_entry"
    ENCRYPTED = "archive_encrypted"
    UNSUPPORTED_COMPRESSION = "archive_unsupported_compression"


class EntryDiagnostic(StrEnum):
    """Entry-level outcomes: the entry is listed, but its content isn't used."""

    FILE_TOO_LARGE = "file_too_large"
    NOT_REGULAR_FILE = "entry_not_regular_file"


class ArchiveRejectedError(Exception):
    def __init__(self, code: ArchiveError, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class ArchiveLimits:
    max_entries: int = 20_000
    max_directory_bytes: int = 16 * MIB
    max_total_bytes: int = 512 * MIB
    max_entry_bytes: int = 32 * MIB
    max_ratio: int = 200
    ratio_min_entry_bytes: int = 1 * MIB
    max_path_length: int = 512
    max_path_depth: int = 64
    max_segment_length: int = 255
    # 1: drop a single top-level folder that holds every entry, as in GitHub's archives
    # ("owner-repo-sha/..."), so paths match the repository and stay the same across commits.
    strip_single_root: int = 0

    def to_dict(self) -> dict[str, int]:
        return asdict(self)

    @classmethod
    def from_dict(cls, values: Mapping[str, object]) -> ArchiveLimits:
        known = {field.name for field in fields(cls)}
        if set(values) - known:
            msg = f"unknown archive limits: {sorted(set(values) - known)}"
            raise ValueError(msg)
        checked: dict[str, int] = {}
        for name, value in values.items():
            if name == "strip_single_root":
                if value not in (0, 1) or type(value) is not int:
                    raise ValueError("archive limit strip_single_root must be 0 or 1")
                checked[name] = value
                continue
            if type(value) is not int or value < 1:
                msg = f"archive limit {name} must be a positive integer"
                raise ValueError(msg)
            checked[name] = value
        return cls(**checked)


class EntryKind(StrEnum):
    FILE = "file"
    DIRECTORY = "directory"
    SPECIAL = "special"  # symbolic links, devices, pipes, sockets: never created or followed


@dataclass(frozen=True, slots=True)
class CheckedEntry:
    index: int  # 1-based position in the central directory, for messages
    path: str  # validated logical path, without a trailing slash
    kind: EntryKind
    info: zipfile.ZipInfo


@dataclass(frozen=True, slots=True)
class ArchiveSummary:
    entries: int
    files: int
    directories: int
    declared_bytes: int


@dataclass(frozen=True, slots=True)
class FileRecord:
    path: str
    size: int  # bytes actually read; the declared size when the entry wasn't read
    sha256: str | None
    diagnostic: EntryDiagnostic | None


@dataclass(frozen=True, slots=True)
class Inventory:
    files: list[FileRecord]  # sorted by path
    directories: int
    total_bytes: int  # decompressed bytes actually read


type ProgressCallback = Callable[[int, int], None]
type FileCallback = Callable[[FileRecord, bytes | None], None]

# ---------------------------------------------------------------- end-of-central-directory records

_LOCAL_HEADER_SIGNATURE = b"PK\x03\x04"
_DIRECTORY_SIGNATURE = b"PK\x01\x02"
_DIRECTORY_RECORD = 46  # fixed part of a central-directory record
_END_SIGNATURE = b"PK\x05\x06"
_END = struct.Struct("<4s4H2LH")  # 22 bytes
_ZIP64_LOCATOR_SIGNATURE = b"PK\x06\x07"
_ZIP64_LOCATOR = struct.Struct("<4sLQL")  # 20 bytes
_ZIP64_END_SIGNATURE = b"PK\x06\x06"
_ZIP64_END = struct.Struct("<4sQ2H2L4Q")  # 56 bytes, the size zipfile reads
_MAX_COMMENT = 0xFFFF
_LOCAL_HEADER_MIN = 30
_ENCRYPTED_FLAGS = 0x0001 | 0x0040  # traditional and strong encryption
_ALLOWED_METHODS = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_UNIX = 3
_CHUNK = 64 * 1024


@dataclass(frozen=True, slots=True)
class _Directory:
    entries: int
    size: int
    offset: int


def _invalid(message: str) -> ArchiveRejectedError:
    return ArchiveRejectedError(ArchiveError.INVALID, message)


def _end_record_position(tail: bytes) -> int:
    """Position of the end record in ``tail``, chosen exactly as ``zipfile`` chooses it (the last
    signature), so both read the same directory; refused unless its comment ends the file."""
    position = tail.rfind(_END_SIGNATURE)
    if position < 0 or position + _END.size > len(tail):
        raise _invalid("The archive is truncated or corrupt.")
    (comment_length,) = struct.unpack_from("<H", tail, position + 20)
    if position + _END.size + comment_length != len(tail):
        raise _invalid("The archive is truncated or corrupt.")
    return position


def _zip64_end_record(handle: BinaryIO, end_offset: int) -> tuple[int, int, int, int]:
    """Entry count, directory size and offset from the ZIP64 records, and where they begin."""
    locator_offset = end_offset - _ZIP64_LOCATOR.size
    record_offset = locator_offset - _ZIP64_END.size
    if record_offset < 0:
        raise _invalid("The archive's ZIP64 records are missing.")
    handle.seek(locator_offset)
    signature, disk, declared_offset, disks = _ZIP64_LOCATOR.unpack(
        handle.read(_ZIP64_LOCATOR.size)
    )
    if signature != _ZIP64_LOCATOR_SIGNATURE or disk != 0 or disks > 1:
        raise _invalid("The archive's ZIP64 locator is invalid.")
    if declared_offset != record_offset:
        raise _invalid("The archive's ZIP64 records don't line up.")
    handle.seek(record_offset)
    (signature, record_size, _made, _needed, disk, directory_disk, disk_entries, entries, size,
     offset) = _ZIP64_END.unpack(handle.read(_ZIP64_END.size))  # fmt: skip
    if (
        signature != _ZIP64_END_SIGNATURE
        or record_size != _ZIP64_END.size - 12
        or disk != 0
        or directory_disk != 0
        or disk_entries != entries
    ):
        raise _invalid("The archive's ZIP64 end record is invalid.")
    return entries, size, offset, record_offset


def _has_zip64_locator(handle: BinaryIO, end_offset: int) -> bool:
    # zipfile uses the ZIP64 records whenever their locator precedes the end record, so do we.
    if end_offset < _ZIP64_LOCATOR.size:
        return False
    handle.seek(end_offset - _ZIP64_LOCATOR.size)
    return handle.read(4) == _ZIP64_LOCATOR_SIGNATURE


def _read_directory_bounds(handle: BinaryIO, file_size: int, limits: ArchiveLimits) -> _Directory:
    """Entry count and directory size, read and limited before ``zipfile`` parses anything."""
    if file_size < _END.size:
        raise _invalid("The file is too small to be a ZIP archive.")
    handle.seek(0)
    if handle.read(4) not in {_LOCAL_HEADER_SIGNATURE, _END_SIGNATURE}:
        raise _invalid("The file is not a ZIP archive.")
    tail_size = min(file_size, _END.size + _MAX_COMMENT)
    handle.seek(file_size - tail_size)
    tail = handle.read(tail_size)
    position = _end_record_position(tail)
    _, disk, directory_disk, disk_entries, entries, size, offset, _ = _END.unpack_from(
        tail, position
    )
    if disk != 0 or directory_disk != 0 or disk_entries != entries:
        raise _invalid("Multi-part archives aren't supported.")
    directory_end = file_size - tail_size + position
    if _has_zip64_locator(handle, directory_end):
        entries, size, offset, directory_end = _zip64_end_record(handle, directory_end)
    elif entries == 0xFFFF or size == 0xFFFFFFFF or offset == 0xFFFFFFFF:
        raise _invalid("The archive's ZIP64 records are missing.")
    # The limits come first: they are what protects the parser below.
    if entries > limits.max_entries:
        raise ArchiveRejectedError(
            ArchiveError.TOO_MANY_ENTRIES,
            f"The archive has more than {limits.max_entries:,} entries.",
        )
    if size > limits.max_directory_bytes:
        raise ArchiveRejectedError(
            ArchiveError.DIRECTORY_TOO_LARGE,
            f"The archive's directory is larger than {limits.max_directory_bytes // MIB} MiB.",
        )
    # No data before the first entry (as in self-extracting files) and none between parts.
    if offset + size != directory_end:
        raise _invalid("The archive's directory doesn't line up with its end record.")
    return _Directory(entries=entries, size=size, offset=offset)


def _check_directory_records(
    handle: BinaryIO, directory: _Directory, limits: ArchiveLimits
) -> None:
    """Count the directory's records the way ``zipfile`` will walk them. It reads records until
    the directory's bytes run out, whatever the end record claims, so a small claimed count could
    otherwise hide hundreds of thousands of records."""
    handle.seek(directory.offset)
    data = handle.read(directory.size)
    if len(data) != directory.size:
        raise _invalid("The archive is truncated.")
    position = 0
    count = 0
    while position < len(data):
        if (
            position + _DIRECTORY_RECORD > len(data)
            or data[position : position + 4] != _DIRECTORY_SIGNATURE
        ):
            raise _invalid("The archive's directory is corrupt.")
        name, extra, comment = struct.unpack_from("<3H", data, position + 28)
        count += 1
        # zipfile cuts names at a NUL byte, so this is the only place one can still be seen.
        if b"\x00" in data[position + _DIRECTORY_RECORD : position + _DIRECTORY_RECORD + name]:
            raise ArchiveRejectedError(
                ArchiveError.UNSAFE_PATH,
                f"Entry {count} has an unsafe path: it contains control characters.",
            )
        position += _DIRECTORY_RECORD + name + extra + comment
        if count > limits.max_entries:
            raise ArchiveRejectedError(
                ArchiveError.TOO_MANY_ENTRIES,
                f"The archive has more than {limits.max_entries:,} entries.",
            )
    if position != len(data) or count != directory.entries:
        raise _invalid("The archive's directory doesn't match its end record.")


# ---------------------------------------------------------------- entries


def normalize_path(raw: str, index: int, limits: ArchiveLimits) -> str:
    """The validated logical path of an entry, or ARCHIVE_UNSAFE_PATH."""

    def unsafe(reason: str) -> ArchiveRejectedError:
        return ArchiveRejectedError(
            ArchiveError.UNSAFE_PATH, f"Entry {index} has an unsafe path: {reason}."
        )

    name = raw.replace("\\", "/")
    if any(unicodedata.category(char) == "Cc" for char in name):
        raise unsafe("it contains control characters")
    if name.startswith("/"):
        raise unsafe("it is absolute")
    if len(name) >= 2 and name[1] == ":" and name[0].isascii() and name[0].isalpha():
        raise unsafe("it starts with a drive letter")
    path = name.removesuffix("/")
    if not path:
        raise unsafe("it is empty")
    if len(path) > limits.max_path_length:
        raise unsafe(f"it is longer than {limits.max_path_length} characters")
    segments = path.split("/")
    if len(segments) > limits.max_path_depth:
        raise unsafe(f"it is nested more than {limits.max_path_depth} levels deep")
    for segment in segments:
        if segment in {"", ".", ".."}:
            raise unsafe("it has an empty, '.' or '..' segment")
        if len(segment) > limits.max_segment_length:
            raise unsafe(f"a name in it is longer than {limits.max_segment_length} characters")
    return path


def _kind(info: zipfile.ZipInfo) -> EntryKind:
    if info.filename.endswith("/"):
        return EntryKind.DIRECTORY
    if info.create_system == _UNIX:
        file_type = stat.S_IFMT(info.external_attr >> 16)
        if file_type not in {0, stat.S_IFREG}:
            return EntryKind.SPECIAL
    return EntryKind.FILE


def _parents(path: str) -> Iterator[str]:
    segments = path.split("/")
    for depth in range(1, len(segments)):
        yield "/".join(segments[:depth])


def _check_entries(
    infos: list[zipfile.ZipInfo], directory: _Directory, limits: ArchiveLimits
) -> list[CheckedEntry]:
    entries: list[CheckedEntry] = []
    occupied: dict[str, int] = {}  # file or special paths -> entry index
    folders: set[str] = set()
    declared = 0
    for index, info in enumerate(infos, start=1):
        if info.flag_bits & _ENCRYPTED_FLAGS:
            raise ArchiveRejectedError(ArchiveError.ENCRYPTED, f"Entry {index} is encrypted.")
        if info.compress_type not in _ALLOWED_METHODS:
            raise ArchiveRejectedError(
                ArchiveError.UNSUPPORTED_COMPRESSION,
                f"Entry {index} uses a compression method other than Stored or Deflate.",
            )
        path = normalize_path(info.filename, index, limits)
        kind = _kind(info)
        if kind is EntryKind.DIRECTORY:
            folders.add(path)
        else:
            if path in occupied:
                raise ArchiveRejectedError(
                    ArchiveError.DUPLICATE_ENTRY,
                    f"Entry {index} repeats the path of entry {occupied[path]}.",
                )
            occupied[path] = index
            folders.update(_parents(path))
        declared += info.file_size
        if declared > limits.max_total_bytes:
            raise ArchiveRejectedError(
                ArchiveError.TOO_LARGE_UNCOMPRESSED,
                f"The archive expands to more than {limits.max_total_bytes // MIB} MiB.",
            )
        if _suspicious_ratio(info.file_size, info.compress_size, limits):
            raise ArchiveRejectedError(
                ArchiveError.SUSPICIOUS_RATIO,
                f"Entry {index} compresses more than {limits.max_ratio}:1.",
            )
        entries.append(CheckedEntry(index=index, path=path, kind=kind, info=info))

    for path, index in occupied.items():
        if path in folders:
            raise ArchiveRejectedError(
                ArchiveError.DUPLICATE_ENTRY,
                f"Entry {index} is a file where other entries need a directory.",
            )
    _check_positions(entries, directory)
    if limits.strip_single_root:
        entries = _strip_single_root(entries)
    return sorted(entries, key=lambda entry: (entry.path, entry.index))


def _strip_single_root(entries: list[CheckedEntry]) -> list[CheckedEntry]:
    """Without the one folder every entry sits in; unchanged when there isn't exactly one, or when
    nothing is inside it. Paths stay normalized: each is a suffix of a normalized path."""
    roots = {entry.path.split("/", 1)[0] for entry in entries}
    if len(roots) != 1:
        return entries
    (root,) = roots
    prefix = root + "/"
    inside = [entry for entry in entries if entry.path.startswith(prefix)]
    if not inside or any(
        entry.path != root and not entry.path.startswith(prefix) for entry in entries
    ):
        return entries
    if any(entry.path == root and entry.kind is not EntryKind.DIRECTORY for entry in entries):
        return entries
    return [replace(entry, path=entry.path[len(prefix) :]) for entry in inside]


def _suspicious_ratio(size: int, compressed: int, limits: ArchiveLimits) -> bool:
    return size >= limits.ratio_min_entry_bytes and size > limits.max_ratio * max(compressed, 1)


def _check_positions(entries: list[CheckedEntry], directory: _Directory) -> None:
    """Every entry's data must sit before the directory and apart from every other entry's: the
    overlapping-entry zip bomb points many directory records at the same compressed data."""
    end = 0
    for entry in sorted(entries, key=lambda item: item.info.header_offset):
        if entry.info.header_offset < end:
            raise ArchiveRejectedError(
                ArchiveError.DUPLICATE_ENTRY, f"Entry {entry.index} overlaps another entry."
            )
        end = entry.info.header_offset + _LOCAL_HEADER_MIN + entry.info.compress_size
    if end > directory.offset:
        raise ArchiveRejectedError(ArchiveError.DUPLICATE_ENTRY, "An entry overlaps the directory.")


_ZIP_ERRORS = (
    zipfile.BadZipFile,
    zipfile.LargeZipFile,
    zlib.error,
    EOFError,
    OSError,
    ValueError,
    NotImplementedError,
    RuntimeError,
    struct.error,
)


@contextmanager
def _open_checked(
    path: Path, limits: ArchiveLimits
) -> Iterator[tuple[zipfile.ZipFile, list[CheckedEntry]]]:
    with path.open("rb") as handle:
        directory = _read_directory_bounds(handle, path.stat().st_size, limits)
        _check_directory_records(handle, directory, limits)
        handle.seek(0)
        try:
            archive = zipfile.ZipFile(handle)
        except _ZIP_ERRORS as exc:
            raise _invalid("The archive is corrupt.") from exc
        with archive:
            infos = archive.infolist()
            if len(infos) != directory.entries:
                raise _invalid("The archive's directory doesn't match its end record.")
            yield archive, _check_entries(infos, directory, limits)


def _summary(entries: list[CheckedEntry]) -> tuple[int, int]:
    files = sum(1 for entry in entries if entry.kind is not EntryKind.DIRECTORY)
    folders = {entry.path for entry in entries if entry.kind is EntryKind.DIRECTORY}
    for entry in entries:
        if entry.kind is not EntryKind.DIRECTORY:
            folders.update(_parents(entry.path))
    return files, len(folders)


def prevalidate(path: Path, limits: ArchiveLimits) -> ArchiveSummary:
    """The API's first line: structure, names and declared sizes; nothing is decompressed."""
    with _open_checked(path, limits) as (_, entries):
        files, folders = _summary(entries)
        return ArchiveSummary(
            entries=len(entries),
            files=files,
            directories=folders,
            declared_bytes=sum(entry.info.file_size for entry in entries),
        )


# ---------------------------------------------------------------- reading (sandbox)


def _read_entry(
    archive: zipfile.ZipFile, entry: CheckedEntry, limits: ArchiveLimits, total: int, retain: int
) -> tuple[FileRecord, int, bytes | None]:
    """Hash the entry with counted bytes; keep its content only while it's within ``retain``."""
    digest = hashlib.sha256()
    size = 0
    kept: list[bytes] | None = [] if retain > 0 else None
    try:
        with archive.open(entry.info) as stream:
            while chunk := stream.read(_CHUNK):
                size += len(chunk)
                total += len(chunk)
                if total > limits.max_total_bytes:
                    raise ArchiveRejectedError(
                        ArchiveError.TOO_LARGE_UNCOMPRESSED,
                        f"The archive expands to more than {limits.max_total_bytes // MIB} MiB.",
                    )
                if size > limits.max_entry_bytes:
                    record = FileRecord(entry.path, size, None, EntryDiagnostic.FILE_TOO_LARGE)
                    return record, total, None
                digest.update(chunk)
                if kept is not None and size <= retain:
                    kept.append(chunk)
                else:
                    kept = None
    except zipfile.BadZipFile as exc:
        if "overlapped" in str(exc).lower():
            raise ArchiveRejectedError(
                ArchiveError.DUPLICATE_ENTRY, f"Entry {entry.index} overlaps another entry."
            ) from exc
        raise _invalid(f"Entry {entry.index} is corrupt.") from exc
    except _ZIP_ERRORS as exc:
        raise _invalid(f"Entry {entry.index} is corrupt.") from exc
    if _suspicious_ratio(size, entry.info.compress_size, limits):
        raise ArchiveRejectedError(
            ArchiveError.SUSPICIOUS_RATIO,
            f"Entry {entry.index} compresses more than {limits.max_ratio}:1.",
        )
    content = None if kept is None else b"".join(kept)
    return FileRecord(entry.path, size, digest.hexdigest(), None), total, content


class ArchiveReader:
    """An archive that passed every structural check, ready to be read once."""

    def __init__(
        self, archive: zipfile.ZipFile, entries: list[CheckedEntry], limits: ArchiveLimits
    ) -> None:
        self._archive = archive
        self._entries = entries
        self._limits = limits

    @property
    def paths(self) -> list[str]:
        """Paths of every entry that isn't a directory, sorted."""
        return [entry.path for entry in self._entries if entry.kind is not EntryKind.DIRECTORY]

    def read(
        self,
        *,
        keep: Callable[[str], bool] | None = None,
        retain_bytes: int = 0,
        on_file: FileCallback | None = None,
        progress: ProgressCallback | None = None,
    ) -> Inventory:
        """Every regular entry is read with counted bytes and hashed. ``on_file`` receives each
        record in path order, with the entry's content when ``keep`` accepts its path and it's at
        most ``retain_bytes`` long, and None otherwise."""
        limits = self._limits
        files, folders = _summary(self._entries)
        records: list[FileRecord] = []
        total = 0
        for entry in self._entries:
            if entry.kind is EntryKind.DIRECTORY:
                continue
            content: bytes | None = None
            if entry.kind is EntryKind.SPECIAL:
                record = FileRecord(entry.path, 0, None, EntryDiagnostic.NOT_REGULAR_FILE)
            elif entry.info.file_size > limits.max_entry_bytes:
                record = FileRecord(
                    entry.path, entry.info.file_size, None, EntryDiagnostic.FILE_TOO_LARGE
                )
            else:
                retain = retain_bytes if keep is not None and keep(entry.path) else 0
                record, total, content = _read_entry(self._archive, entry, limits, total, retain)
            records.append(record)
            if on_file is not None:
                on_file(record, content)
            if progress is not None:
                progress(len(records), files)
        return Inventory(files=records, directories=folders, total_bytes=total)


@contextmanager
def open_archive(path: Path, limits: ArchiveLimits) -> Iterator[ArchiveReader]:
    """The sandbox's second line: every structural check again, then (through ``read``) bounded
    reads with counted bytes."""
    with _open_checked(path, limits) as (archive, entries):
        yield ArchiveReader(archive, entries, limits)


def read_archive(
    path: Path, limits: ArchiveLimits, progress: ProgressCallback | None = None
) -> Inventory:
    """Inventory an archive without keeping any content."""
    with open_archive(path, limits) as reader:
        return reader.read(progress=progress)
