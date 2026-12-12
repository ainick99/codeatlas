"""Language adapters (SYSTEM_DESIGN §9.2): pure functions from one file's text to its analysis.

Adding a language means adding an adapter here, a resolver in ``resolvers`` and fixtures; the
results schema, the worker and the API don't change.
"""

import platform

from codeatlas_analysis.adapters import ecmascript, python
from codeatlas_analysis.model import FileAnalysis


def analyze_source(language: str, path: str, text: str) -> FileAnalysis:
    """Dispatch by language ("python", "javascript" or "typescript"); the path only picks the
    grammar (``.tsx`` versus ``.ts``)."""
    if language == "python":
        return python.analyze(text)
    return ecmascript.analyze(text, ecmascript.grammar_for(path))


def adapter_versions() -> dict[str, dict[str, str]]:
    """Recorded with every snapshot: a change here can change results (PRD FR-ANL-7)."""
    return {
        python.NAME: {
            "adapter": python.VERSION,
            "parser": "cpython-ast",
            "python": platform.python_version(),
        },
        ecmascript.NAME: {"adapter": ecmascript.VERSION, **ecmascript.versions()},
    }
