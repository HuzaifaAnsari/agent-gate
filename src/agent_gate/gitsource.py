"""Git plumbing: the diff under review and full file reads at base/head."""

import subprocess
from pathlib import Path

from agent_gate.rules import Ref


class GitError(RuntimeError):
    pass


class GitSource:
    """Reads files at the merge-base ("base") and head; the diff is merge-base..head."""

    def __init__(self, repo: Path, base: str, head: str = "HEAD"):
        self.repo = repo
        self.base_ref = self._rev(base)
        self.head = self._rev(head)
        self.merge_base = self._git("merge-base", self.base_ref, self.head).strip()

    def diff(self) -> str:
        # --text --no-textconv: a PR-supplied .gitattributes (`*.py -diff`) must not turn hunks into "Binary files differ"
        # --ignore-cr-at-eol: a CRLF<->LF flip is not a change (else every old marker reads as added); mid-line CRs still count
        return self._git("-c", "core.quotepath=off", "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--text",
                         "--ignore-cr-at-eol", "-M",
                         self.merge_base, self.head)

    def read(self, ref: Ref, path: str) -> str | None:
        sha = self.merge_base if ref == "base" else self.head
        try:
            return self._git("show", f"{sha}:{path}")
        except GitError:
            return None

    def config_text(self) -> str | None:
        """The gate config always comes from the protected base branch tip, never the PR."""
        try:
            return self._git("show", f"{self.base_ref}:.agent-gate.toml")
        except GitError:
            return None

    def _rev(self, ref: str) -> str:
        return self._git("rev-parse", "--verify", f"{ref}^{{commit}}").strip()

    def _git(self, *args: str) -> str:
        proc = subprocess.run(["git", *args], cwd=self.repo, capture_output=True)
        if proc.returncode != 0:
            raise GitError(proc.stderr.decode("utf-8", errors="replace").strip() or f"git {args[0]} failed")
        return proc.stdout.decode("utf-8", errors="replace")
