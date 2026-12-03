"""Prepare local runtime layouts without modifying the pinned upstream snapshots."""
import argparse
import gzip
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import asset_root, load_manifest, repository_root, safe_path, sha256, utc_now, write_json


def copy_checked(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if sha256(source) != sha256(target):
            raise FileExistsError("Refusing to overwrite a different file: " + str(target))
        return
    shutil.copy2(source, target)


def extract_zip(source, target):
    count = 0
    with zipfile.ZipFile(source) as archive:
        bad = archive.testzip()
        if bad:
            raise RuntimeError("Corrupt ZIP member: " + bad)
        for member in archive.infolist():
            if member.is_dir():
                continue
            if ((member.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError("Symbolic links are not accepted in data archives")
            output = safe_path(target, member.filename)
            if output.exists():
                if output.stat().st_size != member.file_size:
                    raise FileExistsError("Existing archive member differs: " + str(output))
                # Equal sizes alone do not establish equality.
                with archive.open(member) as reader:
                    digest = hashlib.sha256()
                    for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                        digest.update(chunk)
                if sha256(output) != digest.hexdigest():
                    raise FileExistsError("Existing archive member checksum differs: " + str(output))
            else:
                output.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as reader, output.open("xb") as writer:
                    shutil.copyfileobj(reader, writer, 1024 * 1024)
            count += 1
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("benchmark", choices=["alfworld", "webshop", "search-qa"])
    parser.add_argument("--asset-root")
    parser.add_argument("--include-extras", action="store_true")
    parser.add_argument("--assemble-index", action="store_true")
    args = parser.parse_args()
    storage = asset_root(args.asset_root)
    downloads = storage / "downloads" / args.benchmark
    if args.benchmark == "alfworld":
        required = ["json_2.1.1_json.zip", "json_2.1.1_pddl.zip", "json_2.1.3_tw-pddl.zip"]
        if args.include_extras:
            required += ["pretrained_checkpoints.zip", "seq2seq_data.zip", "mrcnn_alfred_objects_sep13_004.pth"]
    elif args.benchmark == "webshop":
        required = ["items_shuffle.json", "items_ins_v2.json", "items_human_ins.json"]
        if args.include_extras:
            required += ["il_trajs_finalized_images.zip"]
    else:
        required = ["corpus/wiki-18.jsonl.gz"]
        if args.assemble_index:
            required += ["e5-index/part_aa", "e5-index/part_ab"]
    declared = {a["path"]: a for a in load_manifest()["assets"]}
    for name in required:
        key = "downloads/" + args.benchmark + "/" + name
        item, source = declared[key], downloads / name
        if not item.get("sha256") or not source.is_file() or source.stat().st_size != item["bytes"] or sha256(source) != item["sha256"]:
            raise RuntimeError("Missing or corrupt required source asset: " + key)
    runtime = storage / "runtime" / args.benchmark
    runtime.mkdir(parents=True, exist_ok=True)
    if args.benchmark == "alfworld":
        records = []
        for name in ["json_2.1.1_json.zip", "json_2.1.1_pddl.zip", "json_2.1.3_tw-pddl.zip"]:
            records.append({"archive": name, "files": extract_zip(downloads / name, runtime)})
        for name in ["alfred.pddl", "alfred.twl2"]:
            copy_checked(repository_root() / "third_party" / "alfworld" / "alfworld" / "data" / name,
                         runtime / "logic" / name)
        if args.include_extras:
            for name, subdir in [("pretrained_checkpoints.zip", "agents"), ("seq2seq_data.zip", "")]:
                records.append({"archive": name, "files": extract_zip(downloads / name, runtime / subdir)})
            copy_checked(downloads / "mrcnn_alfred_objects_sep13_004.pth",
                         runtime / "detectors" / "mrcnn_alfred_objects_sep13_004.pth")
            copy_checked(downloads / "mrcnn_alfred_objects_sep13_004.pth", runtime / "detectors" / "mrcnn.pth")
        summary = {"archives": records, "splits": {}}
        for split in ["train", "valid_seen", "valid_unseen", "tests_seen", "tests_unseen"]:
            folder = runtime / "json_2.1.1" / split
            summary["splits"][split] = {"trajectories": len(list(folder.rglob("traj_data.json"))),
                                        "games": len(list(folder.rglob("game.tw-pddl")))}
        if not all(summary["splits"][s]["trajectories"] and summary["splits"][s]["games"]
                   for s in ["train", "valid_seen", "valid_unseen"]):
            raise RuntimeError("Required ALFWorld train/validation splits are incomplete")
    elif args.benchmark == "webshop":
        for name in ["items_shuffle.json", "items_ins_v2.json", "items_human_ins.json"]:
            copy_checked(downloads / name, runtime / "data" / name)
        for name in ["items_shuffle_1000.json", "items_ins_v2_1000.json"]:
            if (downloads / name).is_file():
                copy_checked(downloads / name, runtime / "data" / name)
        if args.include_extras:
            extract_zip(downloads / "il_trajs_finalized_images.zip", runtime / "demonstrations")
        # Keep a runnable site copy while leaving third_party unchanged.
        if not (runtime / "site").exists():
            shutil.copytree(repository_root() / "third_party" / "webshop", runtime / "site",
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        site_data = runtime / "site" / "data"
        site_data.mkdir(exist_ok=True)
        for name in ["items_shuffle.json", "items_ins_v2.json", "items_human_ins.json",
                     "items_shuffle_1000.json", "items_ins_v2_1000.json"]:
            source = runtime / "data" / name
            target = site_data / name
            if source.exists() and not target.exists():
                try:
                    target.hardlink_to(source)
                except OSError:
                    copy_checked(source, target)
        # An explicit runtime-only patch makes the full catalog the default.
        config = runtime / "site" / "web_agent_site" / "utils.py"
        text = config.read_text(encoding="utf-8")
        text = text.replace("../data/items_ins_v2_1000.json", "../data/items_ins_v2.json")
        text = text.replace("../data/items_shuffle_1000.json", "../data/items_shuffle.json")
        config.write_text(text, encoding="utf-8", newline="\n")
        summary = {"site": str(runtime / "site"), "full_catalog_default": True,
                   "index_ready": (runtime / "site" / "search_engine" / "indexes").exists()}
    else:
        corpus = downloads / "corpus" / "wiki-18.jsonl.gz"
        uncompressed = runtime / "wiki-18.jsonl"
        if not uncompressed.exists():
            partial = Path(str(uncompressed) + ".expanding")
            with gzip.open(corpus, "rb") as reader, partial.open("xb") as writer:
                shutil.copyfileobj(reader, writer, 4 * 1024 * 1024)
            partial.rename(uncompressed)
        if args.assemble_index:
            index = runtime / "e5_Flat.index"
            if not index.exists():
                partial = Path(str(index) + ".assembling")
                with partial.open("xb") as writer:
                    for name in ["part_aa", "part_ab"]:
                        with (downloads / "e5-index" / name).open("rb") as reader:
                            shutil.copyfileobj(reader, writer, 4 * 1024 * 1024)
                partial.rename(index)
        summary = {"corpus_bytes": uncompressed.stat().st_size,
                   "prebuilt_index_assembled": (runtime / "e5_Flat.index").exists()}
    summary.update({"benchmark": args.benchmark, "prepared_at": utc_now(),
                    "scope": "runtime materialization; does not imply a passed environment smoke test"})
    write_json(runtime / "materialization.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

