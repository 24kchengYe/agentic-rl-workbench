"""Explicit factories for the pinned text environments; heavy imports are lazy."""
import os
import sys
from pathlib import Path
from .core import repository_root


def make_alfworld(asset_root, split="train", batch_size=1):
    import yaml
    from alfworld.agents.environment.alfred_tw_env import AlfredTWEnv
    modes = {"train": "train", "valid_seen": "eval_in_distribution", "valid_unseen": "eval_out_of_distribution"}
    if split not in modes:
        raise ValueError("Expected train, valid_seen or valid_unseen")
    os.environ["ALFWORLD_DATA"] = str(Path(asset_root) / "runtime/alfworld")
    config = yaml.safe_load((repository_root() / "third_party/alfworld/configs/base_config.yaml").read_text(encoding="utf-8"))
    config["general"]["use_cuda"] = False
    return AlfredTWEnv(config, train_eval=modes[split]).init_env(batch_size=batch_size)


def make_webshop(asset_root, catalog="full", **kwargs):
    if catalog not in ("full", "preview"):
        raise ValueError("Expected full or preview catalog")
    site = Path(asset_root) / "runtime/webshop" / ("site" if catalog == "full" else "site-preview")
    index = site / "search_engine" / ("indexes" if catalog == "full" else "indexes_1k")
    if not index.is_dir():
        raise RuntimeError("Build the matching WebShop Lucene index first: " + str(index))
    loaded = sys.modules.get("web_agent_site")
    if loaded is not None and Path(loaded.__file__).resolve().parent != site / "web_agent_site":
        raise RuntimeError("Use separate processes for different WebShop catalog imports")
    sys.path.insert(0, str(site))
    from web_agent_site.envs.web_agent_text_env import WebAgentTextEnv
    return WebAgentTextEnv(observation_mode="text", num_products=None if catalog == "full" else 1000,
                           human_goals=True, **kwargs)
