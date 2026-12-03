"""Build the full or preview Lucene index offline with bounded JSON memory."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import sha256, utc_now, write_json
from workbench.webshop_index import iter_json_array, project_products


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--catalog", choices=["full", "preview"], default="full")
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    suffix = "" if args.catalog == "full" else "_1000"
    source = args.asset_root / "downloads/webshop" / ("items_shuffle" + suffix + ".json")
    site = args.asset_root / "runtime/webshop" / ("site" if args.catalog == "full" else "site-preview")
    if not site.exists():
        raise RuntimeError("Materialize the WebShop site before building its index")
    folder = site / "search_engine" / ("resources" if args.catalog == "full" else "resources_1k")
    index = site / "search_engine" / ("indexes" if args.catalog == "full" else "indexes_1k")
    if index.exists():
        raise FileExistsError("An index already exists; retained without modification: " + str(index))
    folder.mkdir(parents=True, exist_ok=True)
    documents = folder / "documents.jsonl"
    if documents.exists():
        raise FileExistsError("Existing projected documents are retained: " + str(documents))
    count = 0
    with source.open(encoding="utf-8") as reader, documents.open("x", encoding="utf-8") as writer:
        for document in project_products(iter_json_array(reader)):
            writer.write(json.dumps(document) + "\n")
            count += 1
    subprocess.run([sys.executable, "-m", "pyserini.index.lucene", "--collection", "JsonCollection",
                    "--input", str(folder), "--index", str(index), "--generator", "DefaultLuceneDocumentGenerator",
                    "--threads", str(args.threads), "--storePositions", "--storeDocvectors", "--storeRaw"], check=True)
    write_json(index.parent / (index.name + ".provenance.json"), {
        "created_at": utc_now(), "catalog": args.catalog, "source_sha256": sha256(source),
        "documents": count, "projection": "upstream id and contents; unused stored product copy omitted",
        "pyserini": "0.17.0", "documents_sha256": sha256(documents)})
    print(json.dumps({"index": str(index), "documents": count, "catalog": args.catalog}))


if __name__ == "__main__":
    main()
