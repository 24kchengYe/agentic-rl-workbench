"""Seal successful receipts without asserting that an entire profile is ready."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import load_manifest, repository_root, safe_path, sha256, write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    args = parser.parse_args()
    records = {}
    for line in (args.asset_root / "acquisition.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("status") in ("present", "downloaded"):
            records[row["id"]] = row
    manifest = load_manifest()
    changed = []
    for item in manifest["assets"]:
        if item.get("sha256") and item.get("bytes") is not None:
            continue
        row = records.get(item["id"])
        if row is None:
            continue
        path = safe_path(args.asset_root, item["path"])
        if path.stat().st_size != row["bytes"] or sha256(path) != row["sha256"]:
            raise ValueError("Receipt no longer matches the acquired file: " + item["id"])
        if item.get("bytes") is not None and item["bytes"] != row["bytes"]:
            raise ValueError("Acquired size conflicts with the upstream declaration")
        item.update(bytes=row["bytes"], sha256=row["sha256"])
        changed.append(item["id"])
    write_json(repository_root() / "manifests/assets.lock.json", manifest)
    print(json.dumps({"sealed_ids": changed, "note": "This operation does not claim profile completeness."}))


if __name__ == "__main__":
    main()
