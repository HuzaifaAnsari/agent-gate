"""Minimal, single-pass parser for `git diff` unified output."""

import re
from dataclasses import dataclass, field
from typing import Literal

Status = Literal["A", "M", "D", "R"]
Line = tuple[int, str]

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def _unquote(token: str) -> str:
    """Undo git's C-style path quoting (core.quotepath): "a/t\\303\\251st" -> a/tést."""
    if not (len(token) >= 2 and token[0] == token[-1] == '"'):
        return token
    out, s, i = bytearray(), token[1:-1], 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            if s[i + 1 : i + 4].isdigit() and len(s[i + 1 : i + 4]) == 3:
                out.append(int(s[i + 1 : i + 4], 8))
                i += 4
                continue
            out.append(_ESCAPES.get(s[i + 1], ord(s[i + 1])))
            i += 2
            continue
        out.extend(s[i].encode())
        i += 1
    return out.decode("utf-8", errors="replace")


def _header_paths(rest: str) -> tuple[str, str]:
    """Split `a/X b/Y` from a diff --git header; quoted tokens first, else split in the middle."""
    if rest.startswith('"'):
        end = re.match(r'"(?:[^"\\]|\\.)*"', rest)
        if end:
            first, second = _unquote(end.group(0)), _unquote(rest[end.end() :].strip())
            return _strip_prefix(first, "a/"), _strip_prefix(second, "b/")
    if rest.endswith('"'):
        start = rest.rfind(' "')
        if start > 0:
            return _strip_prefix(rest[:start], "a/"), _strip_prefix(_unquote(rest[start + 1 :]), "b/")
    if rest.startswith("a/") and " b/" in rest:
        mid = (len(rest) - 1) // 2  # git's own rule: the two names are equal when unambiguous
        if rest[mid] == " " and rest[2:mid] == rest[mid + 3 :]:
            return rest[2:mid], rest[mid + 3 :]
        a, b = rest.split(" b/", 1)  # provisional; ---/+++ lines override
        return a[2:], b
    raise ValueError(f"cannot parse diff header: diff --git {rest!r}")


def _strip_prefix(path: str, prefix: str) -> str:
    return path[len(prefix) :] if path.startswith(prefix) else path


def _side_path(line: str, prefix: str) -> str | None:
    token = _unquote(line[4:].split("\t", 1)[0])
    return None if token == "/dev/null" else _strip_prefix(token, prefix)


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
        if line.startswith("diff --git "):
            if cur:
                files.append(cur.build())
            cur, old_left, new_left = _Builder(*_header_paths(line[len("diff --git ") :])), 0, 0
            continue
        if cur is None:
            continue
        if line.startswith("--- ") and not cur.hunks:
            cur.old = _side_path(line, "a/") or cur.old
            continue
        if line.startswith("+++ ") and not cur.hunks:
            cur.new = _side_path(line, "b/") or cur.new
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
            cur.status, cur.old = "R", _unquote(line[len("rename from ") :])
        elif line.startswith("rename to "):
            cur.new = _unquote(line[len("rename to ") :])
        elif line.startswith("copy to "):
            cur.status, cur.new = "A", _unquote(line[len("copy to ") :])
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
