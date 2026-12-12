"""Python adapter: CPython's ``ast`` for structure and ``tokenize`` for line counts (ADR-0011).

What it extracts from one file's text (PRD FR-ANL-2, FR-ANL-8):

- **Symbols:** classes, functions, methods (functions directly in a class body), nested functions,
  and names assigned at module or class level: ``constant`` when the name is UPPER_CASE or
  annotated ``Final``, ``type_alias`` for ``type X = ...`` or a ``TypeAlias`` annotation,
  ``variable`` otherwise. A name assigned more than once in the same scope is listed once, at its
  first assignment; repeated definitions of functions and classes are all listed.
- **Exports:** module-level names listed in a literal ``__all__``, or, without one, names that
  don't start with an underscore.
- **Imports** anywhere in the file, ``type_only_import`` inside ``if TYPE_CHECKING:``.
- **References** from functions and methods: calls by name or dotted name, and class bases and
  decorators.
- **Complexity** per function: 1 plus ``if``/``elif``, loops, ``except`` clauses, conditional
  expressions, comprehension ``for`` and ``if`` clauses, extra boolean operands and refutable
  ``case`` clauses. Nested functions and classes count separately; lambdas count toward the
  function they're in.

Files with syntax errors get a diagnostic and no symbols: ``ast`` has no error recovery. Nothing
here imports, compiles or executes the code.
"""

import ast
import io
import re
import tokenize
import warnings
from typing import NamedTuple

from codeatlas_analysis.model import (
    MAX_IMPORT_NAMES,
    MAX_NAME,
    MAX_QUALIFIED_NAME,
    MAX_SIGNATURE,
    MAX_SPECIFIER,
    Binding,
    Diagnostic,
    DiagnosticCode,
    FileAnalysis,
    FileStatus,
    ImportKind,
    LineCounts,
    RawImport,
    RawReference,
    ReferenceKind,
    Severity,
    Symbol,
    SymbolKind,
    clip,
    doc_excerpt,
)
from codeatlas_analysis.text import (
    LineIndex,
    Span,
    approximate_line_counts,
    count_lines,
    split_lines,
)

NAME = "python"
VERSION = "1"

_CONSTANT_NAME = re.compile(r"_*[A-Z][A-Z0-9_]*")
_MAX_DOTTED_SEGMENTS = 32
_BLOCKS = (
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.TryStar,
    ast.Match,
)
_DECISIONS = (ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.ExceptHandler)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


class _Scope(NamedTuple):
    kind: str  # "module", "class" or "function"
    parent: int | None  # the enclosing symbol
    prefix: str  # qualified-name prefix, ending in "." unless empty
    function: int | None  # the innermost function: complexity and calls are counted for it
    type_checking: bool  # inside ``if TYPE_CHECKING:``
    depth: int  # block nesting inside the current function


def dotted_name(node: ast.expr) -> str | None:
    """``a``, ``a.b.c``; None for anything else (calls, subscripts, literals)."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute) and len(parts) < _MAX_DOTTED_SEGMENTS:
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def _docstring_node(node: ast.AST) -> ast.Expr | None:
    body = getattr(node, "body", None)
    if body and isinstance(body[0], ast.Expr):
        value = body[0].value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            return body[0]
    return None


def _unparse(node: ast.AST) -> str | None:
    try:
        return ast.unparse(node)
    except RecursionError, ValueError:
        return None


def _type_params(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> str:
    if not node.type_params:
        return ""
    rendered = [_unparse(param) for param in node.type_params]
    return "[" + ", ".join(text or "..." for text in rendered) + "]"


def _function_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    arguments = _unparse(node.args)
    text = f"{prefix} {node.name}{_type_params(node)}({'...' if arguments is None else arguments})"
    if node.returns is not None:
        text += f" -> {_unparse(node.returns) or '...'}"
    return clip(text, MAX_SIGNATURE)


def _class_signature(node: ast.ClassDef) -> str:
    arguments = [_unparse(base) or "..." for base in node.bases]
    arguments += [_unparse(keyword) or "..." for keyword in node.keywords]
    inside = f"({', '.join(arguments)})" if arguments else ""
    return clip(f"class {node.name}{_type_params(node)}{inside}", MAX_SIGNATURE)


def _annotation_kind(annotation: ast.expr | None) -> SymbolKind | None:
    if annotation is None:
        return None
    target = annotation.value if isinstance(annotation, ast.Subscript) else annotation
    name = dotted_name(target)
    if name in {"Final", "typing.Final", "typing_extensions.Final"}:
        return SymbolKind.CONSTANT
    if name in {"TypeAlias", "typing.TypeAlias", "typing_extensions.TypeAlias"}:
        return SymbolKind.TYPE_ALIAS
    return None


def _target_names(target: ast.expr) -> list[ast.Name]:
    names: list[ast.Name] = []
    pending = [target]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Name):
            names.append(node)
        elif isinstance(node, ast.Tuple | ast.List):
            pending.extend(reversed(node.elts))
        elif isinstance(node, ast.Starred):
            pending.append(node.value)
    return names


def _assigns_all(statement: ast.stmt) -> bool:
    if isinstance(statement, ast.Assign):
        return any(
            isinstance(target, ast.Name) and target.id == "__all__" for target in statement.targets
        )
    return (
        isinstance(statement, ast.AnnAssign | ast.AugAssign)
        and isinstance(statement.target, ast.Name)
        and statement.target.id == "__all__"
    )


def _literal_all(module: ast.Module) -> set[str] | None:
    """Names in a module-level ``__all__`` built only from string literals (``=`` and ``+=``);
    None if there's no such list or it's built some other way."""
    names: set[str] | None = None
    for statement in module.body:
        if not _assigns_all(statement):
            continue
        assert isinstance(statement, ast.Assign | ast.AnnAssign | ast.AugAssign)  # noqa: S101
        if not isinstance(statement, ast.AugAssign):
            names = set()
        value = statement.value
        if names is None or not isinstance(value, ast.List | ast.Tuple):
            return None
        for item in value.elts:
            if not (isinstance(item, ast.Constant) and isinstance(item.value, str)):
                return None
            names.add(item.value)
    return names


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _irrefutable(case: ast.match_case) -> bool:
    pattern = case.pattern
    return case.guard is None and isinstance(pattern, ast.MatchAs) and pattern.pattern is None


class _Extractor:
    def __init__(self, lines: list[str]) -> None:
        self.index = LineIndex(lines)
        self.symbols: list[Symbol] = []
        self.imports: list[RawImport] = []
        self.references: list[RawReference] = []
        self.docstrings: list[Span] = []
        self._assigned: set[tuple[int | None, str]] = set()

    # ------------------------------------------------------------ helpers

    def _position(self, node: ast.AST) -> tuple[int, int]:
        line: int = getattr(node, "lineno", 1)
        return line, self.index.column(line, getattr(node, "col_offset", 0))

    def _start(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> ast.AST:
        """Decorated definitions start at their first decorator's ``@``."""
        if not node.decorator_list:
            return node
        first = node.decorator_list[0]
        return ast.Pass(lineno=first.lineno, col_offset=max(first.col_offset - 1, 0))

    def _add_symbol(
        self,
        kind: SymbolKind,
        name: str,
        scope: _Scope,
        node: ast.stmt,
        *,
        start: ast.AST | None = None,
        signature: str | None = None,
        doc: str | None = None,
    ) -> int:
        start_line, start_col = self._position(start or node)
        end_line = node.end_lineno or start_line
        end_col = self.index.column(end_line, node.end_col_offset or 0)
        self.symbols.append(
            Symbol(
                kind=kind,
                name=clip(name, MAX_NAME),
                qualified_name=clip(scope.prefix + name, MAX_QUALIFIED_NAME),
                parent=scope.parent,
                start_line=start_line,
                start_col=start_col,
                end_line=end_line,
                end_col=max(end_col, start_col) if end_line == start_line else end_col,
                signature=signature,
                doc=doc,
            )
        )
        return len(self.symbols) - 1

    def _reference(self, source: int, kind: ReferenceKind, node: ast.expr) -> None:
        name = dotted_name(node)
        if name is not None:
            line, col = self._position(node)
            self.references.append(RawReference(source, kind, clip(name, MAX_SPECIFIER), line, col))

    def _document(
        self, node: ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
    ) -> str | None:
        docstring = _docstring_node(node)
        if docstring is None:
            return None
        start_line, start_col = self._position(docstring)
        end_line = docstring.end_lineno or start_line
        end_col = self.index.column(end_line, docstring.end_col_offset or 0)
        self.docstrings.append((start_line - 1, start_col - 1, end_line - 1, end_col - 1))
        return doc_excerpt(ast.get_docstring(node) or "")

    def _bump(self, scope: _Scope, amount: int = 1) -> None:
        if scope.function is not None and amount > 0:
            symbol = self.symbols[scope.function]
            symbol.complexity = (symbol.complexity or 1) + amount

    def _nest(self, scope: _Scope, depth: int) -> None:
        if scope.function is not None:
            symbol = self.symbols[scope.function]
            symbol.nesting = max(symbol.nesting or 0, depth)

    # ------------------------------------------------------------ the walk

    def run(self, module: ast.Module) -> str | None:
        module_doc = self._document(module)
        exported = _literal_all(module)
        stack: list[tuple[ast.AST, _Scope]] = [
            (statement, _Scope("module", None, "", None, False, 0))
            for statement in reversed(module.body)
        ]
        while stack:
            node, scope = stack.pop()
            self._visit(node, scope, stack)
        for symbol in self.symbols:
            if symbol.parent is None:
                symbol.exported = (
                    symbol.name in exported
                    if exported is not None
                    else not symbol.name.startswith("_")
                )
        return module_doc

    def _visit(self, node: ast.AST, scope: _Scope, stack: list[tuple[ast.AST, _Scope]]) -> None:
        if isinstance(node, ast.ClassDef):
            self._class(node, scope, stack)
        elif isinstance(node, _FUNCTIONS):
            self._function(node, scope, stack)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            self._import(node, scope)
        elif scope.kind != "function" and isinstance(node, ast.Assign | ast.AnnAssign):
            self._assignment(node, scope)
        elif scope.kind != "function" and isinstance(node, ast.TypeAlias):
            self._type_alias(node, scope)
        elif isinstance(node, ast.If):
            self._if(node, scope, stack)
        else:
            self._generic(node, scope, stack)

    def _class(
        self, node: ast.ClassDef, scope: _Scope, stack: list[tuple[ast.AST, _Scope]]
    ) -> None:
        start = self._start(node)
        index = self._add_symbol(
            SymbolKind.CLASS,
            node.name,
            scope,
            node,
            start=start,
            signature=_class_signature(node),
            doc=self._document(node),
        )
        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            self._reference(index, ReferenceKind.DECORATOR, target)
        for base in node.bases:
            target = base.value if isinstance(base, ast.Subscript) else base
            self._reference(index, ReferenceKind.BASE_CLASS, target)
        inner = _Scope("class", index, f"{scope.prefix}{node.name}.", None, scope.type_checking, 0)
        stack.extend((statement, inner) for statement in reversed(node.body))

    def _function(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        scope: _Scope,
        stack: list[tuple[ast.AST, _Scope]],
    ) -> None:
        kind = SymbolKind.METHOD if scope.kind == "class" else SymbolKind.FUNCTION
        start = self._start(node)
        index = self._add_symbol(
            kind,
            node.name,
            scope,
            node,
            start=start,
            signature=_function_signature(node),
            doc=self._document(node),
        )
        self.symbols[index].complexity = 1
        self.symbols[index].nesting = 0
        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            self._reference(index, ReferenceKind.DECORATOR, target)
        inner = _Scope(
            "function", index, f"{scope.prefix}{node.name}.", index, scope.type_checking, 0
        )
        stack.extend((statement, inner) for statement in reversed(node.body))

    def _import(self, node: ast.Import | ast.ImportFrom, scope: _Scope) -> None:
        line, col = self._position(node)
        if isinstance(node, ast.Import):
            kind = ImportKind.TYPE_ONLY_IMPORT if scope.type_checking else ImportKind.IMPORT
            for alias in node.names:
                local = alias.asname or alias.name
                self.imports.append(
                    RawImport(
                        kind=kind,
                        specifier=clip(alias.name, MAX_SPECIFIER),
                        line=line,
                        col=col,
                        bindings=(Binding(local, None),),
                    )
                )
            return
        kind = ImportKind.TYPE_ONLY_IMPORT if scope.type_checking else ImportKind.FROM_IMPORT
        names = tuple(clip(alias.name, MAX_NAME) for alias in node.names[:MAX_IMPORT_NAMES])
        self.imports.append(
            RawImport(
                kind=kind,
                specifier=clip(node.module or "", MAX_SPECIFIER),
                line=line,
                col=col,
                names=names,
                bindings=tuple(
                    Binding(alias.asname or alias.name, alias.name)
                    for alias in node.names
                    if alias.name != "*"
                ),
                level=node.level,
            )
        )

    def _assignment(self, node: ast.Assign | ast.AnnAssign, scope: _Scope) -> None:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        annotation = node.annotation if isinstance(node, ast.AnnAssign) else None
        declared = _annotation_kind(annotation)
        rendered = None if annotation is None else _unparse(annotation)
        for target in targets:
            for name in _target_names(target):
                if (scope.parent, name.id) in self._assigned:
                    continue
                self._assigned.add((scope.parent, name.id))
                kind = declared or (
                    SymbolKind.CONSTANT
                    if _CONSTANT_NAME.fullmatch(name.id)
                    else SymbolKind.VARIABLE
                )
                signature = (
                    None if rendered is None else clip(f"{name.id}: {rendered}", MAX_SIGNATURE)
                )
                self._add_symbol(kind, name.id, scope, node, signature=signature)

    def _type_alias(self, node: ast.TypeAlias, scope: _Scope) -> None:
        name = node.name.id
        params = [_unparse(param) or "..." for param in node.type_params]
        rendered = f"type {name}" + (f"[{', '.join(params)}]" if params else "")
        value = _unparse(node.value)
        signature = clip(f"{rendered} = {value or '...'}", MAX_SIGNATURE)
        self._add_symbol(SymbolKind.TYPE_ALIAS, name, scope, node, signature=signature)

    def _if(self, node: ast.If, scope: _Scope, stack: list[tuple[ast.AST, _Scope]]) -> None:
        inside = scope._replace(type_checking=scope.type_checking or _is_type_checking(node.test))
        if scope.kind == "function":
            self._bump(scope)
            self._nest(scope, scope.depth + 1)
            inside = inside._replace(depth=scope.depth + 1)
        orelse = node.orelse
        if len(orelse) == 1 and isinstance(orelse[0], ast.If):
            stack.append((orelse[0], scope))  # elif: the same nesting level as its if
        else:
            branch = scope._replace(depth=inside.depth)
            stack.extend((statement, branch) for statement in reversed(orelse))
        stack.extend((statement, inside) for statement in reversed(node.body))
        stack.append((node.test, scope))

    def _generic(self, node: ast.AST, scope: _Scope, stack: list[tuple[ast.AST, _Scope]]) -> None:
        if scope.kind == "function":
            self._measure(node, scope)
            if isinstance(node, ast.Call):
                assert scope.function is not None  # noqa: S101 - set for every function scope
                self._reference(scope.function, ReferenceKind.CALL, node.func)
            if isinstance(node, _BLOCKS):
                self._nest(scope, scope.depth + 1)
                scope = scope._replace(depth=scope.depth + 1)
        children = list(ast.iter_child_nodes(node))
        stack.extend((child, scope) for child in reversed(children))

    def _measure(self, node: ast.AST, scope: _Scope) -> None:
        if isinstance(node, _DECISIONS):
            self._bump(scope)
        elif isinstance(node, ast.BoolOp):
            self._bump(scope, len(node.values) - 1)
        elif isinstance(node, ast.comprehension):
            self._bump(scope, 1 + len(node.ifs))
        elif isinstance(node, ast.match_case) and not _irrefutable(node):
            self._bump(scope)


def _line_counts(text: str, lines: list[str], docstrings: list[Span]) -> LineCounts:
    spans = list(docstrings)
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                (start_line, start_col), (end_line, end_col) = token.start, token.end
                spans.append((start_line - 1, start_col, end_line - 1, end_col))
    except tokenize.TokenError, SyntaxError:
        return approximate_line_counts(lines, "#")
    return count_lines(lines, spans)


def _parse_failure(
    lines: list[str], code: DiagnosticCode, message: str, line: int | None, col: int | None
) -> FileAnalysis:
    return FileAnalysis(
        status=FileStatus.PARSE_ERROR,
        lines=approximate_line_counts(lines, "#"),
        diagnostics=[Diagnostic(Severity.ERROR, code, message, line, col)],
    )


def analyze(text: str) -> FileAnalysis:
    """Analyze one Python file's text (newlines already normalized). Pure: no I/O."""
    lines = split_lines(text)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # invalid escape sequences and the like
            module = ast.parse(text, type_comments=False)
    except SyntaxError as exc:  # also IndentationError and TabError
        line = exc.lineno if isinstance(exc.lineno, int) and exc.lineno > 0 else None
        col = (
            exc.offset
            if line is not None and isinstance(exc.offset, int) and exc.offset > 0
            else None
        )
        return _parse_failure(
            lines,
            DiagnosticCode.SYNTAX_ERROR,
            "The file has a syntax error, so no symbols were extracted from it.",
            line,
            col,
        )
    except ValueError:
        return _parse_failure(
            lines, DiagnosticCode.SYNTAX_ERROR, "The file isn't valid Python source.", None, None
        )
    except RecursionError, MemoryError:
        return _parse_failure(
            lines,
            DiagnosticCode.PARSE_LIMIT,
            "The file is nested too deeply or is too large for the parser.",
            None,
            None,
        )

    extractor = _Extractor(lines)
    module_doc = extractor.run(module)
    return FileAnalysis(
        status=FileStatus.ANALYZED,
        lines=_line_counts(text, lines, extractor.docstrings),
        symbols=extractor.symbols,
        imports=extractor.imports,
        references=extractor.references,
        doc=module_doc,
    )
