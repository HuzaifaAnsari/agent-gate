"""D1: AG006/AG007 against the LIVE registries, through the gate's real requirements.txt diff path.

Pools: (A) plausible invented package names of the kind LLMs hallucinate, (B) top PyPI packages written in
non-normalized spellings (must never block), (C) the newest packages on PyPI (should warn on age).
Only counts are saved; names stay in bench/data/.
"""

import itertools
import json
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_gate.analyze import analyze  # noqa: E402
from agent_gate.config import Config  # noqa: E402
from agent_gate.registry import Registry  # noqa: E402
from common import DATA, fetch, save_result, write_jsonl  # noqa: E402

TOP = "https://hugovk.github.io/top-pypi-packages/top-pypi-packages.min.json"
NEWEST = "https://pypi.org/rss/packages.xml"
PREFIX = ["fast", "py", "easy", "smart", "auto", "async", "simple", "super", "open", "quick"]
CORE = ["json", "yaml", "http", "pandas", "torch", "llm", "agent", "vector", "pdf", "csv", "redis", "s3", "jwt", "sql"]
SUFFIX = ["utils", "helper", "tools", "client", "parser", "kit", "lite", "plus", "validator", "sdk"]


def evaluate_pool(names: list[str], registry: Registry, now: datetime) -> dict:
    out = {"n": len(names), "AG006_block": 0, "AG007_warn": 0, "pass": 0}
    for name in names:
        diff = f"diff --git a/requirements.txt b/requirements.txt\n--- a/requirements.txt\n+++ b/requirements.txt\n@@ -1,0 +1,1 @@\n+{name}\n"
        rules = {f.rule for f in analyze(diff, Config(), registry=registry, now=now)}
        key = "AG006_block" if "AG006" in rules else "AG007_warn" if "AG007" in rules else "pass"
        out[key] += 1
    return out


def _respell(name: str, i: int) -> str:
    variants = [name.replace("-", "_"), name.replace("-", ".").title(), name.upper(), name.replace("-", "_").capitalize()]
    return variants[i % len(variants)]


def main() -> None:
    now = datetime.now(timezone.utc)
    registry = Registry(cache_path=DATA / "registry-cache.json")
    rng = random.Random(20261127)
    invented = sorted({f"{p}-{c}-{s}" for p, c, s in itertools.product(PREFIX, CORE, SUFFIX)})
    invented = rng.sample(invented, 200)
    top = [row["project"] for row in json.loads(fetch(TOP))["rows"][:200]]
    respelled = [_respell(n, i) for i, n in enumerate(top)]
    items = re.findall(r"<item>(.*?)</item>", fetch(NEWEST).decode("utf-8"), flags=re.S)  # skip the channel <title>
    newest = list(dict.fromkeys(m.group(1) for i in items if (m := re.search(r"<title>([A-Za-z0-9][\w.\-]*)", i))))
    write_jsonl("d1-pools", [{"pool": "invented", "names": invented}, {"pool": "top-respelled", "names": respelled},
                             {"pool": "newest", "names": newest}])
    result = {
        "A_invented_plausible_names": evaluate_pool(invented, registry, now),
        "B_top_pypi_respelled": evaluate_pool(respelled, registry, now),
        "C_newest_pypi": evaluate_pool(newest, registry, now),
        "min_package_age_days": Config().min_package_age_days,
        "run_at": now.date().isoformat(),
    }
    save_result("d1_dependency_pools", result)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
