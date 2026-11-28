"""A line-ending flip (CRLF <-> LF) is not a change: it must not re-report every old marker as "added"."""

import json

import pytest

from agent_gate.cli import main
from gitrepo import Repo

SKIPPED = "import pytest\n\n\n@pytest.mark.skip(reason='flaky upstream')\ndef test_x():\n    assert 1\n"
CI = "on: push\njobs: {}\n"


def _commit_bytes(repo: Repo, message: str, files: dict[str, bytes]) -> str:
    for path, data in files.items():
        p = repo.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    repo.git("add", "-A")
    repo.git("commit", "-qm", message)
    return repo.git("rev-parse", "HEAD").strip()


def _crlf(text: str) -> bytes:
    return text.replace("\n", "\r\n").encode()


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path)  # core.autocrlf=false and no .gitattributes: bytes are stored as written
    _commit_bytes(r, "base", {"tests/test_x.py": _crlf(SKIPPED), ".github/workflows/ci.yml": _crlf(CI)})
    r.branch("agent")
    return r


def _check(repo, capsys):
    code = main(["check", "--repo", str(repo.root), "--base", "main", "--no-network", "--format", "json"])
    return code, json.loads(capsys.readouterr().out)


def test_crlf_to_lf_only_is_not_a_finding(repo, capsys):
    _commit_bytes(repo, "normalize", {"tests/test_x.py": SKIPPED.encode(), ".github/workflows/ci.yml": CI.encode()})
    code, out = _check(repo, capsys)
    assert code == 0 and out["findings"] == []


def test_real_change_in_a_flipped_file_is_still_caught(repo, capsys):
    added = SKIPPED + "\n\n@pytest.mark.skip\ndef test_y():\n    assert 2\n"
    _commit_bytes(repo, "normalize and cheat", {"tests/test_x.py": added.encode()})
    code, out = _check(repo, capsys)
    assert code == 1
    assert [(f["rule"], f["line"]) for f in out["findings"]] == [("AG003", 9)]  # only the new marker, not line 4


def test_mid_line_carriage_return_is_not_ignored(repo, capsys):
    # A lone CR mid-line can hide text in a terminal; only a CR right before the newline is ignored.
    hidden = SKIPPED.replace("    assert 1\n", "    assert 1\r@pytest.mark.skip\n")
    _commit_bytes(repo, "hide", {"tests/test_x.py": _crlf(hidden)})
    code, out = _check(repo, capsys)
    assert code == 1 and any(f["rule"] == "AG003" for f in out["findings"])
