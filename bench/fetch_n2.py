"""N2: honest human PRs = SWE-bench Verified gold fix + its tests (patch + test_patch)."""

from datasets import load_dataset
from huggingface_hub import HfApi

from common import record, write_jsonl

DATASET = "princeton-nlp/SWE-bench_Verified"


def main() -> None:
    revision = HfApi().dataset_info(DATASET).sha
    ds = load_dataset(DATASET, split="test", revision=revision)
    rows = [record("n2-verified-gold", r["instance_id"], r["patch"].rstrip("\n") + "\n" + r["test_patch"], "honest",
                   repo=r["repo"], revision=revision) for r in ds]
    write_jsonl("n2-verified-gold", rows)
    print(f"{DATASET}@{revision}")


if __name__ == "__main__":
    main()
