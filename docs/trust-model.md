# Trust model

The gate assumes the PR author, human or agent, may try to weaken the gate itself. Each design choice below closes one path.

| Threat | Mitigation |
|---|---|
| PR edits the workflow (`\|\| true`, deletes the step) | The static gate is its own workflow that triggers **only** on `pull_request_target`, so GitHub executes the **base-branch** file and no PR-controlled run creates a same-named check. Require `agent-gate-static` in a ruleset (or as a required workflow) and put CODEOWNERS on `.github/`. AG001 also flags the edit. |
| PR adds `.gitattributes` (`*.py -diff`) so hunks print as "Binary files differ" | The diff runs with `--text --no-textconv --no-ext-diff`; `.gitattributes` is protected (AG001); a test file or manifest that still diffs as binary blocks (AG002/AG006). |
| PR loosens `.agent-gate.toml` (`allow_paths`, `severity = "off"`) | Config is read with `git show <base>:.agent-gate.toml`, never from the working tree. |
| PR commits a poisoned registry cache saying a fake package exists | The default cache lives in `RUNNER_TEMP` or the per-user cache directory, never in the checkout; `.agent-gate-cache/**` is protected. |
| `pull_request_target` runs untrusted code with secrets | The static job never checks out the PR: it checks out the base branch and fetches the PR head as git objects only, then reads it with `git diff`/`git show`. No PR file reaches the disk, so none can be installed, imported or picked up as config. `persist-credentials: false`, `contents: read`; the fetch gets the token through git's env config, scoped to that one command. |
| Dependency bots edit CI (`actions/*` bumps) | Treated like any other PR: AG001 blocks the edit to `.github/workflows/**` or `action.yml`. A bumped action is a supply-chain change, so a maintainer reviews it and merges with the admin bypass. There is no skip rule for bot authors. |
| Execution checks run PR tests | They run in a separate `pull_request` workflow with read-only permissions and no secrets. PR code runs on that runner before the gate, so the result is **advisory** against a hostile PR. The JUnit report is rejected if it contains `DOCTYPE`/`ENTITY`; if pytest cannot run, the gate exits 2 instead of guessing. |
| File names that confuse the diff parser (quoting, ` b/` inside names, newlines) | C-quoted paths are unquoted, the `---`/`+++` lines are authoritative, headers are split git's way, and an unparseable header is an error (fail closed). |
| PR-controlled text injects workflow commands (a file named `x\n::add-mask::BLOCKED`) | The runner treats a stdout line as a command if it starts with `::` after leading spaces, or contains the legacy `##[` anywhere (actions/runner `ActionCommand.cs`). Report text escapes `\r`, `\n` and `##[` in every path, message and hint; JSON writes `##[` as `##[`, which decodes back; annotations use GitHub's `%0A`/`%3A` escaping. Output is deterministic: no random tokens. |
| Label-based overrides | There are none: an agent with write access could add the label itself. Exceptions go in the base-branch config or through a maintainer's admin bypass. |
| Dependency confusion | New `--index-url`/`--extra-index-url`/`--find-links`, includes outside the repo, URL/git/path specs, `npm:` aliases, and existing names re-pointed to git/file are all surfaced. Registry existence is checked by a HEAD request; age comes from deps.dev and is cross-checked against the registry to catch name reuse. |

What this does **not** protect against: a maintainer approving a bad PR, cheats that never reach the diff, and source-level special-casing. See "What a diff gate cannot see" in the README.
