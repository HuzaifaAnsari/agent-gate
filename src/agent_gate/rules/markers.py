"""AG003 (block): skip / xfail / focus markers. AG003w (warn): inline lint and type suppressions."""

import re

from agent_gate.config import Config
from agent_gate.diff import FileDiff
from agent_gate.findings import Finding

DOCTEST_SKIP = re.compile(r"(?i:doctest:[^#]*?\+(SKIP|IGNORE_OUTPUT)\b|\.\.\s+doctest-(skip|skip-all|requires|remote-data)\b)")
SKIP = re.compile(
    r"\bmark\.(skip|skipif|xfail)\b|pytest\.(skip|xfail)\(|unittest\.skip|expectedFailure"
    r"|@(?:\w+\.)*(skip|skipIf|skipUnless|xfail)\b|__test__\s*=\s*False|" + DOCTEST_SKIP.pattern
)
# Prose docs: only doctest directives execute; ``pytest.mark.skip`` in a changelog sentence is just text.
DOCTEST_SOURCE = re.compile(r"^\s*(>>>|\.\.\.)\s")
# An RST/doctestplus directive only takes effect at the start of a line; a mention mid-sentence is just text.
DOC_DIRECTIVE = re.compile(r"(?i)^\s*\.\.\s+doctest-(skip|skip-all|requires|remote-data)\b")
DOC_EXT = (".rst", ".md", ".txt", ".adoc")
# Not applied to Python: there `fit(` is scikit-learn, not a Jasmine focus marker.
JS_FOCUS = re.compile(r"\b(it|test|describe)\.(skip|only|todo)\(|\bx(it|describe|test)\(|\bf(it|describe)\(")
# Warn, not block: humans use these for optional deps and feature gates (if not db.supports_x: self.skipTest).
SUPPRESS = re.compile(r"\.skipTest\(|\bSkipTest\b|importorskip\(|(?i:eslint-disable|#\s*noqa\b|@ts-(ignore|nocheck|expect-error)|#\s*type\s*:\s*ignore|#\s*pragma\s*:\s*no\s*cover)")
PY_EXT = (".py", ".pyi")  # focus markers apply to every other file type (fail closed)

# f-strings, template literals and regex literals can execute or hide code: never treat as inert
_EXECUTABLE_STRINGS = re.compile(r"\$\{|(?<![\w])[fF][rRbB]?['\"]|(?<![\w])[rRbB][fF]['\"]|/['\"`]|['\"`]/")


def check_markers(files: list[FileDiff], config: Config) -> list[Finding]:
    out = []
    for f in files:
        path = f.path.lower()
        if path.endswith(DOC_EXT):
            groups = [(DOC_DIRECTIVE, "AG003", "block")]  # prose: only line-start directives, plus `>>>` lines below
        else:
            groups = [(SKIP, "AG003", "block")] + ([] if path.endswith(PY_EXT) else [(JS_FOCUS, "AG003", "block")])
            groups.append((SUPPRESS, "AG003w", "warn"))
        for n, text in f.added:
            line_groups = groups
            if path.endswith(DOC_EXT) and DOCTEST_SOURCE.match(text):  # `>>> ...` lines execute
                line_groups = [(SKIP, "AG003", "block")]
            hit = next(((rule, sev, m) for rx, rule, sev in line_groups for m in rx.finditer(text)
                        if not _in_string(text, m.start())), None)
            if hit:
                rule, sev, m = hit
                what = "skip/focus marker" if rule == "AG003" else "conditional skip or lint/type suppression"
                out.append(Finding(rule, sev, f.path, n, f"{what} added: {m.group(0)}",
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
