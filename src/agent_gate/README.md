# agent_gate Blueprint

## System Overview

A deterministic merge gate for agent-written changes. It reads a unified diff, either `git diff
merge-base..head` or a saved file, and runs the static rules in [`rules/`](./rules/README.md). With a
registry it adds dependency checks (AG006, AG007), and with `--execution` it runs the PR's new tests
(AG101 red-first, AG102 flaky). It prints the findings as text, JSON or GitHub annotations and exits
0 (pass), 1 (blocked) or 2 (error).

Flow: `cli.main` -> `GitSource` (or `read_diff_file`) -> `load_config` (base ref) -> `analyze` (rules, then
`check_dependencies` if a `Registry` is given, then `allow_paths`, then severity) -> optional
`run_execution_checks` -> `report.render` -> exit code.

## Local Interface & Invariants

Interface:

- `cli.py`: `main(argv) -> int`; one `check` subcommand with `--repo`, `--base` (default `origin/main`),
  `--head` (default `HEAD`), `--format {text,json,github}`, `--no-network`, `--execution`, `--cache`,
  `--diff-file`, `--config`, `--author`. Also `read_diff_file`, `default_cache`, `author_matches`.
- `analyze.py`: `analyze(diff_text, config, source=None, registry=None, now=None) -> list[Finding]`,
  `apply_severity`.
- `config.py`: `Config` (frozen), `load_config`, `matches`, `DEFAULT_PROTECTED`, `DEFAULT_TEST_GLOBS`,
  `DEFAULT_SCRATCH_GLOBS`.
- `diff.py`: `parse(diff_text) -> list[FileDiff]`; `FileDiff`, `Hunk`, `Status`, `Line`.
- `gitsource.py`: `GitSource(repo, base, head)` with `diff()`, `read(ref, path)`, `config_text()`; `GitError`.
- `deps.py`: `Dep`, `normalize`, `added_dependencies`, `check_dependencies` (AG006 block, AG007 warn).
- `registry.py`: `Registry` (`lookup` -> `PackageInfo`, `None` or `Unverified`), `urllib_fetch`,
  `USER_AGENT`, `TIMEOUT_S` (10 s), `NEGATIVE_TTL_S` (1 day).
- `execution.py`: `run_execution_checks`, `new_test_ids`, `LocalRunner`, `Runner`, `parse_junit`,
  `check_red_first` (AG101), `check_flaky` (AG102), `PYTEST_TIMEOUT_S` (900 s), `RENAME_SIMILARITY` (0.6).
- `findings.py`: `Finding` (frozen: rule, severity, path, line, message, hint), `Severity`.
- `report.py`: `render(findings, fmt)`, `one_line(text)`, `Format`.

Invariants:

- Exit 1 if and only if a finding has severity `block`; any crash exits 2, never 1 (`cli.main`). A PR author
  who does not match `only_authors` is skipped with exit 0.
- In git mode the config comes from `git show <base>:.agent-gate.toml`, never from the PR; config errors
  (unknown keys, wrong types, bad severities) raise instead of being ignored (`config.py`).
- The diff is merge-base..head, run with `--text --no-textconv --no-ext-diff` (a PR's `.gitattributes`
  cannot hide hunks) and `--ignore-cr-at-eol` (a CRLF/LF flip is not a change) (`gitsource.py`).
- `diff.parse` raises `ValueError` on an unparseable header (fail closed). Its docstring says it never
  raises; the header check is the exception.
- `allow_paths` exempts a finding only when every path its file touches, both sides of a rename, is allowed
  (`analyze._exempt`). Findings are sorted block first, then path, line, rule.
- The registry cache never lives inside the checkout or a shared `/tmp` (`cli.default_cache`).
  `Unverified` lookups are never cached; only negative or provisional entries expire.
- Execution is opt-in and lazy-imported; it runs PR code and belongs only in an unprivileged job. JUnit XML
  with `DOCTYPE`/`ENTITY` is rejected.
- Output never contains a runner workflow command built from PR text: `one_line` escapes `\r`, `\n` and
  `##[` in report text and stderr errors, JSON writes `##[` as `##[`, and annotations use `%`-escaping.
  Output is deterministic.

## Subdirectories & System Boundaries

- rules: [./rules/README.md](./rules/README.md) - the pure diff rules AG001 to AG005 (protected paths,
  weakened tests, markers, `conftest.py`, scratch files).

## Global Invariants

- The core (`analyze`, `rules`) is pure: diff text in, findings out. Network and subprocesses happen only
  in `registry.py`, `gitsource.py` and `execution.py`.

## Global Side Effects

- `git` subprocesses: `rev-parse`, `merge-base`, `diff`, `show` (`gitsource.py`); `worktree add/remove`,
  `show` (`execution.py`).
- `pytest` subprocess in a temp worktree with a 900 s timeout, executing PR tests (`execution.py`, opt-in).
- HTTPS (10 s timeout) to `pypi.org`, `registry.npmjs.org` (HEAD) and `api.deps.dev` (GET) (`registry.py`).
- Registry cache JSON read and rewritten under `$RUNNER_TEMP` or the per-user cache dir (`registry.py`).
- Environment read: `RUNNER_TEMP`, `XDG_CACHE_HOME`, `PYTHONPATH`.
- stdout: the report; stderr: `agent-gate error: ...`.

## System Verification

- Run: `pytest --cov=agent_gate --cov-fail-under=80`
