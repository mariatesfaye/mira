"""Chunker tests."""

from __future__ import annotations

from mira.services.chunker import chunk_source


def test_chunk_python_functions() -> None:
    source = '''\
def alpha():
    return 1

class Beta:
    def method(self):
        return 2
'''
    chunks = chunk_source("mod.py", source, "python")
    symbols = {c.symbol for c in chunks}
    assert "alpha" in symbols or any("alpha" in s for s in symbols)
    assert any("Beta" in c.symbol or c.symbol == "Beta" for c in chunks)


def test_line_fallback_for_unknown() -> None:
    text = "\n".join(f"line {i}" for i in range(100))
    chunks = chunk_source("notes.txt", text, "text")
    assert len(chunks) >= 1
    assert chunks[0].start_line == 1
