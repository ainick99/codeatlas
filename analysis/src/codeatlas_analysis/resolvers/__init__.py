"""Stage 5: resolving import specifiers to files in the archive (ADR-0011).

Resolution only ever looks at the archive's own paths and configuration files. Whatever can't be
matched is classified (standard library, external package, dynamic) or left unresolved with a
note that says why; nothing is guessed (PRD FR-ANL-4).
"""

import posixpath
from dataclasses import dataclass

from codeatlas_analysis.model import Binding, Resolution


@dataclass(frozen=True, slots=True)
class Outcome:
    resolution: Resolution
    target: str | None = None  # an archive path, for RESOLVED only
    external: str | None = None  # the package or standard-library module, for STDLIB and EXTERNAL
    note: str | None = None  # why, for UNRESOLVED
    names: tuple[str, ...] | None = None  # the imported names this outcome covers (None: all)
    bindings: tuple[Binding, ...] | None = None  # the bindings it covers (None: all)


def unresolved(note: str) -> Outcome:
    return Outcome(Resolution.UNRESOLVED, note=note)


def parent_directory(path: str) -> str:
    return posixpath.dirname(path)


def join_inside(directory: str, relative: str) -> str | None:
    """Join and normalize; None if the result leaves the archive."""
    joined = posixpath.normpath(posixpath.join(directory, relative)) if relative else directory
    if joined == ".":
        return ""
    if joined == ".." or joined.startswith(("../", "/")):
        return None
    return joined
