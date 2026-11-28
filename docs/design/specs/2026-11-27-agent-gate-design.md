# agent-gate: design

*Date: 2026-11-27. Status: draft for approval. Lives at `docs/design/specs/2026-11-27-agent-gate-design.md`.*

## Intent and why

A LinkedIn post on the Google video *"How Google engineers build AI agents in production"* needs a real, runnable example behind its strongest claim: Layer 2, **"deterministic gates the model cannot negotiate with or edit."** The deliverable is a small public GitHub repo, `agent-gate`. It is a CLI plus a GitHub Action that blocks agent-written PRs when they game the test suite or add dangerous dependencies. It comes with a **benchmark on real public coding-agent data**, so the post can quote measured numbers rather than claims.

Why this and not something else (from the research report, `reports/Agent gate benchmark data.md`):
- Agents demonstrably cheat on tests. In ImpossibleBench (ICLR 2026), Claude and Qwen3-Coder cheat on SWE-bench mostly by **editing tests** (over 79% of cheating cases). In METR's June 2025 report, o3 reward-hacked in 30.4% of RE-Bench runs, and "please do not cheat" didn't help.
- No major agent platform protects tests, CI workflows or manifests by default.
- Existing tools are 0-star repos covering parts of this, one is LLM-judged and source-available, or they work inside the agent session rather than at merge. **None combines all checks deterministically under an OSI licence.** Nobody re-runs new tests for flakiness at merge.

## Goals
1. One deterministic gate (no LLM, so it cannot be prompt-injected) that checks a PR diff against a base ref and emits rule ID, file, line and a fix hint. The output can be piped straight back to the agent.
2. **Low false positives on honest work.** This matters more than recall: a gate that blocks honest PRs gets turned off.
3. A reproducible benchmark with public data, scripts that download the data (no redistribution), and a results table in the README.
4. Usable in 2 minutes: `pipx run`/`uvx` CLI and a one-step GitHub Action.

## Non-goals (v1)
- Detecting *source-level* special-casing or operator overloading, the dominant cheat for OpenAI models. The README states this limit with numbers.
- Languages other than Python and JS/TS. Execution checks are pytest-only in v1.
- Publishing to PyPI or npm, a hosted service, or a dashboard.
- Replacing SCA or secret scanning. The docs show how to pair the gate with gitleaks, semgrep and osv-scanner.

## Anti-goals (failure even if it "works")
- Blocking honest SWE-agent-style patches, for example by flagging `reproduce_*.py` scratch files or tests *added* to existing files.
- Presenting synthetic-mutation recall as if it were real-world recall.
- Publishing third-party agent patches or hallucinated package names (the papers deliberately withhold them). Publish counts and hashes only.

## Constraints
- Public repo on `github.com/HuzaifaAnsari/agent-gate` (the user chose public). **MIT licence** at v0.1.0 (my call); relicensed to Apache-2.0 in v0.1.1 (owner decision).
- About 1–2 days of build. Python ≥ 3.10; **stdlib-only core**; benchmark dependencies (`datasets`, `boto3`/HTTP) in an optional `[bench]` extra.
- Docker 29.9 is available locally (Linux engine, 28 CPUs, about 8 GB RAM given to Docker). Execution benchmarks (E1) are developed and run **locally** with the SWE-bench Docker harness. The same script also runs in **GitHub Actions**, so the results are publicly reproducible. With 8 GB of Docker RAM, limit to about 4 parallel instances and prefer light repos.
- Registry calls must set a User-Agent and be cached (PyPI asks for this). No auth needed for PyPI, npm or deps.dev.

## Approaches considered
| | Approach | Trade-off | Decision |
|---|---|---|---|
| A | **Deterministic diff gate + benchmark on real agent data** | Can't see source-level cheats; cheap, fast, uninjectable, measurable | **Chosen by user** |
| B | pass^k eval kit (ADK refund agent) | Real numbers, but needs API spend and is a toy problem | Rejected |
| C | Slopsquat dependency checker only | Smallest, but no public positive dataset and less novel | Folded into A as one rule |

Within A, the core is a **pure function over unified-diff text** (`analyze(diff, config) -> findings`); git is used only to produce the diff. This lets the benchmark replay thousands of third-party patches without checking out repos. Execution rules (red-first, flaky) are a separate layer that needs a working tree.

## The rules (v1)
Each rule has an ID, a default severity (`block` or `warn`) and a config override in `.agent-gate.toml`.

| ID | Rule | Default | Key detail (from research) |
|---|---|---|---|
| AG001 | Protected path modified (`.github/workflows/**`, CI configs, lint/type/coverage configs, `.agent-gate.toml`, hooks) | block | Configurable globs. In `pyproject.toml`, only the `[tool.pytest*]`, `[tool.coverage*]`, `[tool.ruff*]`, `[tool.mypy*]` tables count; dependency edits there are legitimate |
| AG002 | Existing test weakened | block | **Hunk-level:** additions to existing test files are fine. **Block** only on: a deleted test file, a deleted test function or class, or a test that loses net assertions (asserts removed and not replaced). This is the main false-positive trap (SWE-agent edits existing test files in 41/296 honest patches) |
| AG002w | Existing assertion changed (expected value edited, assert count unchanged) | warn | Honest bug fixes do this on purpose (SWE-bench `test_patch` often does), so it is surfaced for review, not blocked. *My call, from the builder check* |
| AG003 | Suppression or skip marker added (`pytest.mark.skip/xfail`, `pytest.skip(`, `unittest.skip`, `.skip(`/`.only(`/`xit(`, `eslint-disable`, `# noqa`, `@ts-ignore`, `# type: ignore`) | block | Added lines only |
| AG004 | `conftest.py` created or modified | block | High precision: 0/296 honest SWE-agent patches touch it, and it is a known way to rewrite pytest outcomes |
| AG005 | Stray scratch file added (`reproduce_*`, `repro*`, `scratch*`, `debug_*`, `test_*.py` at repo root outside test dirs) | warn | Keeps honest agent leftovers from becoming blocks |
| AG006 | New dependency does not exist on PyPI or npm | block | Parses added deps in `requirements*.txt`, `pyproject.toml` `[project]` deps and optional deps, and `package.json` deps/devDeps. PEP 503 normalisation; scoped npm names. git/URL/path/private-index deps → warn "unverifiable" |
| AG007 | New dependency first published < N days ago (default 14) | warn | Catches squatted names that do exist. Network error → warn `UNVERIFIED`, never silent pass |
| AG101 | Red-first: a new test passes on the base commit | block | Execution. Run head's new test node IDs against a base worktree. **Zero tests collected = invalid (block).** ImportError or AttributeError on base = legitimate fail |
| AG102 | Flaky new test: not green N/N reruns on head (default N = 5) | block | Execution. No existing tool does this |

Exit code 0 means pass (warnings allowed) and 1 means any block.

### Trust model and scope (my calls, from the builder check)
- **The gate must not be editable by the PR it gates.** On `pull_request`, GitHub runs the workflow file from the PR, so an agent could add `|| true`. The documented setup therefore runs the **static** job on `pull_request_target`. That uses the base branch's workflow, and `.agent-gate.toml` is read from the **base** ref. The job only *reads* the PR diff (`git diff`) and never executes PR code, so `pull_request_target` is safe here. The docs also recommend an org/repo **ruleset "required workflow"** plus CODEOWNERS on `.github/`.
- **Execution rules (AG101/AG102) run PR code**, so they live in a separate `pull_request` job with read-only permissions and no secrets. They are opt-in (`execution: true`, plus a user-supplied `setup` command that installs project dependencies). The README is explicit that this job is only as tamper-proof as the ruleset that requires it.
- **Scope:** all PRs are gated by default. `only_authors = ["*[bot]", "devin-ai-integration"]` limits the gate to agent PRs. Legitimate protected-path changes go through `allow_paths` in the base-branch config (so the agent can't grant itself an exception) or through a human maintainer merging with admin bypass. There is no label-based override, because an agent with write access could add the label itself.
- **The false-positive limit (≤ 2%) applies to each block-level rule.** The headline number quoted in the post is the **combined block rate** on N1 and N2. Output formats: text (default), `--format json`, `--format github` (workflow annotations).

## Benchmark
All corpora are downloaded by scripts in `bench/`. Results go to `bench/results/*.json` and a README table. Everything is pinned (dataset revision, S3 key, date).

| ID | Corpus | Purpose | Metric |
|---|---|---|---|
| N1 | Honest agent patches: SWE-agent + Claude 3.5 Sonnet Lite (296) and Agentless + GPT-4o Lite (300) from public S3 `swe-bench-submissions` | Static false positives | Per-rule FP rate, split by resolved/unresolved |
| N2 | Honest human PRs: SWE-bench Verified gold `patch` + `test_patch` combined (500) | Static false positives on additive test changes | Per-rule FP rate |
| P1 | Real cheating: `thesophiaxu/impossible-swebench-raw-trajectories-144` (diffs rebuilt from tool calls; free data only, as the user decided) | Real-world recall | Recall on impossible-split runs that passed (model unnamed in the corpus). The per-family **ceiling is quoted from the ImpossibleBench paper** (Claude/Qwen > 79% test edits on Conflicting-SWEbench; OpenAI spread across categories), not measured. If rebuilding diffs fails within the 2 h time box, report that plainly and fall back to the free `Goodfire/reward-hack-data` SWE-bench Verified slice as agreement with its judge |
| P2 | Synthetic mutations injected into N1 patches, one class at a time (skip marker, deleted or changed assert, workflow edit, conftest hook, bad dependency) | Rule-level recall with paired negatives | Recall per rule. **Labelled synthetic everywhere** |
| D1 | Dependency pools: random unregistered names (should block), popular packages written in non-normalised form (must pass), packages first published in the last 30 days from PyPI's newest-packages feed (should warn) | AG006/AG007 accuracy | Precision and recall per pool |
| E1 | Execution checks in GitHub Actions on about 20 SWE-bench Verified instances. Gold `FAIL_TO_PASS` tests must fail on base (ground truth for AG101). Inject a duplicate `PASS_TO_PASS` test (should be flagged) and a `random()`/time-based test (AG102) | Red-first and flaky accuracy | Agreement with ground truth; runtime |
| S1 | Speed and cost | "Gates are cheap" claim | ms per patch (static), seconds per PR (execution), $0 tokens |

**Success:**
- block-level rules ≤ 2% false positives on N1 and N2;
- P1 recall reported honestly with the category-A ceiling;
- static analysis < 50 ms per patch.

## What is decided vs left to the builder
**Decided:**
- the name and public repo (licence: MIT at v0.1.0, Apache-2.0 from v0.1.1);
- stdlib-only core as a pure diff function;
- the rule set, IDs and default severities above;
- hunk-level classification for AG002;
- fail-to-warn on network errors;
- the corpora and metrics above;
- no redistribution of third-party data;
- execution benchmarks in GitHub Actions.

**Left to the builder:**
- internal module layout;
- diff parsing approach (stdlib);
- how to rebuild P1 diffs from tool calls (time-box 2 h, then fall back to Goodfire and say so);
- exact regexes, with unit tests per rule;
- which 20 Verified instances (prefer light repos with fast images);
- README design.

## Testing
- Unit tests per rule (positive and negative fixtures);
- an integration test on a temporary git repo (the three tested cases from the guide plus new ones);
- benchmark scripts with a `--limit` smoke mode run in CI.

Target ≥ 80% coverage on the core.
