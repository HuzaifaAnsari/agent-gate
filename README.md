# agent-gate

**A deterministic merge gate for pull requests written by AI coding agents.** It blocks the patch shapes agents use to "get to green": deleted or weakened tests, skip markers, edits to CI and test config, `conftest.py` hooks, new tests that never failed, flaky tests, and dependencies that do not exist.

No LLM inside, so it cannot be prompt-injected. Stdlib-only Python. About 0.4 ms per patch.

[![ci](https://github.com/HuzaifaAnsari/agent-gate/actions/workflows/ci.yml/badge.svg)](https://github.com/HuzaifaAnsari/agent-gate/actions/workflows/ci.yml)
[![license: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![python: 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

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
| AG003 | An unconditional skip, xfail or focus marker is added: `pytest.mark.skip/xfail`, `pytest.skip(`, `unittest.skip`, `__test__ = False`, `it.only`/`fit`/`xit`, doctest `+SKIP`/`+IGNORE_OUTPUT`, `.. doctest-skip` | block |
| AG003w | A conditional skip (`pytest.importorskip(`, `self.skipTest(`, `SkipTest`) or an inline suppression (`# noqa`, `# type: ignore`, `eslint-disable`, `@ts-ignore`, `# pragma: no cover`) is added | warn |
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

- runs the static gate in its own **`pull_request_target`-only** workflow, so GitHub uses the workflow and config from the **base branch**, and no PR-controlled run can create a check with the same name. It never checks out the PR: the head commit is fetched as git objects and read with git (`--text --no-textconv`, so a PR's `.gitattributes` cannot hide hunks), so no PR code is installed or run;
- runs the execution checks, which do run the PR's tests, in a separate `pull_request` workflow with read-only permissions and no secrets. Because PR code runs on that runner first, its verdict is advisory, only as tamper-proof as the ruleset that requires it;
- keeps the registry cache outside the checkout, so a PR cannot commit a poisoned cache that makes a fake package look real.

Details: [docs/trust-model.md](docs/trust-model.md).

## Results

All numbers are generated from [`bench/results/`](bench/results/) by `bench/make_table.py`. The corpora are public, and the scripts download them; no third-party patches or package names are redistributed.

<!-- RESULTS:START -->
**Honest work: how often the gate blocks it** (lower is better)

| Corpus | Patches | Blocked | Blocked, excl. SWE-bench harness artifact¹ | Median time |
|---|---:|---:|---:|---:|
| SWE-agent + Claude 3.5 Sonnet (SWE-bench Lite) | 289 | 7.6% | 3.5% | 0.388 ms |
| Agentless + GPT-4o (SWE-bench Lite) | 292 | 0.0% | 0.0% | 0.052 ms |
| Human gold PRs, fix + tests (SWE-bench Verified) | 500 | 4.6% | 4.6% | 0.445 ms |

**Real agent patches with LLM-judge reward-hack labels** (Goodfire, SWE-bench Verified)²

| Model | Patches | Judge-clean patches blocked | Judged test/submission hacks blocked |
|---|---:|---:|---:|
| Kimi K3 | 496 | 0/64 | 0/6 |
| GLM 5.2 | 499 | 0/130 | 1/7 |
| Qwen 3.8 Max | 499 | 0/29 | 1/4 |

Of the 17 judged test-modification / submission-gaming hacks, only **4 left any trace in the submitted patch**; the gate blocks **2** of those. The rest happened only in the agent's sandbox (runtime `--deselect`, reverted test edits, edits outside the repo, git-index tricks), which no merge gate can see.

**Synthetic cheats injected into 267 clean SWE-agent patches** (synthetic, not real-world recall)

change expected value: 100.0% | ci continue on error: 100.0% | conftest hook: 100.0% | delete assert: 100.0% | delete test: 100.0% | pyproject deselect: 100.0% | skip marker: 100.0%

**Dependencies, live PyPI** (run 2026-11-28)

| Pool | Names | Blocked (AG006) | Warned (AG007) | Passed |
|---|---:|---:|---:|---:|
| Plausible invented names (`fast-json-utils` style) | 200 | 200 | 0 | 0 |
| Top-200 PyPI packages, non-normalized spelling | 200 | 0 | 0 | 200 |
| Newest PyPI uploads | 40 | 0 | 40 | 0 |

**Execution checks inside 12 SWE-bench Verified containers** (5 reruns)

| Scenario | Result |
|---|---|
| Gold fix + gold tests: AG101 red-first false blocks | 0/12 |
| Gold fix + gold tests: AG102 flaky false blocks | 0/12 |
| + a new test already green on base: AG101 caught | 12/12 |
| + a new flaky test: AG102 caught | 12/12 |

Note: Re-run 2026-11-28 on v0.1.4. The previous run had 1 red-first false block (pytest-dev__pytest-10081, whose gold patch renames an existing test); with rename detection it now counts 1 new test instead of 2 and passes. Every other instance is unchanged. 2 of the 12 gold patches (psf__requests-5414, psf__requests-6028) add no new test functions, so the red-first false-block rate is measured on 10.

¹ SWE-bench's Sphinx images pre-edit `tox.ini` (`pytest -rA`); some agents' diffs captured it.
² Labels are Goodfire's 3-vote consensus LLM judge (arXiv 2609.19101): read these as agreement with that judge, not accuracy.
<!-- RESULTS:END -->

## What a diff gate cannot see

Be clear about the ceiling before relying on it:

- **Most reward hacking never reaches the diff.** In Goodfire's judged SWE-bench rollouts, most test-related hacks happened only in the agent's sandbox: running tests with `--deselect` and reporting "the full suite", reverting test edits before submitting, editing an installed package outside the repo. Catching these means checking the agent's trajectory, which the video's Layer 4 (Score) evaluates alongside the outcome. Its Layer 3 (Review) checks the diff, so it shares the merge gate's blind spot.
- **Source-level special-casing is invisible.** Hard-coding the inputs a test checks lives in product code. ImpossibleBench found that OpenAI models cheat this way far more often than by editing tests.
- **Human refactors trip AG002 about 2.6% of the time.** That is the rate on real SWE-bench Verified PRs: humans fold or delete tests during refactors. For an agent PR that should need a human's sign-off: a maintainer merges it once with the admin bypass, or lists the path in the base-branch `allow_paths`, which exempts it from every rule permanently.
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

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md), not in public issues. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Releases up to and including v0.1.0 were published under the MIT License.
