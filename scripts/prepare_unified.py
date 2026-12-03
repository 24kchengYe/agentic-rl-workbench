"""Run after extracting the unified archive; all operations are offline."""
import argparse
import subprocess
import sys
from pathlib import Path

CODE_COMMIT = "__CODE_COMMIT__"


def main():
    parser = argparse.ArgumentParser(description="Prepare the extracted offline benchmark kit")
    parser.add_argument("--install-environments", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    repo = root / "agentic-rl-workbench"
    if not repo.exists():
        subprocess.run(["git", "clone", "--config", "core.autocrlf=false", "--config", "core.eol=lf",
                        "--branch", "main", str(root / "source/project.bundle"), str(repo)], check=True)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    if commit != CODE_COMMIT:
        raise RuntimeError("An existing code checkout differs; it has been preserved")
    sys.path.insert(0, str(repo))
    from workbench.bundle import unpack
    for manifest in sorted((root / "offline-bundles").glob("*.bundle.json")):
        unpack(manifest, root / "assets/offline")
    for manifest in sorted((root / "extras-bundles").glob("*.bundle.json")):
        unpack(manifest, root / "assets")
    if args.install_environments:
        if not sys.platform.startswith("linux"):
            raise RuntimeError("The supplied runtime environments target Ubuntu 22.04 x86_64")
        for environment in ("alfworld", "webshop", "retriever"):
            subprocess.run(["bash", str(repo / "scripts/install_linux_offline.sh"),
                            str(root / "assets"), environment], check=True)
    print("Offline code and assets prepared.")
    print("Code: " + str(repo))
    print("Assets: " + str(root / "assets"))
    print("Next: follow agentic-rl-workbench/docs/offline.md for materialization and full indexing.")


if __name__ == "__main__":
    main()
