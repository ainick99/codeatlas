"""JavaScript and TypeScript adapter: tree-sitter grammars (ADR-0011).

``.js``, ``.mjs``, ``.cjs`` and ``.jsx`` use the JavaScript grammar (which includes JSX), ``.ts``,
``.mts`` and ``.cts`` the TypeScript grammar, and ``.tsx`` the TSX grammar.

What it extracts from one file's text (PRD FR-ANL-3, FR-ANL-8):

- **Symbols:** function, class and (TypeScript) interface, type alias, enum and namespace
  declarations; class methods, method signatures and fields (fields holding a function count as
  methods); module-level ``const`` (``constant``), ``let`` and ``var`` (``variable``) names, where a
  name bound to a function or class expression becomes a ``function`` or ``class``; and functions
  declared or bound with ``const``/``let`` inside other functions. Destructuring patterns don't
  become symbols.
- **Exports:** ``export`` declarations, ``export default``, and names in ``export { ... }``.
  CommonJS ``module.exports`` isn't interpreted.
- **Imports:** ``import`` (``type_only_import`` for ``import type``, ``side_effect_import`` for
  ``import "x"``), re-exports, ``require()`` and ``import()`` (``literal`` is false when the
  argument isn't a string, which makes the edge ``dynamic``) and TypeScript ``import x =
  require()``.
- **References** from functions and methods: calls and ``new`` by name or dotted name, JSX
  elements whose names start with a capital letter (components), class ``extends`` and
  ``implements``, interface ``extends`` and decorators.
- **Complexity** per function: 1 plus ``if``, loops, ``case`` clauses, ``catch``, conditional
  expressions and ``&&``, ``||`` and ``??``. Anonymous functions count toward the function they're
  in; anonymous functions at module level (callbacks passed to top-level calls) aren't attributed
  to any symbol.

tree-sitter recovers from syntax errors, so files with errors keep the symbols it could read,
with status ``parse_error`` and a diagnostic. Nothing here executes the code.
"""

from importlib.metadata import version
from typing import NamedTuple

import tree_sitter
import tree_sitter_javascript
import tree_sitter_typescript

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
    RawImport,
    RawReference,
    ReferenceKind,
    Severity,
    Symbol,
    SymbolKind,
    clip,
    doc_excerpt,
)
from codeatlas_analysis.text import LineIndex, Span, count_lines, split_lines

NAME = "ecmascript"
VERSION = "1"

type Node = tree_sitter.Node

_JAVASCRIPT = tree_sitter.Language(tree_sitter_javascript.language())
_TYPESCRIPT = tree_sitter.Language(tree_sitter_typescript.language_typescript())
_TSX = tree_sitter.Language(tree_sitter_typescript.language_tsx())

_FUNCTION_VALUES = frozenset(
    {"arrow_function", "function_expression", "function", "generator_function"}
)
_FUNCTION_DECLARATIONS = frozenset({"function_declaration", "generator_function_declaration"})
_CLASS_DECLARATIONS = frozenset({"class_declaration", "abstract_class_declaration"})
_BLOCKS = frozenset(
    {
        "for_statement",
        "for_in_statement",
        "while_statement",
        "do_statement",
        "try_statement",
        "switch_statement",
        "with_statement",
    }
)
_DECISIONS = frozenset(
    {
        "for_statement",
        "for_in_statement",
        "while_statement",
        "do_statement",
        "switch_case",
        "catch_clause",
        "ternary_expression",
    }
)
_SHORT_CIRCUIT = frozenset({"&&", "||", "??"})
_JSX_ELEMENTS = frozenset({"jsx_opening_element", "jsx_self_closing_element"})
_NOT_WALKED = frozenset(
    {
        "comment",
        "decorator",
        "formal_parameters",
        "type_annotation",
        "type_arguments",
        "type_parameters",
        "interface_body",
        "enum_body",
    }
)
_MAX_DOTTED_SEGMENTS = 32


def versions() -> dict[str, str]:
    """Parser and grammar versions, recorded with every snapshot."""
    return {
        "tree_sitter": version("tree-sitter"),
        "tree_sitter_javascript": version("tree-sitter-javascript"),
        "tree_sitter_typescript": version("tree-sitter-typescript"),
    }


def _comment_query(language: tree_sitter.Language) -> tree_sitter.Query:
    kinds = ["comment"]
    if language.id_for_node_kind("hash_bang_line", True):
        kinds.append("hash_bang_line")
    return tree_sitter.Query(language, "[" + " ".join(f"({kind})" for kind in kinds) + "] @comment")


_GRAMMARS = {
    "javascript": (_JAVASCRIPT, _comment_query(_JAVASCRIPT)),
    "typescript": (_TYPESCRIPT, _comment_query(_TYPESCRIPT)),
    "tsx": (_TSX, _comment_query(_TSX)),
}


def grammar_for(path: str) -> str:
    lowered = path.lower()
    if lowered.endswith(".tsx"):
        return "tsx"
    if lowered.endswith((".ts", ".mts", ".cts")):
        return "typescript"
    return "javascript"


class _Scope(NamedTuple):
    kind: str  # "module" (a program or namespace body), "class", "function" or "opaque"
    parent: int | None
    prefix: str
    function: int | None  # the function complexity and calls are counted for
    depth: int  # block nesting inside the current function
    exported: bool = False  # the node is the declaration of an ``export`` statement


_MODULE = _Scope("module", None, "", None, 0)


def _unescape(sequence: str) -> str:
    return sequence[1:] if sequence in {"\\'", '\\"', "\\\\", "\\/", "\\`"} else sequence


class _Extractor:
    def __init__(self, source: bytes, lines: list[str]) -> None:
        self.source = source
        self.index = LineIndex(lines)
        self.symbols: list[Symbol] = []
        self.imports: list[RawImport] = []
        self.references: list[RawReference] = []
        self.exported_names: set[str] = set()

    # ------------------------------------------------------------ helpers

    def text(self, node: Node) -> str:
        return self.source[node.start_byte : node.end_byte].decode("utf-8", "replace")

    def position(self, node: Node) -> tuple[int, int]:
        row, column = node.start_point
        return row + 1, self.index.column(row + 1, column)

    def end_position(self, node: Node) -> tuple[int, int]:
        row, column = node.end_point
        return row + 1, self.index.column(row + 1, column)

    def string_value(self, node: Node | None) -> str | None:
        """The value of a string literal or a template literal without substitutions."""
        if node is None or node.type not in {"string", "template_string"}:
            return None
        parts: list[str] = []
        for child in node.named_children:
            if child.type == "string_fragment":
                parts.append(self.text(child))
            elif child.type == "escape_sequence":
                parts.append(_unescape(self.text(child)))
            elif child.type == "template_substitution":
                return None
        return "".join(parts)

    def dotted(self, node: Node | None) -> str | None:
        """``a``, ``a.b.c``, ``this.m``; None for anything else."""
        parts: list[str] = []
        while node is not None and node.type == "member_expression":
            if len(parts) >= _MAX_DOTTED_SEGMENTS:
                return None
            prop = node.child_by_field_name("property")
            if prop is None:
                return None
            parts.append(self.text(prop))
            node = node.child_by_field_name("object")
        if node is None or node.type not in {"identifier", "this"}:
            return None
        parts.append(self.text(node))
        return ".".join(reversed(parts))

    def jsx_name(self, node: Node | None) -> str | None:
        if node is None:
            return None
        if node.type in {"member_expression", "identifier"}:
            return self.dotted(node)
        if node.type in {"nested_identifier", "jsx_member_expression"}:
            return "".join(self.text(node).split())
        return None  # namespaced names (svg:rect) are elements

    def type_name(self, node: Node) -> str | None:
        if node.type == "generic_type":
            name = node.child_by_field_name("name")
            if name is None:
                return None
            node = name
        if node.type in {"type_identifier", "nested_type_identifier", "identifier"}:
            return "".join(self.text(node).split())
        return self.dotted(node)

    def head(self, node: Node, body: Node | None) -> str:
        """The declaration's text up to its body, decorators left out, whitespace collapsed."""
        start = node.start_byte
        for child in node.children:
            if child.type not in {"decorator", "comment"}:
                start = child.start_byte
                break
        end = body.start_byte if body is not None else node.end_byte
        rendered = " ".join(self.source[start:end].decode("utf-8", "replace").split())
        return clip(rendered, MAX_SIGNATURE)

    def declared_type(self, node: Node, name: str, value: Node | None) -> str | None:
        """A variable's or field's text before its value (``x: number``, ``private y: T``), or
        None when that's just the name."""
        rendered = self.head(node, value).removesuffix("=").rstrip()
        return None if rendered in {"", name} else rendered

    def decorators(self, node: Node) -> list[Node]:
        """Decorators of a declaration: its own (JavaScript), the siblings right before it
        (TypeScript class members) and those on an enclosing ``export`` statement."""
        found = list(node.children_by_field_name("decorator"))
        preceding: list[Node] = []
        sibling = node.prev_named_sibling
        while sibling is not None and sibling.type == "decorator":
            preceding.append(sibling)
            sibling = sibling.prev_named_sibling
        exported = []
        if node.parent is not None and node.parent.type == "export_statement":
            exported = list(node.parent.children_by_field_name("decorator"))
        return exported + list(reversed(preceding)) + found

    def leading_doc(self, node: Node) -> str | None:
        owner = node
        while owner.parent is not None and owner.parent.type in {
            "export_statement",
            "ambient_declaration",
            "lexical_declaration",
            "variable_declaration",
        }:
            owner = owner.parent
        anchor = owner
        comment = owner.prev_sibling
        while comment is not None and comment.type == "decorator":
            anchor, comment = comment, comment.prev_sibling
        if comment is None or comment.type != "comment":
            return None
        if comment.end_point[0] < anchor.start_point[0] - 1:
            return None
        return self.jsdoc(comment)

    def jsdoc(self, comment: Node) -> str | None:
        raw = self.text(comment)
        if not raw.startswith("/**") or raw.startswith("/***"):
            return None
        kept: list[str] = []
        for line in raw[3:].removesuffix("*/").split("\n"):
            stripped = line.strip().lstrip("*").strip()
            if stripped.startswith(("@fileoverview", "@file", "@description")):
                stripped = stripped.split(None, 1)[1] if " " in stripped else ""
            elif stripped.startswith("@"):
                break
            kept.append(stripped)
        return doc_excerpt("\n".join(kept))

    def add(
        self,
        kind: SymbolKind,
        name: str,
        scope: _Scope,
        node: Node,
        *,
        signature: str | None = None,
        doc: str | None = None,
        start: Node | None = None,
    ) -> int:
        name = name or "(anonymous)"  # declare module "" {} and the like
        start_line, start_col = self.position(start if start is not None else node)
        end_line, end_col = self.end_position(node)
        self.symbols.append(
            Symbol(
                kind=kind,
                name=clip(name, MAX_NAME),
                qualified_name=clip(scope.prefix + name, MAX_QUALIFIED_NAME),
                parent=scope.parent,
                start_line=start_line,
                start_col=start_col,
                end_line=end_line,
                end_col=end_col,
                signature=signature,
                doc=doc,
                exported=scope.exported and scope.kind == "module",
            )
        )
        return len(self.symbols) - 1

    def reference(self, source: int, kind: ReferenceKind, name: str | None, node: Node) -> None:
        if name:
            line, col = self.position(node)
            self.references.append(RawReference(source, kind, clip(name, MAX_SPECIFIER), line, col))

    def bump(self, scope: _Scope, amount: int = 1) -> None:
        if scope.function is not None:
            symbol = self.symbols[scope.function]
            symbol.complexity = (symbol.complexity or 1) + amount

    def nest(self, scope: _Scope, depth: int) -> None:
        if scope.function is not None:
            symbol = self.symbols[scope.function]
            symbol.nesting = max(symbol.nesting or 0, depth)

    # ------------------------------------------------------------ the walk

    def run(self, root: Node) -> None:
        stack: list[tuple[Node, _Scope]] = [(root, _MODULE)]
        while stack:
            node, scope = stack.pop()
            self.visit(node, scope, stack)
        for symbol in self.symbols:
            if symbol.parent is None and symbol.name in self.exported_names:
                symbol.exported = True

    def push_children(self, node: Node, scope: _Scope, stack: list[tuple[Node, _Scope]]) -> None:
        children = [child for child in node.named_children if child.type not in _NOT_WALKED]
        stack.extend((child, scope) for child in reversed(children))

    def visit(self, node: Node, scope: _Scope, stack: list[tuple[Node, _Scope]]) -> None:
        kind = node.type
        symbolic = scope.kind in {"module", "function"}
        if kind == "import_statement":
            self.import_statement(node)
        elif kind == "export_statement" and scope.kind == "module":
            self.export_statement(node, scope, stack)
        elif kind in _FUNCTION_DECLARATIONS and symbolic:
            name = node.child_by_field_name("name")
            self.function(
                SymbolKind.FUNCTION,
                self.text(name) if name else "default",
                scope,
                node,
                node,
                stack,
            )
        elif kind == "function_signature" and scope.kind == "module":
            name = node.child_by_field_name("name")
            self.add(
                SymbolKind.FUNCTION,
                self.text(name) if name else "default",
                scope,
                node,
                signature=self.head(node, None),
                doc=self.leading_doc(node),
            )
        elif kind in _CLASS_DECLARATIONS and symbolic:
            self.class_(node, None, scope, stack)
        elif kind in {"lexical_declaration", "variable_declaration"} and symbolic:
            self.variables(node, scope, stack)
        elif (
            kind in {"interface_declaration", "type_alias_declaration", "enum_declaration"}
            and scope.kind == "module"
        ):
            self.type_declaration(node, scope)
        elif kind in {"internal_module", "module"} and scope.kind == "module":
            self.namespace(node, scope, stack)
        elif kind == "ambient_declaration":
            self.push_children(node, scope, stack)
        elif scope.kind == "class":
            self.member(node, scope, stack)
        elif kind == "call_expression":
            self.call(node, scope, stack)
        elif kind in _FUNCTION_VALUES:
            body = node.child_by_field_name("body")
            inner = scope if scope.kind == "function" else _Scope("opaque", None, "", None, 0)
            if body is not None:
                stack.append((body, inner))
        elif kind == "if_statement" and scope.kind == "function":
            self.if_statement(node, scope, stack)
        else:
            self.statement(node, scope, stack)

    def statement(self, node: Node, scope: _Scope, stack: list[tuple[Node, _Scope]]) -> None:
        kind = node.type
        if scope.kind == "function":
            if kind in _DECISIONS:
                self.bump(scope)
            elif kind == "binary_expression":
                operator = node.child_by_field_name("operator")
                if operator is not None and operator.type in _SHORT_CIRCUIT:
                    self.bump(scope)
            elif kind == "new_expression" and scope.function is not None:
                constructor = node.child_by_field_name("constructor")
                self.reference(scope.function, ReferenceKind.CALL, self.dotted(constructor), node)
            elif kind in _JSX_ELEMENTS and scope.function is not None:
                component = self.jsx_name(node.child_by_field_name("name"))
                if component is not None and ("." in component or component[:1].isupper()):
                    self.reference(scope.function, ReferenceKind.CALL, component, node)
            if kind in _BLOCKS:
                self.nest(scope, scope.depth + 1)
                scope = scope._replace(depth=scope.depth + 1)
        self.push_children(node, scope._replace(exported=False), stack)

    def if_statement(self, node: Node, scope: _Scope, stack: list[tuple[Node, _Scope]]) -> None:
        self.bump(scope)
        self.nest(scope, scope.depth + 1)
        inside = scope._replace(depth=scope.depth + 1)
        alternative = node.child_by_field_name("alternative")
        if alternative is not None:
            branches = [child for child in alternative.named_children if child.type != "comment"]
            if len(branches) == 1 and branches[0].type == "if_statement":
                stack.append((branches[0], scope))  # else if: the same level as its if
            else:
                stack.extend((child, inside) for child in reversed(branches))
        consequence = node.child_by_field_name("consequence")
        if consequence is not None:
            stack.append((consequence, inside))
        condition = node.child_by_field_name("condition")
        if condition is not None:
            stack.append((condition, scope))

    # ------------------------------------------------------------ declarations

    def function(
        self,
        kind: SymbolKind,
        name: str,
        scope: _Scope,
        node: Node,
        function: Node,
        stack: list[tuple[Node, _Scope]],
    ) -> int:
        """``node`` spans the declaration; ``function`` is the node with the parameters and body
        (the same node, or an arrow function or function expression bound to a name)."""
        body = function.child_by_field_name("body")
        decorators = self.decorators(node)
        first = decorators[0] if decorators and decorators[0].start_byte < node.start_byte else None
        index = self.add(
            kind,
            name,
            scope,
            node,
            signature=self.head(node, body),
            doc=self.leading_doc(node),
            start=first,
        )
        for decorator in decorators:
            self.decorator(index, decorator)
        if body is not None:
            self.symbols[index].complexity = 1
            self.symbols[index].nesting = 0
            inner = _Scope("function", index, f"{scope.prefix}{name}.", index, 0)
            stack.append((body, inner))
        return index

    def decorator(self, source: int, decorator: Node) -> None:
        expression = next(
            (child for child in decorator.named_children if child.type != "comment"), None
        )
        if expression is not None and expression.type == "call_expression":
            expression = expression.child_by_field_name("function")
        self.reference(source, ReferenceKind.DECORATOR, self.dotted(expression), decorator)

    def class_(
        self, node: Node, name: str | None, scope: _Scope, stack: list[tuple[Node, _Scope]]
    ) -> None:
        name_node = node.child_by_field_name("name")
        name = name or (self.text(name_node) if name_node is not None else "default")
        body = node.child_by_field_name("body")
        decorators = self.decorators(node)
        first = decorators[0] if decorators and decorators[0].start_byte < node.start_byte else None
        index = self.add(
            SymbolKind.CLASS,
            name,
            scope,
            node,
            signature=self.head(node, body),
            doc=self.leading_doc(node),
            start=first,
        )
        for decorator in decorators:
            self.decorator(index, decorator)
        for heritage in (child for child in node.named_children if child.type == "class_heritage"):
            for clause in heritage.named_children:
                if clause.type == "extends_clause":
                    value = clause.child_by_field_name("value")
                    self.reference(index, ReferenceKind.BASE_CLASS, self.dotted(value), clause)
                elif clause.type == "implements_clause":
                    for implemented in clause.named_children:
                        self.reference(
                            index,
                            ReferenceKind.BASE_CLASS,
                            self.type_name(implemented),
                            implemented,
                        )
                elif clause.type != "comment":
                    self.reference(index, ReferenceKind.BASE_CLASS, self.dotted(clause), clause)
        if body is not None:
            inner = _Scope("class", index, f"{scope.prefix}{name}.", None, 0)
            members = [child for child in body.named_children if child.type != "comment"]
            stack.extend((member, inner) for member in reversed(members))

    def member(self, node: Node, scope: _Scope, stack: list[tuple[Node, _Scope]]) -> None:
        kind = node.type
        if kind == "method_definition":
            name = node.child_by_field_name("name")
            self.function(
                SymbolKind.METHOD, self.text(name) if name else "?", scope, node, node, stack
            )
        elif kind in {"method_signature", "abstract_method_signature"}:
            name = node.child_by_field_name("name")
            self.add(
                SymbolKind.METHOD,
                self.text(name) if name else "?",
                scope,
                node,
                signature=self.head(node, None),
                doc=self.leading_doc(node),
            )
        elif kind in {"field_definition", "public_field_definition"}:
            name = node.child_by_field_name("property") or node.child_by_field_name("name")
            label = self.text(name) if name is not None else "?"
            value = node.child_by_field_name("value")
            if value is not None and value.type in _FUNCTION_VALUES:
                self.function(SymbolKind.METHOD, label, scope, node, value, stack)
            else:
                self.add(
                    SymbolKind.VARIABLE,
                    label,
                    scope,
                    node,
                    signature=self.declared_type(node, label, value),
                    doc=self.leading_doc(node),
                )

    def variables(self, node: Node, scope: _Scope, stack: list[tuple[Node, _Scope]]) -> None:
        keyword = node.child_by_field_name("kind")
        constant = keyword is not None and self.text(keyword) == "const"
        for declarator in node.named_children:
            if declarator.type != "variable_declarator":
                continue
            name = declarator.child_by_field_name("name")
            value = declarator.child_by_field_name("value")
            named = name is not None and name.type == "identifier"
            label = self.text(name) if name is not None else ""
            if named and value is not None and value.type in _FUNCTION_VALUES:
                self.function(SymbolKind.FUNCTION, label, scope, declarator, value, stack)
            elif named and value is not None and value.type == "class" and scope.kind == "module":
                self.class_(value, label, scope, stack)
            elif named and scope.kind == "module":
                kind = SymbolKind.CONSTANT if constant else SymbolKind.VARIABLE
                self.add(
                    kind,
                    label,
                    scope,
                    declarator,
                    signature=self.declared_type(declarator, label, value),
                    doc=self.leading_doc(declarator),
                )
                if value is not None:
                    stack.append((value, scope._replace(exported=False)))
            elif value is not None:
                stack.append((value, scope._replace(exported=False)))

    def type_declaration(self, node: Node, scope: _Scope) -> None:
        kinds = {
            "interface_declaration": SymbolKind.INTERFACE,
            "type_alias_declaration": SymbolKind.TYPE_ALIAS,
            "enum_declaration": SymbolKind.ENUM,
        }
        name = node.child_by_field_name("name")
        body = None if node.type == "type_alias_declaration" else node.child_by_field_name("body")
        index = self.add(
            kinds[node.type],
            self.text(name) if name is not None else "?",
            scope,
            node,
            signature=self.head(node, body),
            doc=self.leading_doc(node),
        )
        for clause in (
            child for child in node.named_children if child.type == "extends_type_clause"
        ):
            for extended in clause.named_children:
                self.reference(index, ReferenceKind.BASE_CLASS, self.type_name(extended), extended)

    def namespace(self, node: Node, scope: _Scope, stack: list[tuple[Node, _Scope]]) -> None:
        name_node = node.child_by_field_name("name")
        if name_node is None:
            return
        name = self.string_value(name_node) or "".join(self.text(name_node).split())
        body = node.child_by_field_name("body")
        index = self.add(
            SymbolKind.NAMESPACE,
            name,
            scope,
            node,
            signature=self.head(node, body),
            doc=self.leading_doc(node),
        )
        if body is not None:
            inner = _Scope("module", index, f"{scope.prefix}{name}.", None, 0)
            self.push_children(body, inner, stack)

    # ------------------------------------------------------------ imports and exports

    def import_statement(self, node: Node) -> None:
        source = node.child_by_field_name("source")
        type_only = any(child.type == "type" for child in node.children if not child.is_named)
        names: list[str] = []
        bindings: list[Binding] = []
        kind = ImportKind.SIDE_EFFECT_IMPORT
        for child in node.named_children:
            if child.type == "import_require_clause":
                source = child.child_by_field_name("source")
                identifier = next(
                    (item for item in child.named_children if item.type == "identifier"), None
                )
                if identifier is not None:
                    bindings.append(Binding(self.text(identifier), None))
                kind = ImportKind.REQUIRE
            elif child.type == "import_clause":
                kind = ImportKind.TYPE_ONLY_IMPORT if type_only else ImportKind.IMPORT
                self.import_clause(child, names, bindings)
        specifier = self.string_value(source)
        line, col = self.position(node)
        self.imports.append(
            RawImport(
                kind=kind,
                specifier=clip(specifier or "", MAX_SPECIFIER),
                line=line,
                col=col,
                names=tuple(clip(name, MAX_NAME) for name in names[:MAX_IMPORT_NAMES]),
                bindings=tuple(bindings),
                literal=specifier is not None,
            )
        )

    def import_clause(self, clause: Node, names: list[str], bindings: list[Binding]) -> None:
        for child in clause.named_children:
            if child.type == "identifier":
                names.append("default")
                bindings.append(Binding(self.text(child), "default"))
            elif child.type == "namespace_import":
                identifier = next(
                    (item for item in child.named_children if item.type == "identifier"), None
                )
                names.append("*")
                if identifier is not None:
                    bindings.append(Binding(self.text(identifier), None))
            elif child.type == "named_imports":
                for specifier in child.named_children:
                    if specifier.type != "import_specifier":
                        continue
                    imported = specifier.child_by_field_name("name")
                    alias = specifier.child_by_field_name("alias")
                    if imported is None:
                        continue
                    name = self.string_value(imported) or self.text(imported)
                    names.append(name)
                    local = self.text(alias) if alias is not None else name
                    bindings.append(Binding(local, name))

    def export_statement(self, node: Node, scope: _Scope, stack: list[tuple[Node, _Scope]]) -> None:
        source = node.child_by_field_name("source")
        clause = next(
            (child for child in node.named_children if child.type == "export_clause"), None
        )
        if source is not None:
            names: list[str] = []
            if clause is not None:
                for specifier in clause.named_children:
                    exported = specifier.child_by_field_name("name")
                    if specifier.type == "export_specifier" and exported is not None:
                        names.append(self.string_value(exported) or self.text(exported))
            else:
                names.append("*")
            specifier_text = self.string_value(source)
            line, col = self.position(node)
            self.imports.append(
                RawImport(
                    kind=ImportKind.REEXPORT,
                    specifier=clip(specifier_text or "", MAX_SPECIFIER),
                    line=line,
                    col=col,
                    names=tuple(clip(name, MAX_NAME) for name in names[:MAX_IMPORT_NAMES]),
                    literal=specifier_text is not None,
                )
            )
            return
        declaration = node.child_by_field_name("declaration")
        if declaration is not None:
            stack.append((declaration, scope._replace(exported=True)))
            return
        value = node.child_by_field_name("value")
        exported_scope = scope._replace(exported=True)
        if value is not None:
            if value.type in _FUNCTION_VALUES:
                name = value.child_by_field_name("name")
                label = self.text(name) if name is not None else "default"
                self.function(SymbolKind.FUNCTION, label, exported_scope, value, value, stack)
            elif value.type == "class":
                self.class_(value, None, exported_scope, stack)
            elif value.type == "identifier":
                self.exported_names.add(self.text(value))
            else:
                stack.append((value, scope))
            return
        if clause is not None:
            for specifier in clause.named_children:
                local = specifier.child_by_field_name("name")
                if specifier.type == "export_specifier" and local is not None:
                    self.exported_names.add(self.text(local))

    def call(self, node: Node, scope: _Scope, stack: list[tuple[Node, _Scope]]) -> None:
        function = node.child_by_field_name("function")
        arguments = node.child_by_field_name("arguments")
        if function is not None and function.type == "import":
            self.dynamic(node, arguments, ImportKind.DYNAMIC_IMPORT)
        elif (
            function is not None
            and function.type == "identifier"
            and self.text(function) == "require"
        ):
            self.dynamic(node, arguments, ImportKind.REQUIRE)
        elif scope.kind == "function" and scope.function is not None:
            self.reference(scope.function, ReferenceKind.CALL, self.dotted(function), node)
        self.statement(node, scope, stack)

    def dynamic(self, node: Node, arguments: Node | None, kind: ImportKind) -> None:
        values = (
            []
            if arguments is None
            else [child for child in arguments.named_children if child.type != "comment"]
        )
        specifier = self.string_value(values[0]) if values else None
        bindings: tuple[Binding, ...] = ()
        holder = node.parent
        if holder is not None and holder.type == "await_expression":
            holder = holder.parent
        if holder is not None and holder.type == "variable_declarator":
            target = holder.child_by_field_name("name")
            if target is not None and target.type == "identifier":
                bindings = (Binding(self.text(target), None),)
            elif target is not None and target.type == "object_pattern":
                bindings = tuple(
                    Binding(self.text(item), self.text(item))
                    for item in target.named_children
                    if item.type == "shorthand_property_identifier_pattern"
                )
        line, col = self.position(node)
        self.imports.append(
            RawImport(
                kind=kind,
                specifier=clip(specifier or "", MAX_SPECIFIER),
                line=line,
                col=col,
                bindings=bindings,
                literal=specifier is not None,
            )
        )


def _first_error(root: Node) -> Node:
    node = root
    while True:
        for child in node.children:
            if child.is_error or child.is_missing:
                return child
            if child.has_error:
                node = child
                break
        else:
            return node


def analyze(text: str, grammar: str) -> FileAnalysis:
    """Analyze one JavaScript or TypeScript file's text (newlines already normalized) with the
    named grammar ("javascript", "typescript" or "tsx"). Pure: no I/O."""
    language, comments = _GRAMMARS[grammar]
    source = text.encode()
    lines = split_lines(text)
    tree = tree_sitter.Parser(language).parse(source)
    root = tree.root_node

    extractor = _Extractor(source, lines)
    extractor.run(root)

    spans: list[Span] = []
    comment_nodes = tree_sitter.QueryCursor(comments).captures(root).get("comment", [])
    for comment in sorted(comment_nodes, key=lambda item: item.start_byte):
        (start_row, start_col), (end_row, end_col) = comment.start_point, comment.end_point
        spans.append(
            (
                start_row,
                extractor.index.column(start_row + 1, start_col) - 1,
                end_row,
                extractor.index.column(end_row + 1, end_col) - 1,
            )
        )

    module_doc = None
    first = next(iter(root.children), None)
    if first is not None and first.type == "comment":
        following = first.next_sibling
        if following is None or following.start_point[0] > first.end_point[0] + 1:
            module_doc = extractor.jsdoc(first)

    analysis = FileAnalysis(
        status=FileStatus.ANALYZED,
        lines=count_lines(lines, spans),
        symbols=extractor.symbols,
        imports=extractor.imports,
        references=extractor.references,
        doc=module_doc,
    )
    if root.has_error:
        error = _first_error(root)
        line, col = extractor.position(error)
        analysis.status = FileStatus.PARSE_ERROR
        analysis.diagnostics.append(
            Diagnostic(
                Severity.ERROR,
                DiagnosticCode.SYNTAX_ERROR,
                "The parser found syntax errors or syntax it doesn't support, so symbols and "
                "imports from this file may be incomplete.",
                line,
                col,
            )
        )
    return analysis
