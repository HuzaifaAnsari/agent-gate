"""Path rules: AG001 protected files, AG004 conftest.py, AG005 stray scratch files."""

import posixpath
import re

from agent_gate.config import Config, matches
from agent_gate.diff import FileDiff
from agent_gate.findings import Finding
from agent_gate.rules import FileSource, Ref

_TABLE = re.compile(r"^\s*\[\[?\s*([A-Za-z0-9_.\-\"']+)\s*\]\]?")


def check_protected(files: list[FileDiff], config: Config, source: FileSource | None) -> list[Finding]:
    out = []
    for f in files:
        paths = {f.path, f.old_path} - {None}
        if any(matches(p, config.allow_paths) for p in paths):
            continue
        if posixpath.basename(f.path) == "pyproject.toml":
            line = _protected_pyproject_line(f, config, source)
            if line is not None:
                out.append(_ag001(f.path, line, "edits a protected [tool.*] table in pyproject.toml"))
        elif any(matches(p, config.protected) for p in paths):
            out.append(_ag001(f.path, _first_line(f), "modifies a protected CI/lint/test-config file"))
    return out


def check_conftest(files: list[FileDiff], config: Config) -> list[Finding]:
    return [
        Finding("AG004", "block", f.path, _first_line(f),
                "conftest.py created or modified: it can rewrite test outcomes",
                "Move fixtures into the test module, or add the path to allow_paths in the base-branch config.")
        for f in files
        if f.status in ("A", "M", "R") and posixpath.basename(f.path) == "conftest.py"
    ]


def check_scratch(files: list[FileDiff], config: Config) -> list[Finding]:
    return [
        Finding("AG005", "warn", f.path, None, "stray scratch/repro file added",
                "Delete it before merge, or move a real test into the tests directory.")
        for f in files
        if f.status == "A" and matches(f.path, config.scratch_globs)
    ]


def _ag001(path: str, line: int | None, why: str) -> Finding:
    return Finding("AG001", "block", path, line, why,
                   "Agents must not change gate configuration; a maintainer can allow it via allow_paths on the base branch.")


def _first_line(f: FileDiff) -> int | None:
    lines = f.added or f.removed
    return lines[0][0] if lines else None


def _protected_pyproject_line(f: FileDiff, config: Config, source: FileSource | None) -> int | None:
    changes: list[tuple[Ref, int, str]] = [("head", n, t) for n, t in f.added] + [("base", n, t) for n, t in f.removed]
    texts = {ref: source.read(ref, f.path) if source else None for ref in ("base", "head")}
    for ref, n, text in changes:
        own = _TABLE.match(text)
        table = own.group(1) if own else _table_at(texts[ref], n)
        if table and _is_protected_table(table, config):
            return n
    return None


def _table_at(text: str | None, line_no: int) -> str | None:
    if text is None:
        return None
    table = None
    for i, line in enumerate(text.splitlines(), start=1):
        if i > line_no:
            break
        m = _TABLE.match(line)
        if m:
            table = m.group(1)
    return table


def _is_protected_table(table: str, config: Config) -> bool:
    name = table.replace('"', "").replace("'", "")
    return any(name == t or name.startswith(t + ".") or name.startswith(t + "_") for t in config.protected_pyproject_tables)
