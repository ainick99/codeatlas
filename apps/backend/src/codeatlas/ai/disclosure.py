"""What a workspace owner accepts before AI explanations are enabled (PRD FR-AI-1, NFR-PRIV-2).

Versioned: changing what is sent, to whom, or the retention terms is a new ``DISCLOSURE_VERSION``,
and workspaces that accepted an older version have to accept again before AI runs. The retention
summary was checked against Anthropic's published policies on 2026-12-12 (docs/privacy/AI.md).
"""

from dataclasses import dataclass

DISCLOSURE_VERSION = "2026-12-12"


@dataclass(frozen=True, slots=True)
class Disclosure:
    version: str
    provider: str
    sent: tuple[str, ...]
    not_sent: tuple[str, ...]
    retention: tuple[str, ...]
    links: tuple[tuple[str, str], ...]


ANTHROPIC = Disclosure(
    version=DISCLOSURE_VERSION,
    provider="Anthropic (Claude API)",
    sent=(
        "For each module someone asks to explain: its path, its figures (lines, symbols, how "
        "many files import it), its symbols' names, signatures and documentation comments, its "
        "imports and the paths of files that import it, and the analyzer's diagnostics for it.",
        "Excerpts of that module's source code, up to about 24,000 characters, with obvious "
        "secrets (keys, tokens, passwords in code) replaced. Replacing secrets is best effort.",
    ),
    not_sent=(
        "The contents of any other file, the archive itself, and anything about your account or "
        "your workspace's members.",
        "Anything at all until an owner enables AI here, and nothing for modules nobody asks "
        "about.",
    ),
    retention=(
        "Anthropic's commercial policy deletes API inputs and outputs within 30 days. Content "
        "flagged by its trust and safety systems can be kept for up to 2 years, and data can be "
        "kept longer where the law requires it.",
        "Anthropic's API documentation says retained API data isn't used for model training "
        "without the customer's permission.",
        "CodeAtlas stores the explanation it shows you, and for each request only token counts, "
        "status and timing: never the prompt or the answer in its logs.",
    ),
    links=(
        (
            "Anthropic: API and data retention",
            "https://platform.claude.com/docs/en/manage-claude/api-and-data-retention",
        ),
        (
            "Anthropic: how long organization data is stored",
            "https://privacy.claude.com/en/articles/"
            "7996866-how-long-do-you-store-my-organization-s-data",
        ),
        ("Anthropic: Privacy Policy", "https://www.anthropic.com/legal/privacy"),
    ),
)

MOCK = Disclosure(
    version=DISCLOSURE_VERSION,
    provider="Mock provider (development only)",
    sent=("Nothing leaves this server: the mock answers from the evidence deterministically.",),
    not_sent=("Everything: the mock provider makes no network requests.",),
    retention=("Explanations are stored in CodeAtlas like any other document.",),
    links=(),
)


def disclosure_for(provider: str) -> Disclosure:
    return MOCK if provider == "mock" else ANTHROPIC
