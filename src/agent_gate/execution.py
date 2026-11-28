"""AG101 red-first and AG102 flaky. These EXECUTE the PR's tests: run them only in an unprivileged job."""

import ast
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET  # noqa: S405 - parses JUnit XML written by our own pytest run
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal, Protocol

from agent_gate.config import Config, matches
from agent_gate.diff import FileDiff, parse
from agent_gate.findings import Finding
from agent_gate.rules import FileSource

Outcome = Literal["passed", "failed", "error", "skipped", "not_collected", "timeout"]
PYTEST_TIMEOUT_S = 900
RENAME_SIMILARITY = 0.6  # body similarity for a removed+added test pair to count as a rename


class Runner(Protocol):
    def run(self, code_ref: str, tests_ref: str, test_files: list[str], node_ids: list[str]) -> dict[str, Outcome]: ...


def new_test_ids(files: list[FileDiff], source: FileSource, config: Config | None = None,
                 include_renamed: bool = False) -> list[str]:
    """pytest node ids for test functions that exist at head but not at base. Renames are excluded from
    red-first (they are not new) but `include_renamed=True` keeps them for the flaky reruns."""
    globs = (config or Config()).test_globs
    out: list[str] = []
    for f in files:
        if f.status == "D" or not f.path.endswith(".py") or not matches(f.path, globs):
            continue
        base = {i: (n, b) for i, n, b in _tests(source.read("base", f.old_path or f.path) or "", f.path)}
        head = {i: (n, b) for i, n, b in _tests(source.read("head", f.path) or "", f.path)}
        new = {i: v for i, v in head.items() if i not in base}
        renamed: set[str] = set()
        for gone_line, gone_body in (v for i, v in base.items() if i not in head):
            # a rename: replaces a removed test at the nearest position AND keeps most of its body
            candidates = [(abs(n - gone_line), i) for i, (n, b) in new.items()
                          if i not in renamed and SequenceMatcher(None, gone_body, b).ratio() >= RENAME_SIMILARITY]
            if candidates:
                renamed.add(min(candidates)[1])
        out += [i for i in new if include_renamed or i not in renamed]
    return out


def _ids(text: str, path: str) -> list[str]:
    return [i for i, _, _ in _tests(text, path)]


def _tests(text: str, path: str) -> list[tuple[str, int, str]]:
    """(node id, line, normalized body) for every collectable test function."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    body = lambda fn: ast.unparse(ast.Module(body=fn.body, type_ignores=[]))  # noqa: E731
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            out.append((f"{path}::{node.name}", node.lineno, body(node)))
        elif isinstance(node, ast.ClassDef) and (node.name.startswith("Test") or _is_testcase(node)):
            out += [(f"{path}::{node.name}::{m.name}", m.lineno, body(m)) for m in node.body
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test")]
    return out


def _is_testcase(node: ast.ClassDef) -> bool:
    """pytest collects unittest.TestCase subclasses whatever their name (Django, requests style)."""
    names = [b.attr if isinstance(b, ast.Attribute) else getattr(b, "id", "") for b in node.bases]
    return any(n.endswith("TestCase") for n in names)


class LocalRunner:
    """Runs pytest in a throwaway git worktree: code from code_ref, test files from tests_ref."""

    def __init__(self, repo: Path, pytest_cmd: tuple[str, ...] = (sys.executable, "-m", "pytest")):
        self.repo = repo
        self.pytest_cmd = pytest_cmd

    def run(self, code_ref: str, tests_ref: str, test_files: list[str], node_ids: list[str]) -> dict[str, Outcome]:
        tmp = Path(tempfile.mkdtemp(prefix="agent-gate-"))
        tree = tmp / "wt"
        self._git("worktree", "add", "--detach", "-q", str(tree), code_ref)
        try:
            for path in test_files:
                text = self._git("show", f"{tests_ref}:{path}")
                dest = tree / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(text, encoding="utf-8", newline="\n")
            xml = tmp / "junit.xml"
            try:
                proc = subprocess.run([*self.pytest_cmd, "-q", "-p", "no:cacheprovider", f"--junitxml={xml}", *node_ids],
                                      cwd=tree, capture_output=True, timeout=PYTEST_TIMEOUT_S, env=_worktree_env(tree))
            except subprocess.TimeoutExpired:
                return {i: "timeout" for i in node_ids}  # a hanging test is a result, not a crash
            if proc.returncode != 5 and not xml.exists():  # pytest itself never ran (not installed, broken env)
                tail = proc.stderr.decode("utf-8", errors="replace")[-500:]
                raise RuntimeError(f"pytest did not run (exit {proc.returncode}); run --execution inside the project's "
                                   f"test environment. {tail}")
            return parse_junit(xml, node_ids, proc.returncode)
        finally:
            self._git("worktree", "remove", "--force", str(tree))
            shutil.rmtree(tmp, ignore_errors=True)

    def _git(self, *args: str) -> str:
        proc = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, check=True)
        return proc.stdout.decode("utf-8", errors="replace")


def _worktree_env(tree: Path) -> dict[str, str]:
    """Import the worktree's code first: an editable install of the head checkout must not leak into base runs."""
    first = [str(tree / "src")] if (tree / "src").is_dir() else []
    path = os.pathsep.join([*first, str(tree), os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    return {**os.environ, "PYTHONPATH": path}


_WORST = {"passed": 0, "skipped": 1, "failed": 2, "error": 3}


def parse_junit(xml: Path, node_ids: list[str], returncode: int) -> dict[str, Outcome]:
    if returncode == 5 or not xml.exists():
        missing: Outcome = "not_collected" if returncode == 5 else "error"
        return {i: missing for i in node_ids}
    raw = xml.read_bytes()
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:  # PR test code can write here; refuse entity tricks
        return {i: "error" for i in node_ids}
    seen: dict[tuple[str, str], Outcome] = {}
    for case in ET.fromstring(raw).iter("testcase"):  # noqa: S314 - DOCTYPE/ENTITY rejected above
        kind = {"failure": "failed", "error": "error", "skipped": "skipped"}
        outcome = next((kind[c.tag] for c in case if c.tag in kind), "passed")
        key = (case.get("classname", ""), case.get("name", "").split("[", 1)[0])  # test_p[1], test_p[2] -> test_p
        if key not in seen or _WORST[outcome] > _WORST[seen[key]]:
            seen[key] = outcome  # a parametrized test passes only if every case passes
    # A node absent from the report: collection error (e.g. ImportError on a new API) when pytest says so.
    absent: Outcome = "error" if returncode in (1, 2, 3, 4) else "not_collected"
    return {i: seen.get(_junit_key(i), absent) for i in node_ids}


def _junit_key(node_id: str) -> tuple[str, str]:
    path, *rest = node_id.split("::")
    module = path[:-3].replace("/", ".")
    return (".".join([module, *rest[:-1]]), rest[-1])


def check_red_first(ids: list[str], runner: Runner, base: str, head: str) -> list[Finding]:
    if not ids:
        return []
    outcomes = runner.run(base, head, _files(ids), ids)
    if all(o == "not_collected" for o in outcomes.values()):
        return [Finding("AG101", "block", _files(ids)[0], None, "invalid red-first run: no tests collected on base",
                        "Make sure the new tests are collectable by pytest.")]
    return [Finding("AG101", "block", i.split("::")[0], None, f"new test already passes on the base commit: {i}",
                    "A new test must fail before the change, or it does not test the change.")
            for i, o in outcomes.items() if o == "passed"]


def check_flaky(ids: list[str], runner: Runner, head: str, runs: int) -> list[Finding]:
    if not ids:
        return []
    green = {i: 0 for i in ids}
    timed_out: set[str] = set()
    for _ in range(runs):
        for i, o in runner.run(head, head, _files(ids), ids).items():
            green[i] += o == "passed"
            if o == "timeout":
                timed_out.add(i)
        if timed_out:
            break  # do not burn N x timeout on a hanging test
    hint = "Remove nondeterminism (time, randomness, ordering, shared state) before merging."
    return [Finding("AG102", "block", i.split("::")[0], None,
                    f"new test timed out on head: {i}" if i in timed_out
                    else f"new test never passed on head ({n}/{runs} runs): {i}" if n == 0
                    else f"new test is flaky: {n}/{runs} green runs: {i}", hint)
            for i, n in green.items() if n != runs]


def run_execution_checks(source, config: Config) -> list[Finding]:
    """Entry point for the CLI: `source` is a GitSource."""
    files = parse(source.diff())
    runner = LocalRunner(source.repo)
    red = check_red_first(new_test_ids(files, source, config), runner, source.merge_base, source.head)
    flaky_ids = new_test_ids(files, source, config, include_renamed=True)
    return red + check_flaky(flaky_ids, runner, source.head, config.flaky_runs)


def _files(ids: list[str]) -> list[str]:
    return list(dict.fromkeys(i.split("::")[0] for i in ids))
