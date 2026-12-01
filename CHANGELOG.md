# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- README: trajectory checking maps to the video's Layer 4 (Score), which evaluates trajectories from traces.
  Layer 3 (Review) checks the diff, so it shares the merge gate's blind spot. The README said "Layers 3 and 4".

### Changed
- Benchmark: E1 (12 SWE-bench containers) re-measured on v0.1.4. Red-first false blocks on honest gold PRs went
  from 1/12 to 0/12: the one block was `pytest-dev__pytest-10081`, a renamed test, which rename detection now
  handles. Planted cheats are still caught 12/12 (red-first) and 12/12 (flaky). Two of the 12 gold patches add
  no new test functions, so the false-block rate rests on 10.
- `bench/make_table.py` writes the README with LF line endings on every platform.

## [0.1.4] - 2026-11-28

### Fixed
- A blocked run's log now says what blocked. GitHub's job log shows an `::error` annotation as a bare
  `Error: <message>`, without the file, the rule or a verdict, and caps annotations at 10 per type per step.
  `--format github` now prints the annotations followed by the readable report
  (`BLOCK AG001  .gitattributes:1  ...`, the fix hint, and `agent-gate: N block, M warn -> BLOCKED`).
- Security: PR-controlled text (file paths can hold newlines) can no longer become a workflow command in the
  privileged job's log. Report text escapes `\r`, `\n` and the legacy `##[` prefix, and JSON writes `##[` as
  `##[`. This also covers `--format text`, `--format json` and the error messages on stderr, which the
  runner parses too (a malformed diff header used to be quoted raw). Output stays deterministic.
- The gate no longer prints Python `SyntaxWarning`s about the PR's own code into the job log. AG002's
  tautology check parses PR-written assertions with `ast`, and an invalid escape such as `"\["` used to
  print `<unknown>:1: SyntaxWarning: invalid escape sequence` (seen on this release's own PR).

### Changed
- AG001 and AG004 share one hint that names both ways forward and their cost: a one-off merge with the admin
  bypass, or a permanent `allow_paths` exemption from every rule.
- All text files are stored with LF line endings (`.gitattributes`: `* text=auto eol=lf`). The repo had mixed
  CRLF and LF files, so editors on different platforms produced whole-file whitespace diffs.
- Example workflows pin `@v0.1.4`.

## [0.1.3] - 2026-11-28

### Fixed
- A line-ending flip (CRLF to LF or back) no longer reads as a change. Before, every existing skip marker or
  suppression in a flipped file was reported as "added": normalizing this repo's line endings produced
  3 blocks and 17 warnings, and now produces only the expected AG001 on `.gitattributes`. The diff runs with
  `--ignore-cr-at-eol`; a carriage return in the middle of a line still counts.

### Changed
- The Action runs `actions/setup-python@v7` (Node 24); the Node 20 deprecation warning is gone.
- Example workflows pin `@v0.1.3`.

## [0.1.2] - 2026-11-28

### Fixed
- The static example workflow failed on fork PRs with `actions/checkout` v7 (and v6.1.0+), which refuses
  to check out fork PR code under `pull_request_target`. It now checks out the base branch and fetches the
  PR head as git objects only, so the PR's files never reach the disk. The fetch authenticates through
  git's environment config, so it also works for private repositories with `persist-credentials: false`.

### Added
- `head` input on the Action (default `HEAD`): the commit under review, which only has to exist as git objects.

### Changed
- Example workflows use `actions/checkout@v7` and pin `@v0.1.2`.

## [0.1.1] - 2026-11-28

### Changed
- Relicensed from MIT to the **Apache License 2.0** (adds an explicit patent grant). Added `NOTICE`.
  v0.1.0 remains available under MIT.
- Example workflows pin `@v0.1.1`.
- Design and plan documents moved to `docs/design/`.

### Fixed
- AG003 false positive: in prose docs (`.md`, `.rst`, `.txt`, `.adoc`), a doctest directive mentioned mid-sentence no longer
  blocks; only line-start `.. doctest-skip` directives and `>>>` lines count (found by dogfooding the gate on this repo).
- README rule table: `pytest.importorskip(`, `self.skipTest(` and `SkipTest` are listed under AG003w (warn),
  matching the code. They were wrongly listed as AG003 (block).

### Added
- `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, issue forms (bug, false positive, feature),
  a pull request template, `CODEOWNERS` and Dependabot for GitHub Actions.

## [0.1.0] - 2026-11-28

First public release (MIT License).

### Added
- Static rules AG001–AG007: protected paths, weakened tests, skip markers and suppressions, `conftest.py`,
  scratch files, non-existent or brand-new dependencies.
- Opt-in execution rules AG101 (red-first) and AG102 (flaky).
- CLI (`agent-gate check`), composite GitHub Action, and static and execution example workflows.
- A benchmark on public data (SWE-bench agent patches, SWE-bench Verified, Goodfire reward-hack labels,
  live PyPI pools, SWE-bench containers) with results in `bench/results/`.

[Unreleased]: https://github.com/HuzaifaAnsari/agent-gate/compare/v0.1.4...HEAD
[0.1.4]: https://github.com/HuzaifaAnsari/agent-gate/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/HuzaifaAnsari/agent-gate/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/HuzaifaAnsari/agent-gate/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/HuzaifaAnsari/agent-gate/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/HuzaifaAnsari/agent-gate/releases/tag/v0.1.0
