# agent_gate.rules

## Overview

The diff-inspection checks. Each rule takes parsed `FileDiff` objects plus a `Config` and returns `Finding`
objects that block or warn on changes that weaken a test suite: protected config edits, `conftest.py`,
scratch files, deleted or weakened tests, and skip, focus or suppression markers. The package docstring
defines every rule as a pure function: `(files, config[, source, ...]) -> list[Finding]`.

## Interface

- `Ref` (`__init__.py`): `Literal["base", "head"]`, the git ref a file is read from.
- `FileSource` (`__init__.py`): protocol with `read(ref, path) -> str | None`; full file text at that ref,
  or `None` when the file does not exist there.
- `check_protected(files, config, source)` (`paths.py`): **AG001** block when a path or old path matches
  `config.protected`, or when `pyproject.toml` changes a protected `[tool.*]` table.
- `check_conftest(files, config)` (`paths.py`): **AG004** block for any added, modified or renamed
  `conftest.py`.
- `check_scratch(files, config)` (`paths.py`): **AG005** warn for added files matching `config.scratch_globs`.
- `MAINTAINER_OVERRIDE` (`paths.py`): the one hint string for path blocks (AG001, and appended to AG004):
  a one-off merge with the admin bypass, or a permanent `allow_paths` exemption.
- `check_tests_weakened(files, config)` (`tests_weakened.py`): **AG002** block (test deleted, file moved out
  of test paths, assertion removed without replacement, binary test diff) or **AG002w** warn (assertion
  changed in place); at most one finding per file.
- `check_markers(files, config)` (`markers.py`): **AG003** block for skip, xfail and focus markers, and
  **AG003w** warn for conditional skips and lint or type suppressions; at most one finding per added line.
- Regexes used by the rules: `SKIP`, `DOCTEST_SKIP`, `DOCTEST_SOURCE`, `DOC_DIRECTIVE`, `JS_FOCUS`,
  `SUPPRESS` (`markers.py`); `TEST_DEF`, `ASSERT`, `TRIVIAL`, `COMMENT` (`tests_weakened.py`).
- Extension tuples: `DOC_EXT` (`.rst`, `.md`, `.txt`, `.adoc`) and `PY_EXT` (`.py`, `.pyi`).

## Invariants

- Markers fail closed: a marker is ignored only when it sits inside a provably balanced single-line string
  literal. Triple quotes, an unbalanced quote, a comment, an f-string, a `${` template or a regex-like
  literal on the line make it count (`markers.py:_in_string`, `_EXECUTABLE_STRINGS`).
- Only added lines are scanned for markers. In prose docs only line-start `.. doctest-*` directives and
  `>>>`/`...` doctest source lines count; JS focus markers never apply to `.py`/`.pyi` (`fit(` is
  scikit-learn there).
- `skipTest`, `importorskip` and lint or type suppressions warn instead of block: humans use them for
  optional dependencies and feature gates.
- Renames are checked against both the old and the new path (`check_protected`).
- A protected `pyproject.toml` table is compared as parsed TOML when a `FileSource` is given; a parse error on
  either side counts as changed. Without a source (saved-diff mode), line heuristics flag protected headers,
  dotted keys and test-config keys (`_TEST_CONFIG_KEYS`).
- A deleted test file, a renamed-away test file and an unreadable (binary) test diff all block.
- A removed test or assertion is not a block when the same text is re-added anywhere in the file (a move).
  Tautological replacements (`assert True`, `assert x == x`) do not count as a replacement.
- Parsing PR-written assertion text with `ast` never prints Python warnings into the job log
  (`tests_weakened.py:_is_trivial`).
- `allow_paths` is applied after the rules run, by `analyze._exempt` in the parent package, not inside
  `check_conftest`.

## Side Effects

- None in this package. `check_protected` calls the injected `FileSource.read`, which does git I/O when the
  caller passes `GitSource`.

## Verification

- Run: `pytest tests/test_rules_paths_markers.py tests/test_rules_tests_weakened.py`
