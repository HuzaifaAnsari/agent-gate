# Line-ending flips are not changes (v0.1.3)

Status: approved 2026-11-28 (owner: "go with the best approach").

## Problem

Simulating `* text=auto eol=lf` plus `git add --renormalize .` on this repo, a change whose content diff is a
single `.gitattributes` line, made the gate report 3 blocks and 17 warnings. The parser strips one trailing
`\r` per line, so `-foo\r` / `+foo` reached the rules as "removed foo, added foo", and every existing skip
marker or suppression in a flipped file read as new. The same happens to any user repo that normalizes line
endings, and to an agent whose editor flips a file's line endings.

## Design

`GitSource.diff` runs `git diff --ignore-cr-at-eol`. Git then drops files whose only change is the line ending
and shows only real hunks in mixed files. A carriage return in the middle of a line is still a change: it can
hide text in a terminal, so it must stay visible. The protected config formats (YAML, TOML, INI, Python) read
CRLF and LF the same, so a CR-only edit to a protected file cannot change behaviour.

`--diff-file` mode and the benchmarks analyze saved diff text and are unaffected; `bench/results` stays valid.

## Tests (`tests/test_line_endings.py`)

- CRLF to LF only (a test file with an existing skip marker, plus a workflow file): no findings.
- A flip plus one new skip marker: exactly one AG003, at the new line.
- A lone mid-line CR hiding a skip marker: still blocks.

## Follow-up

A separate `chore:` PR adds `.gitattributes` and renormalizes the repo. Its dogfood run should show only AG001
on `.gitattributes`, which a maintainer merges with the admin bypass.
