"""Acquire the full benchmark payloads, runtimes and three tested wheelhouses."""
import argparse
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.bundle import unpack
from workbench.core import read_json
from workbench.download import fetch_one


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--parts", type=Path, required=True)
    parser.add_argument("--repo", default="24kchengYe/agentic-rl-workbench")
    parser.add_argument("--tag", default="assets-2026-12-02")
    parser.add_argument("--proxy")
    parser.add_argument("--environment-only", choices=["alfworld", "webshop", "retriever"],
                        help="Acquire one wheelhouse plus Python/JDK, without benchmark payloads")
    parser.add_argument("--skip-optional-extras", action="store_true",
                        help="Skip the separately inventoried WebShop visual/baseline resources")
    args = parser.parse_args()
    script = Path(__file__).resolve().parent / "restore_release.py"
    command = [sys.executable, str(script), "--download", "--profile", "all", "--parts", str(args.parts),
               "--destination", str(args.asset_root), "--repo", args.repo, "--tag", args.tag]
    if args.proxy:
        command += ["--proxy", args.proxy]
    if args.environment_only:
        runtime = read_json(Path(__file__).resolve().parents[1] / "manifests/runtime-assets.lock.json")
        for item in runtime["assets"]:
            fetch_one(item, args.asset_root, args.proxy)
    else:
        subprocess.run(command, check=True)
    base = f"https://github.com/{args.repo}/releases/download/{args.tag}/"
    for environment in ([args.environment_only] if args.environment_only else ["alfworld", "webshop", "retriever"]):
        name = f"wheelhouse-{environment}-ubuntu22-x86_64-cp310.bundle.json"
        fetch_one({"id": name, "path": name, "url": base + name}, args.parts, args.proxy)
        manifest = read_json(args.parts / name)
        if manifest.get("format") != "tar-split":
            raise ValueError("Unexpected wheel bundle format")
        for part in manifest["parts"]:
            fetch_one({"id": part["name"], "path": part["name"], "url": base + part["name"],
                       "bytes": part["bytes"], "sha256": part["sha256"]}, args.parts, args.proxy)
        unpack(args.parts / name, args.asset_root / "offline")
    if not args.environment_only and not args.skip_optional_extras:
        extra_manifest = read_json(Path(__file__).resolve().parents[1] / "manifests/upstream-extras.json")
        for name in extra_manifest["download_bundles"]:
            fetch_one({"id": name, "path": name, "url": base + name}, args.parts, args.proxy)
            manifest = read_json(args.parts / name)
            for part in manifest["parts"]:
                fetch_one({"id": part["name"], "path": part["name"], "url": base + part["name"],
                           "bytes": part["bytes"], "sha256": part["sha256"]}, args.parts, args.proxy)
            unpack(args.parts / name, args.asset_root)
    print("Selected runtimes and wheelhouses restored and verified." if args.environment_only else
          "All registered benchmark payloads, runtimes and wheelhouses restored and verified. Known unavailable optional resources remain listed in manifests/upstream-extras.json.")


if __name__ == "__main__":
    main()
