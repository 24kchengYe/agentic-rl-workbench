"""Inventory and acquire every file in the optional upstream Drive folders."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.bundle import pack
from workbench.core import safe_path, sha256, utc_now, write_json

FOLDERS = {
    "resnet-image-features": "1jglJDqNV2ryrlZzrS0yOEk-aRAcLAhNw",
    "pretrained-baselines": "1liZmB1J38yY_zsokJAxRfN8xVO1B_YmD",
    "sample-human-trajectories": "16H7LZe2otq4qGnKw_Ic1dkt-o3U9Zsto",
}


def main():
    import gdown
    import requests
    original_request = requests.Session.request

    def bounded_request(self, *args, **kwargs):
        kwargs.setdefault("timeout", (30, 120))
        return original_request(self, *args, **kwargs)

    requests.Session.request = bounded_request
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--only-role", choices=list(FOLDERS))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    inventory = {"captured_at": utc_now(), "folders": [], "scope": "Optional WebShop upstream resources; separate from the text benchmark profile"}
    acquired = []
    for role, drive_id in FOLDERS.items():
        if args.only_role and role != args.only_role:
            continue
        record = {"role": role, "url": "https://drive.google.com/drive/folders/" + drive_id,
                  "status": "not_acquired", "files": []}
        try:
            files = gdown.download_folder(id=drive_id, output=str(args.output / "webshop-extras" / role),
                                          quiet=True, use_cookies=False, skip_download=True,
                                          remaining_ok=(role == "sample-human-trajectories"))
            if files is None:
                raise RuntimeError("The public folder cannot be listed anonymously")
            record["status"] = "listed"
            record["listing_policy"] = "Upstream setup.sh remaining_ok=True (50-example sample)" if role == "sample-human-trajectories" else "Require an exhaustive folder listing"
            for file in files:
                # Treat returned paths as untrusted archive names.
                relative = "webshop-extras/" + role + "/" + file.path.replace("\\", "/")
                destination = safe_path(args.output, relative)
                destination.parent.mkdir(parents=True, exist_ok=True)
                row = {"gdrive_id": file.id, "path": relative, "status": "not_acquired"}
                try:
                    result = gdown.download(id=file.id, output=str(destination), quiet=True,
                                            use_cookies=False, resume=True)
                    if not result or not destination.is_file():
                        raise RuntimeError("The public file could not be downloaded")
                    row.update(status="verified", bytes=destination.stat().st_size, sha256=sha256(destination))
                    acquired.append({"id": "optional-" + file.id, "path": relative,
                                     "bytes": row["bytes"], "sha256": row["sha256"]})
                except Exception as error:
                    row.update(status="unavailable", error_type=type(error).__name__)
                record["files"].append(row)
            record["status"] = "complete" if files and all(f["status"] == "verified" for f in record["files"]) else "incomplete"
        except Exception as error:
            record.update(status="unavailable", error_type=type(error).__name__,
                          reason="Anonymous public listing failed; no credentials or bypass were used")
        inventory["folders"].append(record)
        print(json.dumps(record), flush=True)
    inventory_path = args.output / ("webshop-" + args.only_role + "-inventory.json" if args.only_role else "webshop-extras-inventory.json")
    write_json(inventory_path, inventory)
    subprocess.run(["gh", "release", "upload", args.tag, str(inventory_path)], check=True)
    if acquired:
        acquired.append({"path": inventory_path.name, "bytes": inventory_path.stat().st_size, "sha256": sha256(inventory_path)})
        prefix = "webshop-" + args.only_role if args.only_role else "webshop-optional-upstream-extras"
        manifest = Path(pack(args.output, acquired, args.output / "packages", prefix))
        parts = json.loads(manifest.read_text(encoding="utf-8"))["parts"]
        for path in [manifest] + [manifest.parent / p["name"] for p in parts]:
            subprocess.run(["gh", "release", "upload", args.tag, str(path)], check=True)


if __name__ == "__main__":
    main()
