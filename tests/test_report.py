import json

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


def test_github_format_escapes_newlines_and_percent():
    f = Finding("AG001", "block", "a.yml", 1, "100% bad\nline2", "")
    assert render([f], "github") == "::error file=a.yml,line=1,title=AG001::100%25 bad%0Aline2"


def test_json_schema_keys():
    data = json.loads(render(F, "json"))
    assert data["version"] == 1 and data["blocked"] is True
    assert set(data["findings"][0]) == {"rule", "severity", "path", "line", "message", "hint"}


def test_text_summary_counts():
    text = render(F, "text")
    assert "1 block, 1 warn" in text and text.rstrip().endswith("BLOCKED")
