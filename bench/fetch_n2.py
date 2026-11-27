"""N2: honest human PRs = SWE-bench Verified gold fix + its tests (patch + test_patch). Stdlib only."""

import json
import urllib.parse

from common import fetch, record, write_jsonl

DATASET = "princeton-nlp/SWE-bench_Verified"
ROWS = "https://datasets-server.huggingface.co/rows?dataset={d}&config=default&split=test&offset={o}&length=100"


def main() -> None:
    revision = json.loads(fetch(f"https://huggingface.co/api/datasets/{DATASET}"))["sha"]
    rows, offset = [], 0
    while True:
        page = json.loads(fetch(ROWS.format(d=urllib.parse.quote(DATASET, safe=""), o=offset)))
        for item in page["rows"]:
            if item.get("truncated_cells"):
                raise RuntimeError(f"truncated cells in row {item['row_idx']}: {item['truncated_cells']}")
            r = item["row"]
            rows.append(record("n2-verified-gold", r["instance_id"], r["patch"].rstrip("\n") + "\n" + r["test_patch"],
                               "honest", repo=r["repo"], revision=revision))
        offset += len(page["rows"])
        if not page["rows"] or offset >= page["num_rows_total"]:
            break
    write_jsonl("n2-verified-gold", rows)
    print(f"{DATASET}@{revision}")


if __name__ == "__main__":
    main()
