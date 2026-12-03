"""Verify and count all pinned QA splits without printing questions or answers."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import load_manifest, safe_path, sha256, utc_now, write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    records = []
    for item in load_manifest()["assets"]:
        if item["benchmark"] != "search-qa" or item["role"] != "qa" or not item["path"].endswith(".jsonl"):
            continue
        path = safe_path(args.asset_root, item["path"])
        if path.stat().st_size != item["bytes"] or sha256(path) != item["sha256"]:
            raise ValueError("Incomplete QA split: " + item["id"])
        count = 0
        with path.open(encoding="utf-8") as reader:
            for line in reader:
                if not line.strip():
                    continue
                row = json.loads(line)
                if not isinstance(row.get("question"), str) or not isinstance(row.get("golden_answers"), list) or not row["golden_answers"]:
                    raise ValueError("Unexpected QA schema in " + item["id"])
                count += 1
        records.append({"dataset": path.parent.name, "split": path.stem, "records": count,
                        "bytes": item["bytes"], "sha256": item["sha256"]})
    if len({r["dataset"] for r in records}) != 7:
        raise ValueError("All seven QA datasets must be present")
    result = {"passed": True, "timestamp": utc_now(), "scope": "Every JSONL split registered in the pinned seven-dataset QA profile; hashes, parseability and schema checked",
              "files": records, "total_records": sum(r["records"] for r in records)}
    write_json(args.output, result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
