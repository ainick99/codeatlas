"""The JavaScript and TypeScript adapter (ADR-0011; PRD FR-ANL-3, FR-ANL-5, FR-ANL-6, AC-7)."""

from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from codeatlas_analysis.adapters import ecmascript
from codeatlas_analysis.model import DiagnosticCode, FileAnalysis, FileStatus, ImportKind
from codeatlas_analysis.text import SourceDecodeError, decode_utf8

FIXTURES = Path(__file__).parent / "fixtures" / "adapters" / "ecmascript"


def view(analysis: FileAnalysis, golden: Any) -> dict[str, Any]:
    data = asdict(analysis)
    for symbol in data["symbols"]:
        symbol["range"] = (
            f"{symbol.pop('start_line')}:{symbol.pop('start_col')}"
            f"-{symbol.pop('end_line')}:{symbol.pop('end_col')}"
        )
    return dict(golden.compact(data))


def analyze_fixture(name: str) -> FileAnalysis:
    text = decode_utf8((FIXTURES / name).read_bytes())
    return ecmascript.analyze(text, ecmascript.grammar_for(name))


@pytest.mark.parametrize(
    "name", sorted(path.name for path in FIXTURES.iterdir() if not path.name.endswith(".json"))
)
def test_fixtures_match_their_golden_files(name: str, golden: Any) -> None:
    golden.check(FIXTURES / f"{name}.expected.json", view(analyze_fixture(name), golden))


@pytest.mark.parametrize(
    ("path", "grammar"),
    [
        ("a.js", "javascript"),
        ("a.jsx", "javascript"),
        ("a.mjs", "javascript"),
        ("a.cjs", "javascript"),
        ("a.ts", "typescript"),
        ("a.d.ts", "typescript"),
        ("a.MTS", "typescript"),
        ("a.cts", "typescript"),
        ("a.tsx", "tsx"),
    ],
)
def test_grammars_follow_the_extension(path: str, grammar: str) -> None:
    assert ecmascript.grammar_for(path) == grammar


def test_syntax_errors_keep_what_could_be_read() -> None:
    analysis = analyze_fixture("broken.ts")

    assert analysis.status is FileStatus.PARSE_ERROR
    assert [item.code for item in analysis.diagnostics] == [DiagnosticCode.SYNTAX_ERROR]
    assert "before" in [symbol.name for symbol in analysis.symbols]


def test_jsx_parses_in_plain_javascript_files() -> None:
    analysis = ecmascript.analyze("export const App = () => <Main title='x' />;\n", "javascript")

    assert analysis.status is FileStatus.ANALYZED
    assert [(item.name, item.kind.value) for item in analysis.references] == [("Main", "call")]


def test_columns_count_characters_not_bytes() -> None:
    analysis = ecmascript.analyze("const café = 1, thé = 2;\n", "javascript")

    assert [(item.name, item.start_col, item.end_col) for item in analysis.symbols] == [
        ("café", 7, 15),
        ("thé", 17, 24),
    ]


def test_non_literal_specifiers_are_marked() -> None:
    analysis = ecmascript.analyze("require(name);\nimport(`./${x}.js`);\n", "javascript")

    assert [(item.kind, item.specifier, item.literal) for item in analysis.imports] == [
        (ImportKind.REQUIRE, "", False),
        (ImportKind.DYNAMIC_IMPORT, "", False),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "x = " + "[" * 20_000 + "]" * 20_000 + ";\n",
        "function f() {" + "if (a) {" * 5_000 + "}" * 5_000 + "}\n",
        "a" + " && a" * 20_000 + ";\n",
        "\x00\x01 not code at all {{{ ) ] '",
    ],
    ids=["deep arrays", "deep blocks", "long chains", "garbage"],
)
def test_pathological_sources_never_raise(text: str) -> None:
    analysis = ecmascript.analyze(text, "typescript")

    assert analysis.status in {FileStatus.ANALYZED, FileStatus.PARSE_ERROR}


def test_invalid_utf8_is_refused() -> None:
    with pytest.raises(SourceDecodeError):
        decode_utf8(b"const x = '\xff';\n")
