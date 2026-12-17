"""Explicit surrogate ranking and existing test-fixture behavior, without services.

Uses the actual project Markdown parser/chunker. BM25 here is a small reference
formula with character tokens, NOT BM25S/jieba; vector/rerank are mock contracts.
"""

from collections import Counter
from hashlib import sha256
from math import log
import re
from unicodedata import normalize

from enterprise_rag.core.documents import PARSER_PROFILE_ID, chunk_units, parse_document

from .ablation import BRANCH_K, FINAL_K, REVIEW_K


def tokens(text: str) -> list[str]:
    return re.findall(r"[\u3400-\u9fff]|[a-z0-9]+", normalize("NFKC", text).casefold())


def vector(text: str) -> list[float]:
    # Same three-dimensional fixture as tests/conftest.py::TestEmbedding.
    return [0., 1., 0.] if "保护区" in text else [0., 0., 1.] if "页面置换" in text else [1., 0., 0.]


class OfflineBackend:
    def __init__(self, dataset: dict, documents: dict[str, bytes]):
        self.passages = []
        self.units = {}
        for entry in dataset["manifest"]["documents"]:
            parsed = parse_document(entry["path"].rsplit("/", 1)[-1], documents[entry["id"]])
            self.units[entry["id"]] = {u.key: u.text for u in parsed.units}
            for chunk in chunk_units(parsed.units, 450):
                stable = f"{entry['id']}:{chunk.unit_key}:{chunk.start}:{chunk.end}"
                self.passages.append({"id": sha256(stable.encode()).hexdigest(), "content": chunk.text,
                                      "document": entry["id"], "unit": chunk.unit_key,
                                      "start": chunk.start, "end": chunk.end})
        self.passages.sort(key=lambda p: p["id"])
        self.counts = [Counter(tokens(p["content"])) for p in self.passages]
        self.lengths = [sum(count.values()) for count in self.counts]
        self.average = sum(self.lengths) / len(self.lengths)
        self.frequencies = Counter(term for count in self.counts for term in count)
        self.metadata = {
            "kind": "contract_fixture", "generation": "tests/conftest.py::GroundedChat (first candidate; 火星 => empty)",
            "review": "tests/integration/test_evaluation_runner.py::CountingChat (always unsupported; complete)",
            "vector": "tests/conftest.py::TestEmbedding, 3D fixed word rules; in-memory dot product",
            "lexical": "reference BM25, single Han character/ASCII tokens; NOT BM25S or jieba",
            "bm25": {"k1": 1.5, "b": .75}, "rerank": "mock token-set intersection, NOT BGE",
            "rrf_constant": 60, "chunk_chars": 450, "generation_k": FINAL_K, "review_k": REVIEW_K,
            "branch_k": BRANCH_K, "chunks": len(self.passages), "parser_runtime": PARSER_PROFILE_ID,
            "parser_manifest": dataset["manifest"]["parser_profile"],
            "parser_note": "Markdown-only; parser profile may differ due to installed pypdf version; no PDF evaluated",
        }

    def validate_gold(self, questions):
        for q in questions:
            for fact in q["facts"]:
                for bundle in fact["bundles"]:
                    for span in bundle:
                        text = self.units.get(span["document"], {}).get(span["unit"], "")
                        if (not 0 <= span["start"] < span["end"] <= len(text) or not span.get("quote")
                                or text[span["start"]:span["end"]] != span["quote"]):
                            raise ValueError("Development gold span mismatch")

    def _lexical(self, question):
        query = tokens(question)
        scores = []
        for i, count in enumerate(self.counts):
            value = 0.
            for term in query:
                tf, df = count[term], self.frequencies[term]
                idf = log(1 + (len(self.passages) - df + .5) / (df + .5))
                value += idf * tf * 2.5 / (tf + 1.5 * (.25 + .75 * self.lengths[i] / self.average))
            if value > 0:
                scores.append((i, value))
        return [i for i, _ in sorted(scores, key=lambda pair: (-pair[1], self.passages[pair[0]]["id"]))[:BRANCH_K]]

    def retrieve(self, question, retrieval):
        dense, lexical = [], []
        if retrieval != "bm25":
            query = vector(question)
            dense = sorted(range(len(self.passages)), key=lambda i: (
                -sum(a * b for a, b in zip(query, vector(self.passages[i]["content"]))), self.passages[i]["id"]))
            dense = dense[:BRANCH_K]
        if retrieval != "vector":
            lexical = self._lexical(question)
        ranked = dense if retrieval == "vector" else lexical
        if retrieval.startswith("hybrid"):
            fused = Counter()
            for branch in (dense, lexical):
                for rank, i in enumerate(branch, 1):
                    fused[i] += 1 / (60 + rank)
            ranked = sorted(fused, key=lambda i: (-fused[i], self.passages[i]["id"]))[:BRANCH_K]
        if retrieval == "hybrid_rerank":
            query_tokens = set(tokens(question))
            ranked = sorted(ranked, key=lambda i: -len(query_tokens & set(self.counts[i])))
        return {"candidates": [self.passages[i] for i in ranked[:FINAL_K]],
                "review_candidates": [self.passages[i] for i in ranked[:REVIEW_K]],
                "strategy": f"mock_{retrieval}", "vector_ids": [self.passages[i]["id"] for i in dense],
                "lexical_ids": [self.passages[i]["id"] for i in lexical],
                "query_embedding_calls": int(retrieval != "bm25")}

    def generate(self, question, candidates):
        if not candidates or "火星" in question:
            return {"answer_status": "insufficient_evidence", "answer": "证据不足。", "claims": [],
                    "refusal_reason": "no_candidates" if not candidates else "no_draft"}
        first = candidates[0]
        return {"answer_status": "answered", "answer": first["content"],
                "claims": [{"text": first["content"], "evidence_ids": [first["id"]]}], "refusal_reason": None}

    def review(self, question, answer, candidates):
        if answer["answer_status"] != "answered":
            return answer
        return {"answer_status": "insufficient_evidence", "answer": "替身审阅器固定判不支持。",
                "claims": [], "refusal_reason": "unsupported_claims"}

    def close(self):
        pass
