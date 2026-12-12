"""Import resolution rules (ADR-0011; PRD FR-ANL-4): resolved inside the archive, classified,
or unresolved with a reason; never guessed."""

import pytest

from codeatlas_analysis.model import Binding, ImportKind, RawImport, Resolution
from codeatlas_analysis.resolvers import Outcome
from codeatlas_analysis.resolvers.ecmascript import EcmascriptResolver
from codeatlas_analysis.resolvers.jsonc import ConfigError, parse
from codeatlas_analysis.resolvers.python import PythonResolver


def folders(paths: list[str]) -> frozenset[str]:
    result: set[str] = set()
    for path in paths:
        parts = path.split("/")[:-1]
        result.update("/".join(parts[:depth]) for depth in range(1, len(parts) + 1))
    return frozenset(result)


def python_resolver(paths: list[str]) -> PythonResolver:
    return PythonResolver(paths, folders(paths))


def plain(specifier: str) -> RawImport:
    return RawImport(ImportKind.IMPORT, specifier, 1, 1, bindings=(Binding(specifier, None),))


def from_import(specifier: str, *names: str, level: int = 0) -> RawImport:
    return RawImport(
        ImportKind.FROM_IMPORT,
        specifier,
        1,
        1,
        names=names,
        bindings=tuple(Binding(name, name) for name in names if name != "*"),
        level=level,
    )


PYTHON_TREE = [
    "src/shop/__init__.py",
    "src/shop/models.py",
    "src/shop/api/__init__.py",
    "src/shop/api/views.py",
    "tests/test_models.py",
    "tools/a/common/util.py",
    "tools/b/common/util.py",
    "tools/a/run.py",
    "tools/b/run.py",
    "plugins/loader.py",
    "__init__.py",
]


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("src/shop/models.py", "shop.models"),
        ("src/shop/__init__.py", "shop"),
        ("src/shop/api/views.py", "shop.api.views"),
        ("tests/test_models.py", "test_models"),
        ("__init__.py", "__init__"),
    ],
)
def test_python_module_names_follow_package_roots(path: str, module: str) -> None:
    assert python_resolver(PYTHON_TREE).module_name(path) == module


def test_python_absolute_imports_search_the_source_roots() -> None:
    resolver = python_resolver(PYTHON_TREE)

    assert resolver.resolve("tests/test_models.py", plain("shop.models")) == [
        Outcome(Resolution.RESOLVED, target="src/shop/models.py")
    ]
    assert resolver.resolve("tests/test_models.py", plain("os.path")) == [
        Outcome(Resolution.STDLIB, external="os")
    ]
    assert resolver.resolve("tests/test_models.py", plain("requests.adapters")) == [
        Outcome(Resolution.EXTERNAL, external="requests")
    ]


def test_python_own_root_wins_and_other_matches_are_ambiguous() -> None:
    resolver = python_resolver(PYTHON_TREE)

    assert resolver.resolve("tools/a/run.py", plain("common.util")) == [
        Outcome(Resolution.RESOLVED, target="tools/a/common/util.py")
    ]
    (outcome,) = resolver.resolve("tests/test_models.py", plain("common.util"))
    assert outcome.resolution is Resolution.UNRESOLVED
    assert outcome.note is not None
    assert outcome.note.startswith("Ambiguous: 2")


def test_python_relative_imports_count_dots_and_stay_inside() -> None:
    resolver = python_resolver(PYTHON_TREE)

    assert resolver.resolve("src/shop/api/views.py", from_import("models", "Item", level=2)) == [
        Outcome(
            Resolution.RESOLVED,
            target="src/shop/models.py",
            names=("Item",),
            bindings=(Binding("Item", "Item"),),
        )
    ]
    (outcome,) = resolver.resolve("plugins/loader.py", from_import("x", "y", level=3))
    assert outcome.resolution is Resolution.UNRESOLVED
    assert outcome.note == "The relative import goes above the archive root."
    (outcome,) = resolver.resolve("src/shop/models.py", from_import("missing", "y", level=1))
    assert outcome.resolution is Resolution.UNRESOLVED


def test_python_from_imports_split_into_submodules() -> None:
    resolver = python_resolver(PYTHON_TREE)

    outcomes = resolver.resolve("src/shop/models.py", from_import("shop.api", "views", "router"))

    assert outcomes == [
        Outcome(
            Resolution.RESOLVED,
            target="src/shop/api/__init__.py",
            names=("router",),
            bindings=(Binding("router", "router"),),
        ),
        Outcome(
            Resolution.RESOLVED,
            target="src/shop/api/views.py",
            names=("views",),
            bindings=(Binding("views", None),),
        ),
    ]


def test_python_namespace_packages() -> None:
    resolver = python_resolver(PYTHON_TREE)

    (outcome,) = resolver.resolve("src/shop/models.py", plain("plugins"))
    assert outcome.resolution is Resolution.UNRESOLVED
    assert outcome.note == "A namespace package (a folder without __init__.py)."
    assert resolver.resolve("src/shop/models.py", from_import("plugins", "loader")) == [
        Outcome(
            Resolution.RESOLVED,
            target="plugins/loader.py",
            names=("loader",),
            bindings=(Binding("loader", None),),
        )
    ]


def test_jsonc_accepts_comments_and_trailing_commas() -> None:
    text = (
        b'{\n // line\n "a": "x // not a comment /* nor this */",\n'
        b' /* block */ "b": [1, 2,],\n "c": "q\\"uote",\n}'
    )

    assert parse(text) == {"a": "x // not a comment /* nor this */", "b": [1, 2], "c": 'q"uote'}


@pytest.mark.parametrize("text", [b"{ /* open", b"{ not json }", b"\xff\xfe", b"[" * 100_000])
def test_jsonc_reports_bad_input(text: bytes) -> None:
    with pytest.raises(ConfigError):
        parse(text)


ES_TREE = [
    "src/app.ts",
    "src/util.ts",
    "src/legacy.js",
    "src/lib/index.tsx",
    "src/data.json",
    "src/feature/sub/deep.ts",
    "src/shared/button.tsx",
    "types/global.d.ts",
    "packages/ui/package.json",
    "packages/ui/src/index.ts",
    "packages/ui/src/theme.ts",
    "packages/core/package.json",
    "packages/core/lib/main.js",
    "packages/core/tsconfig.json",
    "packages/core/lib/use.js",
    "dup/one/package.json",
    "dup/two/package.json",
    "tsconfig.base.json",
    "tsconfig.json",
]
CONFIGS = {
    # paths are relative to baseUrl, here inherited from the base configuration (as in TypeScript)
    "tsconfig.base.json": b'{"compilerOptions": {"baseUrl": "src"}}',
    "tsconfig.json": (
        b'{"extends": "./tsconfig.base", "compilerOptions": {"paths": {"@/*": ["*"], '
        b'"@/feature/*": ["feature/sub/*"], "@shared/*": ["shared/*"], '
        b'"#missing/*": ["../nowhere/*"]}}}'
    ),
    "packages/ui/package.json": (
        b'{"name": "@acme/ui", "main": "dist/index.js", '
        b'"exports": {".": {"types": "./src/index.ts"}}}'
    ),
    "packages/core/package.json": b'{"name": "core", "main": "lib/main.js"}',
    "packages/core/tsconfig.json": b"{ broken",
    "dup/one/package.json": b'{"name": "twin"}',
    "dup/two/package.json": b'{"name": "twin"}',
}


def es_resolve(source: str, specifier: str, *, literal: bool = True) -> Outcome:
    resolver = EcmascriptResolver(ES_TREE, folders(ES_TREE), CONFIGS)
    raw = RawImport(ImportKind.IMPORT, specifier, 1, 1, literal=literal)
    (outcome,) = resolver.resolve(source, raw)
    return outcome


@pytest.mark.parametrize(
    ("specifier", "target"),
    [
        ("./util", "src/util.ts"),
        ("./util.js", "src/util.ts"),
        ("./legacy.js", "src/legacy.js"),
        ("./lib", "src/lib/index.tsx"),
        ("./data.json", "src/data.json"),
        ("../types/global", "types/global.d.ts"),
        ("@/util", "src/util.ts"),
        ("@/feature/deep", "src/feature/sub/deep.ts"),
        ("@shared/button", "src/shared/button.tsx"),
        ("util", "src/util.ts"),
        ("@acme/ui", "packages/ui/src/index.ts"),
        ("@acme/ui/src/theme", "packages/ui/src/theme.ts"),
        ("core", "packages/core/lib/main.js"),
    ],
)
def test_ecmascript_specifiers_resolve_to_archive_files(specifier: str, target: str) -> None:
    assert es_resolve("src/app.ts", specifier) == Outcome(Resolution.RESOLVED, target=target)


@pytest.mark.parametrize(
    ("specifier", "expected"),
    [
        ("node:fs/promises", Outcome(Resolution.STDLIB, external="fs")),
        ("path", Outcome(Resolution.STDLIB, external="path")),
        ("react-dom/client", Outcome(Resolution.EXTERNAL, external="react-dom")),
        ("@tanstack/query/core", Outcome(Resolution.EXTERNAL, external="@tanstack/query")),
    ],
)
def test_ecmascript_classifies_what_is_not_in_the_archive(
    specifier: str, expected: Outcome
) -> None:
    assert es_resolve("src/app.ts", specifier) == expected


@pytest.mark.parametrize(
    ("source", "specifier", "note"),
    [
        ("src/app.ts", "./nothing", "No matching file in the archive."),
        ("src/app.ts", "../../outside", "The path goes above the archive root."),
        ("src/app.ts", "/abs/path", "An absolute path can't be resolved inside the archive."),
        ("src/app.ts", "https://esm.sh/x", "A URL or protocol specifier."),
        ("src/app.ts", "#missing/x", "It matches a tsconfig paths pattern, but no file was found."),
        (
            "src/app.ts",
            "twin",
            "Ambiguous: several package.json files in the archive use this name.",
        ),
        ("src/app.ts", "core/missing", "The workspace package has no matching file."),
        ("src/app.ts", "", "The specifier is empty."),
    ],
)
def test_ecmascript_unresolved_specifiers_say_why(source: str, specifier: str, note: str) -> None:
    assert es_resolve(source, specifier) == Outcome(Resolution.UNRESOLVED, note=note)


def test_ecmascript_non_literal_specifiers_are_dynamic() -> None:
    assert es_resolve("src/app.ts", "", literal=False).resolution is Resolution.DYNAMIC


def test_unreadable_configuration_is_reported_and_ignored() -> None:
    resolver = EcmascriptResolver(ES_TREE, folders(ES_TREE), CONFIGS)

    assert sorted(resolver.problems) == ["packages/core/tsconfig.json"]
    raw = RawImport(ImportKind.IMPORT, "./main.js", 1, 1)
    assert resolver.resolve("packages/core/lib/use.js", raw) == [
        Outcome(Resolution.RESOLVED, target="packages/core/lib/main.js")
    ]


def test_configuration_never_reaches_outside_the_archive() -> None:
    """Threat model T-ANL-5: extends and baseUrl that point outside are ignored; nothing is read
    from the filesystem by a repository-supplied path."""
    paths = ["app/tsconfig.json", "app/src/main.ts", "app/src/util.ts"]
    configs = {
        "app/tsconfig.json": (
            b'{"extends": "../../../etc/tsconfig.json", '
            b'"compilerOptions": {"baseUrl": "../../..", "paths": {"x/*": ["/etc/*"]}}}'
        )
    }
    resolver = EcmascriptResolver(paths, folders(paths), configs)

    assert resolver.problems == {}
    for specifier in ("x/passwd", "util", "etc/passwd"):
        (outcome,) = resolver.resolve(
            "app/src/main.ts", RawImport(ImportKind.IMPORT, specifier, 1, 1)
        )
        assert outcome.target is None
