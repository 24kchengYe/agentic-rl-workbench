"""Build release volumes independently, then audit every file before activation."""
import hashlib
import io
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.download_kit import RangeTransport
from workbench.core import read_json, repository_root, utc_now, write_json
from workbench.unified import audit_archive, iter_window, plan_digest


def load_plan():
    return read_json(repository_root() / "manifests/unified-plan.json")


def selected_tag(explicit=None):
    if explicit:
        return explicit
    event = os.environ.get("GITHUB_EVENT_PATH")
    return (read_json(event).get("inputs") or {}).get("tag", "") if event else ""


def is_unified(tag=None):
    return selected_tag(tag).startswith("offline-kit-")


def indices():
    plan = load_plan()
    return list(range(math.ceil(plan["archive_bytes"] / plan["part_bytes"])))


def api(method, path, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request("https://api.github.com/repos/" + os.environ["GH_REPO"] + path,
                                     data=body, method=method, headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                                     "Accept": "application/vnd.github+json", "Content-Type": "application/json"})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                return json.load(response)
        except Exception:
            if attempt == 5:
                raise RuntimeError("GitHub release API operation failed") from None
            time.sleep(min(2 ** attempt, 15))


def get_release(tag, plan):
    release = api("GET", "/releases/tags/" + tag)
    if tag != plan["release_tag"] or ("plan-sha256=" + plan_digest(plan)) not in release.get("body", ""):
        raise ValueError("Release does not declare this exact frozen archive plan")
    return release


def part_name(plan, index):
    return plan["archive_name"] + ".part-" + str(index + 1).zfill(5)


def upload(release, name, reader, size, digest, label):
    existing = next((a for a in release["assets"] if a["name"] == name), None)
    if existing:
        if existing.get("digest") == "sha256:" + digest and existing.get("state") == "uploaded" and existing["size"] == size and existing.get("label") == label:
            return existing
        raise FileExistsError("A conflicting release asset is preserved: " + name)
    if not release["upload_url"].startswith("https://uploads.github.com/"):
        raise ValueError("Unexpected release upload host")
    url = release["upload_url"].split("{", 1)[0] + "?" + urllib.parse.urlencode({"name": name, "label": label})
    request = urllib.request.Request(url, data=reader, method="POST", headers={
        "Authorization": "Bearer " + os.environ["GH_TOKEN"], "Content-Type": "application/octet-stream",
        "Content-Length": str(size)})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            asset = json.load(response)
    except Exception:
        raise RuntimeError("Release upload failed; existing files were preserved") from None
    for _ in range(6):
        if asset.get("digest") == "sha256:" + digest and asset.get("state") == "uploaded":
            return asset
        time.sleep(2)
        asset = api("GET", "/releases/assets/" + str(asset["id"]))
    raise ValueError("Uploaded release asset checksum differs")


def mirror(index, tag):
    plan = load_plan()
    release = get_release(tag, plan)
    name = part_name(plan, index)
    start = index * plan["part_bytes"]
    size = min(plan["part_bytes"], plan["archive_bytes"] - start)
    if size <= 0:
        raise ValueError("Part index outside archive")
    identity = "plan=" + plan_digest(plan) + ";sha256="
    existing = next((a for a in release["assets"] if a["name"] == name), None)
    if existing:
        checksum = (existing.get("digest") or "").removeprefix("sha256:")
        if existing["state"] == "uploaded" and existing["size"] == size and len(checksum) == 64 and existing.get("label") == identity + checksum:
            print("Verified volume already published: " + name)
            return
        raise FileExistsError("A conflicting release asset is preserved: " + name)
    content, digest, count = io.BytesIO(), hashlib.sha256(), 0
    for block in iter_window(plan, start, size, RangeTransport(), workers=4):
        content.write(block)
        digest.update(block)
        count += len(block)
        if count // (256 * 1024 * 1024) != (count - len(block)) // (256 * 1024 * 1024):
            print(json.dumps({"volume": index + 1, "assembled_bytes": count, "total": size}), flush=True)
    if count != size:
        raise ValueError("The virtual TAR omitted bytes")
    checksum = digest.hexdigest()
    content.seek(0)
    upload(release, name, content, size, checksum, identity + checksum)
    print(json.dumps({"published_volume": name, "bytes": count, "sha256": checksum}), flush=True)


def finalize(tag, output):
    plan = load_plan()
    release = get_release(tag, plan)
    by_name = {a["name"]: a for a in release["assets"]}
    base = f"https://github.com/{os.environ['GH_REPO']}/releases/download/{tag}/"
    parts = []
    for index in indices():
        name = part_name(plan, index)
        asset = by_name.get(name)
        size = min(plan["part_bytes"], plan["archive_bytes"] - index * plan["part_bytes"])
        digest = (asset.get("digest") or "").removeprefix("sha256:") if asset else ""
        if not asset or asset["size"] != size or asset["state"] != "uploaded" or len(digest) != 64 or asset.get("label") != "plan=" + plan_digest(plan) + ";sha256=" + digest:
            raise ValueError("Missing or conflicting published volume: " + name)
        parts.append({"name": name, "url": base + name, "offset": index * plan["part_bytes"],
                      "bytes": size, "sha256": digest})
    result = audit_archive(plan, parts, RangeTransport(), workers=4)
    manifest = {"schema_version": 1, "format": "single-tar-split-v1", "archive_name": plan["archive_name"],
                "part_bytes": plan["part_bytes"], "parts": parts, "release": tag,
                "source_release": plan["source_release"], "code_commit": plan["code_commit"],
                "plan_sha256": plan_digest(plan), "created_at": release["created_at"],
                "members": [{k: m[k] for k in ("path", "bytes", "sha256")} for m in plan["members"]],
                "audit_scope": "Every published volume and every original TAR member was streamed and SHA-256 checked", **result}
    output.mkdir(parents=True, exist_ok=True)
    path = output / "manifest.json"
    write_json(path, manifest)
    for name, data in [(path.name, path.read_bytes()), ("download_kit.py", (repository_root() / "scripts/download_kit.py").read_bytes())]:
        upload(release, name, io.BytesIO(data), len(data), hashlib.sha256(data).hexdigest(), "verified-plan=" + plan_digest(plan))
    print(json.dumps({"release": tag, "parts": len(parts), **result}), flush=True)
