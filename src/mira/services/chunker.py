"""AST-aware code chunking with line-based fallback."""

from __future__ import annotations

import hashlib
from pathlib import Path

from tree_sitter import Language, Parser

from mira.domain.models import CodeChunk

# Language detection by extension
EXT_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
}

# Node types that become chunks per language
CHUNK_TYPES: dict[str, set[str]] = {
    "python": {
        "function_definition",
        "class_definition",
        "decorated_definition",
    },
    "javascript": {
        "function_declaration",
        "class_declaration",
        "method_definition",
        "export_statement",
        "lexical_declaration",
    },
    "typescript": {
        "function_declaration",
        "class_declaration",
        "method_definition",
        "export_statement",
        "lexical_declaration",
        "interface_declaration",
        "type_alias_declaration",
    },
    "tsx": {
        "function_declaration",
        "class_declaration",
        "method_definition",
        "export_statement",
        "lexical_declaration",
        "interface_declaration",
        "type_alias_declaration",
    },
}

MAX_CHUNK_LINES = 120
MIN_CHUNK_LINES = 3
LINE_FALLBACK_WINDOW = 80


def detect_language(path: Path) -> str:
    return EXT_LANGUAGE.get(path.suffix.lower(), "text")


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chunk_id(path: str, start: int, end: int, symbol: str) -> str:
    raw = f"{path}:{start}:{end}:{symbol}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _load_languages() -> dict[str, Language]:
    langs: dict[str, Language] = {}
    try:
        import tree_sitter_python as tsp

        langs["python"] = Language(tsp.language())
    except Exception:  # noqa: BLE001
        pass
    try:
        import tree_sitter_javascript as tsjs

        langs["javascript"] = Language(tsjs.language())
    except Exception:  # noqa: BLE001
        pass
    try:
        import tree_sitter_typescript as tsts

        langs["typescript"] = Language(tsts.language_typescript())
        langs["tsx"] = Language(tsts.language_tsx())
    except Exception:  # noqa: BLE001
        pass
    return langs


_LANGUAGES = _load_languages()


def chunk_source(path: str, text: str, language: str | None = None) -> list[CodeChunk]:
    lang = language or detect_language(Path(path))
    file_hash = content_hash(text)
    if lang in _LANGUAGES and lang in CHUNK_TYPES:
        chunks = _chunk_with_tree_sitter(path, text, lang, file_hash)
        if chunks:
            return chunks
    return _chunk_by_lines(path, text, lang, file_hash)


def _chunk_with_tree_sitter(
    path: str, text: str, language: str, file_hash: str
) -> list[CodeChunk]:
    parser = Parser(_LANGUAGES[language])
    source = text.encode("utf-8")
    tree = parser.parse(source)
    wanted = CHUNK_TYPES[language]
    lines = text.splitlines()
    chunks: list[CodeChunk] = []

    def visit(node: object) -> None:
        ntype = getattr(node, "type", "")
        children = getattr(node, "children", []) or []
        if ntype in wanted:
            start = getattr(node, "start_point", (0, 0))[0] + 1
            end = getattr(node, "end_point", (0, 0))[0] + 1
            if end - start + 1 > MAX_CHUNK_LINES:
                for child in children:
                    visit(child)
                return
            if end < start:
                return
            body = "\n".join(lines[start - 1 : end])
            if not body.strip():
                return
            symbol = _extract_symbol(node, source) or "<anonymous>"
            chunks.append(
                CodeChunk(
                    id=chunk_id(path, start, end, symbol),
                    path=path,
                    symbol=symbol,
                    start_line=start,
                    end_line=end,
                    language=language,
                    text=body,
                    content_hash=file_hash,
                )
            )
            return
        for child in children:
            visit(child)

    visit(tree.root_node)

    # Attach leftover module-level content if nothing found
    if not chunks and text.strip():
        return _chunk_by_lines(path, text, language, file_hash)

    # Merge tiny adjacent leftovers? Keep simple: also add a module header chunk
    # only when we have definitions — skip to avoid duplication.
    return _merge_small_siblings(chunks, path, language, file_hash)


def _extract_symbol(node: object, source: bytes) -> str:
    # Prefer named child "name"
    name_node = None
    child_by_field = getattr(node, "child_by_field_name", None)
    if callable(child_by_field):
        name_node = child_by_field("name")
    if name_node is not None:
        start = getattr(name_node, "start_byte", 0)
        end = getattr(name_node, "end_byte", 0)
        return source[start:end].decode("utf-8", errors="replace")

    # decorated_definition -> dig into definition
    ntype = getattr(node, "type", "")
    if ntype == "decorated_definition":
        for child in getattr(node, "children", []) or []:
            if getattr(child, "type", "") in {
                "function_definition",
                "class_definition",
            }:
                return _extract_symbol(child, source)
    if ntype == "export_statement":
        for child in getattr(node, "children", []) or []:
            sym = _extract_symbol(child, source)
            if sym:
                return sym
    return ""


def _merge_small_siblings(
    chunks: list[CodeChunk], path: str, language: str, file_hash: str
) -> list[CodeChunk]:
    if len(chunks) <= 1:
        return chunks
    chunks = sorted(chunks, key=lambda c: (c.path, c.start_line))
    merged: list[CodeChunk] = []
    buf: list[CodeChunk] = []

    def flush() -> None:
        nonlocal buf
        if not buf:
            return
        if len(buf) == 1:
            merged.append(buf[0])
        else:
            start = buf[0].start_line
            end = buf[-1].end_line
            text = "\n\n".join(c.text for c in buf)
            symbol = ", ".join(c.symbol for c in buf if c.symbol)
            merged.append(
                CodeChunk(
                    id=chunk_id(path, start, end, symbol),
                    path=path,
                    symbol=symbol or "<group>",
                    start_line=start,
                    end_line=end,
                    language=language,
                    text=text,
                    content_hash=file_hash,
                )
            )
        buf = []

    for chunk in chunks:
        nlines = chunk.end_line - chunk.start_line + 1
        if nlines < MIN_CHUNK_LINES:
            buf.append(chunk)
            total = sum(c.end_line - c.start_line + 1 for c in buf)
            if total >= MIN_CHUNK_LINES:
                flush()
        else:
            flush()
            merged.append(chunk)
    flush()
    return merged


def _chunk_by_lines(
    path: str, text: str, language: str, file_hash: str
) -> list[CodeChunk]:
    lines = text.splitlines()
    if not lines:
        return []
    chunks: list[CodeChunk] = []
    for start in range(0, len(lines), LINE_FALLBACK_WINDOW):
        end = min(len(lines), start + LINE_FALLBACK_WINDOW)
        body = "\n".join(lines[start:end])
        if not body.strip():
            continue
        sline = start + 1
        eline = end
        symbol = f"<lines {sline}-{eline}>"
        chunks.append(
            CodeChunk(
                id=chunk_id(path, sline, eline, symbol),
                path=path,
                symbol=symbol,
                start_line=sline,
                end_line=eline,
                language=language,
                text=body,
                content_hash=file_hash,
            )
        )
    return chunks
