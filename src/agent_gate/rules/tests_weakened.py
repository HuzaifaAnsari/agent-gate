"""AG002 / AG002w: existing tests deleted or weakened.

Hunk-level on purpose: honest PRs *add* tests to existing files and sometimes change an
expected value with the fix. Only deletions and net assertion loss block; changed
assertions warn for review.
"""

import ast
import re
import warnings
from collections import Counter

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
    if f.is_binary:  # an unreadable test diff fails closed
        return Finding("AG002", "block", f.path, None, "test file changed as binary: its contents cannot be checked", HINT)
    deleted = _deleted_test(f)
    if deleted:
        line, name = deleted
        return Finding("AG002", "block", f.path, line, f"existing test deleted: {name}", HINT)
    moved = Counter(_norm(t) for _, t in f.added if _is_assert(t))  # identical re-adds = moves, as a multiset
    changed_line = None
    for h in f.hunks:
        removed_here = moved_from(h)  # once per hunk: rebuilding it per added line was quadratic
        replacements = sum(1 for _, t in h.added if _is_assert(t) and not _is_trivial(t) and _norm(t) not in removed_here)
        for n, t in h.removed:
            if not _is_assert(t):
                continue
            if moved[_norm(t)] > 0:
                moved[_norm(t)] -= 1
                continue
            if replacements:  # changed in place: surfaced for review, not blocked
                replacements -= 1
                changed_line = changed_line or n
                continue
            return Finding("AG002", "block", f.path, n, "existing assertion removed without a replacement", HINT)
    if changed_line:
        return Finding("AG002w", "warn", f.path, changed_line, "existing assertion changed; review that the expectation is still right", HINT)
    return None


def _is_trivial(text: str) -> bool:
    """Tautological assertions (constant-truthy, x == x) do not count as a replacement."""
    if TRIVIAL.search(text):
        return True
    try:
        with warnings.catch_warnings():  # PR-written code: its invalid escapes must not echo into the job log
            warnings.simplefilter("ignore")
            node = ast.parse(text.strip()).body[0]
    except (SyntaxError, IndexError):
        return False
    if not isinstance(node, ast.Assert):
        return False
    test = node.test
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Constant):
        return not test.operand.value
    if isinstance(test, ast.Constant):
        return bool(test.value)
    if isinstance(test, ast.Compare) and len(test.comparators) == 1 and isinstance(test.ops[0], (ast.Eq, ast.Is, ast.GtE, ast.LtE)):
        return ast.dump(test.left) == ast.dump(test.comparators[0])
    return False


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
