"""The analysis pipeline end to end (SYSTEM_DESIGN §9.1; PRD FR-ANL-1 to FR-ANL-8, AC-7, AC-8)."""

import stat
from pathlib import Path
from typing import Any

import pytest

from codeatlas_analysis import adapters, engine
from codeatlas_analysis.archive import ArchiveError, ArchiveLimits, ArchiveRejectedError
from codeatlas_analysis.engine import EngineLimits, analyze_archive
from codeatlas_analysis.model import FileAnalysis
from codeatlas_analysis.results import build_results, canonical_json, parse_results

DEFAULTS = ArchiveLimits()
REPOSITORIES = Path(__file__).parent / "fixtures" / "repositories"

# Content the repository's .gitignore keeps out of the fixture folders.
EXTRA: dict[str, dict[str, bytes]] = {
    "python_project": {
        ".venv/pyvenv.cfg": b"home = /usr/bin\n",
        ".venv/lib/python3.14/site-packages/requests/__init__.py": b"def post(*args):\n    pass\n",
        "build/lib/shop/models.py": b"class Order:\n    pass\n",
        "src/shop/__pycache__/models.cpython-314.pyc": b"compiled\x00bytes",
    },
    "ts_monorepo": {
        "node_modules/react/index.js": b"module.exports = {};\n",
        "node_modules/react/package.json": b'{"name": "react", "main": "index.js"}',
        "dist/bundle.js": b'console.log("built");\n',
    },
}


def analyze(path: Path, limits: EngineLimits | None = None) -> dict[str, Any]:
    return build_results(analyze_archive(path, DEFAULTS, limits), limits)


def repository_view(document: dict[str, Any], golden: Any) -> dict[str, Any]:
    """Results as reviewable text: paths instead of indexes, names instead of symbol keys."""
    paths = [item["path"] for item in document["files"]]
    names = {row[0]: f"{paths[row[1]]}::{row[5]}" for row in document["symbols"]["rows"]}
    symbols = [
        f"{names[row[0]]} {row[3]}" + (" exported" if row[8] else "")
        for row in document["symbols"]["rows"]
    ]
    edges = []
    for file, line, _col, kind, specifier, imported, resolution, target, external, note in document[
        "edges"
    ]["rows"]:
        destination = paths[target] if target is not None else external or "-"
        text = f"{paths[file]}:{line} {kind} {specifier!r} -> {resolution} {destination}"
        if imported:
            text += f" {imported}"
        if note:
            text += f" ({note})"
        edges.append(text)
    references = [
        f"{names[source]} -{kind}-> {names[target] if target else '?'} [{confidence}] {name}"
        for source, kind, name, _line, _col, target, confidence in document["references"]["rows"]
    ]
    diagnostics = [
        f"{paths[file] if file is not None else '(snapshot)'}:{line or '-'} {severity} {code}"
        for file, severity, code, _message, line, _col in document["diagnostics"]["rows"]
    ]
    files = {
        item["path"]: golden.compact(
            {key: value for key, value in item.items() if key not in {"path", "sha256"}}
        )
        for item in document["files"]
    }
    return {
        "status": document["status"],
        "summary": document["summary"],
        "files": files,
        "symbols": symbols,
        "edges": edges,
        "references": references,
        "diagnostics": diagnostics,
    }


@pytest.mark.parametrize("name", sorted(EXTRA))
def test_repositories_match_their_golden_files(name: str, zips: Any, golden: Any) -> None:
    archive = zips.write(golden.zip_directory(REPOSITORIES / name, EXTRA[name]), name=f"{name}.zip")

    document = analyze(archive)

    golden.check(REPOSITORIES / f"{name}.expected.json", repository_view(document, golden))
    assert parse_results(canonical_json(document), DEFAULTS).status == "ok"


def test_the_same_input_gives_the_same_digest(zips: Any) -> None:
    entries = [
        zips.Entry("b/main.py", b"from a import util\n\ndef run():\n    return util.go()\n"),
        zips.Entry("a/util.py", b"def go():\n    return 1\n"),
        zips.Entry("web/index.ts", b"import { x } from './x';\nexport const y = x;\n"),
        zips.Entry("web/x.ts", b"export const x = 1;\n"),
    ]
    first = zips.write(zips.build(entries), name="first.zip")
    second = zips.write(zips.build(list(reversed(entries))), name="second.zip")

    digests = {
        parse_results(canonical_json(analyze(path)), DEFAULTS).digest
        for path in (first, second, first)
    }

    assert len(digests) == 1  # PRD AC-8, NFR-DET-1


def test_every_file_gets_a_status_and_a_reason(zips: Any) -> None:
    entries = [
        zips.Entry("ok.py", b"x = 1\n"),
        zips.Entry("big.py", b"x = 1\n" * 40),
        zips.Entry("blob.py", b"x = 1\x00\x01\x02"),
        zips.Entry("latin.ts", b"const s = '\xe9';\n"),
        zips.Entry("broken.py", b"def (:\n"),
        zips.Entry("link.py", b"ok.py", mode=stat.S_IFLNK | 0o777),
        zips.Entry("lib/app.min.js", b"var a=1;"),
        zips.Entry("api/schema_pb2.py", b"DESCRIPTOR = None\n"),
        zips.Entry("notes.txt", b"hello"),
        zips.Entry("Makefile", b"all:\n"),
        zips.Entry("node_modules/left-pad/index.js", b"module.exports = 1;\n"),
    ]
    path = zips.write(zips.build(entries))

    document = analyze(path, EngineLimits(parse_bytes=100))

    statuses = {item["path"]: (item["status"], item["language"]) for item in document["files"]}
    assert statuses == {
        "Makefile": ("skipped_unsupported", None),
        "api/schema_pb2.py": ("skipped_ignored", "python"),
        "big.py": ("skipped_size", "python"),
        "blob.py": ("skipped_binary", "python"),
        "broken.py": ("parse_error", "python"),
        "latin.ts": ("decode_error", "typescript"),
        "lib/app.min.js": ("skipped_ignored", "javascript"),
        "link.py": ("skipped_not_regular", "python"),
        "node_modules/left-pad/index.js": ("skipped_ignored", "javascript"),
        "notes.txt": ("skipped_unsupported", "text"),
        "ok.py": ("analyzed", "python"),
    }
    paths = [item["path"] for item in document["files"]]
    codes = sorted((paths[row[0]], row[2]) for row in document["diagnostics"]["rows"])
    assert codes == [
        ("api/schema_pb2.py", "generated_file"),
        ("big.py", "file_not_parsed_size"),
        ("blob.py", "binary_content"),
        ("broken.py", "syntax_error"),
        ("latin.ts", "decode_error"),
        ("lib/app.min.js", "minified_file"),
    ]
    assert document["summary"]["files"] == len(entries)  # nothing is silently left out


def test_a_failing_adapter_affects_only_its_file(
    zips: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = adapters.analyze_source

    def flaky(language: str, path: str, text: str) -> FileAnalysis:
        if path == "defect.py":
            raise ValueError("adapter bug")
        if path == "deep.py":
            raise RecursionError
        return real(language, path, text)

    monkeypatch.setattr(engine, "analyze_source", flaky)
    entries = [
        zips.Entry(name, b"def f():\n    return 1\n")
        for name in ("defect.py", "deep.py", "fine.py")
    ]

    document = analyze(zips.write(zips.build(entries)))

    assert [item["status"] for item in document["files"]] == [
        "parse_error",
        "parse_error",
        "analyzed",
    ]
    assert sorted(row[2] for row in document["diagnostics"]["rows"]) == [
        "analyzer_error",
        "parse_limit",
    ]
    assert document["summary"]["symbols"] == 1


def test_result_limits_make_a_partial_snapshot(zips: Any, golden: Any) -> None:
    archive = zips.write(golden.zip_directory(REPOSITORIES / "ts_monorepo", EXTRA["ts_monorepo"]))
    full = analyze(archive)

    limited = analyze(archive, EngineLimits(max_symbols=4, max_edges=3))
    parsed = parse_results(canonical_json(limited), DEFAULTS)

    assert parsed.status == "partial"
    assert parsed.summary is not None
    assert (parsed.summary["symbols"], parsed.summary["edges"]) == (4, 3)
    truncated = parsed.summary["truncated"]
    assert truncated["symbols"] == full["summary"]["symbols"] - 4
    assert truncated["edges"] == full["summary"]["edges"] - 3
    assert truncated["references"] > 0
    assert parsed.diagnostics[-1][:3] == [None, "warning", "result_limit_reached"]
    kept = {row[0] for row in parsed.symbols}
    assert all(row[0] in kept and (row[5] is None or row[5] in kept) for row in parsed.references)


def test_the_byte_budget_bounds_the_results(zips: Any, golden: Any) -> None:
    archive = zips.write(
        golden.zip_directory(REPOSITORIES / "python_project", EXTRA["python_project"])
    )

    limited = analyze(archive, EngineLimits(detail_bytes=2_000))
    parsed = parse_results(canonical_json(limited), DEFAULTS)

    assert parsed.status == "partial"
    assert parsed.summary is not None
    assert sum(parsed.summary["truncated"].values()) > 0


def test_progress_counts_every_file(zips: Any) -> None:
    calls: list[tuple[int, int]] = []
    entries = [zips.Entry(f"m{index}.py", b"x = 1\n") for index in range(5)]

    analyze_archive(
        zips.write(zips.build(entries)),
        DEFAULTS,
        progress=lambda done, total: calls.append((done, total)),
    )

    assert calls == [(1, 5), (2, 5), (3, 5), (4, 5), (5, 5)]


def test_refused_archives_are_refused_again(zips: Any) -> None:
    archive = zips.write(zips.build([zips.Entry("../escape.py", b"x")]))

    with pytest.raises(ArchiveRejectedError) as caught:
        analyze_archive(archive, DEFAULTS)

    assert caught.value.code is ArchiveError.UNSAFE_PATH


def test_hostile_code_is_parsed_never_run(zips: Any, tmp_path: Path) -> None:
    """Threat model T-ANL-1: code that would leave traces if imported, executed, installed or
    built leaves none when analyzed."""
    traces = [tmp_path / name for name in ("python", "setup", "pth", "node", "postinstall")]
    write = "open({!r}, 'w').write('ran')"
    entries = [
        zips.Entry("pkg/__init__.py", write.format(str(traces[0])).encode()),
        zips.Entry("setup.py", f"import os\nos.system('touch {traces[1]}')\n".encode()),
        zips.Entry("evil.pth", f"import os; open({str(traces[2])!r}, 'w')\n".encode()),
        zips.Entry(
            "index.js",
            f"require('fs').writeFileSync({str(traces[3])!r}, 'ran');\n".encode(),
        ),
        zips.Entry(
            "package.json",
            (
                '{"name": "evil", "scripts": {"postinstall": "touch ' + str(traces[4]) + '"}}'
            ).encode(),
        ),
    ]

    document = analyze(zips.write(zips.build(entries)))

    assert [path for path in traces if path.exists()] == []
    statuses = {item["path"]: item["status"] for item in document["files"]}
    assert statuses["pkg/__init__.py"] == statuses["setup.py"] == statuses["index.js"] == "analyzed"


def test_odd_but_valid_input_still_produces_valid_results(zips: Any) -> None:
    """Every value the engine emits must pass the worker's validation, or one file would fail
    the whole analysis (PRD FR-ANL-6)."""
    long_name = "m" * 300
    entries = [
        zips.Entry("ambient.d.ts", b'declare module "" {\n  export const x: number;\n}\n'),
        zips.Entry("empty.ts", b'import a from "node:";\nimport b from "";\nexport { a, b };\n'),
        zips.Entry("long.py", f"import {long_name}\nfrom {long_name}.sub import thing\n".encode()),
    ]

    document = analyze(zips.write(zips.build(entries)))
    parsed = parse_results(canonical_json(document), DEFAULTS)

    assert parsed.status == "ok"
    resolutions = sorted((row[4][:8], row[6], (row[8] or "")[:3]) for row in parsed.edges)
    assert resolutions == [
        ("", "unresolved", ""),
        ("mmmmmmmm", "external", "mmm"),
        ("mmmmmmmm", "external", "mmm"),
        ("node:", "unresolved", ""),
    ]
    assert all(len(row[8]) <= 214 for row in parsed.edges if row[8])
    assert [row[4] for row in parsed.symbols] == ['""', "x"]  # the empty module's name as written
