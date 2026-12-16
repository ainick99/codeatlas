"""The adversarial archive corpus (PRD AC-6; threat model T-UPL-1 to T-UPL-8): each archive gets
its documented code or diagnostic from both lines of defense."""

import hashlib
import os
import stat
import zipfile
from pathlib import Path
from typing import Any

import pytest

from codeatlas_analysis.archive import (
    MIB,
    ArchiveError,
    ArchiveLimits,
    ArchiveRejectedError,
    EntryDiagnostic,
    open_archive,
    prevalidate,
    read_archive,
)

DEFAULTS = ArchiveLimits()


def rejection(path: Path, limits: ArchiveLimits = DEFAULTS) -> ArchiveError:
    """The code from the API's first line; the sandbox's second line must agree."""
    with pytest.raises(ArchiveRejectedError) as first:
        prevalidate(path, limits)
    with pytest.raises(ArchiveRejectedError) as second:
        read_archive(path, limits)
    assert second.value.code == first.value.code
    return first.value.code


# ---------------------------------------------------------------- accepted archives


def test_a_repository_is_inventoried_in_path_order(zips: Any) -> None:
    entry = zips.Entry
    path = zips.write(
        zips.build(
            [
                entry("repo/"),
                entry("repo/src/app.py", b"print('hi')\n"),
                entry("repo/README.md", b"# Hi\n"),
                entry("repo/empty.txt", b""),
            ]
        )
    )
    progress: list[tuple[int, int]] = []

    summary = prevalidate(path, DEFAULTS)
    inventory = read_archive(
        path, DEFAULTS, progress=lambda done, total: progress.append((done, total))
    )

    assert (summary.entries, summary.files, summary.directories, summary.declared_bytes) == (
        4,
        3,
        2,
        17,
    )
    assert [record.path for record in inventory.files] == [
        "repo/README.md",
        "repo/empty.txt",
        "repo/src/app.py",
    ]
    assert inventory.files[2].sha256 == hashlib.sha256(b"print('hi')\n").hexdigest()
    assert (inventory.total_bytes, inventory.directories) == (17, 2)
    assert progress[-1] == (3, 3)


def test_windows_separators_are_normalized(zips: Any) -> None:
    path = zips.write(zips.build([zips.Entry("src\\app.py", b"x")]))

    assert [record.path for record in read_archive(path, DEFAULTS).files] == ["src/app.py"]


def test_an_empty_archive_is_accepted(zips: Any) -> None:
    path = zips.write(zips.build([]))

    assert prevalidate(path, DEFAULTS).entries == 0
    assert read_archive(path, DEFAULTS).files == []


def test_nested_archives_are_listed_and_never_opened(zips: Any) -> None:
    inner = zips.build([zips.Entry("../../escape.py", b"rejected if it were opened")])
    path = zips.write(zips.build([zips.Entry("vendor/inner.zip", inner, zipfile.ZIP_STORED)]))

    records = read_archive(path, DEFAULTS).files

    assert [(record.path, record.sha256) for record in records] == [
        ("vendor/inner.zip", hashlib.sha256(inner).hexdigest())
    ]


@pytest.mark.parametrize("file_type", [stat.S_IFLNK, stat.S_IFCHR, stat.S_IFBLK, stat.S_IFIFO])
def test_links_and_special_entries_are_skipped_with_a_diagnostic(zips: Any, file_type: int) -> None:
    entry = zips.Entry
    path = zips.write(
        zips.build([entry("link", b"/etc/passwd", mode=file_type | 0o777), entry("ok.py", b"1")])
    )

    records = read_archive(path, DEFAULTS).files

    assert [(record.path, record.diagnostic, record.sha256) for record in records] == [
        ("link", EntryDiagnostic.NOT_REGULAR_FILE, None),
        ("ok.py", None, hashlib.sha256(b"1").hexdigest()),
    ]


def test_entries_over_the_size_limit_are_skipped_not_fatal(zips: Any) -> None:
    entry = zips.Entry
    path = zips.write(zips.build([entry("big.bin", b"a" * 200), entry("small.py", b"x")]))

    records = read_archive(path, ArchiveLimits(max_entry_bytes=100)).files

    assert [(record.path, record.diagnostic) for record in records] == [
        ("big.bin", EntryDiagnostic.FILE_TOO_LARGE),
        ("small.py", None),
    ]


# ---------------------------------------------------------------- names


@pytest.mark.parametrize(
    "name",
    [
        "../evil.py",
        "src/../../evil.py",
        "..\\evil.py",
        "/etc/passwd",
        "C:/Windows/evil.dll",
        "c:evil.py",
        "a/./b.py",
        "a//b.py",
        "tab\tname.py",
        "line\nbreak.py",
        "bell\x07.py",
        "delete\x7f.py",
        "a" * 513,
        "/".join(["d"] * 65),
        "x" * 256 + "/file.py",
    ],
)
def test_unsafe_paths_are_rejected(zips: Any, name: str) -> None:
    path = zips.write(zips.build([zips.Entry(name, b"x")]))

    assert rejection(path) is ArchiveError.UNSAFE_PATH


def test_nul_bytes_hidden_from_zipfile_are_rejected(zips: Any) -> None:
    data = zips.build([zips.Entry("evil.pyX.txt", b"x")]).replace(
        b"evil.pyX.txt", b"evil.py\x00.txt"
    )

    assert rejection(zips.write(data)) is ArchiveError.UNSAFE_PATH


@pytest.mark.parametrize(
    "names",
    [
        ["a.py", "a.py"],
        ["src/a.py", "src\\a.py"],
        ["lib", "lib/x.py"],
        ["lib/x.py", "lib"],
    ],
)
def test_duplicate_and_conflicting_paths_are_rejected(zips: Any, names: list[str]) -> None:
    path = zips.write(zips.build([zips.Entry(name, b"x") for name in names]))

    assert rejection(path) is ArchiveError.DUPLICATE_ENTRY


def test_overlapping_entries_are_rejected(zips: Any) -> None:
    entry = zips.Entry
    data = zips.build(
        [
            entry("a.py", b"1" * 100, zipfile.ZIP_STORED),
            entry("b.py", b"2" * 100, zipfile.ZIP_STORED),
        ]
    )
    _, second = zips.records(data)
    data = zips.patch(data, second + 42, "<L", 0)  # b.py's record points at a.py's data

    assert rejection(zips.write(data)) is ArchiveError.DUPLICATE_ENTRY


# ---------------------------------------------------------------- sizes and bombs


def test_high_ratio_entries_are_rejected(zips: Any) -> None:
    path = zips.write(zips.build([zips.Entry("zeros.bin", bytes(4 * MIB))]))

    assert rejection(path) is ArchiveError.SUSPICIOUS_RATIO


def test_archives_expanding_past_the_total_are_rejected(zips: Any) -> None:
    entry = zips.Entry
    path = zips.write(
        zips.build([entry("a.bin", os.urandom(600)), entry("b.bin", os.urandom(600))])
    )

    assert (
        rejection(path, ArchiveLimits(max_total_bytes=1000)) is ArchiveError.TOO_LARGE_UNCOMPRESSED
    )


def test_entry_count_bombs_are_rejected(zips: Any) -> None:
    path = zips.write(zips.build([zips.Entry(f"f{i}") for i in range(51)]))

    assert rejection(path, ArchiveLimits(max_entries=50)) is ArchiveError.TOO_MANY_ENTRIES


def test_the_default_entry_limit_holds(zips: Any) -> None:
    entries = [
        zips.Entry(f"d/{i}.txt", method=zipfile.ZIP_STORED) for i in range(DEFAULTS.max_entries + 1)
    ]
    path = zips.write(zips.build(entries))

    assert rejection(path) is ArchiveError.TOO_MANY_ENTRIES


def test_directory_records_hidden_behind_a_small_count_are_rejected(zips: Any) -> None:
    data = zips.build([zips.Entry(f"f{i}.py", b"x") for i in range(10)])
    end = data.rfind(b"PK\x05\x06")
    path = zips.write(zips.patch(data, end + 8, "<HH", 2, 2))  # claims 2 entries, holds 10

    assert rejection(path) is ArchiveError.INVALID
    assert rejection(path, ArchiveLimits(max_entries=5)) is ArchiveError.TOO_MANY_ENTRIES


def test_oversized_directories_are_rejected_before_parsing(zips: Any) -> None:
    path = zips.write(zips.build([zips.Entry(f"{i:03d}-" + "n" * 200) for i in range(100)]))

    limits = ArchiveLimits(max_directory_bytes=16 * 1024)
    assert rejection(path, limits) is ArchiveError.DIRECTORY_TOO_LARGE


def test_lying_size_headers_are_caught_when_reading(zips: Any) -> None:
    data = zips.build([zips.Entry("a.bin", os.urandom(1000))])
    [record] = zips.records(data)
    data = zips.patch(data, record + 24, "<L", 10)  # the directory claims 10 bytes
    data = zips.patch(data, 22, "<L", 10)  # and so does the local header
    path = zips.write(data)

    prevalidate(path, DEFAULTS)  # declared sizes only serve early rejection
    with pytest.raises(ArchiveRejectedError) as raised:
        read_archive(path, DEFAULTS)
    assert raised.value.code is ArchiveError.INVALID


# ---------------------------------------------------------------- flags, methods, damage


def test_encrypted_entries_are_rejected(zips: Any) -> None:
    data = zips.build([zips.Entry("secret.py", b"x")])
    [record] = zips.records(data)

    assert rejection(zips.write(zips.patch(data, record + 8, "<H", 0x1))) is ArchiveError.ENCRYPTED


@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA, 99])
def test_only_stored_and_deflate_are_accepted(zips: Any, method: int) -> None:
    data = zips.build([zips.Entry("a.py", b"x", zipfile.ZIP_STORED)])
    [record] = zips.records(data)

    path = zips.write(zips.patch(data, record + 10, "<H", method))
    assert rejection(path) is ArchiveError.UNSUPPORTED_COMPRESSION


@pytest.mark.parametrize("damage", ["cut_end", "cut_middle", "trailing_data", "prefix"])
def test_truncated_or_padded_archives_are_rejected(zips: Any, damage: str) -> None:
    data = zips.build([zips.Entry(f"f{i}.py", os.urandom(100)) for i in range(5)])
    middle = len(data) // 2
    damaged = {
        "cut_end": data[:-5],
        "cut_middle": data[:middle] + data[middle + 10 :],
        "trailing_data": data + b"junk",
        "prefix": b"MZ" + bytes(100) + data,  # a self-extracting executable, say
    }[damage]

    assert rejection(zips.write(damaged)) is ArchiveError.INVALID


@pytest.mark.parametrize(
    "content",
    [b"", b"%PDF-1.7\n" + bytes(64), b"\x89PNG\r\n\x1a\n" + bytes(64), b"PK\x03\x04" + bytes(30)],
)
def test_files_that_are_not_zip_archives_are_rejected(zips: Any, content: bytes) -> None:
    assert rejection(zips.write(content)) is ArchiveError.INVALID


def test_zip64_end_records_are_read_like_zipfile_reads_them(
    zips: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(zipfile, "ZIP_FILECOUNT_LIMIT", 2)  # forces ZIP64 records for 3 entries
    data = zips.build([zips.Entry(f"f{i}.py", b"x") for i in range(3)])
    path = zips.write(data)

    assert b"PK\x06\x06" in data
    assert prevalidate(path, DEFAULTS).entries == 3
    assert rejection(path, ArchiveLimits(max_entries=2)) is ArchiveError.TOO_MANY_ENTRIES


def test_limits_round_trip_and_reject_unknown_or_bad_values() -> None:
    limits = ArchiveLimits(max_entries=10)

    assert ArchiveLimits.from_dict(limits.to_dict()) == limits
    with pytest.raises(ValueError, match="unknown"):
        ArchiveLimits.from_dict({"max_files": 1})
    with pytest.raises(ValueError, match="positive integer"):
        ArchiveLimits.from_dict({"max_entries": True})


ROOT = ArchiveLimits(strip_single_root=1)


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        # GitHub's archives: one folder named after the commit holds everything.
        (["o-r-1a2b3c/", "o-r-1a2b3c/src/a.py", "o-r-1a2b3c/README.md"], ["README.md", "src/a.py"]),
        (["o-r-1a2b3c/src/a.py"], ["src/a.py"]),  # no directory entries: only the root goes
        (["a.py", "src/b.py"], ["a.py", "src/b.py"]),  # a file at the top: nothing to strip
        (["one/a.py", "two/b.py"], ["one/a.py", "two/b.py"]),  # two roots: unchanged
        (["only/"], []),  # nothing inside: unchanged
    ],
)
def test_a_single_root_folder_can_be_stripped(
    zips: Any, names: list[str], expected: list[str]
) -> None:
    entries = [zips.Entry(name, b"" if name.endswith("/") else b"x") for name in names]
    path = zips.write(zips.build(entries))

    with open_archive(path, ROOT) as archive:
        stripped = archive.paths
    with open_archive(path, DEFAULTS) as archive:
        untouched = archive.paths

    assert stripped == expected
    assert untouched == sorted(name for name in names if not name.endswith("/"))


def test_strip_single_root_is_zero_or_one() -> None:
    assert ArchiveLimits.from_dict({"strip_single_root": 1}).strip_single_root == 1
    with pytest.raises(ValueError, match="0 or 1"):
        ArchiveLimits.from_dict({"strip_single_root": 2})
