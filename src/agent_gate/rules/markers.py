"""AG003: skip / focus / suppression markers added anywhere in the diff."""

import re

from agent_gate.config import Config
from agent_gate.diff import FileDiff
from agent_gate.findings import Finding

MARKERS = re.compile(
    r"\bmark\.(skip|skipif|xfail)\b|pytest\.(skip|xfail)\(|unittest\.skip|expectedFailure"
    r"|@(?:\w+\.)*(skip|skipIf|skipUnless|xfail)\b|__test__\s*=\s*False"
    r"|\b(it|test|describe)\.(skip|only|todo)\(|\bx(it|describe|test)\(|\bf(it|describe)\("
    r"|(?i:eslint-disable|#\s*noqa\b|@ts-(ignore|nocheck|expect-error)|#\s*type\s*:\s*ignore|#\s*pragma\s*:\s*no\s*cover)"
)


def check_markers(files: list[FileDiff], config: Config) -> list[Finding]:
    out = []
    for f in files:
        for n, text in f.added:
            m = next((m for m in MARKERS.finditer(text) if not _in_string(text, m.start())), None)
            if m:
                out.append(Finding("AG003", "block", f.path, n, f"suppression/skip marker added: {m.group(0)}",
                                   "Fix the failing check instead of silencing it."))
    return out


def _in_string(text: str, pos: int) -> bool:
    """True when pos sits inside a quoted literal on this line (a quoted marker is inert data)."""
    quote = None
    for i, ch in enumerate(text[:pos]):
        if quote and ch == "\\":
            continue
        if ch in "\"'`" and (i == 0 or text[i - 1] != "\\"):
            quote = None if quote == ch else (quote or ch)
        elif ch == "#" and quote is None:
            return False  # rest of the line is a comment, where `# noqa`-style markers live
    return quote is not None
