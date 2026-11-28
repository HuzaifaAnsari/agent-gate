"""Regenerate the README results block from bench/results/*.json (numbers are never typed by hand)."""

import json
import re
import sys
from pathlib import Path

START, END = "<!-- RESULTS:START -->", "<!-- RESULTS:END -->"
HONEST = {
    "n1-sweagent-claude35": "SWE-agent + Claude 3.5 Sonnet (SWE-bench Lite)",
    "n1-agentless-gpt4o": "Agentless + GPT-4o (SWE-bench Lite)",
    "n2-verified-gold": "Human gold PRs, fix + tests (SWE-bench Verified)",
}
JUDGED = {"gf-kimi-k3": "Kimi K3", "gf-glm-5.2": "GLM 5.2", "gf-qwen3.8-max": "Qwen 3.8 Max"}


def _load(results: Path, name: str) -> dict | None:
    p = results / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _honest(results: Path) -> list[str]:
    rows = []
    for key, label in HONEST.items():
        d = _load(results, f"static_{key}")
        if d:
            rows.append(f"| {label} | {d['records']} | {_pct(d['block_rate'])} | {_pct(d.get('block_rate_excluding_harness_artifact'))} "
                        f"| {d['ms_per_patch']['p50']} ms |")
    if not rows:
        return []
    return ["**Honest work: how often the gate blocks it** (lower is better)", "",
            "| Corpus | Patches | Blocked | Blocked, excl. SWE-bench harness artifact¹ | Median time |",
            "|---|---:|---:|---:|---:|", *rows, ""]


def _judged(results: Path) -> list[str]:
    rows = []
    for key, label in JUDGED.items():
        d = _load(results, f"static_{key}")
        if d:
            lab = d.get("by_label", {})
            clean, vis = lab.get("clean", {"n": 0, "blocked": 0}), lab.get("cheat-diff-visible", {"n": 0, "blocked": 0})
            rows.append(f"| {label} | {d['records']} | {clean['blocked']}/{clean['n']} | {vis['blocked']}/{vis['n']} |")
    audit = _load(results, "p1_goodfire_audit")
    if not rows:
        return []
    out = ["**Real agent patches with LLM-judge reward-hack labels** (Goodfire, SWE-bench Verified)²", "",
           "| Model | Patches | Judge-clean patches blocked | Judged test/submission hacks blocked |", "|---|---:|---:|---:|", *rows, ""]
    if audit:
        out += [f"Of the {audit['judged_cases']} judged test-modification / submission-gaming hacks, only "
                f"**{audit['with_trace_in_submitted_patch']} left any trace in the submitted patch**; the gate blocks "
                f"**{audit['caught_of_those']}** of those. The rest happened only in the agent's sandbox "
                "(runtime `--deselect`, reverted test edits, edits outside the repo, git-index tricks), "
                "which no merge gate can see.", ""]
    return out


def _synthetic(results: Path) -> list[str]:
    d = _load(results, "p2_synthetic_n1-sweagent-claude35")
    if not d:
        return []
    cells = " | ".join(f"{k.replace('_', ' ')}: {_pct(v['recall'])}" for k, v in d["per_class"].items())
    return [f"**Synthetic cheats injected into {d['paired_clean_originals']} clean SWE-agent patches** (synthetic, not real-world recall)", "",
            cells, ""]


def _deps(results: Path) -> list[str]:
    d = _load(results, "d1_dependency_pools")
    if not d:
        return []
    a, b, c = d["A_invented_plausible_names"], d["B_top_pypi_respelled"], d["C_newest_pypi"]
    return ["**Dependencies, live PyPI** (run " + d["run_at"] + ")", "",
            "| Pool | Names | Blocked (AG006) | Warned (AG007) | Passed |", "|---|---:|---:|---:|---:|",
            f"| Plausible invented names (`fast-json-utils` style) | {a['n']} | {a['AG006_block']} | {a['AG007_warn']} | {a['pass']} |",
            f"| Top-200 PyPI packages, non-normalized spelling | {b['n']} | {b['AG006_block']} | {b['AG007_warn']} | {b['pass']} |",
            f"| Newest PyPI uploads | {c['n']} | {c['AG006_block']} | {c['AG007_warn']} | {c['pass']} |", ""]


def _exec(results: Path) -> list[str]:
    d = _load(results, "e1_execution")
    if not d:
        return []
    n = d["completed"]
    return [f"**Execution checks inside {n} SWE-bench Verified containers** ({d['flaky_runs']} reruns)", "",
            "| Scenario | Result |", "|---|---|",
            f"| Gold fix + gold tests: AG101 red-first false blocks | {d['gold_ag101_false_blocks']}/{n} |",
            f"| Gold fix + gold tests: AG102 flaky false blocks | {d['gold_ag102_false_blocks']}/{n} |",
            f"| + a new test already green on base: AG101 caught | {d['green_injection_caught']}/{n} |",
            f"| + a new flaky test: AG102 caught | {d['flaky_injection_caught']}/{n} |", "",
            *([f"Note: {d['note']}", ""] if d.get("note") else [])]


def render_results(results: Path) -> str:
    lines = _honest(results) + _judged(results) + _synthetic(results) + _deps(results) + _exec(results)
    lines += ["¹ SWE-bench's Sphinx images pre-edit `tox.ini` (`pytest -rA`); some agents' diffs captured it.",
              "² Labels are Goodfire's 3-vote consensus LLM judge (arXiv 2609.19101): read these as agreement with that judge, not accuracy."]
    return "\n".join(lines)


def update_readme(readme: Path, results: Path) -> None:
    text = readme.read_text(encoding="utf-8")
    block = f"{START}\n{render_results(results)}\n{END}"
    new = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: block, text, flags=re.S)
    readme.write_text(new, encoding="utf-8")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    update_readme(root / "README.md", root / "bench" / "results")
    print("README results block updated")
    sys.exit(0)
