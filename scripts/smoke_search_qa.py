"""Exercise a real offline E5 model, FAISS lookup and the upstream QA scorer.

The three documents are an explicitly synthetic connectivity fixture. This is
not the 21M-passage Wikipedia benchmark or a model performance measurement.
"""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import utc_now, write_json
from workbench.search_qa import SearchQAEnv


def main():
    import faiss
    import numpy as np
    import torch
    from transformers import AutoModel, AutoTokenizer
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    model_path = args.asset_root / "downloads/search-qa/e5-model"
    tokenizer = AutoTokenizer.from_pretrained(model_path, local_files_only=True)
    model = AutoModel.from_pretrained(model_path, local_files_only=True).eval()
    documents = [
        {"title": "France", "contents": "Paris is the capital and largest city of France."},
        {"title": "Japan", "contents": "Tokyo is the capital of Japan."},
        {"title": "Germany", "contents": "Berlin is the capital of Germany."},
    ]

    def encode(texts):
        inputs = tokenizer(texts, max_length=256, padding=True, truncation=True, return_tensors="pt")
        with torch.no_grad():
            output = model(**inputs)
            hidden = output.last_hidden_state.masked_fill(~inputs["attention_mask"][..., None].bool(), 0.0)
            pooled = hidden.sum(1) / inputs["attention_mask"].sum(1)[..., None]
            return torch.nn.functional.normalize(pooled, dim=-1).numpy().astype(np.float32)

    index = faiss.IndexFlatIP(model.config.hidden_size)
    index.add(encode(["passage: " + d["contents"] for d in documents]))

    def retrieve(query):
        distances, ids = index.search(encode(["query: " + query]), 2)
        return [{"document": documents[int(i)], "score": float(s)} for i, s in zip(ids[0], distances[0])]

    env = SearchQAEnv(retrieve, max_searches=2)
    reset = env.reset({"question": "What is the capital of France?", "golden_answers": ["Paris"]})
    step = env.step("<search>capital of France</search>")
    if "Paris" not in step.observation:
        raise RuntimeError("The actual E5 encoder did not retrieve the fixture passage")
    result = env.step("<answer>Paris</answer>")
    if result.reward != 1 or not result.terminated:
        raise RuntimeError("Upstream exact-match scoring did not terminate correctly")
    qa_path = args.asset_root / "downloads/search-qa/qa/bamboogle/test.jsonl"
    rows = [json.loads(line) for line in qa_path.read_text().splitlines() if line.strip()]
    if len(rows) != 125 or not all("question" in row and "golden_answers" in row for row in rows):
        raise RuntimeError("Bamboogle data shape differs from the pinned fixture")
    record = {"benchmark": "search-qa", "kind": "engineering-smoke-test", "passed": True,
              "timestamp": utc_now(), "scope": "real E5 + FAISS on 3 synthetic documents; real upstream prompt/EM; not full-index evaluation",
              "encoder": "intfloat/e5-base-v2", "device": "cpu", "fixture_documents": len(documents),
              "bamboogle_records": len(rows), "actions": ["search", "answer"],
              "reward": result.reward, "terminal": result.terminated, "policy_evaluation": False}
    write_json(args.output, record)
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
