"""Decoding source bytes, converting parser positions and counting lines.

Parsers report columns as UTF-8 byte offsets; the model uses 1-based character columns, so a
column means the same thing whatever the file's characters are. Newlines are normalized to
``\\n`` before parsing, which keeps every parser's line numbers in step with the line counts.
"""

import codecs
import io
import tokenize
from collections.abc import Iterable, Sequence

from codeatlas_analysis.model import LineCounts


class SourceDecodeError(Exception):
    """The bytes aren't text in the encoding the file declares (or UTF-8)."""


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def decode_python(data: bytes) -> str:
    """PEP 263: a UTF-8 BOM or a coding cookie in the first two lines, otherwise UTF-8."""
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    except (SyntaxError, LookupError) as exc:  # unknown or non-text codec, or a cookie that
        raise SourceDecodeError from exc  # contradicts the BOM
    try:
        text = data.decode(encoding)
    except (LookupError, UnicodeDecodeError) as exc:  # LookupError: not a text encoding
        raise SourceDecodeError from exc
    return normalize_newlines(text)


def decode_utf8(data: bytes) -> str:
    if data.startswith(codecs.BOM_UTF8):
        data = data[len(codecs.BOM_UTF8) :]
    try:
        return normalize_newlines(data.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise SourceDecodeError from exc


def split_lines(text: str) -> list[str]:
    """The file's lines, without the empty string after a final newline."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


class LineIndex:
    """Converts parser positions (1-based line, 0-based UTF-8 byte column) to the model's."""

    def __init__(self, lines: Sequence[str]) -> None:
        self._lines = lines
        self._encoded: dict[int, bytes] = {}

    def column(self, line: int, byte_col: int) -> int:
        """1-based character column of a 1-based line and 0-based byte column."""
        if byte_col <= 0:
            return 1
        if not 1 <= line <= len(self._lines):
            return byte_col + 1
        text = self._lines[line - 1]
        if text.isascii():
            return byte_col + 1
        encoded = self._encoded.get(line)
        if encoded is None:
            encoded = self._encoded[line] = text.encode()
        return len(encoded[:byte_col].decode("utf-8", "ignore")) + 1


type Span = tuple[int, int, int, int]  # 0-based start line, start column, end line, end column


def count_lines(lines: Sequence[str], comment_spans: Iterable[Span]) -> LineCounts:
    """Each line is code if anything but whitespace is left once comments are removed, a comment
    line if only comments are on it, and blank otherwise. Columns are characters, ends exclusive."""
    covered: dict[int, list[tuple[int, int]]] = {}
    for start_line, start_col, end_line, end_col in comment_spans:
        for number in range(start_line, min(end_line, len(lines) - 1) + 1):
            start = start_col if number == start_line else 0
            end = end_col if number == end_line else len(lines[number])
            covered.setdefault(number, []).append((start, end))
    code = comment = blank = 0
    for number, text in enumerate(lines):
        if not text.strip():
            blank += 1
            continue
        intervals = covered.get(number)
        if intervals is None:
            code += 1
            continue
        kept: list[str] = []
        position = 0
        for start, end in sorted(intervals):
            if start > position:
                kept.append(text[position:start])
            position = max(position, end)
        kept.append(text[position:])
        if "".join(kept).strip():
            code += 1
        else:
            comment += 1
    return LineCounts(code=code, comment=comment, blank=blank, approximate=False)


def approximate_line_counts(lines: Sequence[str], comment_prefix: str) -> LineCounts:
    """For files that don't tokenize: blank lines, lines starting with the comment prefix, and
    everything else as code. Labeled approximate."""
    blank = sum(1 for text in lines if not text.strip())
    comment = sum(1 for text in lines if text.lstrip().startswith(comment_prefix))
    return LineCounts(
        code=len(lines) - blank - comment, comment=comment, blank=blank, approximate=True
    )
