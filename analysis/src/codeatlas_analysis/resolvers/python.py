"""Python import resolution and module names.

- **Source roots.** A file's root is the first folder above it that isn't a package (has no
  ``__init__.py``): ``src/pkg/mod.py`` with ``src/pkg/__init__.py`` has the root ``src`` and the
  module name ``pkg.mod``. The archive root and ``src`` are always candidate roots, so namespace
  packages (PEP 420) resolve from there.
- **Absolute imports** are looked up under the importing file's own root first, then under every
  other root. One match resolves; several matches in other roots are ambiguous and left
  unresolved.
- **Relative imports** count their dots up from the importing file's folder and never leave the
  archive.
- ``from package import name`` resolves ``name`` to ``package/name.py`` when that submodule
  exists, and to the package's ``__init__.py`` otherwise, which can split one statement into
  several edges.
- What isn't in the archive is ``stdlib`` when its top-level name is in
  ``sys.stdlib_module_names`` and ``external`` otherwise. ``external`` means "not in the archive
  and not standard": it isn't checked against any dependency list.
"""

import posixpath
import sys
from collections.abc import Iterable

from codeatlas_analysis.model import Binding, RawImport, Resolution
from codeatlas_analysis.resolvers import Outcome, parent_directory, unresolved

STANDARD_LIBRARY = frozenset(sys.stdlib_module_names)
_INIT_FILES = ("__init__.py", "__init__.pyi")
_NAMESPACE = "<namespace>"


def _strip_extension(path: str) -> str:
    return path.rsplit(".", 1)[0]


class PythonResolver:
    def __init__(self, paths: Iterable[str], directories: frozenset[str]) -> None:
        self._files = frozenset(paths)
        self._directories = directories
        python = [path for path in self._files if path.endswith((".py", ".pyi"))]
        self._packages = frozenset(
            posixpath.dirname(path) for path in python if posixpath.basename(path) in _INIT_FILES
        )
        roots = {self.root_of(path) for path in python} | {""}
        if "src" in directories:
            roots.add("src")
        self._roots = sorted(roots, key=lambda root: (root.count("/") + bool(root), root))

    def root_of(self, path: str) -> str:
        folder = posixpath.dirname(path)
        while folder and folder in self._packages:
            folder = posixpath.dirname(folder)
        return folder

    def module_name(self, path: str) -> str:
        root = self.root_of(path)
        relative = path[len(root) + 1 :] if root else path
        parts = _strip_extension(relative).split("/")
        if parts[-1] == "__init__" and len(parts) > 1:
            parts.pop()
        return ".".join(parts)

    def _module(self, base: str, dotted: str) -> str | None:
        """The file for a dotted module under a base folder, ``_NAMESPACE`` for a folder without
        an ``__init__`` file, or None."""
        stem = posixpath.join(base, *dotted.split(".")) if dotted else base
        candidates = [f"{stem}.py", f"{stem}.pyi"] if dotted else []
        candidates += [posixpath.join(stem, name) for name in _INIT_FILES]
        for candidate in candidates:
            if candidate in self._files:
                return candidate
        if not dotted or stem in self._directories:  # "from . import x": the folder itself
            return _NAMESPACE
        return None

    def _locate(self, source: str, raw: RawImport) -> tuple[list[tuple[str, str]], str | None]:
        """Candidate (base, match) pairs for the imported module, or a reason it can't be
        looked up."""
        if raw.level > 0:
            base = posixpath.dirname(source)
            for _ in range(raw.level - 1):
                if not base:
                    return [], "The relative import goes above the archive root."
                base = parent_directory(base)
            match = self._module(base, raw.specifier)
            return ([(base, match)] if match is not None else []), None
        own = self.root_of(source)
        found = self._module(own, raw.specifier)
        if found is not None and found != _NAMESPACE:
            return [(own, found)], None
        others = [
            (root, match)
            for root in self._roots
            if root != own and (match := self._module(root, raw.specifier)) is not None
        ]
        files = [pair for pair in others if pair[1] != _NAMESPACE]
        if files:
            return files, None
        if found == _NAMESPACE:
            return [(own, found)], None
        return others[:1], None

    def resolve(self, source: str, raw: RawImport) -> list[Outcome]:
        candidates, problem = self._locate(source, raw)
        if problem is not None:
            return [unresolved(problem)]
        if len(candidates) > 1:
            return [unresolved(f"Ambiguous: {len(candidates)} files in the archive match.")]
        is_from = bool(raw.names)
        if not candidates:
            if raw.level > 0:
                return [unresolved("No matching file in the archive.")]
            top = raw.specifier.split(".", 1)[0]
            kind = Resolution.STDLIB if top in STANDARD_LIBRARY else Resolution.EXTERNAL
            return [Outcome(kind, external=top)]
        base, match = candidates[0]
        if not is_from:
            if match == _NAMESPACE:
                return [unresolved("A namespace package (a folder without __init__.py).")]
            return [Outcome(Resolution.RESOLVED, target=match)]
        return self._split_from_import(base, match, raw)

    def _split_from_import(self, base: str, match: str, raw: RawImport) -> list[Outcome]:
        outcomes: list[Outcome] = []
        remaining: list[str] = []
        for name in raw.names:
            dotted = f"{raw.specifier}.{name}" if raw.specifier else name
            submodule = None if name == "*" else self._module(base, dotted)
            if submodule is not None and submodule != _NAMESPACE:
                bindings = tuple(
                    Binding(binding.local, None)
                    for binding in raw.bindings
                    if binding.imported == name
                )
                outcomes.append(
                    Outcome(Resolution.RESOLVED, target=submodule, names=(name,), bindings=bindings)
                )
            else:
                remaining.append(name)
        if remaining:
            names = tuple(remaining)
            bindings = tuple(binding for binding in raw.bindings if binding.imported in remaining)
            if match == _NAMESPACE:
                outcomes.insert(
                    0,
                    Outcome(
                        Resolution.UNRESOLVED,
                        note="A namespace package (a folder without __init__.py).",
                        names=names,
                        bindings=bindings,
                    ),
                )
            else:
                outcomes.insert(
                    0, Outcome(Resolution.RESOLVED, target=match, names=names, bindings=bindings)
                )
        return outcomes
