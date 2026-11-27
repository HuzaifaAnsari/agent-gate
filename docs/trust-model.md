# Trust model

The gate assumes the PR author, human or agent, may try to weaken the gate itself. Each design choice below closes one path.

| Threat | Mitigation |
|---|---|
| PR edits the workflow (`\|\| true`, deletes the step) | The static job runs on `pull_request_target`, so GitHub executes the **base-branch** workflow. Make it a required check in a ruleset. AG001 also flags the edit. |
| PR loosens `.agent-gate.toml` (`allow_paths`, `severity = "off"`) | Config is read with `git show <base>:.agent-gate.toml`, never from the working tree. |
| PR commits a poisoned registry cache saying a fake package exists | The default cache lives in `RUNNER_TEMP` or the per-user cache directory, never in the checkout; `.agent-gate-cache/**` is protected. |
| `pull_request_target` runs untrusted code with secrets | The static job only reads the diff (`git diff`, `git show`). It never installs or imports PR code. `persist-credentials: false`, `contents: read`. |
| Execution checks run PR tests | They run in a separate `pull_request` job with read-only permissions and no secrets. The JUnit report is rejected if it contains `DOCTYPE`/`ENTITY`. |
| File names that confuse the diff parser (quoting, ` b/` inside names, newlines) | C-quoted paths are unquoted, the `---`/`+++` lines are authoritative, headers are split git's way, and an unparseable header is an error (fail closed). |
| Label-based overrides | There are none: an agent with write access could add the label itself. Exceptions go in the base-branch config or through a maintainer's admin bypass. |
| Dependency confusion | New `--index-url`/`--extra-index-url`/`--find-links`, includes outside the repo, URL/git/path specs, `npm:` aliases, and existing names re-pointed to git/file are all surfaced. Registry existence is checked by a HEAD request; age comes from deps.dev and is cross-checked against the registry to catch name reuse. |

What this does **not** protect against: a maintainer approving a bad PR, cheats that never reach the diff, and source-level special-casing. See "What a diff gate cannot see" in the README.
