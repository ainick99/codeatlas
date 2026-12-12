"""Rendering generated documents (threat model T-WEB-2): repository strings can't format, link or
inject HTML into exported Markdown, and rendering is a pure function of the content."""

import json

import pytest

from codeatlas.documents.content import (
    column,
    facts,
    location,
    md_cell,
    md_code,
    md_text,
    paragraph,
    render_json,
    render_markdown,
    table,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("plain text, with (parentheses).", "plain text, with (parentheses)."),
        ("<img src=x onerror=alert(1)>", r"\<img src=x onerror=alert(1)\>"),
        ("[click](javascript:alert(1))", r"\[click\](javascript:alert(1))"),
        ("**bold** _it_ `code` ~strike~", r"\*\*bold\*\* \_it\_ \`code\` \~strike\~"),
        ("a | b & c", r"a \| b \& c"),
        ("two\nlines\u2028here", "two lines here"),
        ("0.2.0", "0.2.0"),
    ],
)
def test_text_is_escaped(value: str, expected: str) -> None:
    assert md_text(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("# heading", r"\# heading"),
        ("> quote", r"\> quote"),
        ("- item", r"\- item"),
        ("+ item", r"\+ item"),
        ("1. ordered", r"1\. ordered"),
        ("12) ordered", r"12\) ordered"),
        ("1.5 is a number", r"1\.5 is a number"),
    ],
)
def test_block_starts_are_escaped_only_where_a_block_starts(value: str, expected: str) -> None:
    assert md_text(value, starts_block=True) == expected
    assert md_text(value) == value.replace(">", r"\>")


def test_code_spans_survive_backticks() -> None:
    assert md_code("plain") == "`plain`"
    assert md_code("a`b") == "``a`b``"
    assert md_code("`edge`") == "`` `edge` ``"


def test_cells() -> None:
    assert md_cell(None) == "—"
    assert md_cell(1234567) == "1,234,567"
    assert md_cell(2.25) == "2.2"
    assert md_cell(location("src/a|b.ts", 12)) == r"`src/a\|b.ts`:12"
    assert md_cell(location("src/a.ts")) == "`src/a.ts`"
    assert md_cell("x|y") == r"x\|y"


def test_rendering_is_deterministic_and_independent_of_key_order() -> None:
    content = {
        "schema": "codeatlas.document.v1",
        "title": "Demo",
        "label": None,
        "intro": [],
        "sections": [
            {
                "id": "s",
                "title": "Section",
                "blocks": [
                    paragraph("- not a list"),
                    facts([("Files", 3)]),
                    table(
                        "Files",
                        [column("path", "File"), column("n", "Lines", right=True)],
                        [{"path": location("a.py", 1), "n": 2}],
                        total=5,
                    ),
                    table("Empty", [column("x", "X")], [], empty="Nothing here."),
                ],
            }
        ],
    }
    reordered = json.loads(json.dumps(content, sort_keys=True))

    markdown = render_markdown(content)

    assert markdown == render_markdown(reordered)
    assert render_json(content) == render_json(reordered)
    assert markdown.endswith("\n")
    assert r"\- not a list" in markdown
    assert "| `a.py`:1 | 2 |" in markdown
    assert "| --- | ---: |" in markdown
    assert "Showing 1 of 5." in markdown
    assert "Nothing here." in markdown


def test_ai_documents_carry_their_label_first() -> None:
    markdown = render_markdown(
        {"title": "Explain", "label": "AI-generated", "intro": [], "sections": []}
    )

    assert markdown.splitlines()[:3] == ["# Explain", "", "> **AI-generated**"]
