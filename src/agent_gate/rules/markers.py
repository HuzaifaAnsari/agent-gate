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


# f-strings, template literals and regex literals can execute or hide code: never treat as inert
_EXECUTABLE_STRINGS = re.compile(r"\$\{|(?<![\w])[fF][rRbB]?['\"]|(?<![\w])[rRbB][fF]['\"]|/['\"`]|['\"`]/")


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
    """True only when pos is provably inside a cleanly balanced single-line string literal.
    Fails closed: comments, triple quotes, or an unbalanced line mean the marker counts."""
    if '"""' in text or "'''" in text or _EXECUTABLE_STRINGS.search(text):
        return False
    quote, i, inside_at_pos = None, 0, False
    while i < len(text):
        if i == pos:
            inside_at_pos = quote is not None
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'`":
            quote = ch
        elif ch == "#" or text.startswith("//", i) or text.startswith("/*", i):
            if i <= pos:
                return False  # marker sits in a comment, where directives live
            break
        i += 1
    return inside_at_pos and quote is None
