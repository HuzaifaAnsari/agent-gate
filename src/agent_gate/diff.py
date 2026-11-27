"""Minimal, single-pass parser for `git diff` unified output."""

import re
from dataclasses import dataclass, field
from typing import Literal

Status = Literal["A", "M", "D", "R"]
Line = tuple[int, str]

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_GIT = re.compile(r"^diff --git a/(.*) b/(.*)$")


@dataclass(frozen=True)
class Hunk:
    removed: tuple[Line, ...]
    added: tuple[Line, ...]


@dataclass(frozen=True)
class FileDiff:
    path: str
    old_path: str | None
    status: Status
    is_binary: bool
    hunks: tuple[Hunk, ...]

    @property
    def added(self) -> tuple[Line, ...]:
        return tuple(line for h in self.hunks for line in h.added)

    @property
    def removed(self) -> tuple[Line, ...]:
        return tuple(line for h in self.hunks for line in h.removed)


@dataclass
class _Builder:
    old: str
    new: str
    status: Status = "M"
    is_binary: bool = False
    hunks: list[tuple[list[Line], list[Line]]] = field(default_factory=list)

    def build(self) -> FileDiff:
        path = self.old if self.status == "D" else self.new
        old_path = None if self.status == "A" else self.old
        hunks = tuple(Hunk(tuple(r), tuple(a)) for r, a in self.hunks if r or a)
        return FileDiff(path, old_path, self.status, self.is_binary, hunks)


def parse(diff_text: str) -> list[FileDiff]:
    """Parse unified diff text into per-file changes. Never raises on odd input."""
    files: list[FileDiff] = []
    cur: _Builder | None = None
    old_no = new_no = old_left = new_left = 0  # *_left: lines still owed by the current hunk
    for raw in diff_text.split("\n"):
        line = raw.rstrip("\r")
        if (old_left or new_left) and cur and line[:1] in ("+", "-", " ", ""):
            kind = line[:1] or " "  # some tools strip the space on blank context lines
            _record(cur, kind + line[1:], old_no, new_no)
            old_no, old_left = old_no + (kind != "+"), old_left - (kind != "+")
            new_no, new_left = new_no + (kind != "-"), new_left - (kind != "-")
            continue
        m = _GIT.match(line)
        if m:
            if cur:
                files.append(cur.build())
            cur, old_left, new_left = _Builder(m.group(1), m.group(2)), 0, 0
            continue
        if cur is None:
            continue
        h = _HUNK.match(line)
        if h:
            old_no, new_no = int(h.group(1)), int(h.group(3))
            old_left = int(h.group(2) if h.group(2) is not None else 1)
            new_left = int(h.group(4) if h.group(4) is not None else 1)
            cur.hunks.append(([], []))
        elif line.startswith("new file mode"):
            cur.status = "A"
        elif line.startswith("deleted file mode"):
            cur.status = "D"
        elif line.startswith("rename from "):
            cur.status, cur.old = "R", line[len("rename from "):]
        elif line.startswith("rename to "):
            cur.new = line[len("rename to "):]
        elif line.startswith(("Binary files", "GIT binary patch")):
            cur.is_binary = True
    if cur:
        files.append(cur.build())
    return files


def _record(cur: _Builder, line: str, old_no: int, new_no: int) -> None:
    removed, added = cur.hunks[-1]
    if line[0] == "+":
        added.append((new_no, line[1:]))
    elif line[0] == "-":
        removed.append((old_no, line[1:]))
