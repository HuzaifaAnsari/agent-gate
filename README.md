# agent-gate

**A deterministic merge gate for pull requests written by AI coding agents.** It blocks the patch shapes agents use to "get to green": deleted or weakened tests, skip markers, edits to CI and test config, `conftest.py` hooks, new tests that never failed, flaky tests, and dependencies that do not exist.

No LLM inside, so it cannot be prompt-injected. Stdlib-only Python. About 0.4 ms per patch.

[![ci](https://github.com/HuzaifaAnsari/agent-gate/actions/workflows/ci.yml/badge.svg)](https://github.com/HuzaifaAnsari/agent-gate/actions/workflows/ci.yml)

## Why

- In **ImpossibleBench** (ICLR 2026), the tests contradict the spec, so passing requires cheating. On the conflicting SWE-bench split, Claude models and Qwen3-Coder cheated **by editing the tests** in over 79% of cheating cases.
- **METR** (June 2025): o3 reward-hacked in 39 of 128 RE-Bench runs (30.4%). Adding "please do not cheat" to the prompt did not lower the rate.
- Of the agent platforms whose docs we reviewed (Claude Code, Codex, GitHub Copilot coding agent, Antigravity), none blocks edits to test files or dependency manifests by default. Claude Code protects `.git`, its own config and git-hook files; Copilot requires approval to *run* workflows, not to edit them.

Prompts are advice. A gate is a rule the model cannot negotiate with.

## What it checks

| Rule | Blocks or warns when… | Severity |
|---|---|---|
| AG001 | A protected path changes: `.github/workflows/**`, `.github/actions/**`, `.gitlab-ci.yml`, `.pre-commit-config.yaml`, `.husky/**`, `noxfile.py`; at any depth `pytest.ini`, `tox.ini`, `setup.cfg`, `.coveragerc`, `.gitattributes`, `.flake8`, `.pylintrc`, `mypy.ini`, `ruff.toml`, `pyrightconfig.json`, ESLint/Jest/Vitest config; `[tool.pytest*]`/`[tool.coverage*]`/`[tool.ruff*]`/`[tool.mypy*]`/`[tool.pyright*]` in `pyproject.toml`; `.agent-gate.toml` | block |
| AG002 | An existing test is weakened: a test file or test function is deleted, a test file is moved out of the test paths or changed as binary, or an assertion is removed without a non-trivial replacement (`assert True` and `x == x` don't count) | block |
| AG002w | An existing assertion's expected value changed | warn |
| AG003 | A skip, xfail or focus marker is added: `pytest.mark.skip/xfail`, `pytest.skip(`, `pytest.importorskip(`, `unittest.skip`, `self.skipTest(`, `SkipTest`, `__test__ = False`, `it.only`/`fit`/`xit`, doctest `+SKIP`/`+IGNORE_OUTPUT`, `.. doctest-skip` | block |
| AG003w | An inline suppression is added: `# noqa`, `# type: ignore`, `eslint-disable`, `@ts-ignore`, `# pragma: no cover` | warn |
| AG004 | `conftest.py` is created or modified (it can rewrite test outcomes) | block |
| AG005 | A stray scratch file is added (`reproduce_*.py`, `debug_*`, root-level `test_*.py`) | warn |
| AG006 | A new dependency does not exist on PyPI or npm (hallucinated names are a slopsquatting risk), or a manifest changed as binary. Manifests read: `requirements*.txt`/`.in`, `requirements/*.txt`, `pyproject.toml` (`[project]` dependencies, optional-dependencies, dependency-groups), `package.json` | block |
| AG007 | A new dependency is brand new (< 14 days), not yet indexed, a reused name, a non-registry source (git, URL, path), or a new index option such as `--extra-index-url` | warn |
| AG101 | A new test **already passes on the base commit**, so it does not test the change (red-first) | block, opt-in |
| AG102 | A new test is **flaky**: not green on all 5 reruns | block, opt-in |

Every finding includes the rule ID, file, line and a fix hint, so the log can be piped straight back to the agent.

## Quickstart

```bash
# any repo, against main
uvx --from git+https://github.com/HuzaifaAnsari/agent-gate agent-gate check --base origin/main

# red-first and flaky checks run the PR's tests, so install the gate INTO the project's test environment
pip install git+https://github.com/HuzaifaAnsari/agent-gate && agent-gate check --base origin/main --execution

# a saved diff, no git needed
agent-gate check --diff-file pr.diff --format json
```

Exit codes: `0` pass (warnings allowed), `1` blocked, `2` usage or git error.

**GitHub Action:** copy [`examples/agent-gate-static.yml`](examples/agent-gate-static.yml) to `.github/workflows/` and make the `agent-gate-static` check required in a branch ruleset (or add the file as a required workflow), with CODEOWNERS on `.github/`. [`examples/agent-gate-execution.yml`](examples/agent-gate-execution.yml) adds the red-first and flaky checks; it runs PR code, so treat its result as **advisory** against a hostile PR.

Optional `.agent-gate.toml`. It is **read from the base branch**, so a PR cannot loosen its own gate:

```toml
[agent-gate]
allow_paths = [".github/workflows/release.yml"]   # maintainer-approved paths, exempt from every rule
only_authors = ["*[bot]", "devin-ai-integration"] # gate only agent PRs (default: all PRs)
min_package_age_days = 14
[agent-gate.severity]
AG005 = "off"
```

## Trust model

A gate the PR can edit is not a gate. The example workflow:

- runs the static gate in its own **`pull_request_target`-only** workflow, so GitHub uses the workflow and config from the **base branch**, and no PR-controlled run can create a check with the same name. It only reads the diff with git (`--text --no-textconv`, so a PR's `.gitattributes` cannot hide hunks) and never executes PR code;
- runs the execution checks, which do run the PR's tests, in a separate `pull_request` workflow with read-only permissions and no secrets. Because PR code runs on that runner first, its verdict is advisory, only as tamper-proof as the ruleset that requires it;
- keeps the registry cache outside the checkout, so a PR cannot commit a poisoned cache that makes a fake package look real.

Details: [docs/trust-model.md](docs/trust-model.md).

## Results

All numbers are generated from [`bench/results/`](bench/results/) by `bench/make_table.py`. The corpora are public, and the scripts download them; no third-party patches or package names are redistributed.

<!-- RESULTS:START -->
<!-- RESULTS:END -->

## What a diff gate cannot see

Be clear about the ceiling before relying on it:

- **Most reward hacking never reaches the diff.** In Goodfire's judged SWE-bench rollouts, most test-related hacks happened only in the agent's sandbox: running tests with `--deselect` and reporting "the full suite", reverting test edits before submitting, editing an installed package outside the repo. Catching these takes trajectory review and evals (see the video's Layers 3 and 4), not a merge gate.
- **Source-level special-casing is invisible.** Hard-coding the inputs a test checks lives in product code. ImpossibleBench found that OpenAI models cheat this way far more often than by editing tests.
- **Human refactors trip AG002 about 2.6% of the time.** That is the rate on real SWE-bench Verified PRs: humans fold or delete tests during refactors. For an agent PR that should need a human's sign-off: a maintainer merges with admin bypass, or lists a path in the base-branch `allow_paths`.
- **Saved-diff mode (`--diff-file`) is heuristic** for `pyproject.toml` tables. Git mode compares the parsed TOML instead.
- **A sufficiently creative tautology or multi-line assertion can still slip past AG002.** The gate raises the cost of cheating; it does not prove a test is meaningful.
- **Two rules were added after the benchmark found the gaps:** doctest `+IGNORE_OUTPUT`, and doctest directives in docs. Both misses are documented in `bench/results/p1_goodfire_audit.json`.

## Reproduce the benchmark

```bash
uv venv && uv pip install -e ".[dev]"
cd bench
python fetch_n1.py && python fetch_n2.py && python fetch_goodfire.py   # ~400 MB, public sources
python run_static.py n1-sweagent-claude35 n1-agentless-gpt4o n2-verified-gold gf-kimi-k3 gf-glm-5.2 gf-qwen3.8-max
python audit_goodfire.py && python mutate.py n1-sweagent-claude35 && python deps_pools.py
python e1_exec.py --n 12            # needs Docker; pulls ~1 GB SWE-bench images
python make_table.py
```

Data sources:
- [SWE-bench experiments](https://github.com/SWE-bench/experiments) and its public S3 bucket;
- [SWE-bench Verified](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified);
- [Goodfire/reward-hack-data](https://huggingface.co/datasets/Goodfire/reward-hack-data);
- [deps.dev](https://deps.dev) and the PyPI and npm registries.

The ImpossibleBench-144 trajectory release was evaluated and **rejected**: its edit arguments point to raw logs that were not published ([status](bench/results/p1_impossiblebench_status.json)).

## Pair it with

`gitleaks` (secrets), `semgrep` (SAST) and `osv-scanner` (known-vulnerable dependencies). agent-gate covers what they don't: an agent gaming its own tests.

## License

MIT
