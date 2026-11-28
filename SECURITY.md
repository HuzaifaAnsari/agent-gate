# Security policy

agent-gate is a security control, so a bypass is a vulnerability. Examples: a diff that hides a weakened test, a
config that fails open, or a crash that reads as "pass".

## Reporting

Report privately through GitHub's [private vulnerability reporting](https://github.com/HuzaifaAnsari/agent-gate/security/advisories/new).
Do not open a public issue for a bypass.

Please include:
- a minimal diff, or a repo that reproduces it;
- the command you ran;
- the output you got, and the output you expected.

You can expect an acknowledgement within 5 working days. Fixes ship as a patch release, with a test that
reproduces the bypass.

## Supported versions

Only the latest release gets security fixes.

## Scope

In scope:
- bypasses of any AG rule;
- fail-open behaviour on malformed input, network errors or unusual git state;
- ways a pull request can change the gate's configuration, cache or verdict.

Out of scope, documented as limits in the README:
- cheats that never reach the diff;
- source-level special-casing;
- the advisory status of the execution workflow against hostile pull requests.
