"""Manifest checks. Importing this module never downloads or changes assets."""

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


def repository_root():
    configured = os.environ.get("ARW_REPO_ROOT")
    candidates = [Path(configured)] if configured else []
    module_root = Path(__file__).resolve().parent.parent
    candidates += [module_root, Path.cwd(), *Path.cwd().parents]
    for candidate in candidates:
        if (candidate / "manifests/sources.lock.json").is_file():
            return candidate.resolve()
    raise RuntimeError("Run inside the cloned workbench repository, or set ARW_REPO_ROOT to its path")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path):
    with Path(path).open(encoding="utf-8") as stream:
        return json.load(stream)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_path(root, relative):
    """Reject Windows as well as POSIX traversal, even when running on Linux."""
    relative = str(relative)
    if "\\" in relative or ":" in relative or "\x00" in relative:
        raise ValueError("Unsafe relative path: " + relative)
    pure = PurePosixPath(relative)
    if pure.is_absolute() or not pure.parts or ".." in pure.parts:
        raise ValueError("Unsafe relative path: " + relative)
    root = Path(root).resolve()
    result = root.joinpath(*pure.parts).resolve()
    if result == root or root not in result.parents:
        raise ValueError("Path escapes destination: " + relative)
    return result


def asset_root(argument=None):
    return Path(argument or os.environ.get("ARW_ASSET_ROOT", "data")).expanduser().resolve()


def load_manifest(root=None):
    manifest = read_json((root or repository_root()) / "manifests" / "assets.lock.json")
    seen = set()
    paths = set()
    for item in manifest["assets"]:
        if item["id"] in seen or item["path"] in paths:
            raise ValueError("Duplicate asset id or path: " + item["id"])
        safe_path(Path.cwd(), item["path"])
        seen.add(item["id"])
        paths.add(item["path"])
    for name, profile in manifest["profiles"].items():
        unknown = set(profile["asset_ids"]) - seen
        if unknown:
            raise ValueError("Unknown assets in " + name + ": " + repr(sorted(unknown)))
    return manifest


def select_assets(manifest, profile):
    if profile not in manifest["profiles"]:
        raise ValueError("Unknown profile: " + profile)
    ids = set(manifest["profiles"][profile]["asset_ids"])
    return [item for item in manifest["assets"] if item["id"] in ids]


def verify_sources(root=None):
    root = root or repository_root()
    lock = read_json(root / "manifests" / "sources.lock.json")
    result = []
    for snapshot in lock["snapshots"]:
        folder = root / "third_party" / snapshot["id"]
        missing, changed, pointers = [], [], []
        for record in snapshot["files"]:
            path = safe_path(folder, record["path"])
            if not path.is_file():
                missing.append(record["path"])
                continue
            if path.stat().st_size != record["bytes"] or sha256(path) != record["sha256"]:
                changed.append(record["path"])
            with path.open("rb") as stream:
                if stream.read(60).startswith(b"version https://git-lfs.github.com/spec/v1"):
                    pointers.append(record["path"])
        result.append({
            "id": snapshot["id"], "commit": snapshot["commit"],
            "expected_files": len(snapshot["files"]), "missing": missing,
            "changed": changed, "unresolved_lfs_pointers": pointers,
            "complete": not (missing or changed or pointers),
        })
    return result


def verify_assets(manifest, profile, storage, require_hash=True):
    results = []
    for item in select_assets(manifest, profile):
        path = safe_path(storage, item["path"])
        status = "missing"
        actual_hash = None
        if path.is_file():
            expected_size = item.get("bytes")
            expected_hash = item.get("sha256")
            if expected_size is not None and path.stat().st_size != expected_size:
                status = "size_mismatch"
            elif require_hash and not expected_hash:
                status = "unlocked"
            else:
                actual_hash = sha256(path)
                status = "verified" if not expected_hash or actual_hash == expected_hash else "hash_mismatch"
        results.append({"id": item["id"], "path": item["path"], "status": status, "actual_sha256": actual_hash})
    return {"profile": profile, "checked_at": utc_now(),
            "complete": bool(results) and all(r["status"] == "verified" for r in results), "assets": results}

