"""JavaScript and TypeScript import resolution.

In order:

1. ``node:`` specifiers are the runtime's standard library.
2. Relative specifiers (``./``, ``../``) are joined to the importing file's folder and probed:
   the exact path, then ``.ts``, ``.tsx``, ``.d.ts``, ``.js``, ``.jsx``, ``.mjs``, ``.cjs``,
   ``.mts``, ``.cts`` and ``.json`` appended, then ``index`` with those extensions. A ``.js``
   specifier also finds the ``.ts``/``.tsx`` source it's compiled from (``.mjs`` → ``.mts``,
   ``.cjs`` → ``.cts``).
3. For other specifiers, the nearest ``tsconfig.json`` (or ``jsconfig.json``) above the importing
   file: its ``paths`` patterns (the longest matching prefix wins), then ``baseUrl``. ``extends``
   is followed for relative paths inside the archive; ``include``, ``files``, project references
   and extended configurations from packages are not interpreted.
4. Workspace packages: a ``package.json`` in the archive whose ``name`` matches. A subpath is
   probed inside the package; the package itself through ``exports`` (a string, or the ``.``
   entry's ``types``, ``import``, ``module``, ``default``, ``require`` or ``node`` condition when
   it's a string), ``types``, ``typings``, ``module``, ``main``, then ``index``.
5. Node.js built-in module names are the standard library; other bare specifiers are external
   packages, named by their first segment (two for ``@scope/name``).

Specifiers that aren't string literals are ``dynamic``. Configuration files that don't parse are
reported and skipped.
"""

import posixpath
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from codeatlas_analysis.model import MAX_EXTERNAL, RawImport, Resolution, clip
from codeatlas_analysis.resolvers import Outcome, join_inside, unresolved
from codeatlas_analysis.resolvers.jsonc import ConfigError, parse

NODE_BUILTINS = frozenset(
    {
        "assert",
        "async_hooks",
        "buffer",
        "child_process",
        "cluster",
        "console",
        "constants",
        "crypto",
        "dgram",
        "diagnostics_channel",
        "dns",
        "domain",
        "events",
        "fs",
        "http",
        "http2",
        "https",
        "inspector",
        "module",
        "net",
        "os",
        "path",
        "perf_hooks",
        "process",
        "punycode",
        "querystring",
        "readline",
        "repl",
        "stream",
        "string_decoder",
        "sys",
        "timers",
        "tls",
        "trace_events",
        "tty",
        "url",
        "util",
        "v8",
        "vm",
        "wasi",
        "worker_threads",
        "zlib",
    }
)

_EXTENSIONS = (".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".json")
_SOURCES_FOR_OUTPUT = {
    ".js": (".ts", ".tsx"),
    ".jsx": (".tsx",),
    ".mjs": (".mts",),
    ".cjs": (".cts",),
}
_CONDITIONS = ("types", "import", "module", "default", "require", "node")
_PROTOCOL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
_PROJECT_CONFIGS = ("tsconfig.json", "jsconfig.json")  # tsconfig.json wins in the same folder
_MAX_EXTENDS = 8
UNREADABLE = "This configuration file couldn't be parsed, so it was ignored for import resolution."


@dataclass(frozen=True, slots=True)
class _Config:
    base_url: str | None
    paths: tuple[tuple[str, tuple[str, ...]], ...]
    paths_base: str


@dataclass(frozen=True, slots=True)
class _Package:
    directory: str
    entries: tuple[str, ...]


def package_name(specifier: str) -> str:
    if specifier.startswith("@"):
        return "/".join(specifier.split("/", 2)[:2])
    return specifier.split("/", 1)[0]


def _entries(manifest: dict[str, object]) -> tuple[str, ...]:
    values: list[str] = []
    exports = manifest.get("exports")
    if isinstance(exports, dict):
        root = exports.get(".") if any(str(key).startswith(".") for key in exports) else exports
        if isinstance(root, str):
            values.append(root)
        elif isinstance(root, dict):
            values += [root[name] for name in _CONDITIONS if isinstance(root.get(name), str)]
    elif isinstance(exports, str):
        values.append(exports)
    for field in ("types", "typings", "module", "main"):
        value = manifest.get(field)
        if isinstance(value, str):
            values.append(value)
    return tuple(values)


class EcmascriptResolver:
    def __init__(
        self, paths: Iterable[str], directories: frozenset[str], configs: Mapping[str, bytes]
    ) -> None:
        self._files = frozenset(paths)
        self._directories = directories
        self.problems: dict[str, str] = {}  # configuration path -> why it was ignored
        parsed: dict[str, dict[str, object]] = {}
        for path in sorted(configs):
            try:
                value = parse(configs[path])
            except ConfigError:
                self.problems[path] = UNREADABLE
                continue
            if isinstance(value, dict):
                parsed[path] = value
            else:
                self.problems[path] = UNREADABLE

        self._configs: dict[str, _Config] = {}
        for path in sorted(parsed):
            folder, name = posixpath.split(path)
            if name in _PROJECT_CONFIGS and folder not in self._configs:
                base_url, paths_map, paths_dir = self._options(path, parsed, 0)
                self._configs[folder] = _Config(
                    base_url=base_url,
                    paths=paths_map or (),
                    paths_base=base_url if base_url is not None else (paths_dir or folder),
                )

        self._packages: dict[str, _Package | None] = {}
        for path, manifest in sorted(parsed.items()):
            declared = manifest.get("name")
            if posixpath.basename(path) != "package.json" or not isinstance(declared, str):
                continue
            if not declared:
                continue
            package = _Package(posixpath.dirname(path), _entries(manifest))
            self._packages[declared] = None if declared in self._packages else package
        self._config_cache: dict[str, _Config | None] = {}

    def _options(
        self, path: str, parsed: dict[str, dict[str, object]], depth: int
    ) -> tuple[str | None, tuple[tuple[str, tuple[str, ...]], ...] | None, str | None]:
        """``baseUrl``, ``paths`` and the folder ``paths`` is relative to without ``baseUrl``,
        following relative ``extends`` (later configurations override earlier ones)."""
        data = parsed.get(path, {})
        folder = posixpath.dirname(path)
        base_url: str | None = None
        paths: tuple[tuple[str, tuple[str, ...]], ...] | None = None
        paths_dir: str | None = None
        extends = data.get("extends")
        parents = (
            [extends] if isinstance(extends, str) else extends if isinstance(extends, list) else []
        )
        for parent in parents:
            if not isinstance(parent, str) or not parent.startswith(".") or depth >= _MAX_EXTENDS:
                continue
            target = join_inside(folder, parent)
            if target is not None and not target.endswith(".json"):
                target += ".json"
            if target in parsed:
                inherited = self._options(target, parsed, depth + 1)
                base_url = inherited[0] if inherited[0] is not None else base_url
                if inherited[1] is not None:
                    paths, paths_dir = inherited[1], inherited[2]
        options = data.get("compilerOptions")
        if isinstance(options, dict):
            if isinstance(options.get("baseUrl"), str):
                base_url = join_inside(folder, options["baseUrl"])
            mapping = options.get("paths")
            if isinstance(mapping, dict):
                paths = tuple(
                    (pattern, tuple(item for item in targets if isinstance(item, str)))
                    for pattern, targets in sorted(mapping.items())
                    if isinstance(pattern, str) and isinstance(targets, list)
                )
                paths_dir = folder
        return base_url, paths, paths_dir

    def _config_for(self, source: str) -> _Config | None:
        folder = posixpath.dirname(source)
        if folder in self._config_cache:
            return self._config_cache[folder]
        current = folder
        while True:
            if current in self._configs:
                found: _Config | None = self._configs[current]
                break
            if not current:
                found = None
                break
            current = posixpath.dirname(current)
        self._config_cache[folder] = found
        return found

    def _probe(self, target: str | None) -> str | None:
        if target is None:
            return None
        if target in self._files:
            return target
        stem, extension = posixpath.splitext(target)
        for source in _SOURCES_FOR_OUTPUT.get(extension, ()):
            if stem + source in self._files:
                return stem + source
        for suffix in _EXTENSIONS:
            if target and target + suffix in self._files:
                return target + suffix
        for suffix in _EXTENSIONS:
            index = posixpath.join(target, "index" + suffix)
            if index in self._files:
                return index
        return None

    @staticmethod
    def _match(config: _Config, specifier: str) -> tuple[str, ...] | None:
        best: tuple[str, ...] | None = None
        best_prefix = -1
        for pattern, targets in config.paths:
            if "*" not in pattern:
                if pattern == specifier:
                    return targets
                continue
            prefix, _, suffix = pattern.partition("*")
            if (
                specifier.startswith(prefix)
                and specifier.endswith(suffix)
                and len(specifier) >= len(prefix) + len(suffix)
                and len(prefix) > best_prefix
            ):
                star = specifier[len(prefix) : len(specifier) - len(suffix)]
                best = tuple(target.replace("*", star, 1) for target in targets)
                best_prefix = len(prefix)
        return best

    def resolve(self, source: str, raw: RawImport) -> list[Outcome]:
        if not raw.literal:
            return [Outcome(Resolution.DYNAMIC, note="The specifier isn't a string literal.")]
        specifier = raw.specifier
        if not specifier:
            return [unresolved("The specifier is empty.")]
        if specifier.startswith("node:"):
            return [Outcome(Resolution.STDLIB, external=package_name(specifier[5:]))]
        if specifier in {".", ".."} or specifier.startswith(("./", "../")):
            target = join_inside(posixpath.dirname(source), specifier)
            if target is None:
                return [unresolved("The path goes above the archive root.")]
            return [self._outcome(self._probe(target), "No matching file in the archive.")]
        if specifier.startswith("/"):
            return [unresolved("An absolute path can't be resolved inside the archive.")]
        if _PROTOCOL.match(specifier):
            return [unresolved("A URL or protocol specifier.")]

        config = self._config_for(source)
        matched_pattern = False
        if config is not None:
            candidates = self._match(config, specifier) if config.paths else None
            if candidates is not None:
                matched_pattern = True
                for candidate in candidates:
                    found = self._probe(join_inside(config.paths_base, candidate))
                    if found is not None:
                        return [Outcome(Resolution.RESOLVED, target=found)]
            if config.base_url is not None:
                found = self._probe(join_inside(config.base_url, specifier))
                if found is not None:
                    return [Outcome(Resolution.RESOLVED, target=found)]

        name = package_name(specifier)
        if name in self._packages:
            return [self._workspace(self._packages[name], specifier[len(name) :].lstrip("/"))]
        if matched_pattern:
            return [unresolved("It matches a tsconfig paths pattern, but no file was found.")]
        if name in NODE_BUILTINS:
            return [Outcome(Resolution.STDLIB, external=name)]
        return [Outcome(Resolution.EXTERNAL, external=clip(name, MAX_EXTERNAL))]

    def _workspace(self, package: _Package | None, subpath: str) -> Outcome:
        if package is None:
            return unresolved("Ambiguous: several package.json files in the archive use this name.")
        if subpath:
            found = self._probe(join_inside(package.directory, subpath))
            return self._outcome(found, "The workspace package has no matching file.")
        for entry in package.entries:
            found = self._probe(join_inside(package.directory, entry))
            if found is not None:
                return Outcome(Resolution.RESOLVED, target=found)
        found = self._probe(join_inside(package.directory, "index"))
        return self._outcome(found, "The workspace package's entry point isn't in the archive.")

    @staticmethod
    def _outcome(found: str | None, note: str) -> Outcome:
        if found is None:
            return unresolved(note)
        return Outcome(Resolution.RESOLVED, target=found)
