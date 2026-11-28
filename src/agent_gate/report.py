"""Render findings as text (humans and agents), JSON (tools), or GitHub workflow annotations."""

import json
from dataclasses import asdict
from typing import Literal

from agent_gate.findings import Finding

Format = Literal["text", "json", "github"]

# The Actions runner parses two command forms (actions/runner ActionCommand.cs): a line that starts with "::"
# after leading spaces, and the legacy "##[" anywhere in a line. Findings carry PR-controlled text (a git path
# can hold a newline), so report text must never contain either; stdout of the privileged job is parsed.
_LEGACY = "##["


def render(findings: list[Finding], fmt: Format) -> str:
    blocked = any(f.severity == "block" for f in findings)
    if fmt == "json":
        body = json.dumps({"version": 1, "blocked": blocked, "findings": [asdict(f) for f in findings]}, indent=2)
        return body.replace(_LEGACY, "##\\u005b")  # "##[" only occurs inside strings; \u005b decodes back to "["
    if fmt == "github":
        # The job log shows an ::error as a bare "Error: <message>" (no file, rule or verdict), and GitHub caps
        # annotations at 10 per type per step, so the readable report follows as the complete list.
        return "\n".join([*(_annotation(f) for f in findings), _text(findings, blocked)])
    return _text(findings, blocked)


def _text(findings: list[Finding], blocked: bool) -> str:
    lines = [f"{f.severity.upper():5} {f.rule:6} {one_line(f.path)}{f':{f.line}' if f.line else ''}  {one_line(f.message)}"
             + (f"\n             fix: {one_line(f.hint)}" if f.hint else "") for f in findings]
    blocks = sum(f.severity == "block" for f in findings)
    lines.append(f"\nagent-gate: {blocks} block, {len(findings) - blocks} warn -> {'BLOCKED' if blocked else 'PASS'}")
    return "\n".join(lines)


def one_line(text: str) -> str:
    """One line, no workflow command: escape line breaks and the legacy command prefix."""
    return text.replace("\r", "\\r").replace("\n", "\\n").replace(_LEGACY, "##\\[")


def _annotation(f: Finding) -> str:
    level = "error" if f.severity == "block" else "warning"
    loc = f"file={_esc_prop(f.path)}" + (f",line={f.line}" if f.line else "")
    msg = f.message + (f" ({f.hint})" if f.hint else "")
    return f"::{level} {loc},title={f.rule}::{_esc(msg)}"


def _esc(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _esc_prop(text: str) -> str:
    return _esc(text).replace(":", "%3A").replace(",", "%2C")
