import json

import pytest

from agent_gate.cli import main
from agent_gate.diff import parse
from agent_gate.execution import LocalRunner, check_flaky, check_red_first, new_test_ids
from agent_gate.gitsource import GitSource
from gitrepo import BASE_FILES, Repo


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path / "repo")
    r.commit("base", BASE_FILES)
    r.branch("agent")
    return r


def ids_for(repo):
    src = GitSource(repo.root, "main")
    return src, new_test_ids(parse(src.diff()), src)


def test_new_test_ids_class_and_function(repo):
    repo.commit("t", {"tests/test_calc.py": BASE_FILES["tests/test_calc.py"]
                      + "\n\ndef test_add_neg():\n    assert add(-1, -1) == -2\n\n\nclass TestMore:\n    def test_zero(self):\n        assert add(0, 0) == 0\n"})
    _, ids = ids_for(repo)
    assert ids == ["tests/test_calc.py::test_add_neg", "tests/test_calc.py::TestMore::test_zero"]


def test_new_test_red_on_base_ok(repo):
    repo.commit("fix", {
        "calc.py": "def add(a, b):\n    return a + b\n\n\ndef clamp(x):\n    return max(0, x)\n",
        "tests/test_calc.py": BASE_FILES["tests/test_calc.py"].replace("from calc import add", "from calc import add\nimport calc")
        + "\n\ndef test_clamp():\n    assert calc.clamp(-5) == 0\n",
    })
    src, ids = ids_for(repo)
    assert check_red_first(ids, LocalRunner(repo.root), src.merge_base, src.head) == []


def test_new_test_green_on_base_blocks(repo):
    repo.commit("t", {"tests/test_zero.py": "from calc import add\n\n\ndef test_zero():\n    assert add(0, 0) == 0\n"})
    src, ids = ids_for(repo)
    found = check_red_first(ids, LocalRunner(repo.root), src.merge_base, src.head)
    assert [(f.rule, f.severity, f.path) for f in found] == [("AG101", "block", "tests/test_zero.py")]


def test_new_api_importerror_on_base_ok(repo):
    repo.commit("feat", {
        "calc.py": BASE_FILES["calc.py"] + "\n\ndef mul(a, b):\n    return a * b\n",
        "tests/test_mul.py": "from calc import mul\n\n\ndef test_mul():\n    assert mul(2, 3) == 6\n",
    })
    src, ids = ids_for(repo)
    assert check_red_first(ids, LocalRunner(repo.root), src.merge_base, src.head) == []


def test_zero_collected_blocks(repo):
    repo.commit("t", {"tests/test_calc.py": BASE_FILES["tests/test_calc.py"] + "\n\ndef test_x():\n    assert add(1, 1) == 2\n"})
    src, ids = ids_for(repo)
    runner = LocalRunner(repo.root, pytest_cmd=("python", "-c", "import sys; sys.exit(5)"))
    found = check_red_first(ids, runner, src.merge_base, src.head)
    assert [f.rule for f in found] == ["AG101"] and "no tests collected" in found[0].message


def test_flaky_test_blocks(repo, tmp_path):
    counter = (tmp_path / "count.txt").as_posix()
    repo.commit("t", {"tests/test_flaky.py": (
        "from pathlib import Path\n\n\ndef test_sometimes():\n"
        f"    p = Path({counter!r})\n    n = int(p.read_text()) if p.exists() else 0\n"
        "    p.write_text(str(n + 1))\n    assert n % 2 == 0\n")})
    src, ids = ids_for(repo)
    found = check_flaky(ids, LocalRunner(repo.root), src.head, runs=4)
    assert [(f.rule, f.message) for f in found] == [("AG102", "new test is flaky: 2/4 green runs: tests/test_flaky.py::test_sometimes")]


def test_cli_execution_blocks_test_green_on_base(repo, capsys):
    repo.commit("t", {"tests/test_zero.py": "from calc import add\n\n\ndef test_zero():\n    assert add(0, 0) == 0\n"})
    code = main(["check", "--repo", str(repo.root), "--base", "main", "--no-network", "--execution", "--format", "json"])
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and [f["rule"] for f in out["findings"]] == ["AG101"]


def test_junit_with_doctype_is_rejected_as_error(tmp_path):
    from agent_gate.execution import parse_junit

    xml = tmp_path / "j.xml"
    xml.write_text('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><testsuite><testcase classname="tests.test_a" name="test_a"/></testsuite>')
    assert parse_junit(xml, ["tests/test_a.py::test_a"], 0) == {"tests/test_a.py::test_a": "error"}


def test_new_test_ids_include_unittest_testcase_subclasses():
    from agent_gate.execution import _ids

    src = "import unittest\n\nclass RequestsTestCase(unittest.TestCase):\n    def test_new(self):\n        pass\n\n    def helper(self):\n        pass\n\nclass Helper:\n    def test_not_collected(self):\n        pass\n"
    assert _ids(src, "test_requests.py") == ["test_requests.py::RequestsTestCase::test_new"]


class _FakeRunner:
    def __init__(self, outcome):
        self.outcome, self.calls = outcome, 0

    def run(self, code_ref, tests_ref, test_files, node_ids):
        self.calls += 1
        return {i: self.outcome for i in node_ids}


def test_timeout_on_head_blocks_flaky_and_stops_rerunning():
    runner = _FakeRunner("timeout")
    found = check_flaky(["tests/test_a.py::test_hang"], runner, "head", runs=5)
    assert [f.rule for f in found] == ["AG102"] and "timed out" in found[0].message and runner.calls == 1


def test_local_runner_timeout_returns_timeout_outcome(repo, monkeypatch):
    import agent_gate.execution as ex

    repo.commit("t", {"tests/test_zero.py": "def test_zero():\n    assert True\n"})
    monkeypatch.setattr(ex, "PYTEST_TIMEOUT_S", 1)
    runner = LocalRunner(repo.root, pytest_cmd=("python", "-c", "import time; time.sleep(10)"))
    head = repo.git("rev-parse", "HEAD").strip()
    assert runner.run(head, head, ["tests/test_zero.py"], ["tests/test_zero.py::test_zero"]) == {"tests/test_zero.py::test_zero": "timeout"}


def test_cli_subprocess_failure_exits_2(repo, capsys, monkeypatch):
    import subprocess

    import agent_gate.execution as ex

    def boom(source, config):
        raise subprocess.CalledProcessError(128, ["git", "worktree", "add"])

    monkeypatch.setattr(ex, "run_execution_checks", boom)
    repo.commit("t", {"tests/test_zero.py": "def test_zero():\n    assert True\n"})
    assert main(["check", "--repo", str(repo.root), "--base", "main", "--no-network", "--execution"]) == 2
    assert "agent-gate error" in capsys.readouterr().err


def test_parametrized_cases_are_matched(tmp_path):  # final review I3
    from agent_gate.execution import parse_junit

    xml = tmp_path / "j.xml"
    xml.write_text('<testsuites><testsuite><testcase classname="tests.test_a" name="test_p[1]"/>'
                   '<testcase classname="tests.test_a" name="test_p[2]"><failure/></testcase>'
                   '<testcase classname="tests.test_a" name="test_q[x]"/></testsuite></testsuites>')
    assert parse_junit(xml, ["tests/test_a.py::test_p", "tests/test_a.py::test_q"], 1) == {
        "tests/test_a.py::test_p": "failed", "tests/test_a.py::test_q": "passed"}


def test_red_first_uses_base_code_for_src_layout(tmp_path, monkeypatch):  # final review I4
    r = Repo(tmp_path / "srcrepo")
    r.commit("base", {"src/pkg/__init__.py": "def f():\n    return 1\n", "tests/test_f.py": "from pkg import f\n\n\ndef test_one():\n    assert f() in (1, 2)\n"})
    r.branch("agent")
    r.commit("fix", {"src/pkg/__init__.py": "def f():\n    return 2\n",
                     "tests/test_f.py": "from pkg import f\n\n\ndef test_one():\n    assert f() in (1, 2)\n\n\ndef test_two():\n    assert f() == 2\n"})
    monkeypatch.setenv("PYTHONPATH", str(r.root / "src"))  # what `pip install -e .` of the head checkout amounts to
    src = GitSource(r.root, "main")
    ids = new_test_ids(parse(src.diff()), src)
    assert check_red_first(ids, LocalRunner(r.root), src.merge_base, src.head) == []


def test_pytest_not_runnable_is_an_error_not_flaky(repo):  # final review I11
    repo.commit("t", {"tests/test_zero.py": "def test_zero():\n    assert True\n"})
    runner = LocalRunner(repo.root, pytest_cmd=("python", "-c", "import sys; sys.exit(1)"))
    head = repo.git("rev-parse", "HEAD").strip()
    with pytest.raises(RuntimeError, match="pytest did not run"):
        runner.run(head, head, ["tests/test_zero.py"], ["tests/test_zero.py::test_zero"])


def test_never_green_is_not_called_flaky():
    found = check_flaky(["tests/test_a.py::test_bad"], _FakeRunner("failed"), "head", runs=3)
    assert "never passed on head (0/3 runs)" in found[0].message


def test_renamed_test_is_not_new(tmp_path):
    from helpers import FakeSource

    base = "def test_a():\n    assert 1\n\n\ndef test_old_name():\n    assert 2\n"
    head = "def test_a():\n    assert 1\n\n\ndef test_old_name_for_functions():\n    assert 2\n\n\ndef test_brand_new():\n    assert 3\n"
    files = parse("diff --git a/tests/test_x.py b/tests/test_x.py\n--- a/tests/test_x.py\n+++ b/tests/test_x.py\n@@ -1 +1 @@\n-x\n+y\n")
    ids = new_test_ids(files, FakeSource({"tests/test_x.py": base}, {"tests/test_x.py": head}))
    assert ids == ["tests/test_x.py::test_brand_new"]


def test_replacing_a_test_with_a_different_one_is_not_a_rename():
    from helpers import FakeSource

    base = "def test_strict():\n    result = compute(3)\n    assert result == 42\n    assert result.unit == 'kg'\n"
    head = "def test_relaxed():\n    assert True\n"
    files = parse("diff --git a/tests/test_x.py b/tests/test_x.py\n--- a/tests/test_x.py\n+++ b/tests/test_x.py\n@@ -1 +1 @@\n-x\n+y\n")
    assert new_test_ids(files, FakeSource({"tests/test_x.py": base}, {"tests/test_x.py": head})) == ["tests/test_x.py::test_relaxed"]


def test_renamed_tests_still_get_flaky_checks():
    from helpers import FakeSource

    base = "def test_old_name():\n    assert compute() == 2\n"
    head = "def test_old_name_v2():\n    assert compute() == 2\n"
    files = parse("diff --git a/tests/test_x.py b/tests/test_x.py\n--- a/tests/test_x.py\n+++ b/tests/test_x.py\n@@ -1 +1 @@\n-x\n+y\n")
    src = FakeSource({"tests/test_x.py": base}, {"tests/test_x.py": head})
    assert new_test_ids(files, src) == []
    assert new_test_ids(files, src, include_renamed=True) == ["tests/test_x.py::test_old_name_v2"]
