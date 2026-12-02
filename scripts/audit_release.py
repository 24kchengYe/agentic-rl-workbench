"""Stream published large assets and verify original whole-file checksums."""
import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import utc_now, write_json


def main():
    import requests
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--asset-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    session = requests.Session()
    base = f"https://github.com/{args.repo}/releases/download/{args.tag}/"
    result = session.get(base + "release-index.json", timeout=60)
    result.raise_for_status()
    index = result.json()
    item = next(a for a in index["assets"] if a["id"] == args.asset_id)
    whole = hashlib.sha256()
    count = 0
    for chunk in item["chunks"]:
        # A failed request can be retried without corrupting the cumulative hash.
        for attempt in range(6):
            try:
                trial_whole, trial_part, length = whole.copy(), hashlib.sha256(), 0
                with session.get(base + chunk["file"], stream=True, timeout=(30, 120)) as response:
                    response.raise_for_status()
                    for block in response.iter_content(4 * 1024 * 1024):
                        length += len(block)
                        trial_part.update(block)
                        trial_whole.update(block)
                if length != chunk["bytes"] or trial_part.hexdigest() != chunk["sha256"]:
                    raise ValueError("Published chunk differs from its receipt")
                whole = trial_whole
                count += length
                break
            except Exception:
                if attempt == 5:
                    raise RuntimeError("Published-byte audit failed: " + args.asset_id) from None
                time.sleep(min(2 ** attempt, 20))
        print(json.dumps({"asset_id": args.asset_id, "verified_bytes": count}), flush=True)
    if count != item["bytes"] or whole.hexdigest() != item["sha256"]:
        raise ValueError("Published asset does not match the original upstream SHA-256")
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / ("audit-" + args.asset_id + ".json")
    write_json(path, {"asset_id": args.asset_id, "bytes": count, "sha256": whole.hexdigest(),
                      "passed": True, "timestamp": utc_now(), "scope": "All published chunk bytes streamed in order and matched to the upstream whole-file checksum"})
    subprocess.run(["gh", "release", "upload", args.tag, str(path)], check=True)


if __name__ == "__main__":
    main()
