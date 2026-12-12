"""JSON with comments and trailing commas, as ``tsconfig.json`` and ``jsconfig.json`` allow.

Comments are removed and trailing commas dropped outside string literals, then the standard
``json`` parser does the rest. Input comes from the archive, so failures are reported, not raised.
"""

import json


class ConfigError(Exception):
    pass


def _without_comments(text: str) -> str:
    kept: list[str] = []
    position, length = 0, len(text)
    while position < length:
        char = text[position]
        if char == '"':
            end = position + 1
            while end < length and text[end] != '"':
                end += 2 if text[end] == "\\" else 1
            kept.append(text[position : end + 1])
            position = end + 1
        elif text.startswith("//", position):
            newline = text.find("\n", position)
            position = length if newline < 0 else newline
        elif text.startswith("/*", position):
            close = text.find("*/", position + 2)
            if close < 0:
                raise ConfigError("an unterminated comment")
            kept.append(" ")
            position = close + 2
        else:
            kept.append(char)
            position += 1
    return "".join(kept)


def _without_trailing_commas(text: str) -> str:
    kept: list[str] = []
    position, length = 0, len(text)
    while position < length:
        char = text[position]
        if char == '"':
            end = position + 1
            while end < length and text[end] != '"':
                end += 2 if text[end] == "\\" else 1
            kept.append(text[position : end + 1])
            position = end + 1
            continue
        if char == ",":
            following = position + 1
            while following < length and text[following] in " \t\r\n":
                following += 1
            if following < length and text[following] in "]}":
                position += 1
                continue
        kept.append(char)
        position += 1
    return "".join(kept)


def parse(data: bytes) -> object:
    try:
        text = data.decode("utf-8-sig")
        return json.loads(_without_trailing_commas(_without_comments(text)))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ConfigError(str(type(exc).__name__)) from exc
