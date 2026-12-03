"""Mirror pinned public assets as raw chunks below GitHub's 2 GiB limit.

No credentials or temporary signed URLs are written to the index. A chunk hash
proves transport integrity; the upstream whole-file hash is checked on restore.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import read_json, repository_root, sha256, utc_now, write_json

CHUNK_BYTES = 1792 * 1024 * 1024


def plan():
    root = repository_root()
    catalog = read_json(root / "manifests/assets.lock.json")
    ids = set(catalog["profiles"]["all"]["asset_ids"])
    items = [a for a in catalog["assets"] if a["id"] in ids]
    runtime = read_json(root / "manifests/runtime-assets.lock.json")
    items += runtime["assets"]
    chunks = []
    for item in items:
        if not item.get("bytes") or not item.get("sha256"):
            raise ValueError("Lock every asset before publishing: " + item["id"])
        for number, start in enumerate(range(0, item["bytes"], CHUNK_BYTES)):
            chunks.append({"id": item["id"], "number": number, "start": start,
                           "bytes": min(CHUNK_BYTES, item["bytes"] - start),
                           "asset": item})
    return chunks


def names(chunk):
    stem = chunk["id"] + ".part" + str(chunk["number"]).zfill(4)
    return "payload." + stem, "receipt." + stem + ".json"


def gh(*args, capture=False):
    return subprocess.run(["gh", *args], check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def download_chunk(chunk, destination):
    import requests
    item = chunk["asset"]
    session = requests.Session()
    if item.get("transport") == "gdrive":
        if chunk["start"] or chunk["bytes"] != item["bytes"]:
            raise ValueError("Google Drive chunking is not supported")
        import gdown
        result = gdown.download(id=item["gdrive_id"], output=str(destination), quiet=True)
        if not result:
            raise RuntimeError("Google Drive did not return a file")
    elif chunk["start"] == 0 and chunk["bytes"] == item["bytes"] and item["bytes"] < 64 * 1024 * 1024:
        for attempt in range(6):
            try:
                with session.get(item["url"], stream=True, timeout=(30, 120)) as response:
                    response.raise_for_status()
                    with destination.open("wb") as writer:
                        for block in response.iter_content(1024 * 1024):
                            writer.write(block)
                if destination.stat().st_size != chunk["bytes"]:
                    raise RuntimeError("Incomplete small asset")
                break
            except Exception:
                if attempt == 5:
                    raise RuntimeError("Small-asset transfer failed: " + item["id"]) from None
                time.sleep(2 ** attempt)
    else:
        # Request fresh redirects, then append at most 32 MiB per request.
        # This also handles 40 GiB upstream objects without loading them in RAM.
        offset = 0
        direct = None
        with destination.open("xb") as writer:
            while offset < chunk["bytes"]:
                length = min(32 * 1024 * 1024, chunk["bytes"] - offset)
                first = chunk["start"] + offset
                last = first + length - 1
                for attempt in range(8):
                    try:
                        if direct is None:
                            with session.get(item["url"], params={"arw_nonce": time.time_ns()},
                                             headers={"Range": "bytes=0-0", "Accept-Encoding": "identity"},
                                             stream=True, timeout=(30, 120)) as redirect:
                                redirect.raise_for_status()
                                if redirect.status_code != 206:
                                    raise RuntimeError("Upstream does not support ranges")
                                direct = redirect.url
                        with session.get(direct, headers={"Range": f"bytes={first}-{last}",
                                                          "Accept-Encoding": "identity"},
                                         timeout=(30, 120)) as response:
                            response.raise_for_status()
                            if response.status_code != 206 or not response.headers.get("Content-Range", "").startswith(f"bytes {first}-{last}/"):
                                raise RuntimeError("Unexpected byte range")
                            block = response.content
                        if len(block) != length:
                            raise RuntimeError("Incomplete range")
                        writer.write(block)
                        offset += length
                        break
                    except Exception:
                        direct = None
                        if attempt == 7:
                            raise RuntimeError("Range transfer failed: " + item["id"]) from None
                        time.sleep(min(2 ** attempt, 20))
    if destination.stat().st_size != chunk["bytes"]:
        raise RuntimeError("Chunk size mismatch")
    digest = sha256(destination)
    if chunk["bytes"] == item["bytes"] and digest != item["sha256"]:
        raise RuntimeError("Whole-file checksum mismatch: " + item["id"])
    return digest


def mirror(index, tag, output):
    chunk = plan()[index]
    output.mkdir(parents=True, exist_ok=True)
    payload_name, receipt_name = names(chunk)
    published = json.loads(gh("release", "view", tag, "--json", "assets", capture=True))["assets"]
    existing = {a["name"] for a in published}
    if payload_name in existing and receipt_name in existing:
        print("Already published: " + payload_name)
        return
    path = output / payload_name
    digest = download_chunk(chunk, path)
    receipt = {"schema_version": 1, "asset_id": chunk["id"], "number": chunk["number"],
               "start": chunk["start"], "bytes": chunk["bytes"], "sha256": digest,
               "file": payload_name, "upstream_sha256": chunk["asset"]["sha256"],
               "created_at": utc_now(), "source_commit": os.environ.get("GITHUB_SHA")}
    receipt_path = output / receipt_name
    write_json(receipt_path, receipt)
    if payload_name not in existing:
        gh("release", "upload", tag, str(path))
    if receipt_name not in existing:
        gh("release", "upload", tag, str(receipt_path))
    print(json.dumps({"asset_id": chunk["id"], "part": chunk["number"], "bytes": chunk["bytes"], "sha256": digest}))


def finalize(tag, folder):
    folder.mkdir(parents=True, exist_ok=True)
    gh("release", "download", tag, "--pattern", "receipt.*.json", "--dir", str(folder))
    chunks = plan()
    assets = {}
    for chunk in chunks:
        payload_name, receipt_name = names(chunk)
        receipt = read_json(folder / receipt_name)
        for key, expected in [("asset_id", chunk["id"]), ("number", chunk["number"]),
                              ("start", chunk["start"]), ("bytes", chunk["bytes"]),
                              ("file", payload_name), ("upstream_sha256", chunk["asset"]["sha256"])]:
            if receipt.get(key) != expected:
                raise ValueError("Receipt does not match the plan: " + receipt_name)
        if len(receipt.get("sha256", "")) != 64:
            raise ValueError("Missing chunk checksum")
        entry = assets.setdefault(chunk["id"], {"id": chunk["id"], "path": chunk["asset"]["path"],
                    "bytes": chunk["asset"]["bytes"], "sha256": chunk["asset"]["sha256"],
                    "upstream_url": chunk["asset"]["url"], "chunks": []})
        entry["chunks"].append(receipt)
    result = {"schema_version": 1, "format": "raw-byte-chunks", "release": tag,
              "repository": os.environ["GITHUB_REPOSITORY"], "created_at": utc_now(),
              "source_commit": os.environ["GITHUB_SHA"], "complete_chunk_coverage": True,
              "whole_file_verification": "Required and performed by restore_release.py after reassembly",
              "assets": list(assets.values())}
    index = folder / "release-index.json"
    write_json(index, result)
    gh("release", "upload", tag, str(index))
    print(json.dumps({"assets": len(assets), "chunks": len(chunks), "bytes": sum(a["bytes"] for a in assets.values())}))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("plan")
    for command in ["mirror", "finalize"]:
        p = sub.add_parser(command)
        p.add_argument("--tag", required=True)
        p.add_argument("--output", type=Path, required=True)
        if command == "mirror":
            p.add_argument("--index", type=int, required=True)
    args = parser.parse_args()
    from scripts import expanded_release
    if expanded_release.handles(getattr(args, "tag", None)):
        if args.command == "plan":
            print(json.dumps({"index": expanded_release.indices()}))
        elif args.command == "mirror":
            expanded_release.mirror(args.index, args.tag, args.output)
        else:
            expanded_release.finalize(args.tag, args.output)
        return
    from scripts import full_kit_release
    if full_kit_release.handles(getattr(args, "tag", None)):
        if args.command == "plan":
            print(json.dumps({"index": full_kit_release.indices()}))
        elif args.command == "mirror":
            full_kit_release.mirror(args.index, args.tag)
        else:
            full_kit_release.finalize(args.tag, args.output)
        return
    # Reuse the existing publishing workflow for a unified package. The event
    # input is available to the plan job before matrix jobs receive --tag.
    from scripts import unified_release
    if unified_release.is_unified(getattr(args, "tag", None)):
        if args.command == "plan":
            print(json.dumps({"index": unified_release.indices()}))
        elif args.command == "mirror":
            unified_release.mirror(args.index, args.tag)
        else:
            unified_release.finalize(args.tag, args.output)
        return
    if args.command == "plan":
        print(json.dumps({"index": list(range(len(plan())))}))
    elif args.command == "mirror":
        mirror(args.index, args.tag, args.output)
    else:
        finalize(args.tag, args.output)


if __name__ == "__main__":
    main()
