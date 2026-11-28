"""`agent-gate check`: exit 0 pass, 1 blocked, 2 usage/git error."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from agent_gate.analyze import analyze
from agent_gate.config import load_config
from agent_gate.gitsource import GitError, GitSource
from agent_gate.registry import Registry
from agent_gate.report import one_line, render


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _check(args)
    # Error text can quote PR-controlled paths, and the runner parses stderr for workflow commands too.
    except (GitError, ValueError, OSError, subprocess.SubprocessError, RuntimeError) as e:
        print(f"agent-gate error: {one_line(str(e))}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 - a crash must read as "gate error" (2), never as "blocked" (1)
        print(f"agent-gate error: unexpected {type(e).__name__}: {one_line(str(e))}", file=sys.stderr)
        return 2


def _check(args: argparse.Namespace) -> int:
    source = None
    if args.diff_file:
        diff = read_diff_file(Path(args.diff_file))
        config = load_config(Path(args.config).read_text(encoding="utf-8") if args.config else None)
    else:
        source = GitSource(Path(args.repo), args.base, args.head)
        config = load_config(source.config_text())
        diff = source.diff()
    if config.only_authors and args.author and not author_matches(args.author, config.only_authors):
        _emit(args, {"version": 1, "blocked": False, "findings": [], "skipped": f"author {args.author} not in only_authors"})
        return 0
    registry = None if args.no_network else Registry(Path(args.cache) if args.cache else default_cache())
    findings = analyze(diff, config, source, registry)
    if args.execution:
        if source is None:
            raise ValueError("--execution needs a git repo (not --diff-file)")
        from agent_gate.execution import run_execution_checks  # lazy: runs PR code, opt-in only

        findings += run_execution_checks(source, config)
    print(render(findings, args.format))
    return 1 if any(f.severity == "block" for f in findings) else 0


def read_diff_file(path: Path) -> str:
    """Decode a saved diff, including PowerShell 5.1's UTF-16 `git diff > pr.diff`; refuse text that is not a diff."""
    raw = path.read_bytes()
    if raw[:2] in (bytes([0xFF, 0xFE]), bytes([0xFE, 0xFF])):  # UTF-16 byte-order marks
        text = raw.decode("utf-16", errors="replace")
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    if text.strip() and "diff --git " not in text:
        raise ValueError(f"{path} is not a git unified diff (no 'diff --git' headers)")
    return text


def default_cache() -> Path:
    """Never inside the checked-out tree: a PR could commit a poisoned cache saying a fake package exists."""
    if os.environ.get("RUNNER_TEMP"):  # per-job directory on GitHub runners
        return Path(os.environ["RUNNER_TEMP"]) / "agent-gate-cache" / "registry.json"
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")  # per-user, never a shared /tmp
    return base / "agent-gate" / "registry.json"


def author_matches(author: str, patterns: tuple[str, ...]) -> bool:
    """Only `*` is a wildcard, so `*[bot]` means a literal "[bot]" suffix (fnmatch would read a char class)."""
    return any(re.fullmatch(".*".join(map(re.escape, p.split("*"))), author) for p in patterns)


def _emit(args: argparse.Namespace, payload: dict) -> None:
    print(json.dumps(payload) if args.format == "json" else f"agent-gate: skipped ({payload['skipped']})")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agent-gate", description="Deterministic merge gate for agent-written changes.")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check the diff between --base and --head")
    c.add_argument("--repo", default=".")
    c.add_argument("--base", default="origin/main")
    c.add_argument("--head", default="HEAD")
    c.add_argument("--format", choices=("text", "json", "github"), default="text")
    c.add_argument("--no-network", action="store_true", help="skip registry lookups (AG006/AG007)")
    c.add_argument("--execution", action="store_true", help="run red-first and flaky checks (executes PR code)")
    c.add_argument("--cache", help="registry cache file (default: outside the repo, in RUNNER_TEMP or the per-user cache dir)")
    c.add_argument("--diff-file", help="analyze a saved unified diff instead of git")
    c.add_argument("--config", help="config file for --diff-file mode")
    c.add_argument("--author", help="PR author login, used with only_authors")
    return p


if __name__ == "__main__":
    sys.exit(main())
