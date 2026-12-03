"""Exercise a real offline E5 model, FAISS lookup and the upstream QA scorer.

The three documents are an explicitly synthetic connectivity fixture. This is
not the 21M-passage Wikipedia benchmark or a model performance measurement.
"""
import argparse
import json
import sys
import socket
import threading
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.core import utc_now, write_json
from workbench.search_qa import LocalRetriever, SearchQAEnv
from workbench.retrieval_server import DenseRetriever, E5Encoder, create_app


def main():
    import faiss
    import numpy as np
    import torch
    import uvicorn
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    model_path = args.asset_root / "downloads/search-qa/e5-model"
    encoder = E5Encoder(model_path)
    documents = [
        {"title": "France", "contents": "Paris is the capital and largest city of France."},
        {"title": "Japan", "contents": "Tokyo is the capital of Japan."},
        {"title": "Germany", "contents": "Berlin is the capital of Germany."},
    ]

    index = faiss.IndexFlatIP(encoder.model.config.hidden_size)
    index.add(encoder.encode([d["contents"] for d in documents], is_query=False))
    retriever = DenseRetriever.__new__(DenseRetriever)
    retriever.index, retriever.corpus, retriever.encoder = index, documents, encoder
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(retriever), host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    if not server.started:
        raise RuntimeError("Local retrieval HTTP service did not start")
    try:
        env = SearchQAEnv(LocalRetriever(f"http://127.0.0.1:{port}/retrieve", topk=2), max_searches=2)
        reset = env.reset({"question": "What is the capital of France?", "golden_answers": ["Paris"]})
        step = env.step("<search>capital of France</search>")
        if "Paris" not in step.observation:
            raise RuntimeError("The actual E5 encoder did not retrieve the fixture passage")
        result = env.step("<answer>Paris</answer>")
        if result.reward != 1 or not result.terminated:
            raise RuntimeError("Upstream exact-match scoring did not terminate correctly")
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    qa_path = args.asset_root / "downloads/search-qa/qa/bamboogle/test.jsonl"
    rows = [json.loads(line) for line in qa_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(rows) != 125 or not all("question" in row and "golden_answers" in row for row in rows):
        raise RuntimeError("Bamboogle data shape differs from the pinned fixture")
    record = {"benchmark": "search-qa", "kind": "engineering-smoke-test", "passed": True,
              "timestamp": utc_now(), "scope": "real E5 + FAISS on 3 synthetic documents; real upstream prompt/EM; not full-index evaluation",
              "encoder": "intfloat/e5-base-v2", "device": "cpu", "fixture_documents": len(documents),
              "bamboogle_records": len(rows), "actions": ["search", "answer"],
              "http_service": "real FastAPI/uvicorn loopback request",
              "reward": result.reward, "terminal": result.terminated, "policy_evaluation": False}
    write_json(args.output, record)
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
