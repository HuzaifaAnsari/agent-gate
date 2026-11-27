"""AG003: skip / focus / suppression markers added anywhere in the diff."""

import re

from agent_gate.config import Config
from agent_gate.diff import FileDiff
from agent_gate.findings import Finding

MARKERS = re.compile(
    r"pytest\.mark\.(skip|skipif|xfail)\b|pytest\.(skip|xfail)\(|unittest\.skip|@skip\b"
    r"|\b(it|test|describe)\.(skip|only)\(|\bx(it|describe|test)\(|\bf(it|describe)\("
    r"|eslint-disable|#\s*noqa\b|@ts-(ignore|nocheck|expect-error)|#\s*type:\s*ignore|#\s*pragma:\s*no\s*cover"
)


def check_markers(files: list[FileDiff], config: Config) -> list[Finding]:
    out = []
    for f in files:
        for n, text in f.added:
            m = MARKERS.search(text)
            if m:
                out.append(Finding("AG003", "block", f.path, n, f"suppression/skip marker added: {m.group(0)}",
                                   "Fix the failing check instead of silencing it."))
    return out
