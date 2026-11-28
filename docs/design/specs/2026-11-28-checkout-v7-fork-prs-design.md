# Fork PRs with actions/checkout v7 (v0.1.2)

Status: approved 2026-11-28.

## Problem

`actions/checkout` v7 (backported to v6.1.0) refuses to check out a fork PR's code when the workflow
runs on `pull_request_target`. `examples/agent-gate-static.yml` did exactly that (`ref: head.sha`), so a
repo that copied it and let Dependabot bump checkout would fail the gate on every fork PR.

The static gate never needed the PR's files on disk: `GitSource` reads every file with `git show`, and
the CLI already accepts `--head`. Checking out the PR head was an unforced risk.

## Design

1. `action.yml` gains a `head` input (default `HEAD`, so existing callers are unchanged), passed as `--head`.
2. The static example checks out the **base** branch with checkout v7 and fetches the PR head **as git
   objects only**, by SHA. The PR's files never land in the working tree.
3. The fetch authenticates through `GIT_CONFIG_COUNT/KEY/VALUE` env vars, scoped to that one command, so
   it works for private repos while `persist-credentials: false` stays. The token is never in argv,
   `.git/config` or the logs. (Verified 2026-11-28 against a main-only clone of this repo: commit
   absent before, present after, working tree unchanged, token not under `.git`.)
4. The execution example moves to checkout v7; it runs on `pull_request`, which v7 does not restrict.
5. Release v0.1.2; examples pin `@v0.1.2`.

## Dependabot policy (decided)

Action bumps edit `.github/workflows/**` or `action.yml`, so the dogfood gate blocks them (AG001). That is
intended: a CI action bump is a supply-chain change and needs a human. The maintainer reviews and merges
with the ruleset's admin bypass. No skip rule for bots.

## Tests

- CLI: working tree at base, PR commit present only as objects, `--head <sha>` still catches a deleted test.
- Action/example text checks: `head` input exists and is passed; the static example has no `ref:` to the
  head, no `allow-unsafe-pr-checkout`, keeps `persist-credentials: false`, fetches by SHA; both examples
  pin `@v<__version__>`.

## Out of scope

SHA-pinning this repo's own CI actions; Dependabot grouping.
