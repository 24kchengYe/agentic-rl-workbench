"""Test the real WebShop engine, Lucene search, click and terminal reward."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile
from email.parser import Parser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import repository_root, sha256, utc_now, write_json


def install_spacy_model(storage, wheelhouse=None):
    source = storage / "downloads/webshop/spacy-sm/en_core_web_sm-any-py3-none-any.whl"
    with zipfile.ZipFile(source) as archive:
        metadata = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
        version = Parser().parsestr(archive.read(metadata).decode())["Version"]
    folder = wheelhouse or storage / "runtime/webshop/model-wheels"
    folder.mkdir(parents=True, exist_ok=True)
    normalized = folder / f"en_core_web_sm-{version}-py3-none-any.whl"
    if normalized.exists() and sha256(normalized) != sha256(source):
        raise ValueError("Existing spaCy wheel differs")
    if not normalized.exists():
        shutil.copy2(source, normalized)
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps", str(normalized)], check=True)
    return version


def prepare_preview(storage):
    site = storage / "runtime/webshop/site-preview"
    if not site.exists():
        shutil.copytree(repository_root() / "third_party/webshop", site,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    data = site / "data"
    data.mkdir(exist_ok=True)
    for name in ["items_shuffle_1000.json", "items_ins_v2_1000.json", "items_human_ins.json"]:
        source = storage / "downloads/webshop" / name
        target = data / name
        if target.exists():
            if sha256(target) != sha256(source):
                raise ValueError("Preview data differs: " + name)
        else:
            shutil.copy2(source, target)
    return site


def index_doc(product):
    options = product.get("options", {})
    option_texts = [f"{name}: {', '.join(values)}" for name, values in options.items()]
    return {"id": product["asin"], "contents": " ".join([
        product["Title"], product["Description"], product["BulletPoints"][0],
        ", and ".join(option_texts)]).lower(), "product": product}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--wheelhouse", type=Path)
    args = parser.parse_args()
    model_version = install_spacy_model(args.asset_root, args.wheelhouse)
    site = prepare_preview(args.asset_root)
    sys.path.insert(0, str(site))
    os.chdir(site)
    import web_agent_site.engine.engine as engine
    products, *_ = engine.load_products(str(site / "data/items_shuffle_1000.json"), num_products=1000, human_goals=True)
    resources = site / "search_engine/resources_1k"
    resources.mkdir(parents=True, exist_ok=True)
    documents = resources / "documents.jsonl"
    expected = "".join(json.dumps(index_doc(p)) + "\n" for p in products)
    if documents.exists() and documents.read_text(encoding="utf-8") != expected:
        raise ValueError("Existing index documents differ")
    if not documents.exists():
        documents.write_text(expected, encoding="utf-8")
    index = site / "search_engine/indexes_1k"
    if not index.exists():
        subprocess.run([sys.executable, "-m", "pyserini.index.lucene", "--collection", "JsonCollection",
                        "--input", str(resources), "--index", str(index), "--generator", "DefaultLuceneDocumentGenerator",
                        "--threads", "1", "--storePositions", "--storeDocvectors", "--storeRaw"], check=True)
    from web_agent_site.envs.web_agent_text_env import WebAgentTextEnv
    env = WebAgentTextEnv(observation_mode="text", num_products=1000, human_goals=True, session_prefix="fixed")
    initial = env.observation
    query = products[0]["query"]
    after_search, reward, done, _ = env.step(f"search[{query}]")
    actions = env.get_available_actions()["clickables"]
    product_ids = {p["asin"].lower() for p in products}
    product = next((a for a in actions if a in product_ids), None)
    if not product:
        raise RuntimeError("Real Lucene search returned no clickable product")
    after_click, _, _, _ = env.step(f"click[{product}]")
    if "buy now" not in env.get_available_actions()["clickables"]:
        raise RuntimeError("Product page has no purchase action")
    final, reward, done, _ = env.step("click[buy now]")
    if not done or not all([initial, after_search, after_click, final]) or not 0 <= reward <= 1:
        raise RuntimeError("Invalid terminal interaction")
    record = {"benchmark": "webshop", "kind": "engineering-smoke-test", "passed": True,
              "timestamp": utc_now(), "scope": "1,000-product preview; full product assets are verified separately",
              "catalog_products": len(products), "available_goals": len(env.server.goals),
              "spacy_model_version": model_version, "search_query": query,
              "actions": ["search", "click-product", "buy-now"], "terminal": bool(done),
              "episode_reward": float(reward), "policy_evaluation": False}
    write_json(args.output, record)
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
