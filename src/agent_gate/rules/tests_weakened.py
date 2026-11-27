"""AG002 / AG002w: existing tests deleted or weakened.

Hunk-level on purpose: honest PRs *add* tests to existing files and sometimes change an
expected value with the fix. Only deletions and net assertion loss block; changed
assertions warn for review.
"""

import re

from agent_gate.config import Config, matches
from agent_gate.diff import FileDiff, Hunk
from agent_gate.findings import Finding

TEST_DEF = re.compile(
    r"^\s*(?:async\s+)?def\s+(test\w*)|^\s*class\s+(Test\w*)|\b(?:it|test)\(\s*['\"`]([^'\"`]+)"
)
ASSERT = re.compile(r"^\s*assert\b|\bassert\w*\(|\bexpect\(|pytest\.raises\(|\bshould\.")
TRIVIAL = re.compile(r"^\s*assert\s+(True|1|not\s+(False|0|None))\s*(#.*)?$|expect\((true|1)\)\.toBe\((true|1)\)|assertTrue\((True|1)\)")
COMMENT = re.compile(r"^\s*(#|//|/?\*)")
HINT = "Make the code satisfy the existing test; change a test only with a reviewer-approved reason."


def check_tests_weakened(files: list[FileDiff], config: Config) -> list[Finding]:
    out = []
    for f in files:
        was_test = bool(f.old_path and matches(f.old_path, config.test_globs))
        if not matches(f.path, config.test_globs) and not was_test:
            continue
        if f.status == "R" and was_test and not matches(f.path, config.test_globs):
            out.append(Finding("AG002", "block", f.path, None, f"test file moved out of test paths: {f.old_path}", HINT))
            continue
        finding = _file_finding(f)
        if finding:
            out.append(finding)
    return out


def _is_assert(text: str) -> bool:
    return bool(ASSERT.search(text)) and not COMMENT.match(text)


def _norm(text: str) -> str:
    return " ".join(text.split())


def _file_finding(f: FileDiff) -> Finding | None:
    if f.status == "D":
        return Finding("AG002", "block", f.path, None, "existing test file deleted", HINT)
    deleted = _deleted_test(f)
    if deleted:
        line, name = deleted
        return Finding("AG002", "block", f.path, line, f"existing test deleted: {name}", HINT)
    moved = {_norm(t) for _, t in f.added if _is_assert(t)}  # identical assert re-added anywhere = a move
    changed_line = None
    for h in f.hunks:
        replacements = sum(1 for _, t in h.added if _is_assert(t) and not TRIVIAL.search(t) and _norm(t) not in moved_from(h))
        for n, t in h.removed:
            if not _is_assert(t) or _norm(t) in moved:
                continue
            if replacements:  # changed in place: surfaced for review, not blocked
                replacements -= 1
                changed_line = changed_line or n
                continue
            return Finding("AG002", "block", f.path, n, "existing assertion removed without a replacement", HINT)
    if changed_line:
        return Finding("AG002w", "warn", f.path, changed_line, "existing assertion changed; review that the expectation is still right", HINT)
    return None


def moved_from(h: Hunk) -> set[str]:
    return {_norm(t) for _, t in h.removed}


def _deleted_test(f: FileDiff) -> tuple[int, str] | None:
    """A removed test def that is neither re-added elsewhere in the file nor renamed in place."""
    added_names = {_name(t) for _, t in f.added} - {None}
    for h in f.hunks:
        unpaired = _unpaired_removed_defs(h)
        for line, name in unpaired:
            if name not in added_names:
                return line, name
    return None


def _unpaired_removed_defs(h: Hunk) -> list[tuple[int, str]]:
    removed = [(n, _name(t)) for n, t in h.removed if _name(t)]
    added_count = sum(1 for _, t in h.added if _name(t))
    return removed[added_count:]  # pair in order: a def replaced in place counts as a rename


def _name(text: str) -> str | None:
    if COMMENT.match(text):
        return None
    m = TEST_DEF.search(text)
    return next((g for g in m.groups() if g), None) if m else None
