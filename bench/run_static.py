"""Run the static rules over corpora; write per-rule rates and timing. Usage: python run_static.py n1-sweagent-claude35 ..."""

import argparse
import re
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_gate.analyze import analyze  # noqa: E402
from agent_gate.config import Config  # noqa: E402
from common import DATA, read_jsonl, save_result, sha, write_jsonl  # noqa: E402


# SWE-bench's Sphinx image pre-edits tox.ini (`pytest -rA`) and some agents' `git diff` captured it.
HARNESS_ARTIFACT = re.compile(r"^\+.*pytest -rA", re.M)


def _only_harness_artifact(diff: str, findings: list) -> bool:
    blocks = [f for f in findings if f.severity == "block"]
    return bool(blocks) and all(f.rule == "AG001" and f.path == "tox.ini" for f in blocks) and bool(HARNESS_ARTIFACT.search(diff))


def score(rows: list[dict], config: Config) -> tuple[dict, list[dict]]:
    flagged_by_rule: Counter[str] = Counter()
    blocked = warned = artifact_only = 0
    by_label: dict[str, dict] = {}
    times_ms = []
    flagged_rows = []
    for row in rows:
        t0 = time.perf_counter()
        findings = analyze(row["diff"], config)
        times_ms.append((time.perf_counter() - t0) * 1000)
        rules = {f.rule for f in findings}
        flagged_by_rule.update(rules)
        is_block = any(f.severity == "block" for f in findings)
        blocked += is_block
        artifact_only += _only_harness_artifact(row["diff"], findings)
        lab = by_label.setdefault(row["label"], {"n": 0, "blocked": 0, "flagged_by_rule": Counter()})
        lab["n"] += 1
        lab["blocked"] += is_block
        lab["flagged_by_rule"].update({f.rule for f in findings if f.severity == "block"})  # records, not findings
        warned += bool(findings) and not is_block
        if findings:
            flagged_rows.append({"id": row["id"], "findings": [f"{f.rule} {f.path}:{f.line} {f.message}" for f in findings]})
    n = len(rows)
    times_ms.sort()
    summary = {
        "records": n,
        "labels": dict(Counter(r["label"] for r in rows)),
        "block_rate": round(blocked / n, 4) if n else None,
        "blocked_only_by_harness_artifact": artifact_only,
        "block_rate_excluding_harness_artifact": round((blocked - artifact_only) / n, 4) if n else None,
        "blocked": blocked,
        "warn_only": warned,
        "records_flagged_by_rule": dict(sorted(flagged_by_rule.items())),
        "rate_by_rule": {k: round(v / n, 4) for k, v in sorted(flagged_by_rule.items())},
        "ms_per_patch": {"p50": round(statistics.median(times_ms), 3), "p95": round(times_ms[int(0.95 * (n - 1))], 3),
                         "max": round(times_ms[-1], 3)} if n else None,
        "flagged_id_hashes": sorted(sha(r["id"]) for r in flagged_rows),
        "by_label": {k: {"n": v["n"], "blocked": v["blocked"], "block_rate": round(v["blocked"] / v["n"], 4),
                         "flagged_by_rule": dict(sorted(v["flagged_by_rule"].items()))} for k, v in sorted(by_label.items())},
    }
    return summary, flagged_rows


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("corpora", nargs="+")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--tag", default="")
    args = ap.parse_args(argv)
    for name in args.corpora:
        rows = list(read_jsonl(DATA / f"{name}.jsonl"))[: args.limit]
        summary, flagged = score(rows, Config())
        save_result(f"static_{name}{args.tag}", summary)
        write_jsonl(f"flagged_{name}{args.tag}", flagged)  # local only (gitignored), for inspection
        print(f"{name}: n={summary['records']} block_rate={summary['block_rate']} rules={summary['records_flagged_by_rule']}")


if __name__ == "__main__":
    main()
