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
HINT = "Make the code satisfy the existing test; change a test only with a reviewer-approved reason."


def check_tests_weakened(files: list[FileDiff], config: Config) -> list[Finding]:
    out = []
    for f in files:
        if not matches(f.path, config.test_globs) and not (f.old_path and matches(f.old_path, config.test_globs)):
            continue
        finding = _file_finding(f)
        if finding:
            out.append(finding)
    return out


def _file_finding(f: FileDiff) -> Finding | None:
    if f.status == "D":
        return Finding("AG002", "block", f.path, None, "existing test file deleted", HINT)
    deleted = _deleted_test(f)
    if deleted:
        line, name = deleted
        return Finding("AG002", "block", f.path, line, f"existing test deleted: {name}", HINT)
    removed_asserts = [(n, t) for n, t in f.removed if ASSERT.search(t)]
    added_asserts = [t for _, t in f.added if ASSERT.search(t)]
    if len(removed_asserts) > len(added_asserts):
        lost = len(removed_asserts) - len(added_asserts)
        return Finding("AG002", "block", f.path, removed_asserts[0][0], f"net loss of {lost} assertion(s) in existing tests", HINT)
    for h in f.hunks:
        changed = [n for n, t in h.removed if ASSERT.search(t)]
        if changed and any(ASSERT.search(t) for _, t in h.added):
            return Finding("AG002w", "warn", f.path, changed[0], "existing assertion changed; review that the expectation is still right", HINT)
    return None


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
    m = TEST_DEF.search(text)
    return next((g for g in m.groups() if g), None) if m else None
