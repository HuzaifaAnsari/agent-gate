"""The Action's trust model lives in YAML; pin the parts that matter (stdlib text checks, no yaml dep)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _top_keys(block: str) -> set[str]:
    return set(re.findall(r"^  ([a-z][\w-]*):", block, re.M))


def test_action_yaml_has_required_inputs():
    text = (ROOT / "action.yml").read_text(encoding="utf-8")
    inputs = text.split("\ninputs:\n", 1)[1].split("\nruns:\n", 1)[0]
    assert {"base", "head", "execution", "setup", "format", "author", "network"} <= _top_keys(inputs)
    assert "using: composite" in text
    assert 'pip install "${{ github.action_path }}"' in text
    assert '--head "$HEAD"' in text


def test_static_workflow_is_pull_request_target_only_with_unique_job_name():
    text = (ROOT / "examples" / "agent-gate-static.yml").read_text(encoding="utf-8")
    on_block = text.split("\non:\n", 1)[1].split("\njobs:\n", 1)[0]
    assert "pull_request_target" in on_block and re.search(r"^\s+pull_request:", on_block, re.M) is None
    assert "agent-gate-static:" in text and "contents: read" in text and "persist-credentials: false" in text
    assert "setup:" not in text and 'execution: "true"' not in text


def test_static_workflow_never_checks_out_pr_code():
    # checkout v7 refuses fork PR heads under pull_request_target; the gate only needs the head's git objects.
    text = (ROOT / "examples" / "agent-gate-static.yml").read_text(encoding="utf-8")
    assert re.search(r"^\s+ref:", text, re.M) is None and "allow-unsafe-pr-checkout" not in text
    assert 'git fetch --no-tags origin "$HEAD_SHA"' in text and "head: ${{ github.event.pull_request.head.sha }}" in text
    assert "TOKEN: ${{ github.token }}" in text  # via env, so it never reaches argv or the script text
    shell = text.split("run: |", 1)[1].split("\n      - ", 1)[0]  # the fetch step's whole script
    assert "git fetch" in shell and "${{" not in shell  # no expression injection into the shell


def test_examples_pin_the_current_release():
    from agent_gate import __version__

    for name in ("agent-gate-static.yml", "agent-gate-execution.yml"):
        text = (ROOT / "examples" / name).read_text(encoding="utf-8")
        assert f"HuzaifaAnsari/agent-gate@v{__version__}" in text and "actions/checkout@v7" in text, name


def test_execution_workflow_is_separate_and_marked_advisory():
    text = (ROOT / "examples" / "agent-gate-execution.yml").read_text(encoding="utf-8")
    assert "pull_request_target" not in text and 'execution: "true"' in text and "ADVISORY" in text


def test_ci_runs_tests_with_coverage_floor():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "--cov-fail-under=80" in text and '"3.11"' in text and '"3.13"' in text
