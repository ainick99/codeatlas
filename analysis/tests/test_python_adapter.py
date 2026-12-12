"""The Python adapter (ADR-0011; PRD FR-ANL-2, FR-ANL-5, FR-ANL-6, AC-7)."""

from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from codeatlas_analysis.adapters import python
from codeatlas_analysis.model import DiagnosticCode, FileAnalysis, FileStatus, SymbolKind
from codeatlas_analysis.text import SourceDecodeError, decode_python

FIXTURES = Path(__file__).parent / "fixtures" / "adapters" / "python"


def view(analysis: FileAnalysis, golden: Any) -> dict[str, Any]:
    """The analysis as readable JSON: ranges as "line:col-line:col", empty fields dropped."""
    data = asdict(analysis)
    for symbol in data["symbols"]:
        symbol["range"] = (
            f"{symbol.pop('start_line')}:{symbol.pop('start_col')}"
            f"-{symbol.pop('end_line')}:{symbol.pop('end_col')}"
        )
    return dict(golden.compact(data))


def analyze_fixture(name: str) -> FileAnalysis:
    return python.analyze(decode_python((FIXTURES / name).read_bytes()))


@pytest.mark.parametrize("name", sorted(path.name for path in FIXTURES.glob("*.py")))
def test_fixtures_match_their_golden_files(name: str, golden: Any) -> None:
    golden.check(FIXTURES / f"{name}.expected.json", view(analyze_fixture(name), golden))


def test_a_syntax_error_yields_a_diagnostic_and_no_symbols() -> None:
    analysis = analyze_fixture("syntax_error.py")

    assert analysis.status is FileStatus.PARSE_ERROR
    assert analysis.symbols == []
    assert [(item.code, item.line) for item in analysis.diagnostics] == [
        (DiagnosticCode.SYNTAX_ERROR, 5)
    ]
    assert analysis.lines.approximate


def test_a_coding_cookie_is_honored_and_columns_count_characters() -> None:
    source = "# -*- coding: latin-1 -*-\nrésumé = 1\n".encode("latin-1")

    analysis = python.analyze(decode_python(source))

    symbol = analysis.symbols[0]
    assert (symbol.name, symbol.start_col, symbol.end_col) == ("résumé", 1, 11)


def test_a_bom_and_any_newline_style_are_normalized() -> None:
    source = b"\xef\xbb\xbfdef a():\r\n    return 1\r\n\rdef b():\r    pass\r"

    analysis = python.analyze(decode_python(source))

    assert [(item.name, item.start_line, item.end_line) for item in analysis.symbols] == [
        ("a", 1, 2),
        ("b", 4, 5),
    ]
    assert (analysis.lines.code, analysis.lines.blank) == (4, 1)


@pytest.mark.parametrize(
    "source",
    [
        b"# coding: klingon\n",
        b"# coding: rot13\nx = 1\n",
        b"x = '\xff'\n",
        b"\xef\xbb\xbf# coding: latin-1\n",
    ],
    ids=["unknown encoding", "not a text encoding", "invalid utf-8", "cookie contradicts the bom"],
)
def test_undecodable_sources_are_refused(source: bytes) -> None:
    with pytest.raises(SourceDecodeError):
        decode_python(source)


@pytest.mark.parametrize(
    "text",
    [
        "x = " + "(" * 500 + ")" * 500,
        "x = " + "not " * 50_000 + "y",
        "x = 1\0",
        "def f(a=" + "[" * 150 + "]" * 150 + "): pass\n",
        "\n".join("    " * depth + "if x:" for depth in range(120))
        + "\n"
        + "    " * 120
        + "pass\n",
    ],
    ids=["parentheses", "unary operators", "null byte", "deep default", "deep blocks"],
)
def test_pathological_sources_never_raise(text: str) -> None:
    analysis = python.analyze(text)

    assert analysis.status in {FileStatus.ANALYZED, FileStatus.PARSE_ERROR}
    if analysis.status is FileStatus.PARSE_ERROR:
        assert analysis.diagnostics[0].code in {
            DiagnosticCode.SYNTAX_ERROR,
            DiagnosticCode.PARSE_LIMIT,
        }


def test_parser_warnings_stay_inside_the_adapter() -> None:
    # Invalid escape sequences make CPython warn; the test suite turns warnings into errors.
    analysis = python.analyze('PATTERN = "\\d+"\n')

    assert [item.kind for item in analysis.symbols] == [SymbolKind.CONSTANT]
