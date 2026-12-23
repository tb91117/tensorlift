"""Span edits on source text.

Every rewrite in ``tensorlift apply`` is a list of edits: replace the text
between two character offsets. Edits never overlap; everything outside them
is kept byte for byte, so formatting, comments and line endings survive.

``ast`` reports columns as UTF-8 byte offsets within a line. ``SourceIndex``
turns (line, byte column) pairs into offsets into the decoded text.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

NEWLINE = re.compile(r"\r\n|\r|\n")


@dataclass(frozen=True)
class Edit:
    start: int
    end: int
    text: str

    def overlaps(self, other: Edit) -> bool:
        if self.start == self.end and other.start == other.end:
            return False  # two insertions, even at the same point, can both apply
        if self.start == self.end:
            return other.start < self.start < other.end
        if other.start == other.end:
            return self.start < other.start < self.end
        return self.start < other.end and other.start < self.end


@dataclass
class Fix:
    """One rewrite: the edits that must land together, and what they do."""

    rule: str
    line: int
    title: str
    edits: list[Edit]
    before: str = ""
    needs: frozenset[str] = frozenset()  # "logging": import logging; "shim": the bt_compat module


@dataclass
class Manual:
    """A finding ``apply`` leaves for a person, with the reason."""

    rule: str
    line: int
    symbol: str
    reason: str


@dataclass
class EditSet:
    """Accepts fixes in order and drops any whose edits overlap an accepted one."""

    fixes: list[Fix] = field(default_factory=list)
    conflicts: list[Fix] = field(default_factory=list)

    def add(self, fix: Fix) -> bool:
        taken = [e for f in self.fixes for e in f.edits]
        if any(e.overlaps(t) for e in fix.edits for t in taken):
            self.conflicts.append(fix)
            return False
        self.fixes.append(fix)
        return True

    def edits(self) -> list[Edit]:
        return [e for f in self.fixes for e in f.edits]


def apply_edits(text: str, edits: list[Edit]) -> str:
    """Return ``text`` with every edit applied. Insertions at one point keep their given order."""
    indexed = sorted(enumerate(edits), key=lambda ie: (ie[1].start, ie[1].end, ie[0]))
    out: list[str] = []
    pos = 0
    for _, e in indexed:
        if e.start < pos:
            raise ValueError(f"overlapping edits at offset {e.start}")
        out.append(text[pos : e.start])
        out.append(e.text)
        pos = e.end
    out.append(text[pos:])
    return "".join(out)


class SourceIndex:
    """Offsets of each line in a decoded source text, and ast position conversion."""

    def __init__(self, text: str):
        self.text = text
        self.starts = [0]
        for m in NEWLINE.finditer(text):
            self.starts.append(m.end())
        self._lines: list[str] = []
        for i, s in enumerate(self.starts):
            end = self.starts[i + 1] if i + 1 < len(self.starts) else len(text)
            self._lines.append(text[s:end].rstrip("\r\n"))
        self.newline = "\r\n" if "\r\n" in text else "\n"

    def line(self, lineno: int) -> str:
        return self._lines[lineno - 1] if 0 < lineno <= len(self._lines) else ""

    def line_start(self, lineno: int) -> int:
        return self.starts[lineno - 1]

    def line_end(self, lineno: int) -> int:
        """Offset just past the line's newline (or the end of the text)."""
        return self.starts[lineno] if lineno < len(self.starts) else len(self.text)

    def offset(self, lineno: int, byte_col: int) -> int:
        line = self.line(lineno)
        if line.isascii():
            col = byte_col
        else:
            col = len(line.encode("utf-8")[:byte_col].decode("utf-8", errors="ignore"))
        return self.starts[lineno - 1] + col

    def start(self, node: ast.AST) -> int:
        return self.offset(node.lineno, node.col_offset)  # type: ignore[attr-defined]

    def end(self, node: ast.AST) -> int:
        return self.offset(node.end_lineno, node.end_col_offset)  # type: ignore[attr-defined]

    def segment(self, node: ast.AST) -> str:
        return self.text[self.start(node) : self.end(node)]

    def attr_name_span(self, node: ast.Attribute) -> tuple[int, int] | None:
        """Offsets of the attribute name in ``value.attr`` (it may sit on a later line than the dot)."""
        end = self.end(node)
        start = end - len(node.attr)
        if self.text[start:end] != node.attr:
            return None
        return start, end


def comment_free(text: str) -> bool:
    """True if a stretch of source between two nodes holds no comment."""
    return "#" not in text


def separator_comma(text: str, start: int, end: int) -> int | None:
    """Offset of the comma between two arguments (the stretch holds only spaces, comments and one comma)."""
    i = start
    while i < end:
        ch = text[i]
        if ch == "#":
            nl = NEWLINE.search(text, i)
            i = nl.end() if nl else end
            continue
        if ch == ",":
            return i
        i += 1
    return None
