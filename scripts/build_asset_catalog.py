"""Refresh public upstream metadata without downloading benchmark payloads.

Keep the generated manifest under version control. Review revisions before updating it.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import repository_root, utc_now, write_json


def main():
    import requests
    parser = argparse.ArgumentParser()
    parser.add_argument("--proxy")
    parser.add_argument("--include-search", action="store_true")
    args = parser.parse_args()
    root = repository_root()
    assets, hf_receipts = [], []
    session = requests.Session()
    if args.proxy:
        session.proxies.update({"http": args.proxy, "https": args.proxy})

    def get_json(url):
        for attempt in range(5):
            try:
                response = session.get(url, timeout=(20, 60))
                response.raise_for_status()
                return response.json()
            except requests.RequestException:
                if attempt == 4:
                    raise
                time.sleep(1 + attempt)

    releases = json.loads(subprocess.check_output(["gh", "api", "repos/alfworld/alfworld/releases"], text=True))
    needed = {"json_2.1.1_json.zip": ("core", "trajectories"),
              "json_2.1.1_pddl.zip": ("core", "pddl"),
              "json_2.1.3_tw-pddl.zip": ("core", "textworld-games"),
              "mrcnn_alfred_objects_sep13_004.pth": ("visual", "detector"),
              "pretrained_checkpoints.zip": ("extras", "pretrained-agents"),
              "seq2seq_data.zip": ("extras", "seq2seq-training-data")}
    for release in releases:
        for asset in release["assets"]:
            if asset["name"] not in needed:
                continue
            tier, role = needed[asset["name"]]
            digest = asset.get("digest")
            assets.append({"id": "alfworld-" + role, "benchmark": "alfworld", "tier": tier,
                           "role": role, "path": "downloads/alfworld/" + asset["name"],
                           "url": asset["browser_download_url"], "bytes": asset["size"],
                           "sha256": digest.removeprefix("sha256:") if digest else None,
                           "provenance": "alfworld/alfworld release " + release["tag_name"],
                           "license": "MIT; preserve upstream notices"})
    if len([a for a in assets if a["benchmark"] == "alfworld"]) != len(needed):
        raise RuntimeError("Official ALFWorld downloader resources are missing from the release catalog")

    webshop_files = [
        ("products-full", "items_shuffle.json", "1A2whVgOO0euk5O13n2iYDM0bQRkkRduB", "core"),
        ("attributes-full", "items_ins_v2.json", "1s2j6NgHljiZzQNL3veZaAiyW_qDEgBNi", "core"),
        ("human-instructions", "items_human_ins.json", "14Kb5SPBk_jfdLZ_CDBNitW98QLDlKR5O", "core"),
        ("products-1000", "items_shuffle_1000.json", "1EgHdxQ_YxqIQlvvq5iKlCrkEKR6-j0Ib", "preview"),
        ("attributes-1000", "items_ins_v2_1000.json", "1IduG0xl544V_A_jv3tHXC0kyFi7PnyBu", "preview"),
        ("human-demonstrations", "il_trajs_finalized_images.zip", "1GWC8UlUzfT9PRTRxgYOwuKSJp4hyV1dp", "extras"),
    ]
    for role, name, file_id, tier in webshop_files:
        assets.append({"id": "webshop-" + role, "benchmark": "webshop", "tier": tier,
                       "role": role, "path": "downloads/webshop/" + name, "transport": "gdrive",
                       "gdrive_id": file_id, "url": "https://drive.google.com/uc?id=" + file_id,
                       "bytes": None, "sha256": None,
                       "provenance": "princeton-nlp/WebShop setup.sh or README.md",
                       "license": "Preserve upstream data terms and attribution; code MIT does not relicense third-party product content"})

    # Original Drive objects now require sign-in. Cross-check independent mirrors
    # before replacing acquisition URLs, while retaining all original file IDs.
    mirrors = []
    for repo in ["YWZBrandon/webshop-data", "HongbangYuan/webshop"]:
        data = get_json("https://huggingface.co/api/datasets/" + repo + "?blobs=true")
        mirrors.append((repo, data["sha"], {f["rfilename"]: f for f in data["siblings"]}))
    for item in assets:
        if item["benchmark"] != "webshop" or item["role"] == "human-demonstrations":
            continue
        name = Path(item["path"]).name
        records = [m[2].get(name) for m in mirrors]
        if not all(records) or records[0]["blobId"] != records[1]["blobId"]:
            raise RuntimeError("WebShop mirrors disagree or omit " + name)
        repo, revision, files = mirrors[0]
        file = files[name]
        item["upstream_url"] = item["url"]
        item["transport"] = "http"
        item["url"] = "https://huggingface.co/datasets/" + repo + "/resolve/" + revision + "/" + name + "?download=true"
        item["bytes"] = file["size"]
        item["sha256"] = (file.get("lfs") or {}).get("sha256")
        item["mirror_crosscheck"] = [{"repo": m[0], "revision": m[1], "git_blob_id": m[2][name]["blobId"]} for m in mirrors]
        item["provenance"] = "Official WebShop Drive file; acquired from two matching, revision-pinned community mirrors"

    def hf_snapshot(repo, kind, benchmark, tier, destination, include=None):
        plural = "datasets" if kind == "dataset" else "models"
        data = get_json("https://huggingface.co/api/" + plural + "/" + repo + "?blobs=true")
        revision = data["sha"]
        prefix = "datasets/" if kind == "dataset" else ""
        license_name = (data.get("cardData") or {}).get("license", "not declared in dataset card")
        receipt = {"repo": repo, "kind": kind, "revision": revision, "license": license_name, "files": []}
        for file in data["siblings"]:
            name = file["rfilename"]
            if include and not include(name):
                continue
            file_tier = tier(name) if callable(tier) else tier
            asset_id = benchmark + "-" + destination.replace("/", "-") + "-" + name.replace("/", "--")
            record = {"id": asset_id, "benchmark": benchmark, "tier": file_tier, "role": destination,
                      "path": "downloads/" + benchmark + "/" + destination + "/" + name,
                      "url": "https://huggingface.co/" + prefix + repo + "/resolve/" + revision + "/" + quote(name, safe="/") + "?download=true",
                      "bytes": file.get("size"), "sha256": (file.get("lfs") or {}).get("sha256"),
                      "provenance": "https://huggingface.co/" + prefix + repo + "/tree/" + revision,
                      "license": license_name}
            assets.append(record)
            receipt["files"].append({"path": name, "bytes": file.get("size"), "sha256": record["sha256"]})
        hf_receipts.append(receipt)
        print(json.dumps({"snapshot": repo, "revision": revision, "files": len(receipt["files"]),
                          "bytes": sum(f["bytes"] or 0 for f in receipt["files"])}, ensure_ascii=True), flush=True)

    # The code imports en_core_web_sm, while upstream setup.sh downloads lg. Include both.
    hf_snapshot("spacy/en_core_web_sm", "model", "webshop", "core", "spacy-sm",
                lambda n: n.endswith(".whl") or n in ("README.md", "LICENSE", "LICENSES_SOURCES"))
    hf_snapshot("spacy/en_core_web_lg", "model", "webshop", "extras", "spacy-lg",
                lambda n: n.endswith(".whl") or n in ("README.md", "LICENSE", "LICENSES_SOURCES"))
    if args.include_search:
        sets = {"nq", "hotpotqa", "triviaqa", "popqa", "2wikimultihopqa", "musique", "bamboogle"}
        hf_snapshot("RUC-NLPIR/FlashRAG_datasets", "dataset", "search-qa", "core", "qa",
                    lambda n: n.split("/")[0] in sets or n in ("README.md", ".gitattributes", "LICENSE"))
        hf_snapshot("PeterJinGo/wiki-18-corpus", "dataset", "search-qa", "core", "corpus")
        hf_snapshot("PeterJinGo/wiki-18-e5-index", "dataset", "search-qa", "prebuilt", "e5-index")
        hf_snapshot("intfloat/e5-base-v2", "model", "search-qa",
                    lambda n: "alternate-backend" if n.startswith(("onnx/", "openvino/")) else "core", "e5-model")

    profiles = {}
    def profile(name, description, predicate):
        profiles[name] = {"description": description, "asset_ids": [a["id"] for a in assets if predicate(a)]}
    profile("alfworld-text", "All official JSON, PDDL and TextWorld task archives", lambda a: a["benchmark"] == "alfworld" and a["tier"] == "core")
    profile("alfworld-all", "All six artifacts referenced by the official downloader, including --extra and detector", lambda a: a["benchmark"] == "alfworld")
    profile("webshop-full", "Full product/attribute/instruction files plus the spaCy model imported by the code", lambda a: a["benchmark"] == "webshop" and a["tier"] == "core")
    profile("webshop-preview", "Explicit 1,000-product smoke-test fixture; not the full benchmark", lambda a: a["benchmark"] == "webshop" and (a["tier"] == "preview" or a["role"] in ("human-instructions", "spacy-sm")))
    profile("webshop-all", "Full and preview data, human demonstrations, small and large spaCy packages", lambda a: a["benchmark"] == "webshop")
    profile("confirmed-two-benchmarks", "ALFWorld and WebShop artifacts independent of the Search-QA clarification", lambda a: a["benchmark"] in ("alfworld", "webshop"))
    if args.include_search:
        profile("search-qa-data", "All seven QA datasets and every available split, full Wikipedia corpus, E5 PyTorch model", lambda a: a["benchmark"] == "search-qa" and a["tier"] == "core")
        profile("search-qa-full", "Search-R1 offline assets including the 64.6 GB official exact dense index", lambda a: a["benchmark"] == "search-qa" and a["tier"] != "alternate-backend")
        profile("all", "All registered assets for the three benchmarks, including E5 prebuilt index and extras", lambda a: a["tier"] != "alternate-backend")
    manifest = {"schema_version": 1, "captured_at": utc_now(), "profiles": profiles, "assets": assets,
                "scope_notes": ["Runtime smoke tests are separate from data acquisition.",
                                "Agentic RL text mode is the primary target; HTML image URLs and AI2-THOR Unity builds need separate visual-runtime preparation.",
                                "An asset without a verified SHA-256 is not considered locked or complete.",
                                "WebShop extra image-feature/checkpoint folders are inventoried separately in manifests/upstream-extras.json."]}
    previous = root / "manifests" / "assets.lock.json"
    if previous.exists():
        old = json.loads(previous.read_text(encoding="utf-8"))
        old_assets = {a["id"]: a for a in old["assets"]}
        for item in assets:
            prior = old_assets.get(item["id"])
            if prior and prior["url"] == item["url"]:
                for key in ("sha256", "bytes"):
                    if item.get(key) is None and prior.get(key) is not None:
                        item[key] = prior[key]
    write_json(previous, manifest)
    write_json(root / "manifests" / "huggingface-snapshots.json", {"snapshots": hf_receipts})
    print(json.dumps({"assets": len(assets), "known_bytes": sum(a.get("bytes") or 0 for a in assets)}, ensure_ascii=True))


if __name__ == "__main__":
    main()

