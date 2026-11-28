# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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

[Unreleased]: https://github.com/HuzaifaAnsari/agent-gate/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/HuzaifaAnsari/agent-gate/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/HuzaifaAnsari/agent-gate/releases/tag/v0.1.0
