"""Compare the streaming index projection to the actual pinned upstream code."""
import argparse
import ast
import collections
import decimal
import json
import random
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import repository_root, utc_now, write_json
from workbench.webshop_index import project_products


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = args.asset_root / "downloads/webshop"
    path = repository_root() / "third_party/webshop/web_agent_site/engine/engine.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and
                 node.name in {"load_products", "clean_product_keys", "generate_product_prices"}]
    namespace = {"json": json, "random": random, "re": re, "Decimal": decimal.Decimal,
                 "defaultdict": collections.defaultdict, "tqdm": lambda values, **kwargs: values,
                 "print": lambda *args, **kwargs: None,
                 "HUMAN_ATTR_PATH": str(data / "items_human_ins.json"),
                 "DEFAULT_ATTR_PATH": str(data / "items_ins_v2_1000.json")}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), namespace)
    products, *_ = namespace["load_products"](str(data / "items_shuffle_1000.json"), human_goals=True)
    from scripts.smoke_webshop import index_doc
    original = [{"id": p["asin"], "contents": index_doc(p)["contents"]} for p in products]
    raw = json.loads((data / "items_shuffle_1000.json").read_text(encoding="utf-8"))
    streamed = list(project_products(raw))
    if original != streamed:
        raise AssertionError("Streaming projection differs from the pinned upstream index converter")
    record = {"passed": True, "timestamp": utc_now(), "scope": "Every id/contents pair in the real 1,000-product fixture compared with pinned upstream load_products and converter",
              "products": len(original), "full_catalog_evaluated": False}
    write_json(args.output, record)
    print(json.dumps(record))


if __name__ == "__main__":
    main()
