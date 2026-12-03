"""Prepare local Search-R1 parquet files while preserving every dataset/split."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import sha256, utc_now, write_json
from workbench.search_qa import upstream_functions


def main():
    from datasets import Dataset
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    args = parser.parse_args()
    root = args.asset_root / "downloads/search-qa/qa"
    output = args.asset_root / "runtime/search-qa/qa-parquet"
    make_prefix, _ = upstream_functions()
    records = []
    for source in sorted(root.glob("*/*.jsonl")):
        dataset_name, split = source.parent.name, source.stem
        destination = output / dataset_name / (split + ".parquet")
        if destination.exists():
            raise FileExistsError("Existing parquet is retained: " + str(destination))
        rows = []
        with source.open(encoding="utf-8") as reader:
            for index, line in enumerate(reader):
                sample = json.loads(line)
                question = sample["question"].strip()
                if not question:
                    raise ValueError("Empty question in " + str(source))
                if not question.endswith("?"):
                    question += "?"
                rows.append({"data_source": dataset_name,
                             "prompt": [{"role": "user", "content": make_prefix({"question": question}, "base")}],
                             "ability": "fact-reasoning",
                             "reward_model": {"style": "rule", "ground_truth": {"target": sample["golden_answers"]}},
                             "extra_info": {"split": split, "index": index}})
        destination.parent.mkdir(parents=True, exist_ok=True)
        Dataset.from_list(rows).to_parquet(str(destination))
        records.append({"dataset": dataset_name, "split": split, "rows": len(rows),
                        "source_sha256": sha256(source), "parquet_sha256": sha256(destination)})
    if not records or len({r["dataset"] for r in records}) != 7:
        raise ValueError("All seven pinned QA datasets are required")
    write_json(output / "provenance.json", {"created_at": utc_now(), "split_preserving": True, "files": records})
    print(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
