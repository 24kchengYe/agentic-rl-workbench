"""Fetch the actual E5 encoder and one QA fixture, without the full index."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import load_manifest
from workbench.download import fetch_many


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    args = parser.parse_args()
    manifest = load_manifest()
    selected = [a for a in manifest["assets"] if
                (a["role"] == "e5-model" and a["tier"] != "alternate-backend" and not a["path"].endswith("pytorch_model.bin"))
                or a["id"] == "search-qa-qa-bamboogle--test.jsonl"]
    results = fetch_many(selected, args.asset_root, workers=3)
    if any(r["status"] == "failed" for r in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
