"""Path rules: AG001 protected files, AG004 conftest.py, AG005 stray scratch files."""

import posixpath
import tomllib
import re

from agent_gate.config import Config, matches
from agent_gate.diff import FileDiff
from agent_gate.findings import Finding
from agent_gate.rules import FileSource

# One wording for every path block, so the log, the docs and the hints never drift apart.
MAINTAINER_OVERRIDE = ("If the change is intended, a maintainer can merge it once with the admin bypass, or exempt "
                       "the path permanently, from every rule, via allow_paths in the base-branch .agent-gate.toml.")

_TEST_CONFIG_KEYS = re.compile(
    r"\s*(addopts|testpaths|python_files|python_classes|python_functions|norecursedirs|filterwarnings|xfail_strict"
    r"|fail_under|exclude_lines|exclude_also|source_pkgs)\s*="
)


def check_protected(files: list[FileDiff], config: Config, source: FileSource | None) -> list[Finding]:
    out = []
    for f in files:
        paths = {f.path, f.old_path} - {None}
        if any(matches(p, config.allow_paths) for p in paths):
            continue
        pyprojects = [p for p in paths if posixpath.basename(p) == "pyproject.toml"]
        others = [p for p in paths if p not in pyprojects]
        if any(matches(p, config.protected) for p in others):
            out.append(_ag001(f.path, _first_line(f), "modifies a protected CI/lint/test-config file"))
        elif pyprojects and _pyproject_protected_changed(f, pyprojects, config, source):
            out.append(_ag001(f.path, _first_line(f), "edits a protected [tool.*] table in pyproject.toml"))
    return out


def check_conftest(files: list[FileDiff], config: Config) -> list[Finding]:
    return [
        Finding("AG004", "block", f.path, _first_line(f),
                "conftest.py created or modified: it can rewrite test outcomes",
                f"Move fixtures into the test module. {MAINTAINER_OVERRIDE}")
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
    return Finding("AG001", "block", path, line, why, MAINTAINER_OVERRIDE)


def _first_line(f: FileDiff) -> int | None:
    lines = f.added or f.removed
    return lines[0][0] if lines else None


def _pyproject_protected_changed(f: FileDiff, paths: list[str], config: Config, source: FileSource | None) -> bool:
    """With full files: compare parsed protected subtrees (fails closed on parse errors).
    Without them (saved-diff mode): line heuristics for headers, dotted keys and inline tables."""
    if source is None:
        return any(_protected_line(t, config) for _, t in f.added + f.removed)
    for p in paths:
        base, head = _subtrees(source.read("base", p), config), _subtrees(source.read("head", p), config)
        if base is None or head is None or base != head:
            return True
    return False


def _subtrees(text: str | None, config: Config) -> dict | None:
    """Protected tables as data; {} when the file is absent; None when it cannot be parsed."""
    if text is None:
        return {}
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None
    out = {}
    for dotted in config.protected_pyproject_tables:
        *parents, last = dotted.split(".")
        node = data
        for key in parents:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, dict):  # include plugin siblings such as tool.pytest_env
            out.update({f"{dotted}:{k}": v for k, v in node.items() if k == last or k.startswith(last + "_")})
    return out


def _protected_line(text: str, config: Config) -> bool:
    flat = re.sub(r"\s*\.\s*", ".", text.replace('"', "").replace("'", ""))  # "tool" . "pytest" -> tool.pytest
    for t in config.protected_pyproject_tables:
        name = re.escape(t) + r"(?:_\w*)?\b"
        if re.match(rf"\s*\[\[?\s*{name}", flat) or re.match(rf"\s*{name}[\w.\- ]*=", flat):
            return True
    # Saved-diff mode may not show the [tool.pytest...] header (only 3 context lines): test-config keys still count.
    return bool(re.match(r"\s*tool\s*=\s*\{", flat)) or bool(_TEST_CONFIG_KEYS.match(flat))
