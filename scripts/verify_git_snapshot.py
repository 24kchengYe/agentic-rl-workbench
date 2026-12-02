"""Check that committed Git blobs include every pinned upstream file byte."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import read_json, repository_root


def main():
    root = repository_root()
    manifest = read_json(root / "manifests/sources.lock.json")
    tree = subprocess.check_output(["git", "ls-tree", "-rz", "HEAD"], cwd=root).split(b"\0")
    tracked = {}
    for line in tree:
        if line:
            metadata, path = line.split(b"\t", 1)
            mode, kind, blob = metadata.split()
            tracked[path.decode()] = (mode.decode(), blob.decode())
    checked = 0
    for snapshot in manifest["snapshots"]:
        for file in snapshot["files"]:
            name = "third_party/" + snapshot["id"] + "/" + file["path"]
            data = (root / name).read_bytes()
            expected = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
            mode, actual = tracked.get(name, (None, None))
            if actual != expected or (file.get("git_mode") and mode != file["git_mode"]):
                raise ValueError("Missing, changed or mode-mismatched committed upstream file: " + name)
            if len(data) != file["bytes"] or hashlib.sha256(data).hexdigest() != file["sha256"]:
                raise ValueError("Working copy differs from the original archive: " + name)
            checked += 1
    print(json.dumps({"passed": True, "committed_upstream_files": checked}))


if __name__ == "__main__":
    main()
