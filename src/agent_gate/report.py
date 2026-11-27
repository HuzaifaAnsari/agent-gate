"""Render findings as text (humans and agents), JSON (tools), or GitHub workflow annotations."""

import json
from dataclasses import asdict
from typing import Literal

from agent_gate.findings import Finding

Format = Literal["text", "json", "github"]


def render(findings: list[Finding], fmt: Format) -> str:
    blocked = any(f.severity == "block" for f in findings)
    if fmt == "json":
        return json.dumps({"version": 1, "blocked": blocked, "findings": [asdict(f) for f in findings]}, indent=2)
    if fmt == "github":
        return "\n".join(_annotation(f) for f in findings)
    lines = [f"{f.severity.upper():5} {f.rule:6} {f.path}{f':{f.line}' if f.line else ''}  {f.message}"
             + (f"\n             fix: {f.hint}" if f.hint else "") for f in findings]
    blocks = sum(f.severity == "block" for f in findings)
    lines.append(f"\nagent-gate: {blocks} block, {len(findings) - blocks} warn -> {'BLOCKED' if blocked else 'PASS'}")
    return "\n".join(lines)


def _annotation(f: Finding) -> str:
    level = "error" if f.severity == "block" else "warning"
    loc = f"file={_esc_prop(f.path)}" + (f",line={f.line}" if f.line else "")
    msg = f.message + (f" ({f.hint})" if f.hint else "")
    return f"::{level} {loc},title={f.rule}::{_esc(msg)}"


def _esc(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _esc_prop(text: str) -> str:
    return _esc(text).replace(":", "%3A").replace(",", "%2C")
