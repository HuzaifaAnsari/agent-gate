"""Runner + FileSource backed by a SWE-bench evaluation container (repo at /testbed, conda env `testbed`)."""

import shlex
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_gate.execution import Outcome, parse_junit  # noqa: E402

ExecFn = Callable[[str], tuple[int, str]]


def image_for(instance_id: str) -> str:
    return "swebench/sweb.eval.x86_64." + instance_id.replace("__", "_1776_")


def docker(*args: str, check: bool = True, timeout: int = 1800) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          check=check, timeout=timeout)


class DockerRunner:
    def __init__(self, container: str, exec_fn: ExecFn | None = None):
        self.container = container
        self._exec = exec_fn or self._docker_exec

    def _docker_exec(self, script: str) -> tuple[int, str]:
        p = docker("exec", self.container, "bash", "-lc", script, check=False)
        return p.returncode, p.stdout + p.stderr

    def sh(self, script: str) -> str:
        code, out = self._exec(f"cd /testbed && {script}")
        if code != 0:
            raise RuntimeError(f"container command failed ({code}): {script}\n{out[-2000:]}")
        return out

    def script(self, code_ref: str, tests_ref: str, test_files: list[str], node_ids: list[str]) -> str:
        files = " ".join(map(shlex.quote, test_files))
        ids = " ".join(map(shlex.quote, node_ids))
        return (f"cd /testbed && git checkout -q -f {code_ref} && git clean -fdq && git checkout -q {tests_ref} -- {files}"
                f" && source /opt/miniconda3/bin/activate testbed && rm -f /tmp/agj.xml"
                f" && (python -m pytest -p no:cacheprovider -q --junitxml=/tmp/agj.xml {ids} > /tmp/agj.log 2>&1; echo RC=$?)")

    def run(self, code_ref: str, tests_ref: str, test_files: list[str], node_ids: list[str]) -> dict[str, Outcome]:
        _, out = self._exec(self.script(code_ref, tests_ref, test_files, node_ids))
        rc = int(out.rsplit("RC=", 1)[1].split()[0]) if "RC=" in out else 4
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "agj.xml"
            docker("cp", f"{self.container}:/tmp/agj.xml", str(local), check=False)
            return parse_junit(local, node_ids, rc)


class DockerSource:
    """FileSource over two commits inside the container."""

    def __init__(self, runner: DockerRunner, base: str, head: str):
        self.runner, self.refs = runner, {"base": base, "head": head}

    def read(self, ref: str, path: str) -> str | None:
        code, out = self.runner._exec(f"cd /testbed && git show {self.refs[ref]}:{shlex.quote(path)}")
        return out if code == 0 else None
