"""Local E5/FAISS service with the Search-R1 HTTP schema.

Defaults to CPU FP32 for a portable offline environment. Official Search-R1
CUDA/FP16 evaluation settings remain available in the immutable upstream tree.
"""
import argparse
from pathlib import Path
from typing import List


class E5Encoder:
    def __init__(self, model_path, device="cpu", max_length=256):
        import torch
        from transformers import AutoModel, AutoTokenizer
        self.torch, self.device, self.max_length = torch, device, max_length
        self.tokenizer = AutoTokenizer.from_pretrained(model_path, local_files_only=True)
        self.model = AutoModel.from_pretrained(model_path, local_files_only=True).to(device).eval()

    def encode(self, texts, is_query=True):
        import numpy as np
        prefix = "query: " if is_query else "passage: "
        inputs = self.tokenizer([prefix + t for t in texts], max_length=self.max_length,
                                padding=True, truncation=True, return_tensors="pt")
        inputs = {k: v.to(self.device) for k, v in inputs.items()}
        with self.torch.no_grad():
            hidden = self.model(**inputs).last_hidden_state
            hidden = hidden.masked_fill(~inputs["attention_mask"][..., None].bool(), 0.0)
            pooled = hidden.sum(1) / inputs["attention_mask"].sum(1)[..., None]
            vectors = self.torch.nn.functional.normalize(pooled, dim=-1)
        return vectors.cpu().numpy().astype(np.float32)


class DenseRetriever:
    def __init__(self, asset_root, device="cpu"):
        import datasets
        import faiss
        root = Path(asset_root)
        self.index = faiss.read_index(str(root / "runtime/search-qa/e5_Flat.index"))
        self.corpus = datasets.load_dataset("json", data_files=str(root / "runtime/search-qa/wiki-18.jsonl"),
                                           split="train", cache_dir=str(root / "runtime/search-qa/arrow-cache"))
        if self.index.ntotal != len(self.corpus):
            raise ValueError("Index and corpus document counts do not match")
        self.encoder = E5Encoder(root / "downloads/search-qa/e5-model", device=device)

    def retrieve(self, queries, topk, return_scores):
        scores, ids = self.index.search(self.encoder.encode(queries), min(topk, self.index.ntotal))
        results = []
        for row_ids, row_scores in zip(ids, scores):
            row = []
            for idx, score in zip(row_ids, row_scores):
                doc = self.corpus[int(idx)]
                row.append({"document": doc, "score": float(score)} if return_scores else doc)
            results.append(row)
        return {"result": results}


def create_app(retriever):
    from fastapi import FastAPI
    from pydantic import BaseModel, Field

    class QueryRequest(BaseModel):
        queries: List[str] = Field(min_length=1, max_length=64)
        topk: int = Field(default=3, ge=1, le=100)
        return_scores: bool = False

    app = FastAPI(title="Agentic RL local retrieval")

    @app.post("/retrieve")
    def retrieve(request: QueryRequest):
        return retriever.retrieve(request.queries, request.topk, request.return_scores)

    @app.get("/health")
    def health():
        return {"ready": True}

    return app


def main():
    import uvicorn
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    retriever = DenseRetriever(args.asset_root, device=args.device)
    uvicorn.run(create_app(retriever), host=args.host, port=args.port, workers=1)


if __name__ == "__main__":
    main()
