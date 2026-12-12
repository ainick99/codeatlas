"""Evidence packs for module explanations (ADR-0014; threat model T-AI-1, T-AI-2).

A pack holds one module's indexed facts (its own figures, symbols, imports, importers and
diagnostics) and bounded excerpts of its code, with secrets redacted. Nothing from other files'
contents is included. Every item has a short ID that answers must cite. Sizes are capped; what
the caps leave out is counted so the explanation can say so.
"""

import uuid

from sqlalchemy.orm import Session

from codeatlas.ai.contracts import EvidenceItem, EvidenceKind, EvidencePack
from codeatlas.ai.redaction import redact
from codeatlas.snapshots import queries
from codeatlas.snapshots.models import AnalysisSnapshot, SnapshotFile, Symbol
from codeatlas.storage.blobs import BlobStore
from codeatlas_analysis.text import split_lines

MAX_SYMBOLS = 40
MAX_IMPORTS = 30
MAX_IMPORTERS = 30
MAX_DIAGNOSTICS = 10
MAX_EXCERPT_LINES = 60
MAX_CODE_CHARS = 24_000
MAX_TEXT = 400


def _clip(text: str | None, limit: int = MAX_TEXT) -> str:
    if not text:
        return ""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _module_item(found: SnapshotFile) -> EvidenceItem:
    facts = [
        f"path: {found.path}",
        f"language: {found.language or 'unknown'}",
        f"status: {found.analysis_status}",
        f"lines of code: {found.loc_code if found.loc_code is not None else 'unknown'}",
        f"symbols: {found.symbol_count}",
        f"imported by {found.fan_in} file(s); imports {found.fan_out} file(s) in the archive",
    ]
    if found.module_name:
        facts.append(f"module name: {found.module_name}")
    if found.doc_excerpt:
        facts.append(f"module documentation: {_clip(found.doc_excerpt)}")
    return EvidenceItem(
        id="M1",
        kind=EvidenceKind.MODULE,
        ref=f"file:{found.id}",
        label=found.path,
        path=found.path,
        line_start=None,
        line_end=None,
        text="; ".join(facts),
    )


def build_pack(
    db: Session, blobs: BlobStore, snapshot: AnalysisSnapshot, file_id: uuid.UUID
) -> EvidencePack:
    """The evidence for explaining one module. Raises NotFoundError for an unknown file."""
    detail = queries.file_detail(db, snapshot, file_id)
    found = detail.file
    items: list[EvidenceItem] = [_module_item(found)]
    omitted: dict[str, int] = {}

    symbols = detail.symbols[:MAX_SYMBOLS]
    omitted["symbols"] = len(detail.symbols) - len(symbols) + int(detail.symbols_truncated)
    for index, symbol in enumerate(symbols, start=1):
        parts = [f"{symbol.kind.replace('_', ' ')} {symbol.qualified_name}"]
        if symbol.signature:
            parts.append(f"signature: {_clip(symbol.signature)}")
        parts.append("exported" if symbol.is_exported else "not exported")
        if symbol.doc_excerpt:
            parts.append(f"documentation: {_clip(symbol.doc_excerpt)}")
        if symbol.complexity is not None:
            parts.append(f"complexity (approximate): {symbol.complexity}")
        items.append(
            EvidenceItem(
                id=f"S{index}",
                kind=EvidenceKind.SYMBOL,
                ref=f"sym:{symbol.id}",
                label=symbol.qualified_name,
                path=found.path,
                line_start=symbol.start_line,
                line_end=symbol.end_line,
                text="; ".join(parts),
            )
        )

    imports = detail.imports[:MAX_IMPORTS]
    omitted["imports"] = len(detail.imports) - len(imports) + int(detail.imports_truncated)
    for index, view in enumerate(imports, start=1):
        edge = view.edge
        target = view.target_path or edge.target_external or "(not resolved)"
        names = ", ".join(edge.imported_names[:10]) if edge.imported_names else ""
        items.append(
            EvidenceItem(
                id=f"I{index}",
                kind=EvidenceKind.IMPORT,
                ref=f"edge:{edge.id}",
                label=edge.specifier,
                path=found.path,
                line_start=edge.line,
                line_end=edge.line,
                text=(
                    f"imports {edge.specifier!r} ({edge.resolution}) -> {target}"
                    + (f"; names: {names}" if names else "")
                ),
            )
        )

    importers = detail.importers[:MAX_IMPORTERS]
    omitted["importers"] = detail.importers_total - len(importers)
    for index, view in enumerate(importers, start=1):
        items.append(
            EvidenceItem(
                id=f"R{index}",
                kind=EvidenceKind.IMPORTER,
                ref=f"edge:{view.edge.id}",
                label=view.source_path,
                path=view.source_path,
                line_start=view.edge.line,
                line_end=view.edge.line,
                text=f"{view.source_path} imports this module ({view.edge.specifier!r})",
            )
        )

    for index, diagnostic in enumerate(detail.diagnostics[:MAX_DIAGNOSTICS], start=1):
        items.append(
            EvidenceItem(
                id=f"D{index}",
                kind=EvidenceKind.DIAGNOSTIC,
                ref=f"diag:{diagnostic.id}",
                label=diagnostic.code,
                path=found.path,
                line_start=diagnostic.line,
                line_end=diagnostic.line,
                text=f"{diagnostic.severity} {diagnostic.code}: {_clip(diagnostic.message)}",
            )
        )

    code_items, redactions, code_omitted = _excerpts(db, blobs, snapshot, found, symbols)
    items.extend(code_items)
    if code_omitted:
        omitted["code_lines"] = code_omitted
    return EvidencePack(
        subject_path=found.path,
        subject_file_id=str(found.id),
        items=tuple(items),
        redactions=redactions,
        omitted={key: value for key, value in omitted.items() if value > 0},
    )


def _excerpts(
    db: Session,
    blobs: BlobStore,
    snapshot: AnalysisSnapshot,
    found: SnapshotFile,
    symbols: list[Symbol],
) -> tuple[list[EvidenceItem], int, int]:
    """Code excerpts: each top-level symbol's lines (capped), or the file's start when it has no
    symbols, within a character budget."""
    content = queries.file_content(db, blobs, snapshot, found.id)
    if not content.available or content.text is None:
        return [], 0, 0
    lines = split_lines(content.text)
    ranges: list[tuple[int, int]] = []
    for symbol in symbols:
        if symbol.parent_symbol_id is not None:
            continue  # members are inside their class's excerpt
        start = max(1, symbol.start_line)
        end = min(len(lines), symbol.end_line, start + MAX_EXCERPT_LINES - 1)
        if ranges and start <= ranges[-1][1]:
            continue  # nested or overlapping
        ranges.append((start, end))
    if not ranges:
        ranges = [(1, min(len(lines), MAX_EXCERPT_LINES))]
    items: list[EvidenceItem] = []
    budget = MAX_CODE_CHARS
    redactions = 0
    omitted = 0
    for start, end in ranges:
        text = "\n".join(lines[start - 1 : end])
        if len(text) > budget:
            omitted += end - start + 1
            continue
        text, count = redact(text)
        redactions += count
        budget -= len(text)
        items.append(
            EvidenceItem(
                id=f"C{len(items) + 1}",
                kind=EvidenceKind.CODE,
                ref=f"code:{found.id}#L{start}-{end}",
                label=f"{found.path} lines {start}-{end}",
                path=found.path,
                line_start=start,
                line_end=end,
                text=text,
            )
        )
    return items, redactions, omitted
