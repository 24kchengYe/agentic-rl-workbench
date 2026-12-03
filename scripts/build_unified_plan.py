"""Freeze one TAR layout without downloading or changing benchmark contents."""
import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import read_json, repository_root, write_json
from workbench.unified import compile_archive, plan_digest


def inline(path, data, mode=0o644):
    return {"path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "mode": mode, "data": base64.b64encode(data).decode()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--code-url", required=True)
    parser.add_argument("--code-bytes", required=True, type=int)
    parser.add_argument("--code-sha256", required=True)
    parser.add_argument("--code-commit", required=True)
    parser.add_argument("--release-tag", default="offline-kit-v1")
    parser.add_argument("--output", type=Path, default=Path("manifests/unified-plan.json"))
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError("A frozen plan already exists; publish a new version to revise it")
    root, prefix = repository_root(), "agentic-rl-offline-kit/"
    base = "https://github.com/24kchengYe/agentic-rl-workbench/releases/download/assets-2026-12-02/"
    instructions = """Agentic RL offline kit: ALFWorld + Search-QA (Search-R1) + WebShop

This TAR contains all 55 registered original benchmark/runtime files, the frozen
source Git bundle, the three tested Linux wheelhouses and optional WebShop image
features/baseline checkpoints. Contents and dataset splits are unchanged.

After extracting the TAR, run:
  python prepare.py
Or on Ubuntu 22.04 x86_64 with Python 3.10+ and Git installed:
  python prepare.py --install-environments

No Internet access is used by prepare.py. Git restores the bundled source;
wheelhouse and extra-resource archives are checked and extracted locally.
Follow agentic-rl-workbench/docs/offline.md to materialize benchmark directories
and build the full WebShop index. The full E5 index needs a high-memory host.

Known upstream gap: the separately linked 50 example browser log files cannot be
listed anonymously. The official independent human-demonstration archive and
the full product/attribute/instruction data are included. Primary runtime scope
is text interaction; model training GPU/LLM choices remain experiment-specific.

Keep THIRD_PARTY_NOTICES.md and each upstream license when redistributing.
""".encode()
    prepare = (root / "scripts/prepare_unified.py").read_text(encoding="utf-8").replace("__CODE_COMMIT__", args.code_commit).encode()
    members = [inline(prefix + "README.txt", instructions), inline(prefix + "prepare.py", prepare, 0o755)]
    members.append({"path": prefix + "source/project.bundle", "bytes": args.code_bytes,
                    "sha256": args.code_sha256, "sources": [{"url": args.code_url, "bytes": args.code_bytes}]})
    original = read_json(root / "manifests/release-index.json")
    for item in original["assets"]:
        members.append({"path": prefix + "assets/" + item["path"], "bytes": item["bytes"], "sha256": item["sha256"],
                        "sources": [{"url": base + c["file"], "bytes": c["bytes"]} for c in item["chunks"]]})
    for kind, folder in [("offline-bundles", "wheelhouses"), ("extras-bundles", "extras")]:
        for path in sorted((root / "manifests" / folder).glob("*.bundle.json")):
            content = path.read_bytes()
            members.append(inline(prefix + kind + "/" + path.name, content))
            for part in json.loads(content)["parts"]:
                members.append({"path": prefix + kind + "/" + part["name"], "bytes": part["bytes"],
                                "sha256": part["sha256"], "sources": [{"url": base + part["name"], "bytes": part["bytes"]}]})
    plan = compile_archive(members)
    plan.update(release_tag=args.release_tag, code_commit=args.code_commit,
                source_release="assets-2026-12-02", archive_name="agentic-rl-offline-kit.tar",
                scope="All registered data/model/runtime files, tested wheelhouse bundles, WebShop extras and frozen source")
    write_json(args.output, plan)
    print(json.dumps({"archive_bytes": plan["archive_bytes"], "parts": (plan["archive_bytes"] + plan["part_bytes"] - 1) // plan["part_bytes"],
                      "members": len(members), "original_files": len(original["assets"]), "plan_sha256": plan_digest(plan)}))


if __name__ == "__main__":
    main()
