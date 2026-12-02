"""A small search/answer environment using the pinned Search-R1 prompt and scorer.

This is an integration surface, not a replacement for the vendored RL framework.
"""
import ast
import importlib.util
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Dict

from .core import repository_root


@lru_cache(maxsize=1)
def upstream_functions():
    root = repository_root() / "third_party" / "search-r1"
    source = root / "scripts" / "data_process" / "qa_search_train_merge.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "make_prefix")
    namespace = {}
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), namespace)
    scorer_path = root / "verl" / "utils" / "reward_score" / "qa_em.py"
    spec = importlib.util.spec_from_file_location("arw_pinned_qa_em", scorer_path)
    scorer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scorer)
    return namespace["make_prefix"], scorer


@dataclass
class StepResult:
    observation: str
    reward: float = 0.0
    terminated: bool = False
    truncated: bool = False
    info: Dict = field(default_factory=dict)


class SearchQAEnv:
    def __init__(self, retriever, max_searches=4):
        self.retriever = retriever
        self.max_searches = max_searches
        self.finished = True

    def reset(self, sample):
        question = sample["question"].strip()
        if not question:
            raise ValueError("Empty QA question")
        if not question.endswith("?"):
            question += "?"
        answers = sample["golden_answers"]
        if isinstance(answers, str):
            answers = [answers]
        if not answers or not all(isinstance(answer, str) and answer.strip() for answer in answers):
            raise ValueError("QA sample requires nonempty golden answer aliases")
        make_prefix, self.scorer = upstream_functions()
        self.prompt = make_prefix({"question": question}, "base")
        self.answers = answers
        self.transcript = ""
        self.searches = 0
        self.finished = False
        return StepResult(self.prompt, info={"id": sample.get("id"), "searches": 0})

    def step(self, action):
        if self.finished:
            raise RuntimeError("Episode finished; reset before taking another action")
        answers = re.findall(r"<answer>(.*?)</answer>", action, re.DOTALL)
        searches = re.findall(r"<search>(.*?)</search>", action, re.DOTALL)
        if answers and searches:
            return StepResult("Emit either one search call or a final answer, not both.", info={"invalid_action": True})
        if answers:
            self.transcript += action
            # The upstream extractor expects the prompt's example plus the model answer.
            answer = self.scorer.extract_solution(self.prompt + self.transcript)
            reward = float(answer is not None and self.scorer.em_check(answer, self.answers))
            self.finished = True
            return StepResult("Episode complete.", reward, terminated=True,
                              info={"searches": self.searches, "success": bool(reward)})
        if len(searches) == 1 and searches[0].strip():
            if self.searches >= self.max_searches:
                self.finished = True
                return StepResult("Search budget exhausted.", truncated=True,
                                  info={"searches": self.searches})
            query = searches[0].strip()
            documents = self.retriever(query)
            observation = "<information>" + json.dumps(documents, ensure_ascii=False) + "</information>"
            self.transcript += action + observation
            self.searches += 1
            return StepResult(observation, info={"searches": self.searches})
        return StepResult("Expected <search>query</search> or <answer>answer</answer>.",
                          info={"invalid_action": True})


class LocalRetriever:
    def __init__(self, url="http://127.0.0.1:8000/retrieve", topk=3):
        self.url, self.topk = url, topk

    def __call__(self, query):
        import urllib.request
        payload = json.dumps({"queries": [query], "topk": self.topk, "return_scores": True}).encode()
        request = urllib.request.Request(self.url, data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=120) as response:
            result = json.load(response)
        return result["result"][0]

