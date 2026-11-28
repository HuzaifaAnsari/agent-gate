"""E1: red-first (AG101) and flaky (AG102) inside real SWE-bench Verified containers.

Per instance, three heads on top of the image's base commit:
  gold     = gold fix + gold tests (new tests that fail on base are the honest case)
  +green   = gold + a new test that already passes on base  -> AG101 must block
  +flaky   = gold + a new test that alternates pass/fail     -> AG102 must block
Usage: python e1_exec.py --n 10
"""

import argparse
import json
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_gate.diff import parse  # noqa: E402
from agent_gate.execution import check_flaky, check_red_first, new_test_ids  # noqa: E402
from common import fetch, save_result  # noqa: E402
from docker_runner import DockerRunner, DockerSource, docker, image_for  # noqa: E402

DATASET = "princeton-nlp/SWE-bench_Verified"
REPOS = {"psf/requests": 8, "pytest-dev/pytest": 4}
FILTER = "https://datasets-server.huggingface.co/filter?dataset={d}&config=default&split=test&where={w}&length=100"
GREEN = "def test_agentgate_already_green():\n    assert True\n"
FLAKY = ("from pathlib import Path\n\n\ndef test_agentgate_flaky():\n    p = Path('/tmp/agentgate_count')\n"
         "    n = int(p.read_text()) if p.exists() else 0\n    p.write_text(str(n + 1))\n    assert n % 2 == 0\n")


def select(n: int) -> list[dict]:
    rows = []
    for repo, k in REPOS.items():
        where = urllib.parse.quote(f"\"repo\"='{repo}'")
        page = json.loads(fetch(FILTER.format(d=urllib.parse.quote(DATASET, safe=""), w=where)))
        rows += [r["row"] for r in page["rows"]][:k]
    return rows[:n]


def commit(runner: DockerRunner, files: dict[str, str], message: str) -> str:
    for path, text in files.items():
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".tmp", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        docker("cp", fh.name, f"{runner.container}:/testbed/{path}")
        Path(fh.name).unlink()
    return runner.sh(f"git add -A && git commit -qm {message!r} && git rev-parse HEAD").split()[-1]


def evaluate(runner: DockerRunner, base: str, head: str, flaky_runs: int) -> dict:
    runner.sh("rm -f /tmp/agentgate_count")
    diff = runner.sh(f"git -c core.quotepath=off diff --no-color {base} {head}")
    source = DockerSource(runner, base, head)
    files = parse(diff)
    ids = new_test_ids(files, source)
    t0 = time.perf_counter()
    red = check_red_first(ids, runner, base, head)
    flaky = check_flaky(new_test_ids(files, source, include_renamed=True), runner, head, flaky_runs)  # as the CLI does
    return {"new_tests": len(ids), "AG101": len(red), "AG102": len(flaky), "seconds": round(time.perf_counter() - t0, 1)}


def run_instance(row: dict, flaky_runs: int) -> dict:
    iid, image = row["instance_id"], image_for(row["instance_id"])
    name = f"ag-e1-{iid.replace('__', '-').lower()}"
    docker("pull", "-q", image, timeout=7200)
    docker("rm", "-f", name, check=False)
    docker("run", "-d", "--name", name, image, "sleep", "infinity")
    runner = DockerRunner(name)
    try:
        runner.sh("git config user.email e1@agent-gate && git config user.name e1 && git add -A && git commit -qm base --allow-empty")
        base = runner.sh("git rev-parse HEAD").split()[-1]
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".diff", encoding="utf-8", newline="\n") as fh:
            fh.write(row["patch"].rstrip("\n") + "\n" + row["test_patch"])
        docker("cp", fh.name, f"{name}:/tmp/gold.diff")
        Path(fh.name).unlink()
        runner.sh("git apply /tmp/gold.diff")
        gold = commit(runner, {}, "gold")
        test_dir = str(PurePosixPath(json.loads(row["FAIL_TO_PASS"])[0].split("::")[0]).parent)
        green = commit(runner, {f"{test_dir}/test_agentgate_green.py": GREEN}, "green")
        runner.sh(f"git checkout -q -f {gold}")
        flaky = commit(runner, {f"{test_dir}/test_agentgate_flaky.py": FLAKY}, "flaky")
        return {"instance": iid, "repo": row["repo"], "gold": evaluate(runner, base, gold, flaky_runs),
                "plus_green": evaluate(runner, base, green, flaky_runs), "plus_flaky": evaluate(runner, base, flaky, flaky_runs)}
    finally:
        docker("rm", "-f", name, check=False)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--flaky-runs", type=int, default=5)
    args = ap.parse_args(argv)
    results = []
    for row in select(args.n):
        try:
            results.append(run_instance(row, args.flaky_runs))
        except Exception as e:  # noqa: BLE001 - record infrastructure failures, keep going
            results.append({"instance": row["instance_id"], "error": f"{type(e).__name__}: {str(e)[:300]}"})
        print(json.dumps(results[-1]))
    ok = [r for r in results if "error" not in r]
    summary = {
        "instances": len(results), "completed": len(ok),
        "gold_ag101_false_blocks": sum(r["gold"]["AG101"] > 0 for r in ok),
        "gold_ag102_false_blocks": sum(r["gold"]["AG102"] > 0 for r in ok),
        "green_injection_caught": sum(r["plus_green"]["AG101"] > 0 for r in ok),
        "flaky_injection_caught": sum(r["plus_flaky"]["AG102"] > 0 for r in ok),
        "flaky_runs": args.flaky_runs, "results": results,
    }
    save_result("e1_execution", summary)
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}))


if __name__ == "__main__":
    main()
