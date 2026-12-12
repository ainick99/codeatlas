"""Best-effort removal of obvious secrets from code before it can reach a provider (threat model
T-AI-2). It catches common shapes (private key blocks, cloud and service tokens, credentials
assigned to secret-looking names); it can't catch everything, which the disclosure says.
"""

import re

REPLACEMENT = "[REDACTED]"

_PATTERNS: tuple[re.Pattern[str], ...] = (
    # PEM private keys, whole blocks.
    re.compile(
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
        re.DOTALL,
    ),
    # Provider and service tokens with recognizable prefixes.
    re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}\b"),
    re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}\b"),
    re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}\b"),
    # JSON Web Tokens.
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    # Credentials in URLs: scheme://user:password@host
    re.compile(r"(?<=://)[^\s/:@'\"]+:[^\s/@'\"]+(?=@)"),
)

# A quoted value assigned to a secret-looking name: password = "...", "apiKey": '...'.
_ASSIGNMENT = re.compile(
    r"""(?ix)
    (?P<name>[\w.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key
        |client[_-]?secret|credentials?|auth)[\w.-]*)
    (?P<sep>["']?\s*[:=]>?\s*)
    (?P<quote>["'`])(?P<value>[^"'`\n]{6,})(?P=quote)
    """
)


def redact(text: str) -> tuple[str, int]:
    """The text with likely secrets replaced, and how many replacements were made."""
    count = 0

    def substitute(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return REPLACEMENT

    for pattern in _PATTERNS:
        text = pattern.sub(substitute, text)

    def assignment(match: re.Match[str]) -> str:
        nonlocal count
        if match.group("value") == REPLACEMENT:
            return match.group(0)
        count += 1
        quote = match.group("quote")
        return f"{match.group('name')}{match.group('sep')}{quote}{REPLACEMENT}{quote}"

    return _ASSIGNMENT.sub(assignment, text), count
