"""The Action's trust model lives in YAML; pin the parts that matter (stdlib text checks, no yaml dep)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _top_keys(block: str) -> set[str]:
    return set(re.findall(r"^  ([a-z][\w-]*):", block, re.M))


def test_action_yaml_has_required_inputs():
    text = (ROOT / "action.yml").read_text(encoding="utf-8")
    inputs = text.split("\ninputs:\n", 1)[1].split("\nruns:\n", 1)[0]
    assert {"base", "execution", "setup", "format", "author", "network"} <= _top_keys(inputs)
    assert "using: composite" in text
    assert 'pip install "${{ github.action_path }}"' in text


def test_example_static_job_uses_pull_request_target_and_never_runs_pr_code():
    text = (ROOT / "examples" / "agent-gate.yml").read_text(encoding="utf-8")
    static, execution = text.split("\n  execution:\n", 1)
    assert "pull_request_target" in text
    assert "contents: read" in static and "github.event_name == 'pull_request_target'" in static
    assert "setup:" not in static and "execution: \"true\"" not in static
    assert "github.event_name == 'pull_request'" in execution and 'execution: "true"' in execution


def test_ci_runs_tests_with_coverage_floor():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "--cov-fail-under=80" in text and '"3.11"' in text and '"3.13"' in text
