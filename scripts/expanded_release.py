"""Acquire additional public source artifacts without changing earlier releases."""
import concurrent.futures
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.download_kit import RangeTransport
from scripts.unified_release import api, selected_tag, upload
from workbench.core import read_json, repository_root, utc_now, write_json
from workbench.unified import iter_window, plan_digest, VerifiedVolumeReader

PART_BYTES = 1792 * 1024 * 1024


def handles(tag=None):
    return selected_tag(tag).startswith(("expanded-raw-", "expanded-probe-", "expanded-images-"))


def load_plan(tag):
    if tag.startswith("expanded-raw-"):
        return read_json(repository_root() / "manifests" / (tag + ".json"))
    if tag.startswith("expanded-probe-"):
        return {"release_tag": tag, "kind": "discovery", "jobs": ["urls", "webshop-images"]}
    raise ValueError("No frozen acquisition plan for this tag")


def raw_jobs(plan):
    jobs = []
    for asset in plan["assets"]:
        count = math.ceil(asset["bytes"] / PART_BYTES)
        for start in range(0, count, 8):
            jobs.append({"asset": asset, "first": start, "count": min(8, count - start)})
    return jobs


def indices(tag=None):
    plan = load_plan(selected_tag(tag))
    return list(range(len(plan["jobs"] if plan.get("kind") == "discovery" else raw_jobs(plan))))


def release_info(tag):
    return api("GET", "/releases/tags/" + tag)


def raw_label(asset, number):
    return "expanded-plan=" + plan_digest(asset) + ";part=" + str(number) + ";sha256="


def existing_part(release, asset, number, size):
    prefix = raw_label(asset, number)
    found = [a for a in release["assets"] if a.get("label", "").startswith(prefix)
             and a.get("state") == "uploaded" and a.get("size") == size
             and a.get("digest") == "sha256:" + a["label"][len(prefix):]
             and re.fullmatch("[a-f0-9]{64}", a["label"][len(prefix):])]
    if len({a["digest"] for a in found}) > 1:
        raise ValueError("Conflicting public observations retained for " + asset["id"])
    return found[0] if found else None


def upload_named(tag, name, data, label):
    """Retain failed upload attempts and reuse identical completed objects."""
    release = release_info(tag)
    size = len(data) if isinstance(data, bytes) else data.getbuffer().nbytes
    digest = hashlib.sha256(data if isinstance(data, bytes) else data.getbuffer()).hexdigest()
    existing = next((a for a in release["assets"] if a["name"] == name), None)
    if existing and existing.get("digest") == "sha256:" + digest and existing["size"] == size and existing.get("label") == label:
        return existing
    if existing:
        if existing.get("state") == "uploaded":
            raise FileExistsError("Existing different asset preserved: " + name)
        suffix = 1
        by_name = {a["name"] for a in release["assets"]}
        while name + ".attempt-" + str(suffix) in by_name:
            suffix += 1
        name += ".attempt-" + str(suffix)
    content = io.BytesIO(data) if isinstance(data, bytes) else data
    content.seek(0)
    return upload(release, name, content, size, digest, label)


def mirror_raw(index, tag):
    plan = load_plan(tag)
    job = raw_jobs(plan)[index]
    asset = job["asset"]
    virtual = {"archive_bytes": asset["bytes"], "spans": [{"kind": "remote", "offset": 0,
               "bytes": asset["bytes"], "url": asset["url"], "source_offset": 0,
               "source_bytes": asset["bytes"]}]}
    for number in range(job["first"], job["first"] + job["count"]):
        start = number * PART_BYTES
        size = min(PART_BYTES, asset["bytes"] - start)
        release = release_info(tag)
        if existing_part(release, asset, number, size):
            print(json.dumps({"id": asset["id"], "part": number, "status": "already_published"}), flush=True)
            continue
        # The inventory pins immutable object validators where published.
        import requests
        with requests.get(asset["url"], headers={"Range": "bytes=0-0", "Accept-Encoding": "identity"},
                          stream=True, timeout=(20, 90)) as response:
            response.raise_for_status()
            if asset.get("etag") and response.headers.get("ETag") != asset["etag"]:
                raise ValueError("Upstream validator changed after inventory")
        data = io.BytesIO()
        digest = hashlib.sha256()
        for block in iter_window(virtual, start, size, RangeTransport(), workers=4):
            data.write(block)
            digest.update(block)
        if data.tell() != size:
            raise ValueError("Raw artifact chunk is incomplete")
        checksum = digest.hexdigest()
        if size == asset["bytes"] and asset.get("sha256") and checksum != asset["sha256"]:
            raise ValueError("Published source checksum does not match")
        name = "expanded." + asset["id"] + ".part-" + str(number).zfill(5)
        result = upload_named(tag, name, data, raw_label(asset, number) + checksum)
        print(json.dumps({"id": asset["id"], "part": number, "bytes": size, "sha256": checksum,
                          "asset_name": result["name"]}), flush=True)


def finalize_raw(tag, output):
    plan = load_plan(tag)
    release = release_info(tag)
    base = f"https://github.com/{os.environ['GH_REPO']}/releases/download/{tag}/"
    def audit(asset):
        parts = []
        for number, start in enumerate(range(0, asset["bytes"], PART_BYTES)):
            size = min(PART_BYTES, asset["bytes"] - start)
            found = existing_part(release, asset, number, size)
            if not found:
                raise ValueError("Missing published raw part: " + asset["id"] + " " + str(number))
            parts.append({"name": found["name"], "offset": start, "bytes": size,
                          "url": base + found["name"], "sha256": found["digest"].removeprefix("sha256:")})
        raw = VerifiedVolumeReader(parts, RangeTransport(), workers=4)
        md5 = hashlib.md5()
        with io.BufferedReader(raw, 4 * 1024 * 1024) as reader:
            for block in iter(lambda: reader.read(16 * 1024 * 1024), b""):
                md5.update(block)
        checksum = raw.archive_digest.hexdigest()
        if raw.position != asset["bytes"] or raw.part_index != len(parts):
            raise ValueError("Raw artifact coverage is incomplete")
        if asset.get("sha256") and checksum != asset["sha256"]:
            raise ValueError("Source SHA-256 differs: " + asset["id"])
        if asset.get("md5") and md5.hexdigest() != asset["md5"]:
            raise ValueError("Source MD5 differs: " + asset["id"])
        row = {**asset, "sha256": checksum, "observed_md5": md5.hexdigest(), "parts": parts,
               "verified": True, "checksum_origin": "publisher" if asset.get("sha256") else "observed_during_acquisition"}
        print(json.dumps({"audited": asset["id"], "bytes": asset["bytes"], "sha256": checksum}), flush=True)
        return row
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        assets = list(pool.map(audit, plan["assets"]))
    result = {"schema_version": 1, "format": "expanded-raw-v1", "release": tag,
              "plan_sha256": plan_digest(plan), "producer_commit": os.environ.get("GITHUB_SHA"),
              "created_at": release["created_at"], "verified": True, "assets": assets,
              "scope": "Additional original datasets and visual resources; earlier fixed versions are preserved"}
    output.mkdir(parents=True, exist_ok=True)
    path = output / "expanded-release-index.json"
    write_json(path, result)
    upload_named(tag, path.name, path.read_bytes(), "verified-expanded-plan=" + plan_digest(plan))
    upload_named(tag, "acquisition-plan.json", (json.dumps(plan, indent=2) + "\n").encode(), "expanded-input=" + plan_digest(plan))
    print(json.dumps({"verified": True, "assets": len(assets), "bytes": sum(x["bytes"] for x in assets)}), flush=True)


def mirror(index, tag, output):
    if tag.startswith("expanded-raw-"):
        mirror_raw(index, tag)
    else:
        from scripts.expansion_discovery import mirror as discover
        discover(index, tag, output)


def finalize(tag, output):
    if tag.startswith("expanded-raw-"):
        finalize_raw(tag, output)
    else:
        from scripts.expansion_discovery import finalize as finish
        finish(tag, output)
