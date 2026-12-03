"""Run real reset/step interactions, one episode in each official text split."""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import repository_root, utc_now, write_json


def main():
    import yaml
    from alfworld.agents.environment.alfred_tw_env import AlfredTWEnv
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.environ["ALFWORLD_DATA"] = str(args.asset_root / "runtime/alfworld")
    config = yaml.safe_load((repository_root() / "third_party/alfworld/configs/base_config.yaml").read_text(encoding="utf-8"))
    config["general"]["use_cuda"] = False
    config["dataset"]["num_train_games"] = -1
    config["dataset"]["num_eval_games"] = -1
    results = []
    for split in ["train", "eval_in_distribution", "eval_out_of_distribution"]:
        factory = AlfredTWEnv(config, train_eval=split)
        env = factory.init_env(batch_size=1)
        try:
            observations, info = env.reset()
            if not observations or not observations[0].strip():
                raise RuntimeError("Empty initial observation")
            commands = info.get("admissible_commands", [[]])[0]
            command = "look" if "look" in commands else commands[0]
            after, rewards, dones, step_info = env.step([command])
            if not after or not after[0].strip():
                raise RuntimeError("Empty step observation")
            results.append({"split": split, "available_games": factory.num_games,
                            "action": command, "initial_chars": len(observations[0]),
                            "next_chars": len(after[0]), "step_reward": float(rewards[0]),
                            "step_done": bool(dones[0]), "status": "passed"})
        finally:
            env.close()
    record = {"benchmark": "alfworld", "kind": "engineering-smoke-test",
              "scope": "one reset and one real action in each official text split; no policy evaluation",
              "timestamp": utc_now(), "results": results, "passed": True}
    write_json(args.output, record)
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
