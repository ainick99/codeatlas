# ADR-0011: Static analysis engine

- **Status:** Accepted — approved by the owner on 2026-12-11
- **Date:** 2026-12-11

## Context

The MVP must extract files, modules, imports, symbols, definitions, references where supported,
source locations, parse errors and supported metrics for Python and JavaScript/TypeScript, without
executing code, deterministically and with versioned output. Parser adapters must make new
languages possible. The engine runs inside the sandbox ([ADR-0010](0010-sandboxed-untrusted-input.md)).

## Options considered

| Option | Strengths | Weaknesses |
|---|---|---|
| **Python `ast` for Python; tree-sitter for JavaScript/TypeScript** (chosen) | `ast` is exact for valid Python and has no dependencies; tree-sitter is error-tolerant, fast, widely used, and has grammars for many languages | `ast` gives nothing for files with syntax errors; tree-sitter gives syntax, not types |
| tree-sitter for Python too | One uniform adapter; partial results for broken files | Less precise than `ast` for valid code |
| TypeScript compiler API in a Node.js subprocess | Real module resolution and types | Brings a Node.js runtime and a large toolchain into the sandbox; TypeScript 7's native compiler changes the API |
| Language servers (Pyright, tsserver) | Rich semantics | Heavy, stateful, slow to start, designed for editors |
| SCIP indexers (scip-python, scip-typescript) | Precise cross-references | Depend on the same heavy toolchains; a good later addition for references |
| ctags-style taggers | Very fast, many languages | Definitions only; weak import information |

## Decision

- **Language-neutral model:** files, directories, modules, symbols (with parent, kind, range,
  signature, docstring excerpt, export flag), dependency edges (with specifier, kind, location and
  resolution status), approximate references (with confidence), diagnostics and metrics. Versioned
  by `schema_version`; every snapshot records `analyzer_version` and adapter and grammar versions.
- **Adapters:** `python` (CPython `ast` plus `tokenize` for comment and blank lines; PEP 263
  encoding detection) and `ecmascript` (tree-sitter with the JavaScript grammar for `.js`, `.mjs`,
  `.cjs`, `.jsx`; the TypeScript grammar for `.ts`, `.mts`, `.cts`; the TSX grammar for `.tsx`).
  Adapters are pure functions of a file's bytes and path.
- **Resolvers:**
  - Python: repository source roots (top-level packages, `src/` layouts), relative imports by level,
    `sys.stdlib_module_names` to classify the standard library; everything else external or
    unresolved with a reason.
  - JavaScript/TypeScript: relative specifiers with extension and `index` probing; `tsconfig.json`
    `baseUrl` and `paths` (parsed as JSON with comments, only from inside the archive); workspace
    package names from `package.json`; bare specifiers as external packages; non-literal `import()`
    and `require()` as `dynamic`.
- **Metrics:** lines of code, comment and blank lines; symbol counts; cyclomatic complexity per
  function counted from decision points (labeled approximate); maximum nesting depth; fan-in and
  fan-out from resolved edges. Hotspot ranking combines complexity and size with a documented
  formula.
- **Determinism:** sorted traversal, stable symbol keys from path, qualified name, kind and
  ordinal, no timestamps in results, canonical JSON, SHA-256 digest stored per snapshot.
- **Robustness:** 1 MiB parse limit per file; iterative tree walks; recursion errors and decode
  errors become diagnostics; minified and generated files detected by name and line-length
  heuristics and skipped with a reason.

## Consequences

- Python files with syntax errors produce a diagnostic and no symbols in the MVP (tree-sitter
  fallback for partial results is a possible later addition).
- Module resolution is best effort and labeled; TypeScript project references, conditional
  `exports` maps and bundler-specific aliases are partially or not supported (documented in
  Milestone 5).
- New languages need an adapter, a resolver and fixtures; storage and API don't change.

## Verification

Local probe on 2026-12-11 (Python 3.14.2, Windows, throwaway environment): tree-sitter 0.27.0 loaded
tree-sitter-javascript 0.25.0 (language ABI 15) and tree-sitter-typescript 0.23.2 (TypeScript and
TSX, ABI 14); parsed valid JavaScript, TypeScript and TSX without errors; flagged broken JavaScript
with `has_error`; and returned import sources through `QueryCursor(query).captures(...)`.
`sys.stdlib_module_names` is available (297 entries in 3.14.2).
