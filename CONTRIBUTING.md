# Contributing

Thanks for helping make agent-gate harder to fool.

## Ground rules

- **Every behaviour change starts with a failing test.** A new rule, a new bypass fix or a false-positive fix
  adds a test that fails first and passes after the change.
- **Keep the core stdlib-only.** `src/agent_gate/` has no runtime dependencies. Benchmark helpers live in `bench/`.
- **No LLM calls in `src/`.** The gate must stay deterministic.
- **Prefer a warning to a block when honest code does the same thing.** If a pattern appears in honest human or
  agent patches, measure it with the benchmark before you make it blocking.

## Development

```bash
uv venv && uv pip install -e ".[dev]"
.venv/bin/python -m pytest -q                      # Windows: .venv\Scripts\python
.venv/bin/python -m pytest -q --cov=agent_gate --cov-fail-under=80
```

Tests marked `network` hit live registries. Run them with `pytest -m network`.

## Changing a rule

1. Add a unit test in `tests/` showing the bypass, or the false positive.
2. Make the change.
3. Re-run the static benchmark (see the README section "Reproduce the benchmark"), and record any change in the
   false-block rate in the pull request.
4. Update the rule table in `README.md` and add a line to `CHANGELOG.md` under *Unreleased*.

## Pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/) for commit messages and PR titles
  (`fix:`, `feat:`, `docs:`, `chore:`).
- Keep each PR to one concern; CI must pass.
- Report security issues privately. See [SECURITY.md](SECURITY.md).

By contributing, you agree that your contributions are licensed under the Apache License 2.0.
