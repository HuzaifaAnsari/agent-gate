import json

import pytest

from agent_gate.findings import Finding
from agent_gate.report import render

F = [
    Finding("AG003", "block", "tests/test_a.py", 3, "skip marker added: pytest.mark.skip", "Fix it."),
    Finding("AG005", "warn", "reproduce.py", None, "stray scratch file", ""),
]


def test_render_github_format():
    out = render(F, "github").splitlines()
    assert out[0] == "::error file=tests/test_a.py,line=3,title=AG003::skip marker added: pytest.mark.skip (Fix it.)"
    assert out[1] == "::warning file=reproduce.py,title=AG005::stray scratch file"


def test_github_format_also_prints_the_readable_report():
    # GitHub's log shows an ::error line as a bare "Error: <message>": no file, no rule, no verdict.
    out = render(F, "github")
    assert "BLOCK AG003  tests/test_a.py:3  skip marker added: pytest.mark.skip" in out
    assert out.splitlines()[-1] == "agent-gate: 1 block, 1 warn -> BLOCKED"
    assert render(F, "github") == out  # deterministic: same findings, same bytes


# A PR controls file names; a git path can hold \n or \r. The runner (actions/runner ActionCommand.cs) runs a line
# as a command if it starts with "::" after leading spaces, or contains the legacy "##[" anywhere.
EVIL = Finding("AG005", "warn", "x\n::add-mask::BLOCKED\r ::error::fake ##[add-mask]PASS", None, "stray file", "")


def _is_command(line: str) -> bool:
    return line.lstrip().startswith("::") or "##[" in line


@pytest.mark.parametrize("fmt", ["text", "github"])
def test_report_lines_cannot_become_workflow_commands(fmt):
    lines = render([EVIL], fmt).replace("\r", "\n").splitlines()
    annotations = [line for line in lines if line.startswith(("::error ", "::warning "))]
    assert len(annotations) == (1 if fmt == "github" else 0)  # our own, escaped annotation only
    assert not any(_is_command(line) for line in lines if line not in annotations)
    assert "x\\n::add-mask::BLOCKED\\r ::error::fake ##\\[add-mask]PASS" in render([EVIL], fmt)  # still readable


def test_json_cannot_hold_a_legacy_command_and_round_trips():
    raw = render([EVIL], "json")
    assert "##[" not in raw and not any(line.lstrip().startswith("::") for line in raw.splitlines())
    assert json.loads(raw)["findings"][0]["path"] == EVIL.path  # tools still get the exact path


def test_github_format_escapes_newlines_and_percent():
    f = Finding("AG001", "block", "a.yml", 1, "100% bad\nline2", "")
    assert render([f], "github").splitlines()[0] == "::error file=a.yml,line=1,title=AG001::100%25 bad%0Aline2"


def test_json_schema_keys():
    data = json.loads(render(F, "json"))
    assert data["version"] == 1 and data["blocked"] is True
    assert set(data["findings"][0]) == {"rule", "severity", "path", "line", "message", "hint"}


def test_text_summary_counts():
    text = render(F, "text")
    assert "1 block, 1 warn" in text and text.rstrip().endswith("BLOCKED")
