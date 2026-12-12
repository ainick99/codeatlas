"""The structure of a generated document and its Markdown rendering (SYSTEM_DESIGN §11).

A document is a title, provenance and sections of typed blocks: paragraphs, fact lists, tables and
lists. Cells are plain values or source locations (``{"path": ..., "line": ...}``). The web app
renders the blocks directly, so it never turns Markdown into HTML (threat model T-WEB-2); Markdown
is an export format, rendered here with every repository string escaped, so a file or symbol name
can't inject links, HTML or formatting into a reader's Markdown viewer.

Rendering is a pure function of the content: the same content gives byte-identical output.
"""

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Literal, NotRequired, TypedDict

DOCUMENT_SCHEMA = "codeatlas.document.v1"


class Location(TypedDict):
    path: str
    line: int | None


type Cell = str | int | float | Location | None


class Column(TypedDict):
    key: str
    label: str
    align: NotRequired[Literal["left", "right"]]


class Truncation(TypedDict):
    shown: int
    total: int


class ParagraphBlock(TypedDict):
    type: Literal["paragraph"]
    text: str


class Fact(TypedDict):
    label: str
    value: Cell


class FactsBlock(TypedDict):
    type: Literal["facts"]
    items: list[Fact]


class TableBlock(TypedDict):
    type: Literal["table"]
    caption: str
    columns: list[Column]
    rows: list[dict[str, Cell]]
    truncated: Truncation | None
    empty: str


class ListBlock(TypedDict):
    type: Literal["list"]
    items: list[str]


class Citation(TypedDict):
    id: str
    kind: str
    label: str
    location: Location


class Claim(TypedDict):
    text: str
    evidence: list[Citation]


class ClaimsBlock(TypedDict):
    """AI-generated statements, each with the indexed evidence it cites (ADR-0014)."""

    type: Literal["claims"]
    items: list[Claim]


type Block = ParagraphBlock | FactsBlock | TableBlock | ListBlock | ClaimsBlock


class Section(TypedDict):
    id: str
    title: str
    blocks: list[Block]


# ---------------------------------------------------------------- builders


def paragraph(text: str) -> ParagraphBlock:
    return {"type": "paragraph", "text": text}


def facts(items: Iterable[tuple[str, Cell]]) -> FactsBlock:
    return {"type": "facts", "items": [{"label": label, "value": value} for label, value in items]}


def table(
    caption: str,
    columns: Sequence[Column],
    rows: Sequence[dict[str, Cell]],
    *,
    total: int | None = None,
    empty: str = "None.",
) -> TableBlock:
    total = len(rows) if total is None else total
    return {
        "type": "table",
        "caption": caption,
        "columns": list(columns),
        "rows": list(rows),
        "truncated": {"shown": len(rows), "total": total} if total > len(rows) else None,
        "empty": empty,
    }


def column(key: str, label: str, *, right: bool = False) -> Column:
    result: Column = {"key": key, "label": label}
    if right:
        result["align"] = "right"
    return result


def location(path: str, line: int | None = None) -> Location:
    return {"path": path, "line": line}


def bullet_list(items: Iterable[str]) -> ListBlock:
    return {"type": "list", "items": list(items)}


# ---------------------------------------------------------------- Markdown

# Characters that start emphasis, code, links, HTML or entities anywhere in a line. With brackets
# escaped no link can form, so parentheses can stay as they are.
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_\[\]<>|&~])")
# Characters that only mean something at the start of a line: headings, quotes, list items.
_LINE_START = re.compile(r"^(?:[#>+=-]|\d+(?=[.)]))")
_LINE_BREAKS = re.compile(r"[\r\n\t\u2028\u2029]+")


def md_text(value: str, *, starts_block: bool = False) -> str:
    """Repository or user text as literal Markdown: one line, with every character that could
    format, link or embed HTML escaped. Text that starts a paragraph or list item also has a
    leading heading, quote or list marker escaped."""
    text = _MARKDOWN_SPECIAL.sub(r"\\\1", _LINE_BREAKS.sub(" ", value).strip())
    match = _LINE_START.match(text) if starts_block else None
    if match is None:
        return text
    if text[0].isdigit():  # "1." or "1)" would start an ordered list
        return f"{text[: match.end()]}\\{text[match.end() :]}"
    return "\\" + text


def md_code(value: str) -> str:
    """Inline code that can't be closed early by backticks inside the value."""
    value = _LINE_BREAKS.sub(" ", value)
    longest = max((len(run) for run in re.findall(r"`+", value)), default=0)
    fence = "`" * (longest + 1)
    padding = " " if value.startswith("`") or value.endswith("`") or not value else ""
    return f"{fence}{padding}{value}{padding}{fence}"


def md_cell(value: Cell) -> str:
    match value:
        case None:
            return "—"
        case bool():
            return "yes" if value else "no"
        case int():
            return f"{value:,}"
        case float():
            return f"{value:,.1f}"
        case str():
            return md_text(value)  # escapes | already
        case _:
            path = md_code(value["path"]).replace("|", "\\|")
            return f"{path}:{value['line']}" if value.get("line") else path


def _render_block(block: Mapping[str, Any]) -> list[str]:
    kind = block["type"]
    if kind == "paragraph":
        return [md_text(block["text"], starts_block=True), ""]
    if kind == "list":
        return [*(f"- {md_text(item, starts_block=True)}" for item in block["items"]), ""]
    if kind == "claims":
        lines = []
        for claim in block["items"]:
            sources = ", ".join(
                f"{md_text(item['id'])} {md_cell(item['location'])}" for item in claim["evidence"]
            )
            lines.append(f"- {md_text(claim['text'], starts_block=True)} (evidence: {sources})")
        return [*lines, ""]
    if kind == "facts":
        return [
            *(
                f"- **{md_text(item['label'])}:** {md_cell(item['value'])}"
                for item in block["items"]
            ),
            "",
        ]
    # table
    lines = [f"*{md_text(block['caption'])}*", ""]
    if not block["rows"]:
        return [*lines, md_text(block["empty"]), ""]
    columns = block["columns"]
    lines.append("| " + " | ".join(md_text(col["label"]) for col in columns) + " |")
    lines.append(
        "| "
        + " | ".join("---:" if col.get("align") == "right" else "---" for col in columns)
        + " |"
    )
    for row in block["rows"]:
        lines.append("| " + " | ".join(md_cell(row.get(col["key"])) for col in columns) + " |")
    lines.append("")
    if block.get("truncated"):
        shown, total = block["truncated"]["shown"], block["truncated"]["total"]
        lines += [f"Showing {shown:,} of {total:,}.", ""]
    return lines


def render_markdown(content: Mapping[str, Any]) -> str:
    """The document as Markdown. AI explanations carry their label on the first line."""
    lines = [f"# {md_text(content['title'])}", ""]
    if content.get("label"):
        lines += [f"> **{md_text(content['label'])}**", ""]
    for intro in content.get("intro", []):
        lines += [md_text(intro, starts_block=True), ""]
    for section in content["sections"]:
        lines += [f"## {md_text(section['title'])}", ""]
        for block in section["blocks"]:
            lines += _render_block(block)
    return "\n".join(lines).rstrip("\n") + "\n"


def render_json(content: Mapping[str, Any]) -> str:
    """The document as JSON with sorted keys, so stored and freshly built content render alike."""
    return json.dumps(content, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
