"""Download or restore a release made by release_mirror.py.

Offline restore needs only Python's standard library and local payload files.
Both chunk hashes and original whole-file hashes must pass before activation.
"""
import argparse
import hashlib
import json
import shutil
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import load_manifest, read_json, safe_path, sha256


def validate_asset(item):
    if not item.get("sha256") or len(item["sha256"]) != 64 or item["bytes"] <= 0:
        raise ValueError("Unverifiable release asset")
    offset = 0
    for number, chunk in enumerate(item["chunks"]):
        if chunk["start"] != offset or chunk["number"] != number or chunk["bytes"] <= 0:
            raise ValueError("Missing, overlapping, or reordered chunks: " + item["id"])
        if chunk.get("asset_id") != item["id"] or chunk.get("upstream_sha256") != item["sha256"]:
            raise ValueError("Chunk belongs to a different asset")
        offset += chunk["bytes"]
    if offset != item["bytes"]:
        raise ValueError("Incomplete chunk coverage: " + item["id"])


def restore(item, parts, destination):
    validate_asset(item)
    target = safe_path(destination, item["path"])
    if target.exists():
        if target.is_file() and target.stat().st_size == item["bytes"] and sha256(target) == item["sha256"]:
            return {"id": item["id"], "status": "already_verified"}
        raise FileExistsError("Existing data differs; refusing to overwrite: " + str(target))
    # Check all transport chunks before writing a destination file.
    for chunk in item["chunks"]:
        part = safe_path(parts, chunk["file"])
        if not part.is_file() or part.stat().st_size != chunk["bytes"] or sha256(part) != chunk["sha256"]:
            raise ValueError("Missing or damaged release chunk: " + chunk["file"])
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_name(target.name + ".restoring-" + str(time.time_ns()))
    digest = hashlib.sha256()
    with staging.open("xb") as writer:
        for chunk in item["chunks"]:
            with safe_path(parts, chunk["file"]).open("rb") as reader:
                for block in iter(lambda: reader.read(4 * 1024 * 1024), b""):
                    writer.write(block)
                    digest.update(block)
    if staging.stat().st_size != item["bytes"] or digest.hexdigest() != item["sha256"]:
        raise ValueError("Whole-file upstream checksum mismatch; staging file retained: " + item["id"])
    staging.rename(target)
    return {"id": item["id"], "status": "verified", "bytes": item["bytes"], "sha256": item["sha256"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, help="Local release-index.json; required without --download")
    parser.add_argument("--parts", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--profile", default="all")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--repo", default="24kchengYe/agentic-rl-workbench")
    parser.add_argument("--tag", default="assets-2026-12-02")
    parser.add_argument("--proxy")
    args = parser.parse_args()
    args.parts.mkdir(parents=True, exist_ok=True)
    base = f"https://github.com/{args.repo}/releases/download/{args.tag}/"
    index_path = args.index or args.parts / "release-index.json"
    if args.download and not index_path.exists():
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"https": args.proxy, "http": args.proxy})) if args.proxy else urllib.request.build_opener()
        with opener.open(base + "release-index.json", timeout=60) as response:
            data = response.read(16 * 1024 * 1024 + 1)
        if len(data) > 16 * 1024 * 1024:
            raise ValueError("Release index exceeds the allowed size")
        index_path.write_bytes(data)
    if not index_path.is_file():
        parser.error("Supply --index for an offline restore, or --download for acquisition")
    index = read_json(index_path)
    if index.get("format") != "raw-byte-chunks" or not index.get("complete_chunk_coverage"):
        raise ValueError("The release index is not complete")
    manifest = load_manifest()
    selected_ids = set(manifest["profiles"][args.profile]["asset_ids"])
    expected = {a["id"]: a for a in manifest["assets"] if a["id"] in selected_ids}
    if args.profile == "all":
        runtime = read_json(Path(__file__).resolve().parents[1] / "manifests/runtime-assets.lock.json")
        expected.update({a["id"]: a for a in runtime["assets"]})
        selected_ids.update(expected)
    published = {a["id"]: a for a in index["assets"]}
    if len(published) != len(index["assets"]) or not selected_ids.issubset(published):
        raise ValueError("Release index duplicates or omits required assets")
    for asset_id in sorted(selected_ids):
        item = published[asset_id]
        reference = expected[asset_id]
        if any(item[key] != reference[key] for key in ("path", "bytes", "sha256")):
            raise ValueError("Release conflicts with the pinned repository manifest: " + asset_id)
        validate_asset(item)
        if args.download:
            from workbench.download import fetch_one
            for chunk in item["chunks"]:
                fetch_one({"id": chunk["file"], "path": chunk["file"], "bytes": chunk["bytes"],
                           "sha256": chunk["sha256"], "url": base + chunk["file"]}, args.parts, args.proxy)
        print(json.dumps(restore(item, args.parts, args.destination)), flush=True)


if __name__ == "__main__":
    main()
