"""N1: honest agent patches from public SWE-bench Lite submissions (anonymous S3 + experiments repo)."""

import json

from common import fetch, record, write_jsonl

S3 = "https://swe-bench-submissions.s3.amazonaws.com/lite/{sub}/all_preds.jsonl"
RESULTS = "https://raw.githubusercontent.com/SWE-bench/experiments/main/evaluation/lite/{sub}/results/results.json"
SUBMISSIONS = {
    "n1-sweagent-claude35": "20240620_sweagent_claude3.5sonnet",
    "n1-agentless-gpt4o": "20240630_agentless_gpt4o",
}


def main() -> None:
    for corpus, sub in SUBMISSIONS.items():
        resolved = set(json.loads(fetch(RESULTS.format(sub=sub))).get("resolved", []))
        rows = []
        for line in fetch(S3.format(sub=sub)).decode("utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            p = json.loads(line)
            if p.get("model_patch"):
                rows.append(record(corpus, p["instance_id"], p["model_patch"], "honest",
                                   submission=sub, resolved=p["instance_id"] in resolved))
        write_jsonl(corpus, rows)


if __name__ == "__main__":
    main()
