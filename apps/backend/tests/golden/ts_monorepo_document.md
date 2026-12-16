# Monorepo: technical overview

## Project summary

This document was generated from the static analysis of the uploaded archive. Every figure and list below comes from the analysis index: the code was parsed, never run, and nothing was summarized or inferred by a language model.

- **Files:** 13
- **Files parsed:** 8
- **Folders:** 7
- **Lines of code:** 58
- **Comment lines:** 1
- **Symbols:** 17
- **Import statements:** 15
- **Imports resolved to files in the archive:** 9
- **Analysis:** complete

*Files by language*

| Language | Files | Lines of code |
| --- | ---: | ---: |
| typescript | 7 | 52 |
| json | 4 | 0 |
| javascript | 2 | 6 |

## Module inventory

Each parsed source file is a module. Imported by and Imports count the files connected by resolved imports. The description is the module's own documentation comment or docstring, quoted, when it has one.

*Folders (up to 2 levels deep)*

| Folder | Files | Lines of code | Symbols |
| --- | ---: | ---: | ---: |
| `packages` | 3 | 1 | 1 |
| `packages/broken-config` | 1 | 0 | 0 |
| `packages/ui` | 2 | 1 | 1 |
| `src` | 8 | 57 | 16 |
| `src/components` | 2 | 9 | 3 |
| `src/utils` | 1 | 14 | 6 |

*Modules*

| Module | Language | Lines of code | Symbols | Imported by | Imports | Description |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `packages/ui/src/index.ts` | typescript | 1 | 1 | 1 | 0 | — |
| `src/broken.ts` | typescript | 5 | 1 | 0 | 1 | Parsed with errors: facts may be partial. |
| `src/components/Button.tsx` | typescript | 8 | 3 | 1 | 1 | — |
| `src/components/index.ts` | typescript | 1 | 0 | 1 | 1 | — |
| `src/index.ts` | typescript | 16 | 1 | 0 | 4 | — |
| `src/legacy.cjs` | javascript | 6 | 2 | 0 | 1 | — |
| `src/types.ts` | typescript | 7 | 3 | 1 | 0 | — |
| `src/utils/math.ts` | typescript | 14 | 6 | 4 | 0 | Arithmetic helpers. |

## Dependency overview

- **Resolved to a file in the archive:** 9
- **Standard library or runtime:** 2
- **External package:** 2
- **Not resolved:** 1
- **Dynamic (not a literal):** 1

*Imports between folders (resolved imports only)*

| From folder | To folder | Imports |
| --- | --- | ---: |
| `src` | `src/utils` | 3 |
| `src` | `packages/ui/src` | 1 |
| `src` | `src/components` | 1 |
| `src/components` | `src/utils` | 1 |

*Most depended-on files*

| File | Imported by |
| --- | ---: |
| `src/utils/math.ts` | 4 |
| `packages/ui/src/index.ts` | 1 |
| `src/components/Button.tsx` | 1 |
| `src/components/index.ts` | 1 |
| `src/types.ts` | 1 |

*Packages imported from outside the archive*

| Package | Kind | Imports |
| --- | --- | ---: |
| fs | standard library | 1 |
| lodash | external | 1 |
| path | standard library | 1 |
| react | external | 1 |

## Size and complexity

Complexity is approximate cyclomatic complexity counted from the syntax tree. The hotspot score is total complexity multiplied by log2(2 + lines of code); it is a starting point for review, not a measure of quality.

*Largest files*

| File | Lines of code |
| --- | ---: |
| `src/index.ts` | 16 |
| `src/utils/math.ts` | 14 |
| `src/components/Button.tsx` | 8 |
| `src/types.ts` | 7 |
| `src/legacy.cjs` | 6 |
| `src/broken.ts` | 5 |
| `packages/ui/src/index.ts` | 1 |
| `src/components/index.ts` | 1 |

*Most complex functions, by file*

| File | Highest complexity |
| --- | ---: |
| `src/broken.ts` | 1 |
| `src/components/Button.tsx` | 1 |
| `src/index.ts` | 1 |
| `src/legacy.cjs` | 1 |
| `src/utils/math.ts` | 1 |

*Hotspots (approximate)*

| File | Score |
| --- | ---: |
| `src/utils/math.ts` | 16.0 |
| `src/components/Button.tsx` | 6.6 |
| `src/index.ts` | 4.2 |
| `src/legacy.cjs` | 3.0 |
| `src/broken.ts` | 2.8 |

## Symbol index

*Symbols in file order*

| Symbol | Kind | Defined at | Exported | Signature |
| --- | --- | --- | --- | --- |
| theme | constant | `packages/ui/src/index.ts`:1 | yes | — |
| before | function | `src/broken.ts`:3 | yes | function before(): number |
| ButtonProps | type alias | `src/components/Button.tsx`:3 | no | type ButtonProps = { size: number; label: string }; |
| Button | function | `src/components/Button.tsx`:5 | yes | function Button({ size, label }: ButtonProps) |
| IconButton | function | `src/components/Button.tsx`:9 | yes | function IconButton(props: ButtonProps) |
| main | function | `src/index.ts`:12 | yes | async function main(file: string): Promise\<number\> |
| lodash | constant | `src/legacy.cjs`:2 | no | — |
| legacyTotal | function | `src/legacy.cjs`:4 | no | function legacyTotal(values) |
| Shape | interface | `src/types.ts`:1 | yes | interface Shape |
| Polygon | interface | `src/types.ts`:5 | yes | interface Polygon extends Shape |
| Sides | type alias | `src/types.ts`:9 | yes | type Sides = Shape\["sides"\]; |
| add | function | `src/utils/math.ts`:3 | yes | function add(a: number, b: number): number |
| square | function | `src/utils/math.ts`:7 | yes | square = (value: number): number =\> |
| multiply | function | `src/utils/math.ts`:9 | no | function multiply(a: number, b: number): number |
| Calculator | class | `src/utils/math.ts`:13 | yes | class Calculator |
| Calculator.total | variable | `src/utils/math.ts`:14 | no | — |
| Calculator.push | method | `src/utils/math.ts`:16 | no | push(value: number): this |

## Diagnostics

Diagnostics are what the analyzer reported while parsing: syntax errors, limits it reached and imports it could not follow. They are not lint results.

*Diagnostics by code*

| Severity | Code | Count |
| --- | --- | ---: |
| error | syntax\_error | 1 |
| info | minified\_file | 1 |
| warning | config\_unreadable | 1 |

*Diagnostics in file order*

| Severity | Code | Where | Message |
| --- | --- | --- | --- |
| warning | config\_unreadable | `packages/broken-config/tsconfig.json` | This configuration file couldn't be parsed, so it was ignored for import resolution. |
| error | syntax\_error | `src/broken.ts`:7 | The parser found syntax errors or syntax it doesn't support, so symbols and imports from this file may be incomplete. |
| info | minified\_file | `src/vendor.min.js` | The file looks minified, so it wasn't parsed. |

## Known limitations

- The code was analyzed statically and never run, so behavior that only exists at run time (reflection, monkey-patching, dependency injection, generated code, configuration) is not in this document.
- References between symbols are approximate: they are matched by name and import, without type checking.
- Complexity and line counts are approximate where the language adapter says so.
- 1 import with a computed specifier could not be followed.
- 1 import could not be resolved to a file or package, so dependency lists and impact may be incomplete.
- 1 file had syntax the parser could not read completely.
- 5 files were not parsed (skipped: dependency, build or generated code (including minified files): 1; skipped: language not supported: 4).

*Files that were not parsed*

| File | Reason |
| --- | --- |
| `package.json` | skipped: language not supported |
| `packages/broken-config/tsconfig.json` | skipped: language not supported |
| `packages/ui/package.json` | skipped: language not supported |
| `src/vendor.min.js` | skipped: dependency, build or generated code (including minified files) |
| `tsconfig.json` | skipped: language not supported |

*Imports that could not be resolved*

| Where | Import | Why |
| --- | --- | --- |
| `src/index.ts`:8 | ./polyfills | No matching file in the archive. |

- **Analyzer version:** 0.2.1
- **Results digest (SHA-256):** ce96566291263ea9e7eace7cec3c41391b888d5ea223e6cd6109b91129d7b871
- **Document generator:** doc.v1

*Parsers*

| Adapter | Versions |
| --- | --- |
| ecmascript | adapter 1, tree\_sitter 0.27.0, tree\_sitter\_javascript 0.25.0, tree\_sitter\_typescript 0.23.2 |
| python | adapter 1, parser cpython-ast, python 3.14.11 |
