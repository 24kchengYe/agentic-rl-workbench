"""Publish checksummed wheel bundles only after the real smoke test passed."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.bundle import pack
from workbench.core import read_json, sha256


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--environment", required=True, choices=["alfworld", "webshop", "retriever"])
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    base = args.folder / args.environment
    python = base / "venv/bin/python"
    subprocess.run([str(python), "-m", "pip", "check"], check=True)
    # Version pins instead of machine-specific file:// references for spaCy/ALFWorld.
    code = "import importlib.metadata as m,site; print('\\n'.join(sorted({d.metadata['Name']+'=='+d.version for d in m.distributions(path=site.getsitepackages())})))"
    lock = subprocess.check_output([str(python), "-c", code], text=True)
    (base / "requirements.lock.txt").write_text(lock, encoding="utf-8")
    evidence_name = "search-qa" if args.environment == "retriever" else args.environment
    evidence = args.folder / "evidence" / (evidence_name + ".json")
    if read_json(evidence).get("passed") is not True:
        raise RuntimeError("A successful real environment smoke test is required")
    files = sorted((base / "wheels").glob("*.whl"))
    files += [base / "requirements.lock.txt", base / "build-platform.json", evidence]
    items = [{"id": str(p.relative_to(args.folder)), "path": p.relative_to(args.folder).as_posix(),
              "bytes": p.stat().st_size, "sha256": sha256(p)} for p in files]
    prefix = "wheelhouse-" + args.environment + "-ubuntu22-x86_64-cp310"
    manifest = pack(args.folder, items, args.folder / "packages", prefix)
    metadata = read_json(manifest)
    paths = [Path(manifest)] + [Path(manifest).parent / p["name"] for p in metadata["parts"]]
    for path in paths:
        subprocess.run(["gh", "release", "upload", args.tag, str(path)], check=True)
    # Also expose a readable record and version lock without extracting the bundle.
    public_evidence = args.folder / ("smoke-" + evidence_name + ".json")
    public_evidence.write_bytes(evidence.read_bytes())
    public_lock = args.folder / (args.environment + "-requirements.lock.txt")
    public_lock.write_text(lock, encoding="utf-8")
    subprocess.run(["gh", "release", "upload", args.tag, str(public_evidence), str(public_lock)], check=True)
    print(json.dumps({"environment": args.environment, "wheels": len(items) - 3, "manifest": str(manifest)}))


if __name__ == "__main__":
    main()
