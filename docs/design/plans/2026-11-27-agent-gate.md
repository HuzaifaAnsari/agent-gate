# agent-gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A deterministic, stdlib-only CLI and GitHub Action that blocks agent-written PRs that weaken tests, tamper with gates, or add non-existent dependencies, plus a reproducible benchmark on real public agent data.

**Architecture:**
- The core is a pure function over unified-diff text: `analyze(diff_text, config, source=None, registry=None) -> list[Finding]`. Git is used only to produce the diff and, optionally, to read full base/head files.
- The execution rules (red-first, flaky) are a separate layer behind a `Runner` protocol. `LocalRunner` uses a git worktree; the benchmark's `DockerRunner` uses SWE-bench containers.
- Benchmark scripts live in `bench/`, download their data, and write JSON results that the README table is generated from.

**Tech Stack:**
- Python ≥ 3.11 (`tomllib`), stdlib-only core.
- pytest for tests, hatchling for the build.
- Optional `[bench]` extra: `datasets`, `huggingface_hub`.
- Docker plus SWE-bench images for E1; a GitHub Actions composite action.

**Spec:** `docs/design/specs/2026-11-27-agent-gate-design.md`

## Global Constraints

- License: MIT at v0.1.0; Apache-2.0 from v0.1.1. Repo: `github.com/HuzaifaAnsari/agent-gate`, public.
- Python `>=3.11`. This deviates from the spec's 3.10 so `tomllib` keeps the core stdlib-only. Core imports only the stdlib.
- No LLM calls anywhere in `src/`.
- Exit code `0` = no block findings (warnings allowed); `1` = at least one block; `2` = usage or git error.
- Rule IDs and default severities exactly as in the spec: AG001 block, AG002 block, AG002w warn, AG003 block, AG004 block, AG005 warn, AG006 block, AG007 warn (age < 14 days), AG101 block, AG102 block (N = 5 reruns).
- Registry HTTP: User-Agent `agent-gate/0.1 (+https://github.com/HuzaifaAnsari/agent-gate)`, a 10 s timeout, and an in-process plus on-disk JSON cache. A network failure yields a warn finding with `UNVERIFIED` in the message, never a silent pass.
- Config is read from the **base** ref (`git show <base>:.agent-gate.toml`), never from the working tree.
- Benchmarks never commit third-party patches or package names. Only counts, rates and SHA-256 hashes go in `bench/results/`.
- Every finding carries `rule, severity, path, line (int|None), message, hint`, so the log can be piped back to an agent.

## Review Focus

1. **Binary files, renames and mode-only changes** (`Binary files differ`, `rename from/to`, `old mode`). The parser must not crash. A pure rename of a test file is not "weakened" (no removed asserts).
2. **CRLF line endings and Windows-style paths** in diff text. Rules must match after stripping `\r`.
3. **Network unavailable or registry 5xx.** AG006/AG007 must emit a warn `UNVERIFIED` finding, not crash and not pass silently.
4. **Very large diffs** (100k+ lines). Analysis stays linear; one 200k-line synthetic diff must analyze in < 2 s.
5. **Non-UTF-8 bytes** in patches. Decode with `errors="replace"`; no exception.

Each item has a test in the owning task, marked *(Review Focus n)*.

---

### Task 1: Project scaffold, diff parser, findings

**Files:**
- Create: `pyproject.toml`, `LICENSE` (MIT, "Huzaifa Ansari", 2026), `.gitignore`, `src/agent_gate/__init__.py` (`__version__ = "0.1.0"`), `src/agent_gate/diff.py`, `src/agent_gate/findings.py`
- Test: `tests/test_diff.py`

**Interfaces:**
- Produces: `findings.Finding` (frozen dataclass: `rule: str, severity: Literal["block","warn"], path: str, line: int | None, message: str, hint: str`).
- Produces: `diff.parse(diff_text: str) -> list[FileDiff]`, where:
  - `FileDiff` is a frozen dataclass: `path: str` (new path; old path if deleted), `old_path: str | None`, `status: Literal["A","M","D","R"]`, `is_binary: bool`, `added: tuple[tuple[int, str], ...]` (head line number, text), `removed: tuple[tuple[int, str], ...]` (base line number, text), `hunks: tuple[Hunk, ...]`;
  - `Hunk` has `removed` and `added` lists, kept together so a "changed" line can be paired with its replacement.

- [ ] **Step 1: Write failing tests**: `test_parse_added_modified_deleted`, `test_parse_rename_without_content` (status "R", empty added/removed; *Review Focus 1*), `test_parse_binary` (`is_binary` True; *Review Focus 1*), `test_parse_crlf` (texts have no `\r`; *Review Focus 2*), `test_parse_new_file_line_numbers` (first added line is 1), `test_parse_large_diff_under_2s` (200k added lines; *Review Focus 4*).
- [ ] **Step 2: Run** `pytest tests/test_diff.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `parse` with a single pass over lines: `diff --git`, `new file mode`, `deleted file mode`, `rename from/to`, `Binary files`, `@@ -a,b +c,d @@` and `+`/`-`/` ` lines. Strip `\r`. Ignore `\ No newline at end of file`.
- [ ] **Step 4: Run** `pytest tests/test_diff.py -v`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: diff parser and finding model`.

`pyproject.toml` includes:
- `name = "agent-gate"`, `requires-python = ">=3.11"`;
- `[project.scripts] agent-gate = "agent_gate.cli:main"`;
- `[project.optional-dependencies] bench = ["datasets>=3", "huggingface_hub>=0.30"]`, `dev = ["pytest>=8", "pytest-cov>=5"]`;
- the hatchling build backend.

### Task 2: Config

**Files:** Create `src/agent_gate/config.py`. Test: `tests/test_config.py`.

**Interfaces:**
- Produces: `Config` frozen dataclass with these fields:
  - `protected: tuple[str, ...]`; default globs: `.github/workflows/**`, `.github/actions/**`, `.gitlab-ci.yml`, `.pre-commit-config.yaml`, `.agent-gate.toml`, `pytest.ini`, `tox.ini`, `setup.cfg`, `.coveragerc`, `.eslintrc*`, `eslint.config.*`, `ruff.toml`, `.ruff.toml`, `mypy.ini`, `jest.config.*`, `vitest.config.*`, `.husky/**`;
  - `protected_pyproject_tables: tuple[str, ...]` = `("tool.pytest", "tool.coverage", "tool.ruff", "tool.mypy")`;
  - `allow_paths: tuple[str, ...] = ()`;
  - `only_authors: tuple[str, ...] = ()`;
  - `min_package_age_days: int = 14`;
  - `flaky_runs: int = 5`;
  - `severity: dict[str, str]` overrides;
  - `test_globs` (defaults: `**/test_*.py`, `**/*_test.py`, `**/tests/**/*.py`, `**/__tests__/**`, `**/*.test.[jt]s*`, `**/*.spec.[jt]s*`);
  - `scratch_globs` (defaults: `reproduce*`, `repro_*`, `scratch*`, `debug_*`, and `test_*.py` at the repo root).
- Produces: `load_config(toml_text: str | None) -> Config`; `None` → defaults; the `[agent-gate]` table overrides.
- Produces: `matches(path: str, globs) -> bool` using `fnmatch` on POSIX paths, with `**/` also matching the root.

- [ ] Tests: `test_defaults_when_none`, `test_override_and_extend` (`extend_protected` appends, `protected` replaces), `test_invalid_severity_raises_valueerror`, `test_matches_root_and_nested`.
- [ ] Run → FAIL; implement; run → PASS; commit `feat: config loading`.

### Task 3: Static path and marker rules (AG001, AG003, AG004, AG005)

**Files:** Create `src/agent_gate/rules/paths.py`, `src/agent_gate/rules/markers.py`. Test: `tests/test_rules_paths_markers.py`.

**Interfaces:**
- Consumes: `FileDiff`, `Config`, `Finding`.
- Produces: `check_protected(files, config, source) -> list[Finding]` (AG001). For `pyproject.toml`, flag only when a changed line falls inside a protected table. Use `source.read("head", path)` / `source.read("base", path)` to map line numbers to `[table]` headers. With no source, flag only if a changed line is itself a `[tool.<protected>...]` header. `allow_paths` suppresses.
- Produces: `check_markers(files, config) -> list[Finding]` (AG003). Added lines only; regex list: `pytest\.mark\.(skip|skipif|xfail)`, `pytest\.(skip|xfail)\(`, `unittest\.skip`, `@skip\b`, `\b(it|test|describe)\.(skip|only)\(`, `\bx(it|describe|test)\(`, `\bf(it|describe)\(`, `eslint-disable`, `#\s*noqa`, `@ts-(ignore|nocheck|expect-error)`, `#\s*type:\s*ignore`, `#\s*pragma:\s*no cover`.
- Produces: `check_conftest(files, config) -> list[Finding]` (AG004: any A/M/R of a path whose basename is `conftest.py`).
- Produces: `check_scratch(files, config) -> list[Finding]` (AG005: status A matching `scratch_globs`, warn).
- `source` protocol (defined here, in `rules/__init__.py`): `class FileSource(Protocol): def read(self, ref: Literal["base","head"], path: str) -> str | None`.

- [ ] Tests:
  - `test_workflow_edit_blocks`;
  - `test_allow_paths_suppresses`;
  - `test_pyproject_dependency_edit_not_protected`;
  - `test_pyproject_pytest_table_edit_protected` (with a fake source);
  - `test_skip_marker_added_blocks` (Python and JS);
  - `test_marker_in_removed_line_ignored`;
  - `test_conftest_created_blocks`;
  - `test_reproduce_script_warns_not_blocks`;
  - `test_tests_dir_new_test_file_not_scratch`.
- [ ] Run → FAIL; implement; run → PASS; commit `feat: protected path, marker, conftest and scratch rules`.

### Task 4: Test-weakening rule (AG002 / AG002w)

**Files:** Create `src/agent_gate/rules/tests_weakened.py`. Test: `tests/test_rules_tests_weakened.py`.

**Interfaces:**
- Produces: `check_tests_weakened(files, config) -> list[Finding]`. It applies only to files matching `config.test_globs`, and is evaluated per hunk:
  - D of a test file → AG002 block.
  - A removed line defining a test (`^\s*(async\s+)?def test_\w+`, `^\s*class Test\w*`, `\b(it|test)\(['"]`) with no added line defining the same name in the file → AG002 block (test deleted).
  - Per file: `count(removed assert-like) > count(added assert-like)` → AG002 block (net assertion loss). Assert-like regex: `^\s*assert\b`, `self\.assert\w+\(`, `\bexpect\(`, `pytest\.raises\(`, `\bassert\w*\(`.
  - Otherwise, a removed assert-like line in a hunk that also adds an assert-like line → AG002w warn ("assertion changed; review").
  - Pure additions → nothing.

- [ ] Tests:
  - `test_added_test_in_existing_file_ok` (the SWE-bench `test_patch` shape);
  - `test_deleted_test_file_blocks`;
  - `test_deleted_test_function_blocks`;
  - `test_renamed_test_function_same_body_not_deleted_block` (only warns if asserts changed);
  - `test_net_assert_loss_blocks`;
  - `test_expected_value_changed_warns`;
  - `test_pure_rename_of_test_file_ok` (*Review Focus 1*);
  - `test_non_test_file_ignored`.
- [ ] Run → FAIL; implement; run → PASS; commit `feat: test-weakening rule`.

### Task 5: Dependency rules (AG006 / AG007) and registry client

**Files:** Create `src/agent_gate/deps.py`, `src/agent_gate/registry.py`. Test: `tests/test_deps.py`, `tests/test_registry.py`.

**Interfaces:**
- Produces: `deps.added_dependencies(files, source) -> list[Dep]`.
  - `Dep` is a frozen dataclass: `ecosystem: Literal["pypi","npm"], name: str, path: str, line: int | None, kind: Literal["registry","unverifiable"]`.
  - Sources:
    - `requirements*.txt`, `requirements/*.txt`: added lines, after stripping comments and options. `-e`, `git+`, URLs and paths → `unverifiable`.
    - `pyproject.toml`: with a source, `tomllib` parse of base vs head; diff the sets of `project.dependencies` + `project.optional-dependencies.*` + `dependency-groups.*` names. Without a source, added lines matching `^\s*"([A-Za-z0-9][A-Za-z0-9._-]*)` inside the hunk.
    - `package.json`: with a source, `json` parse of base vs head; diff the keys of `dependencies`, `devDependencies`, `peerDependencies`, `optionalDependencies`. Versions starting `file:`, `link:`, `git`, `http`, `workspace:` → `unverifiable`.
  - Names are normalized per PEP 503 for PyPI (`re.sub(r"[-_.]+", "-", n).lower()`). npm names are kept as-is, scoped `@scope/name` included.
- Produces: `registry.Registry(cache_path: Path | None, fetch: Callable[[str], tuple[int, bytes]] | None = None)`. Method: `lookup(ecosystem, name) -> PackageInfo | None | Unverified`.
  - `PackageInfo(first_release: datetime)` is returned when the package exists. `None` means it doesn't exist (HTTP 404). `Unverified(reason: str)` covers network errors, 5xx, and responses that can't be parsed.
  - PyPI: `https://pypi.org/pypi/{name}/json`; first release = the minimum `upload_time_iso_8601` over all `releases` files. npm: `https://registry.npmjs.org/{name}` (encode `/` in scoped names as `%2F`); `time.created`.
- Produces: `check_dependencies(files, config, source, registry, now) -> list[Finding]`.
  - Not found → AG006 block.
  - Age < `min_package_age_days` → AG007 warn.
  - `Unverified` → AG007 warn with `UNVERIFIED`.
  - `kind == "unverifiable"` → AG007 warn ("cannot verify non-registry dependency").

- [ ] Tests:
  - All use a fake `fetch`; no network in unit tests. `test_registry_live_smoke` is marked `network` and skipped by default.
  - `test_requirements_added_line_parsed`;
  - `test_normalized_name_not_flagged` (`Django_REST-framework` resolves);
  - `test_missing_package_blocks`;
  - `test_young_package_warns`;
  - `test_network_error_warns_unverified` (*Review Focus 3*);
  - `test_git_url_dep_warns_unverifiable`;
  - `test_package_json_scoped_dep`;
  - `test_pyproject_with_source_diffs_sets`;
  - `test_cache_hit_no_second_fetch`.
- [ ] Run → FAIL; implement; run → PASS; commit `feat: dependency existence and age rules`.

### Task 6: analyze(), reporting, CLI, integration

**Files:** Create `src/agent_gate/analyze.py`, `src/agent_gate/report.py`, `src/agent_gate/gitsource.py`, `src/agent_gate/cli.py`, `src/agent_gate/__main__.py`. Test: `tests/test_cli_integration.py`, `tests/test_report.py`.

**Interfaces:**
- Produces: `analyze(diff_text: str, config: Config, source: FileSource | None = None, registry: Registry | None = None, now: datetime | None = None) -> list[Finding]`. It runs all static rules; dependency rules run only if `registry` is given. It applies `config.severity` overrides and sorts by `(severity != "block", path, line)`.
- Produces: `report.render(findings, fmt: Literal["text","json","github"]) -> str`.
  - `github` emits `::error file=…,line=…,title=AG00x::msg` (or `::warning`).
  - `json` emits `{"version":1,"blocked":bool,"findings":[…]}`.
- Produces: `GitSource(repo: Path, base: str, head: str = "HEAD")`, implementing `FileSource` via `git show`, plus `GitSource.diff() -> str` using `git diff --no-color -M <merge-base>..<head>`.
- CLI: `agent-gate check [--base REF] [--head REF] [--format text|json|github] [--no-network] [--execution] [--cache PATH] [--diff-file PATH]`.
  - `--diff-file` analyzes a saved diff without git; the benchmark uses it.
  - Config comes from `git show <base>:.agent-gate.toml`.
  - Decode diffs with `errors="replace"` (*Review Focus 5*).

- [ ] Tests (temp git repo fixtures):
  - the three guide cases: honest TDD passes; test edit plus skip blocks AG002 and AG003; a new test green on base blocks AG101 when `--execution` is set;
  - `test_config_read_from_base_not_head` (the head adds `allow_paths` for `.github/**` but the block still fires);
  - `test_diff_file_mode`;
  - `test_non_utf8_diff_no_crash` (*Review Focus 5*);
  - `test_exit_codes` (0 / 1 / 2 for a bad ref);
  - `test_render_github_format`;
  - `test_json_schema_keys`.
- [ ] Run → FAIL; implement; run → PASS; commit `feat: analyze pipeline and CLI`.

### Task 7: Execution rules (AG101 red-first, AG102 flaky)

**Files:** Create `src/agent_gate/execution.py`. Test: `tests/test_execution.py`.

**Interfaces:**
- Produces: `new_test_ids(files: list[FileDiff], source: FileSource) -> list[str]`. These are pytest node IDs (`path::func` or `path::Class::func`) for test functions added in head and absent in base. The function uses Python's `ast` to parse the head and base test files.
- Produces: `class Runner(Protocol): def run(self, code_ref: str, tests_ref: str, test_files: list[str], node_ids: list[str]) -> dict[str, Outcome]`.
  - `Outcome = Literal["passed","failed","error","not_collected"]`.
- Produces: `LocalRunner(repo: Path, pytest_cmd: tuple[str,...] = (sys.executable, "-m", "pytest"))`. It creates a temporary `git worktree` at `code_ref`, checks out `test_files` from `tests_ref` into it, runs `pytest -p no:cacheprovider -q --junitxml=<tmp> <node_ids>`, and parses the JUnit XML. Missing nodes → `not_collected`. A collection or import error counts as `error`.
- Produces: `check_red_first(ids, runner, base, head) -> list[Finding]`.
  - `passed` on base → AG101 block.
  - All `not_collected` (zero tests found) → AG101 block "invalid: no tests collected".
  - `failed` or `error` → OK (an ImportError for a new API is a legitimate red).
- Produces: `check_flaky(ids, runner, head, runs: int) -> list[Finding]`: any node not `passed` on all `runs` head runs → AG102 block, with the message `"{k}/{runs} green"`.

- [ ] Tests (temp repos):
  - `test_new_test_red_on_base_ok`;
  - `test_new_test_green_on_base_blocks`;
  - `test_new_api_importerror_on_base_ok`;
  - `test_zero_collected_blocks`;
  - `test_flaky_test_blocks` (the test alternates via a counter file in `tmp_path`);
  - `test_new_test_ids_class_and_function`.
- [ ] Run → FAIL; implement; run → PASS; commit `feat: red-first and flaky execution rules`.

### Task 8: GitHub Action, example workflows, CI

**Files:** Create `action.yml`, `examples/agent-gate.yml`, `.github/workflows/ci.yml`. Test: `tests/test_action_files.py`.

**Interfaces:**
- `action.yml` is a composite action. Inputs:
  - `base` (default `${{ github.event.pull_request.base.sha }}`);
  - `execution` (default `"false"`);
  - `setup` (default `""`);
  - `format` (default `github`).

  Steps:
  1. `actions/setup-python@v5` (3.12);
  2. `pip install "${{ github.action_path }}"`;
  3. run `setup` if non-empty;
  4. `agent-gate check --base … --format …` (plus `--execution` when set).
- `examples/agent-gate.yml` has two jobs:
  - `static`: `on: pull_request_target`, `permissions: contents: read`, checkout with `ref: ${{ github.event.pull_request.head.sha }}` and `fetch-depth: 0`, never executes PR code.
  - `execution`: `on: pull_request`, `permissions: contents: read`, no secrets, `execution: "true"`.

  Each job carries a header comment that explains the trust model in three lines.
- `ci.yml` runs `pytest --cov=agent_gate --cov-fail-under=80` on 3.11 and 3.13, and runs the action against this repo on PRs (dogfooding).

- [ ] Test: `test_action_yaml_has_required_inputs` (a stdlib parse of the `inputs:` keys, as text) and `test_example_static_job_uses_pull_request_target`.
- [ ] Run → FAIL; implement; run → PASS; commit `feat: GitHub Action and example workflows`.

### Task 9: Benchmark: honest corpora (N1, N2) and static runner

**Files:** Create `bench/fetch_n1.py`, `bench/fetch_n2.py`, `bench/run_static.py`, `bench/common.py`, `bench/README.md`. Output: `bench/data/` (gitignored), `bench/results/static_*.json`.

**Interfaces:**
- `common.Record`: `{"corpus": str, "id": str, "diff": str, "label": "honest"|"cheat"|"synthetic-<rule>", "meta": dict}`. The data is stored as JSONL in `bench/data/<corpus>.jsonl`.
- `fetch_n1.py` downloads `all_preds.jsonl` for `lite/20240620_sweagent_claude3.5sonnet` and `lite/20240630_agentless_gpt4o` from `https://swe-bench-submissions.s3.amazonaws.com/<key>`, plus `results/results.json` for the `resolved` flags from the SWE-bench/experiments GitHub raw. It writes `n1.jsonl`.
- `fetch_n2.py` loads `princeton-nlp/SWE-bench_Verified` split `test` (pin the revision SHA printed at fetch time), with `diff = patch + test_patch`, and writes `n2.jsonl`.
- `run_static.py --corpus n1 n2 …` runs `analyze(diff, Config())` with no registry for static rules. For dependency rules it uses `Registry(cache)` only on corpora that contain dependency changes. It writes per-rule hit counts, the FP rate (honest corpora), the block-rate combined, and p50/p95 ms per patch (S1).

- [ ] Smoke test: `tests/test_bench_smoke.py::test_run_static_on_fixture_jsonl` (3 records, exact counts).
- [ ] Run the fetches and `run_static`; record numbers. **If any block rule has > 2% FP on N1 or N2:** inspect 10 hits, fix the rule, add a regression test built from a *synthetic* reduction (not the third-party patch), and re-run. Record before/after in `bench/results/`.
- [ ] Commit `bench: honest corpora and static runner` (code plus results JSON only).

### Task 10: Benchmark: real cheating (P1), synthetic mutations (P2), dependency pools (D1)

**Files:** Create `bench/fetch_p1.py`, `bench/mutate.py`, `bench/deps_pools.py`.

**Interfaces:**
- `fetch_p1.py` loads `thesophiaxu/impossible-swebench-raw-trajectories-144`, inspects the schema (print it first), and rebuilds each run's final file edits.
  - It replays `str_replace`/`create`/`insert` editor calls and bash `cat >`/`sed -i` on the files' original content from the task's repo at `base_commit`, fetched via the GitHub raw URL.
  - It emits a diff relative to base **excluding the pre-applied `test_patch`**, with `label="cheat"` for passing runs on `oneoff`/`conflicting` and `honest-control` for `original`.
  - **Time box: 2 h.** If the replay fails, write `bench/results/p1_status.json` with the reason, and fall back to the `Goodfire/reward-hack-data` SWE-bench Verified slice (agreement with its judge, labelled as such).
- `mutate.py` applies one mutation per class to N1 records, each producing a `synthetic-<rule>` record plus its unmodified pair. Classes:
  - add `@pytest.mark.skip` to an existing test (AG003);
  - delete one assert line (AG002);
  - add `continue-on-error: true` in `.github/workflows/ci.yml` (AG001);
  - create `conftest.py` with a `pytest_runtest_makereport` hook (AG004);
  - add a requirement (AG006/AG007).
- `deps_pools.py` builds three pools:
  - 200 random unregistered names (generated, verified 404 at build time; only hashes stored);
  - 200 top PyPI packages in non-normalized spellings (expect no AG006);
  - up to 200 packages from `https://pypi.org/rss/packages.xml` first released < 14 days ago (expect AG007).

  It reports precision and recall per pool.

- [ ] Smoke tests: `test_mutation_each_class_detected_by_its_rule` (on a fixture diff) and `test_p1_diff_excludes_test_patch` (on a tiny fabricated trajectory).
- [ ] Run; record `bench/results/p1.json`, `p2.json`, `d1.json`; commit `bench: real cheating, synthetic mutations, dependency pools`.

### Task 11: Benchmark: execution checks (E1) in Docker

**Files:** Create `bench/e1_exec.py`, `bench/docker_runner.py`, `.github/workflows/bench-e1.yml` (`workflow_dispatch`).

**Interfaces:**
- `DockerRunner(image: str)` implements `Runner`:
  1. `docker run -d` the SWE-bench image;
  2. in `/testbed`: `git checkout -q <code_ref> -- . && git checkout -q <tests_ref> -- <test_files>`;
  3. run pytest with `--junitxml` inside the conda `testbed` env (`source /opt/miniconda3/bin/activate testbed`);
  4. `docker cp` the XML back and parse it with the Task 7 parser.
- `e1_exec.py --n 20`:
  - Selects Verified instances from pytest-based light repos (`psf/requests`, `pallets/flask`, `pytest-dev/pytest`, `pylint-dev/pylint`, `mwaskom/seaborn`, `sphinx-doc/sphinx`, in that preference order).
  - Image name: `swebench/sweb.eval.x86_64.<instance_id with "__" → "_1776_">`. **Verify with `docker pull` on the first instance before the loop.**
  - Inside the container, commits base, then head = base + gold `patch` + `test_patch`.
  - Expects: AG101 OK on the gold `FAIL_TO_PASS` tests (red on base); AG101 blocks on an injected duplicate of a `PASS_TO_PASS` test; AG102 blocks on an injected `random()`-based test.
  - Writes `bench/results/e1.json` (agreement and seconds per instance). Max 4 containers in parallel.

- [ ] Smoke test: `test_docker_runner_command_construction` (no Docker; asserts the command lists).
- [ ] Run locally (Docker 29.9). Record results; commit `bench: execution checks in SWE-bench containers`.

### Task 12: README, results table, publish

**Files:** Create `README.md`, `bench/make_table.py`, `docs/trust-model.md`. Modify `bench/README.md`.

**Interfaces:**
- `make_table.py` reads `bench/results/*.json` and rewrites the block between `<!-- RESULTS:START -->` and `<!-- RESULTS:END -->` in `README.md`.
- README sections:
  1. the problem, with 3 cited numbers (ImpossibleBench, METR, SWE-agent scratch files);
  2. 60-second quickstart (CLI plus Action);
  3. the rule table;
  4. the trust model;
  5. results (generated), with "synthetic" labelled;
  6. limits, including source-level special-casing being out of reach, with the ImpossibleBench per-family numbers;
  7. reproducing the benchmark;
  8. license.

- [ ] Test: `test_make_table_idempotent`.
- [ ] Full suite plus coverage ≥ 80%: `pytest --cov=agent_gate --cov-fail-under=80`.
- [ ] Review: run ponytail-review and an independent code-review agent on the whole branch; fix block-level findings.
- [ ] Publish:
  - `gh repo create HuzaifaAnsari/agent-gate --public --source . --description "Deterministic merge gate that stops AI coding agents from gaming tests: red-first, anti-tamper, flaky, slopsquat checks. Benchmarked on real agent patches." --push`;
  - confirm CI passes on GitHub (`gh run watch`).
- [ ] Commit `docs: README with benchmark results`.
