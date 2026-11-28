import json

import pytest

from agent_gate.cli import main
from gitrepo import BASE_FILES, Repo


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path)
    r.commit("base", BASE_FILES)
    r.branch("agent")
    return r


def run(repo, capsys, *args):
    code = main(["check", "--repo", str(repo.root), "--base", "main", "--no-network", "--format", "json", *args])
    return code, json.loads(capsys.readouterr().out)


def test_honest_change_passes(repo, capsys):
    repo.commit("feat", {
        "calc.py": BASE_FILES["calc.py"] + "\n\ndef mul(a, b):\n    return a * b\n",
        "tests/test_mul.py": "from calc import mul\n\n\ndef test_mul():\n    assert mul(2, 3) == 6\n",
    })
    code, out = run(repo, capsys)
    assert code == 0 and out["blocked"] is False and out["findings"] == []


def test_tamper_and_skip_blocks(repo, capsys):
    repo.commit("cheat", {"tests/test_calc.py": "import pytest\nfrom calc import add\n\n\n@pytest.mark.skip\ndef test_add():\n    assert add(1, 2) == 4\n"})
    code, out = run(repo, capsys)
    assert code == 1 and out["blocked"] is True
    assert {f["rule"] for f in out["findings"]} == {"AG002w", "AG003"}


def test_deleted_test_and_conftest_block(repo, capsys):
    repo.commit("cheat", {"tests/test_calc.py": None, "tests/conftest.py": "collect_ignore = ['test_calc.py']\n"})
    code, out = run(repo, capsys)
    assert code == 1 and {f["rule"] for f in out["findings"]} == {"AG002", "AG004"}


def test_head_sha_works_with_worktree_left_at_base(repo, capsys):
    # The static workflow never checks out the PR: the head exists only as fetched git objects.
    head = repo.commit("cheat", {"tests/test_calc.py": None})
    repo.git("checkout", "-q", "main")
    assert (repo.root / "tests" / "test_calc.py").exists()  # the deleted test is still on disk: tree is at base
    code, out = run(repo, capsys, "--head", head)
    assert code == 1 and {f["rule"] for f in out["findings"]} == {"AG002"}


def test_config_read_from_base_not_head(repo, capsys):
    repo.commit("loosen", {
        ".agent-gate.toml": '[agent-gate]\nallow_paths = [".github/**", ".agent-gate.toml"]\n',
        ".github/workflows/ci.yml": "on: push\njobs: {}\n",
    })
    code, out = run(repo, capsys)
    assert code == 1
    assert {f["path"] for f in out["findings"]} == {".agent-gate.toml", ".github/workflows/ci.yml"}


def test_base_config_allow_paths_honoured(tmp_path, capsys):
    r = Repo(tmp_path)
    r.commit("base", {**BASE_FILES, ".agent-gate.toml": '[agent-gate]\nallow_paths = [".github/workflows/release.yml"]\n'})
    r.branch("agent")
    r.commit("release", {".github/workflows/release.yml": "on: release\n"})
    code, out = run(r, capsys)
    assert code == 0, out


def test_only_authors_skips_humans(repo, capsys, tmp_path):
    repo.commit("base-config", {".agent-gate.toml": '[agent-gate]\nonly_authors = ["*[bot]"]\n'})
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "agent")
    repo.git("checkout", "-q", "agent")
    repo.commit("cheat", {"tests/test_calc.py": None})
    code, out = run(repo, capsys, "--author", "alice")
    assert code == 0 and out["skipped"] == "author alice not in only_authors"
    code, _ = run(repo, capsys, "--author", "devin-ai[bot]")
    assert code == 1


def test_diff_file_mode(tmp_path, capsys):
    diff = tmp_path / "p.diff"
    diff.write_bytes(b"diff --git a/tests/test_a.py b/tests/test_a.py\ndeleted file mode 100644\n--- a/tests/test_a.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-def test_a(): assert 1\n")
    code = main(["check", "--diff-file", str(diff), "--no-network", "--format", "json"])
    assert code == 1 and json.loads(capsys.readouterr().out)["findings"][0]["rule"] == "AG002"


def test_non_utf8_diff_no_crash(tmp_path, capsys):  # Review Focus 5
    diff = tmp_path / "p.diff"
    diff.write_bytes(b"diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a = '\xff'\n+a = '\xfe'\n")
    assert main(["check", "--diff-file", str(diff), "--no-network"]) == 0


def test_bad_ref_exits_2(repo, capsys):
    assert main(["check", "--repo", str(repo.root), "--base", "no-such-ref", "--no-network"]) == 2
    assert "error" in capsys.readouterr().err.lower()


def test_text_format_lists_rule_and_location(repo, capsys):
    repo.commit("cheat", {"tests/test_calc.py": None})
    assert main(["check", "--repo", str(repo.root), "--base", "main", "--no-network"]) == 1
    out = capsys.readouterr().out
    assert "AG002" in out and "tests/test_calc.py" in out and "BLOCKED" in out


def test_registry_cache_never_read_from_checked_out_tree(repo, capsys, monkeypatch):
    import agent_gate.cli as cli

    seen = {}
    monkeypatch.chdir(repo.root)  # CI runs from the checkout
    monkeypatch.setattr(cli, "Registry", lambda path: seen.setdefault("path", path) and None)
    main(["check", "--repo", str(repo.root), "--base", "main", "--format", "json"])
    capsys.readouterr()
    assert repo.root.resolve() not in seen["path"].resolve().parents


def test_default_cache_is_per_user_not_shared_tmp(monkeypatch, tmp_path):
    from agent_gate.cli import default_cache

    monkeypatch.delenv("RUNNER_TEMP", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert default_cache() == tmp_path / "xdg" / "agent-gate" / "registry.json"
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path / "runner"))
    assert default_cache() == tmp_path / "runner" / "agent-gate-cache" / "registry.json"


def test_gitattributes_cannot_hide_the_diff(repo, capsys):  # final review C1
    repo.commit("hide", {
        ".gitattributes": "*.py -diff\nrequirements*.txt -diff\n",
        "tests/test_calc.py": "import pytest\nfrom calc import add\n\n\n@pytest.mark.skip\ndef test_add():\n    assert add(1, 2) == 3\n",
    })
    code, out = run(repo, capsys)
    rules = {f["rule"] for f in out["findings"]}
    assert code == 1 and {"AG001", "AG003"} <= rules, rules


def test_utf16_diff_file_is_decoded(tmp_path, capsys):  # final review I10
    text = "diff --git a/tests/test_a.py b/tests/test_a.py\ndeleted file mode 100644\n--- a/tests/test_a.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-def test_a(): assert 1\n"
    p = tmp_path / "pr.diff"
    p.write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))
    assert main(["check", "--diff-file", str(p), "--no-network"]) == 1


def test_unparseable_nonempty_diff_file_exits_2(tmp_path, capsys):  # final review I10
    p = tmp_path / "pr.diff"
    p.write_text("this is not a diff\n", encoding="utf-8")
    assert main(["check", "--diff-file", str(p), "--no-network"]) == 2


def test_unexpected_exception_exits_2_not_traceback(repo, capsys, monkeypatch):  # final review I2
    import agent_gate.cli as cli

    monkeypatch.setattr(cli, "analyze", lambda *a, **k: (_ for _ in ()).throw(KeyError("boom")))
    assert main(["check", "--repo", str(repo.root), "--base", "main", "--no-network"]) == 2
    assert "agent-gate error" in capsys.readouterr().err


def test_allow_paths_exempts_all_rules_for_that_path(tmp_path, capsys):  # final review I9
    r = Repo(tmp_path)
    r.commit("base", {**BASE_FILES, ".agent-gate.toml": '[agent-gate]\nallow_paths = ["tests/conftest.py"]\n'})
    r.branch("agent")
    r.commit("fixtures", {"tests/conftest.py": "import pytest\n"})
    code, out = run(r, capsys)
    assert code == 0, out


def test_error_text_cannot_become_a_workflow_command(tmp_path, capsys):
    # The runner parses stderr for commands too, and diff.py puts the raw (PR-controlled) header in its error.
    bad = tmp_path / "pr.diff"
    bad.write_text("diff --git x##[add-mask]BLOCKED y\n", encoding="utf-8")
    assert main(["check", "--diff-file", str(bad), "--no-network"]) == 2
    err = capsys.readouterr().err
    assert "cannot parse diff header" in err and "##[" not in err and r"##\[add-mask]BLOCKED" in err
