"""Checking a provider's answer against its evidence (PRD FR-AI-2; threat model T-AI-3).

A claim is kept only if it cites at least one evidence item, every cited ID is in the pack, and
every file, symbol or package it names in backticks appears in the evidence it cites. The rest
are rejected with a reason code and never shown. This catches made-up citations and names; it
can't prove a claim reads its evidence correctly, which the label on every answer says.
"""

import re

from codeatlas.ai.contracts import (
    MAX_CLAIM_CHARS,
    MAX_CLAIMS,
    MAX_EVIDENCE_PER_CLAIM,
    MAX_LIMITATIONS,
    AcceptedClaim,
    EvidencePack,
    GroundedAnswer,
    ModelAnswer,
    RejectedClaim,
)

_NAMED = re.compile(r"`([^`\n]{1,200})`")
_ID = re.compile(r"^[A-Z][0-9]{1,4}$")


def _named_things(text: str) -> list[str]:
    return [name.strip() for name in _NAMED.findall(text) if name.strip()]


_FILE_EXTENSIONS = frozenset(
    {"py", "pyi", "js", "jsx", "mjs", "cjs", "ts", "tsx", "mts", "cts", "json", "md", "txt"}
)


def _supported(name: str, sources: str) -> bool:
    """A named thing is supported when the cited evidence mentions it. A path needs the whole
    path or its file name; a dotted name like ``Calculator.push()`` may be supported by its
    last part (``push``) as a whole word, but never by a bare file extension."""
    name = name.strip().removesuffix("()")
    if name in sources:
        return True
    if "/" in name:
        return name.rsplit("/", 1)[-1] in sources and "." in name.rsplit("/", 1)[-1]
    tail = re.split(r"\.|::|:", name)[-1]
    if tail == name or tail.lower() in _FILE_EXTENSIONS or len(tail) < 3:
        return False
    return re.search(rf"(?<![\w$]){re.escape(tail)}(?![\w$])", sources) is not None


def validate(answer: ModelAnswer, pack: EvidencePack) -> GroundedAnswer:
    known = pack.by_id()
    accepted: list[AcceptedClaim] = []
    rejected: list[RejectedClaim] = []
    for claim in answer.claims[: MAX_CLAIMS * 2]:
        text = " ".join(claim.text.split())
        ids = list(dict.fromkeys(item.strip().upper() for item in claim.evidence if item.strip()))
        if not text:
            rejected.append(RejectedClaim("empty"))
        elif len(text) > MAX_CLAIM_CHARS:
            rejected.append(RejectedClaim("too_long"))
        elif not ids:
            rejected.append(RejectedClaim("no_evidence"))
        elif len(ids) > MAX_EVIDENCE_PER_CLAIM or any(
            not _ID.match(item) or item not in known for item in ids
        ):
            rejected.append(RejectedClaim("unknown_evidence"))
        else:
            cited = tuple(known[item] for item in ids)
            sources = "\n".join(item.mentions() for item in cited)
            if not all(_supported(name, sources) for name in _named_things(text)):
                rejected.append(RejectedClaim("unsupported_name"))
            elif len(accepted) < MAX_CLAIMS:
                accepted.append(AcceptedClaim(text, cited))
    limitations = tuple(
        " ".join(item.split())[:MAX_CLAIM_CHARS]
        for item in answer.limitations[:MAX_LIMITATIONS]
        if item.strip()
    )
    return GroundedAnswer(tuple(accepted), tuple(rejected), limitations)
