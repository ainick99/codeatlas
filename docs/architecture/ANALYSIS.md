# CodeAtlas Cloud Studio — Analysis Engine

How the static analysis engine works, what it reports, and where its results are approximate or
incomplete. The decisions behind it are in [ADR-0010](decisions/0010-sandboxed-untrusted-input.md)
(sandbox) and [ADR-0011](decisions/0011-static-analysis-engine.md) (parsers); the code is the
`codeatlas_analysis` package under [`analysis/`](../../analysis/).

Nothing in the engine imports, compiles, installs, builds or executes repository code. Every
structural fact comes from a parser (PRD FR-ANL; Prompt 5: "do not invent dependencies or symbol
relationships").

## 1. Pipeline

The worker runs the whole pipeline in a sandboxed child process
(`python -I -m codeatlas_analysis.sandbox`) that writes one results file.

| Stage | Module | What happens |
|---|---|---|
| 1. Index | `archive`, `classify` | Every entry is validated again (the API's checks are repeated with counted bytes). Paths are known before anything is read, so ignored folders are settled up front |
| 2. Read | `archive` | Regular entries are read with bounded reads and hashed; content is kept only for files an adapter parses and for configuration files, and only up to 1 MiB |
| 3. Parse and extract | `adapters` | Each file is analyzed as soon as it's read, then its bytes are dropped: memory holds results, not the repository |
| 4. Resolve | `resolvers` | Import specifiers are matched against the archive's own (non-ignored) files and configuration |
| 5. Aggregate | `engine` | Module names, references across files, fan-in and fan-out |
| 6. Emit | `results`, `sandbox` | Results schema version 2, bounded by row limits and a byte budget; parsed files' bytes as `contents/<sha256>` for the source view (256 MiB per analysis), which the worker checks against their hashes before storing them |

A bad file never fails the analysis (PRD FR-ANL-6): decoding, syntax and parser-limit problems, and
even a defect in an adapter, become that file's status and diagnostics.

## 2. File statuses

Every archive entry that isn't a folder is listed with exactly one status (PRD FR-ANL-1).

| Status | Meaning | Diagnostic |
|---|---|---|
| `analyzed` | Parsed without errors | — |
| `parse_error` | The parser reported errors. Python: no symbols. JavaScript/TypeScript: what tree-sitter recovered is kept | `syntax_error`, `parse_limit` or `analyzer_error` |
| `skipped_size` | Over the archive's 32 MiB per-entry limit (not read), or over the 1 MiB parse limit (read and hashed, not parsed) | `file_too_large` or `file_not_parsed_size` |
| `skipped_binary` | A supported extension, but a NUL byte in the first 8 KiB | `binary_content` |
| `skipped_ignored` | In a dependency, build, cache or version-control folder (`node_modules`, `dist`, `build`, `.venv`, any folder holding `pyvenv.cfg`, `__pycache__`, `.git`, `vendor` and others: `classify.IGNORED_DIRECTORIES`), or a minified or generated file | `minified_file` or `generated_file` for the last two |
| `skipped_unsupported` | Not Python, JavaScript or TypeScript; common languages are still named (`markdown`, `json`, `go`, …) | — |
| `skipped_not_regular` | A symbolic link, device or other special entry: never followed | — |
| `decode_error` | Not text in its declared encoding (Python: PEP 263 cookie or BOM, otherwise UTF-8) or not UTF-8 (JavaScript/TypeScript) | `decode_error` |

Other diagnostics: `config_unreadable` (a `tsconfig.json`, `jsconfig.json` or `package.json` that
doesn't parse, so it's ignored for resolution) and `result_limit_reached` (snapshot-level, §5).
Diagnostic messages are fixed sentences; they never quote source text.

## 3. What is extracted

Positions are 1-based lines and 1-based character columns (not bytes) of the text after newlines
are normalized to `\n`; end positions are exclusive. Decorated definitions start at the first
decorator.

### Symbols

| Kind | Python | JavaScript / TypeScript |
|---|---|---|
| `class` | `class` statements, nested too | class declarations and named class expressions |
| `function` | `def` and `async def` outside a class body, nested too | function declarations, signatures (`declare function`, overloads), and names bound to arrow functions or function expressions |
| `method` | `def` directly in a class body | methods, method and abstract signatures, and fields holding a function |
| `variable` | module- and class-level names | `let`/`var` at module level; class fields |
| `constant` | UPPER_CASE names, or annotated `Final` | `const` at module level |
| `type_alias` | `type X = …`, or annotated `TypeAlias` | `type` declarations |
| `interface`, `enum`, `namespace` | — | the TypeScript declarations (`declare module "x"` is a namespace) |

A name assigned more than once in the same Python scope is listed once, at its first assignment;
repeated functions and classes (overloads, property setters) are all listed. Destructuring
patterns don't create symbols. Each symbol has a signature (its declaration up to the body, at most
512 characters), the first paragraph of its docstring or JSDoc comment (at most 500), and, for
module-level symbols, an export flag:

- **Python:** listed in a literal `__all__` (`=` and `+=`); without one, a name not starting with
  an underscore.
- **JavaScript/TypeScript:** `export` declarations, `export default`, and names in
  `export { … }`. CommonJS `module.exports` isn't interpreted.

Symbols are keyed by `sha256(path, qualified name, kind, ordinal)` (32 hex characters), so keys are
stable across runs and unique per snapshot.

### Imports (dependency edges)

| Kind | Source |
|---|---|
| `import`, `from_import` | Python `import` and `from … import`; ES `import … from` |
| `type_only_import` | Python imports inside `if TYPE_CHECKING:`; TypeScript `import type` |
| `side_effect_import` | `import "x"` |
| `reexport` | `export … from "x"` |
| `require` | `require("x")` and TypeScript `import x = require("x")` |
| `dynamic_import` | `import("x")` |

Every edge records its specifier as written, the imported names (at most 50), its position and one
**resolution** (PRD FR-ANL-4):

| Resolution | Meaning |
|---|---|
| `resolved` | A file in the archive |
| `stdlib` | Python's standard library (`sys.stdlib_module_names`) or a Node.js built-in |
| `external` | Not in the archive and not standard: a package, named by its top-level name. It isn't checked against any dependency list |
| `unresolved` | Looked for and not found, ambiguous, or outside the archive; the note says which |
| `dynamic` | The specifier isn't a string literal, so it can't be resolved statically |

The resolution rules, with their order, are in the docstrings of
[`resolvers/python.py`](../../analysis/src/codeatlas_analysis/resolvers/python.py) and
[`resolvers/ecmascript.py`](../../analysis/src/codeatlas_analysis/resolvers/ecmascript.py). One Python
`from package import a, b` statement becomes one edge per target file when some names are
submodules.

### References (approximate, PRD FR-ANL-8)

From functions and methods: calls (and `new`, and JSX elements with a capitalized or dotted name)
by plain or dotted name; from classes and interfaces: base classes, `extends` and `implements`;
from any definition: decorators. A reference is matched:

| Confidence | How |
|---|---|
| `name_match` | A definition with that name in the same file, enclosing function scopes first; `self.x`, `cls.x` and `this.x` go to the enclosing class |
| `import_match` | Through a resolved import: an imported name, or an attribute of an imported module, that a top-level definition of the target file has |
| `unresolved` | Not found. Kept for bases and decorators; calls that match nothing are dropped as noise |

No match is called "exact": dynamic dispatch, rebinding and shadowing can always defeat a
name-based match. Calls are deduplicated per caller and target.

### Metrics (PRD FR-ANL-5)

| Metric | Definition | Labeled |
|---|---|---|
| Lines | Per line: **code** if anything but whitespace is left once comments are removed, **comment** if only comments (Python docstrings count as comments), **blank** otherwise. A blank line inside a multi-line string counts as blank | `approximate` when a Python file doesn't tokenize and lines are classified by text alone |
| Cyclomatic complexity | Per function: 1 + decision points. Python: `if`/`elif`, loops, `except` clauses, conditional expressions, comprehension `for` and `if` clauses, extra boolean operands, refutable `case` clauses. JavaScript/TypeScript: `if`, loops, `case` clauses (not `default`), `catch`, conditional expressions, `&&`, `\|\|`, `??`. Nested named functions count separately; lambdas and anonymous callbacks count toward their enclosing function | Always approximate (decision-point counting) |
| Nesting | Deepest block nesting inside a function; `elif` and `else if` chains don't add depth | — |
| Fan-out / fan-in | Distinct other files a file imports / that import it, through resolved edges | — |

Per file the results also carry the symbol count and the maximum and total complexity. A hotspot
ranking combining complexity and size is left to the query layer (Milestone 6).

## 4. Results file (schema version 2)

One canonical JSON document (sorted keys, no whitespace, UTF-8):

| Key | Content |
|---|---|
| `schema_version`, `analyzer_version`, `adapters` | `2`; the `codeatlas-analysis` package version; per adapter, its own version and the parser, grammar and Python versions |
| `status`, `error` | `ok`, `partial` (rows were left out, §5) or `rejected` (with the archive error code and message) |
| `files` | One object per entry, sorted by path: `path`, `size`, `sha256`, `language`, `status`, `module` (dotted Python module or extensionless ES path; `index` files name their folder), `doc`, `lines`, `symbols`, `complexity` (`max`, `total`), `fan_in`, `fan_out` |
| `symbols` | Columns `key`, `file`, `parent`, `kind`, `name`, `qualified_name`, `signature`, `doc`, `exported`, `start_line`, `start_col`, `end_line`, `end_col`, `complexity`, `nesting` |
| `edges` | Columns `file`, `line`, `col`, `kind`, `specifier`, `names`, `resolution`, `target`, `external`, `note` |
| `references` | Columns `source`, `kind`, `name`, `line`, `col`, `target`, `confidence` |
| `diagnostics` | Columns `file`, `severity`, `code`, `message`, `line`, `col` |
| `summary` | File, folder and byte counts; files by status and by language; line totals; row counts; edges by resolution; rows left out per table |

Each table is `{"columns": [...], "rows": [[...], ...]}`, which keeps the file compact and maps
directly onto the database tables (DATA_MODEL §4.4). `file` and `target` are indexes into `files`;
`parent`, `source` and `target` in the symbol tables are symbol keys.

The worker trusts nothing in this file (threat model T-ANL-4). `results.parse_results` accepts only
the exact schema: known keys and enum values, bounded text and numbers, safe sorted paths,
consistent statuses (no symbols in an unparsed file, digests only for read files), parents before
children, resolved edges with targets and only those, references to known symbols, and a summary
that equals what it recomputes from the rows. The SHA-256 of the canonical serialization is the
snapshot's `result_digest`.

## 5. Determinism and limits

The same archive and analyzer version give the same digest (PRD FR-ANL-7, NFR-DET-1, AC-8): entries
are processed in path order, symbols in source order, nothing depends on time, the machine or the
order of the ZIP's entries, and dependency versions that change parse trees (tree-sitter and its
grammars) are pinned to minor versions and recorded in `adapters`. Python's `ast` follows the
interpreter's minor version, which is recorded too.

| Limit (PRD §9) | Default | When reached |
|---|---|---|
| File size parsed | 1 MiB | `skipped_size` with `file_not_parsed_size` |
| Symbols / edges / references | 500,000 / 1,000,000 / 1,000,000 | Later rows dropped; snapshot `partial`; `result_limit_reached` |
| Diagnostics | 10,000 | As above |
| Serialized rows | 48 MiB | As above (results file: 64 MiB hard limit) |
| Analysis time and memory | 15 minutes; 1 GiB address space (Linux) | The job fails (`analysis_timeout`) or the sandbox stops (retried as `analysis_crashed`) |

Rows are kept in order until a table's limit or the shared byte budget runs out, then every later
row of that table is dropped (diagnostics, then edges, symbols and references), so parents always
precede children and references whose symbols were dropped are dropped with them.

## 6. Limitations

These are documented rather than hidden; the API and UI label them (PRD §7.5, threat model T-ANL-6).

**Python**

- Files with syntax errors yield a diagnostic and no symbols: `ast` has no error recovery. Python 2
  code is therefore a `parse_error`.
- The grammar is that of the analyzer's Python (3.14); code using syntax removed since then fails.
- Names defined dynamically (`globals()`, `setattr`, star imports, metaclasses) aren't seen;
  `__all__` built other than from literals is ignored.
- `importlib.import_module` and `__import__` aren't recorded as imports.
- Resolution assumes source roots from package structure (and `src/`, the archive root); it doesn't
  read `pyproject.toml`, `setup.cfg` or `sys.path` changes. A name found in several roots other than
  the importer's own is reported ambiguous rather than picked.

**JavaScript and TypeScript**

- tree-sitter parses syntax, not types: no type checking, inference or overload resolution.
- tree-sitter-typescript 0.23.2 rejects some valid TypeScript. Seen on a real package:
  `import("…")` types inside construct signatures of a `.d.ts` file. Such files get `parse_error`
  with the symbols it recovered; the diagnostic says "syntax errors or syntax it doesn't support".
- Flow annotations and other non-standard syntax in `.js` files produce errors.
- CommonJS exports (`module.exports`, `exports.x`) don't mark symbols exported; destructured
  `require` bindings are followed for references, other CommonJS patterns aren't.
- `import("…")` in type positions (TypeScript import types) isn't recorded as an edge.
- Resolution supports `paths` (one `*`), `baseUrl`, relative `extends`, workspace `package.json`
  names with simple `exports`, `types`, `module` and `main`. Not supported: `include`/`files`
  scoping, project references, `extends` from packages, nested or pattern `exports` conditions,
  bundler aliases, and `imports` (`#internal`) maps.

**Both**

- References are name-based and approximate; inheritance isn't followed (`self.validate()` where
  `validate` comes from a base class stays unmatched), and calls through variables, parameters or
  return values aren't resolved.
- Re-exports aren't followed when matching references (`from pkg import X` where `pkg/__init__.py`
  re-exports `X` from a submodule).
- Complexity is a decision-point count, not a control-flow-graph computation.
- Minified, generated and binary detection are heuristics; a false positive skips a real file, with
  its reason shown.

## 7. Verification

- Golden files (PRD AC-7): one per adapter fixture under `analysis/tests/fixtures/adapters/` and one
  per sample repository under `analysis/tests/fixtures/repositories/` (a Python `src` layout with a
  namespace package, tests, scripts, a virtual environment and build output; a TypeScript monorepo
  with `paths`, a workspace package, CommonJS, a broken file and a bad configuration). They're
  readable JSON, reviewed line by line. After a deliberate change, regenerate them with
  `CODEATLAS_UPDATE_GOLDEN=1` (see LOCAL_DEVELOPMENT.md) and review the diff before committing.
- Tests for every status, resolution rule, tampered results, limits, determinism, pathological
  input (deep nesting, null bytes, long chains), hostile code that would leave traces if run, and
  configuration pointing outside the archive.
- Real code, measured on 2026-12-12 on the development machine (8 logical CPUs) inside the
  `backend-tools` container; these are single runs, not the Milestone 12 performance measurement:

| Corpus | Files analyzed | Time | Symbols / edges | Notes |
|---|---|---|---|---|
| CPython 3.14.11 standard library (slim image, no test suite) | 652 Python | 20.9 s | 25,276 / 3,916 | 2,984 edges resolved inside the archive; no adapter failures |
| `happy-dom` 21.0.4 package | 1,832 JavaScript and `.d.ts` | 8.4 s | 21,704 / 7,265 | 7,068 edges resolved; one `parse_error` (the grammar limitation above) |
| `react-dom` 19.3.1 package | 38 JavaScript | 7.7 s | 4,490 / 84 | Two files over 1 MiB listed, not parsed |
