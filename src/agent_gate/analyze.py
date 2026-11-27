"""The pure core: diff text in, findings out. No git, no network unless a Registry is passed."""

from dataclasses import replace
from datetime import datetime, timezone

from agent_gate.config import Config, matches
from agent_gate.deps import check_dependencies
from agent_gate.diff import parse
from agent_gate.findings import Finding
from agent_gate.registry import Registry
from agent_gate.rules import FileSource
from agent_gate.rules.markers import check_markers
from agent_gate.rules.paths import check_conftest, check_protected, check_scratch
from agent_gate.rules.tests_weakened import check_tests_weakened


def analyze(diff_text: str, config: Config, source: FileSource | None = None,
            registry: Registry | None = None, now: datetime | None = None) -> list[Finding]:
    files = parse(diff_text)
    found = (
        check_protected(files, config, source)
        + check_tests_weakened(files, config)
        + check_markers(files, config)
        + check_conftest(files, config)
        + check_scratch(files, config)
    )
    if registry is not None:
        found += check_dependencies(files, config, source, registry, now or datetime.now(timezone.utc))
    return apply_severity([f for f in found if not _exempt(f, files, config)], config)


def _exempt(finding: Finding, files: list, config: Config) -> bool:
    """allow_paths (base config only) exempts a finding when EVERY path its file touches is allowed:
    renaming tests/test_x.py into an allowed directory must not exempt the move."""
    sides = {p for f in files if finding.path in (f.path, f.old_path) for p in (f.path, f.old_path) if p} or {finding.path}
    return all(matches(p, config.allow_paths) for p in sides)


def apply_severity(findings: list[Finding], config: Config) -> list[Finding]:
    out = []
    for f in findings:
        sev = config.severity.get(f.rule, f.severity)
        if sev != "off":
            out.append(replace(f, severity=sev))
    return sorted(out, key=lambda f: (f.severity != "block", f.path, f.line or 0, f.rule))
