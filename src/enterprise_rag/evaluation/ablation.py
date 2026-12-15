"""Reproducible retrieval × evidence-gate ablation on the frozen 30-question dev set.

The offline backend is a contract fixture, not an estimate of model quality.
No command in this module accepts a holdout or arbitrary dataset path.
"""

from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import csv
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
from math import floor, isfinite
from pathlib import Path
import platform
from random import Random
import re
import subprocess
from time import perf_counter
from typing import Protocol
from unicodedata import normalize
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[3]
DATASET = ROOT / "data/course_rag/evaluation/v0.4.0"
RETRIEVALS = ("vector", "bm25", "hybrid", "hybrid_rerank")
REVIEWS = ("off", "gate")
FINAL_K, REVIEW_K, BRANCH_K = 5, 10, 20
SEED = 42
OFFLINE_NOTICE = "框架验证，非真实效果"
REASONS = {
    "no_candidates": "no_answer", "no_draft": "no_answer", "missing_citations": "no_answer",
    "unsupported_claims": "no_answer", "contradictory_evidence": "conflict",
    "expired_evidence": "expired", "incomplete_answer": "partial",
}


class AblationError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")


def digest(value) -> str:
    return sha256(canonical(value)).hexdigest()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def load_development() -> tuple[dict, list[dict], dict[str, bytes]]:
    """Only open the original all-development dataset; never read expanded questions."""
    manifest_raw = (DATASET / "manifest.json").read_bytes()
    questions_raw = (DATASET / "questions.jsonl").read_bytes()
    manifest = json.loads(manifest_raw)
    questions = [json.loads(line) for line in questions_raw.splitlines() if line.strip()]
    if (manifest["version"] != "course-rag-v0.4.0" or len(questions) != 30
            or any(q.get("split") != "development" for q in questions)
            or len({q["id"] for q in questions}) != 30):
        raise ValueError("Requires the frozen v0.4.0, 30-question development-only dataset")
    documents = {}
    for entry in manifest["documents"]:
        path = (DATASET / entry["path"]).resolve()
        if not path.is_relative_to(DATASET.resolve()):
            raise ValueError("Source must stay inside the development dataset")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"Source hash mismatch: {entry['id']}")
        documents[entry["id"]] = raw
    return {
        "manifest": manifest,
        "sha256": sha256(manifest_raw + b"\0" + questions_raw).hexdigest(),
        "path": DATASET.relative_to(ROOT).as_posix(),
    }, questions, documents


class Backend(Protocol):
    metadata: dict

    def retrieve(self, question: str, retrieval: str) -> dict: ...
    def generate(self, question: str, candidates: list[dict]) -> dict: ...
    def review(self, question: str, answer: dict, candidates: list[dict]) -> dict: ...
    def close(self) -> None: ...


def _error_code(error: Exception) -> str:
    # Never persist exception messages, URLs, provider responses, or credentials.
    code = getattr(error, "code", None)
    return code if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,64}", code) else "backend_error"


def run_samples(backend: Backend, questions: list[dict], retrievals: list[str], reviews: list[str],
                *, seed: int = SEED, repeats: int = 1):
    """Each retrieval shares its exact draft between off/gate. Labels never enter the backend."""
    rng = Random(seed)
    for repeat in range(repeats):
        shuffled = list(questions)
        rng.shuffle(shuffled)
        for question in shuffled:
            order = list(retrievals)
            rng.shuffle(order)
            for retrieval in order:
                phases, search, draft = {}, None, None

                def timed(name, action):
                    start = perf_counter()
                    try:
                        return action()
                    finally:
                        phases[name] = (perf_counter() - start) * 1000

                def row(review, answer, error=None):
                    return {
                        "variant": f"{retrieval}/{review}", "retrieval": retrieval, "review": review,
                        "repeat": repeat, "question": question,
                        "status": answer["answer_status"] if answer else "error", "answer": answer,
                        "draft": draft, "draft_sha256": digest(draft) if draft is not None else None,
                        "search": search, "error_code": error,
                        "phases_ms": dict(phases), "latency_ms": sum(phases.values()),
                    }

                try:
                    search = timed("retrieval", lambda: backend.retrieve(question["question"], retrieval))
                    draft = timed("generation_binding", lambda: backend.generate(
                        question["question"], search["candidates"]))
                except Exception as error:
                    for review in reviews:
                        yield row(review, None, _error_code(error))
                    continue
                if "off" in reviews:
                    yield row("off", draft)
                if "gate" in reviews:
                    try:
                        answer = timed("review_policy", lambda: backend.review(
                            question["question"], deepcopy(draft), search["review_candidates"]))
                        yield row("gate", answer)
                    except Exception as error:
                        yield row("gate", None, _error_code(error))


def _normalized(text: str) -> str:
    return re.sub(r"\s+", " ", normalize("NFKC", text).casefold()).strip()


def _matches(fact: dict, text: str) -> bool:
    return all(re.search(p, text) for p in fact["patterns"]) and not any(
        re.search(p, text) for p in fact.get("forbidden", []))


def score(row: dict) -> dict:
    """Same answer/refusal rules as evaluation.scoring; no model judge sees gold labels."""
    question, answer = row["question"], row["answer"]
    refused = row["status"] == "insufficient_evidence"
    reason = answer.get("refusal_reason") if refused and answer else None
    predicted = REASONS.get(reason, reason) or row["status"]
    correct = None
    if question["answerable"]:
        text = _normalized(answer["answer"]) if answer else ""
        correct = (row["status"] == "answered"
                   and all(_matches(fact, text) for fact in question["facts"])
                   and all(any(_matches(fact, _normalized(claim["text"])) for fact in question["facts"])
                           for claim in (answer or {}).get("claims", [])))
    return {
        "answer_accuracy": correct,
        "correct_refusal": refused and reason != "review_unavailable" if not question["answerable"] else None,
        "refusal_reason_accuracy": predicted == question["expected_refusal"] if not question["answerable"] else None,
    }


def ratio(values) -> dict:
    present = [v for v in values if v is not None]
    return {"numerator": sum(present), "denominator": len(present),
            "value": sum(present) / len(present) if present else None}


def percentile(values: list[float], p: float) -> float | None:
    ordered = sorted(values)
    if not ordered:
        return None
    position = p * (len(ordered) - 1)
    left = floor(position)
    return ordered[left] + (position - left) * (ordered[min(left + 1, len(ordered) - 1)] - ordered[left])


def aggregate(config: dict, rows: list[dict]) -> dict:
    expected = {(v, q, r) for v in config["variants"] for q in config["question_ids"]
                for r in range(config["repeats"])}
    keys = [(r["variant"], r["question"]["id"], r["repeat"]) for r in rows]
    if len(keys) != len(set(keys)) or set(keys) != expected:
        raise ValueError("Incomplete, duplicate, or unexpected sample results")
    for row in rows:
        if (row["variant"] != f"{row['retrieval']}/{row['review']}"
                or row["question"].get("split") != "development"
                or digest(row["question"]) != config["question_sha256"][row["question"]["id"]]
                or row["status"] not in {"answered", "insufficient_evidence", "error"}
                or (row["status"] == "error") != (row["answer"] is None)
                or (row["answer"] is not None and row["answer"].get("answer_status") != row["status"])
                or not isfinite(row["latency_ms"]) or row["latency_ms"] < 0
                or row["latency_ms"] != sum(row["phases_ms"].values())
                or any(not isfinite(v) or v < 0 for v in row["phases_ms"].values())
                or row["draft_sha256"] != (digest(row["draft"]) if row["draft"] is not None else None)):
            raise ValueError("Invalid sample provenance, status, draft, or timing")
    paired = {}
    for row in rows:
        key = (row["retrieval"], row["question"]["id"], row["repeat"])
        shared = (row["draft_sha256"], digest(row["search"]),
                  {k: v for k, v in row["phases_ms"].items() if k != "review_policy"})
        if key in paired and paired[key] != shared:
            raise ValueError("Off/gate samples did not share upstream work")
        paired[key] = shared
    groups = {}
    for variant in config["variants"]:
        samples = [r for r in rows if r["variant"] == variant]
        scores = [score(r) for r in samples]
        times = [r["latency_ms"] for r in samples]
        groups[variant] = {
            "samples": len(samples), "errors": sum(r["status"] == "error" for r in samples),
            "review_faults": sum((r["answer"] or {}).get("refusal_reason") == "review_unavailable"
                                 or bool(((r["answer"] or {}).get("verification") or {}).get("review_error"))
                                 for r in samples),
            **{key: ratio(s[key] for s in scores) for key in
               ("answer_accuracy", "correct_refusal", "refusal_reason_accuracy")},
            "latency_ms": {"n": len(times), "p50": percentile(times, .5), "p95": percentile(times, .95)},
            "strategies": dict(Counter(r["search"]["strategy"] for r in samples if r["search"])),
            "error_codes": dict(Counter(r["error_code"] for r in samples if r["error_code"])),
        }
    return {"schema_version": 1, "scoring_version": "course-v0.4.0-answer-refusal",
            "notice": config["notice"], "groups": groups}


def _display(metric: dict) -> str:
    return (f"{metric['value']:.2%} ({metric['numerator']}/{metric['denominator']})"
            if metric["value"] is not None else "NA (0/0)")


def summarize(directory: Path) -> dict:
    config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (directory / "samples.jsonl").read_text(encoding="utf-8").splitlines() if line]
    metrics = aggregate(config, rows)
    write_json(directory / "metrics.json", metrics)
    columns = ["variant", "answer_accuracy", "correct_refusal", "refusal_reason_accuracy", "p50_ms", "p95_ms",
               "errors", "review_faults"]
    report = ["# RAG 消融运行", "", config["notice"], "",
              f"运行 `{config['run_id']}`；每组 {len(config['question_ids'])} 题 × {config['repeats']} 次。", "",
              "| 组（检索/审阅） | 可答准确率 | 拒答准确率 | 拒答原因准确率 | p50 ms | p95 ms | 错误 | 审阅故障 |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    with (directory / "summary.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        for variant, values in metrics["groups"].items():
            cells = [variant, *(_display(values[key]) for key in columns[1:4]),
                     *(f"{values['latency_ms'][key]:.3f}" for key in ("p50", "p95")),
                     values["errors"], values["review_faults"]]
            writer.writerow(cells)
            report.append("| " + " | ".join(map(str, cells)) + " |")
    report += ["", "可答题、应拒答题分别作为分母；模型/审阅错误计失败，review_unavailable 不计正确拒答。",
               "延迟包含失败请求；线性插值分位数，与既有 CourseRAG scorer 一致。backend 构造与入库不计入问答延迟；首次检索包含 Jieba/BGE 懒加载。",
               "off/gate 共享检索和草稿，gate 增加实测审阅与策略耗时；不可将两组耗时相加当作总成本。"]
    (directory / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    return metrics


def _git(*args: str) -> str | None:
    process = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)
    return process.stdout.strip() if process.returncode == 0 else None


def _runtime() -> dict:
    packages = {}
    for name in ("pydantic", "pypdf", "bm25s", "jieba", "onnxruntime", "psycopg", "pgvector"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    return {"python": platform.python_version(), "platform": platform.platform(), "packages": packages}


def run(args) -> int:
    dataset, questions, documents = load_development()
    run_id = args.run_id or f"ablation-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}"
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", run_id):
        raise ValueError("Invalid run ID")
    output = args.output.resolve()
    if not output.is_relative_to(ROOT) or output == ROOT:
        raise ValueError("Output must be a directory inside the repository")
    destination = output / run_id
    if destination.exists():
        raise ValueError("Run directory already exists; use a fresh run ID")
    if args.backend == "offline":
        from .ablation_offline import OfflineBackend
        backend = OfflineBackend(dataset, documents)
        backend.validate_gold(questions)
    else:
        from .ablation_live import LiveBackend
        backend = LiveBackend(args.retrievals)
    try:
        config = {
            "schema_version": 1, "run_id": run_id, "created_at": datetime.now(timezone.utc).isoformat(),
            "backend": args.backend, "notice": OFFLINE_NOTICE if args.backend == "offline" else "真实模型开发集运行；仍非盲测结论",
            "dataset": dataset, "split": "development", "question_ids": [q["id"] for q in questions],
            "question_sha256": {q["id"]: digest(q) for q in questions},
            "variants": [f"{r}/{v}" for r in args.retrievals for v in args.reviews],
            "repeats": args.repeats, "seed": args.seed, "backend_details": backend.metadata,
            "git_sha": _git("rev-parse", "HEAD"), "dirty_tracked": bool(_git("status", "--porcelain", "-uno")),
            "uv_lock_sha256": sha256((ROOT / "uv.lock").read_bytes()).hexdigest(), "runtime": _runtime(),
            "source_sha256": {path.relative_to(ROOT).as_posix(): sha256(path.read_bytes()).hexdigest()
                              for path in sorted((ROOT / "src/enterprise_rag").rglob("*.py"))},
            "timing": "Sequential seeded order; cold process; off/gate share retrieval and draft; backend construction/ingestion excluded; first retrieval includes Jieba/BGE lazy loading",
            "latency_percentile": "linear interpolation at p*(n-1), includes errors",
        }
        destination.mkdir(parents=True, exist_ok=False)
        write_json(destination / "config.json", config)
        with (destination / "samples.jsonl").open("w", encoding="utf-8") as stream:
            for row in run_samples(backend, questions, args.retrievals, args.reviews,
                                   seed=args.seed, repeats=args.repeats):
                stream.write(canonical(row).decode() + "\n")
                stream.flush()
        metrics = summarize(destination)
        write_json(destination / "artifacts.json", {name: {
            "bytes": (destination / name).stat().st_size,
            "sha256": sha256((destination / name).read_bytes()).hexdigest(),
        } for name in ("config.json", "samples.jsonl", "metrics.json", "summary.csv", "report.md")})
        print((destination / "report.md").read_text(encoding="utf-8"))
        print(f"Artifacts: {destination.relative_to(ROOT)}")
        return int(any(g["errors"] or g["review_faults"] for g in metrics["groups"].values()))
    finally:
        backend.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    experiment = commands.add_parser("run")
    experiment.add_argument("--backend", choices=("offline", "live"), default="offline")
    experiment.add_argument("--split", choices=("development",), default="development")
    experiment.add_argument("--retrievals", nargs="+", choices=RETRIEVALS, default=list(RETRIEVALS))
    experiment.add_argument("--reviews", nargs="+", choices=REVIEWS, default=list(REVIEWS))
    experiment.add_argument("--repeats", type=int, choices=range(1, 21), default=1)
    experiment.add_argument("--seed", type=int, default=SEED)
    experiment.add_argument("--output", type=Path, default=ROOT / "runs")
    experiment.add_argument("--run-id")
    replay = commands.add_parser("summarize")
    replay.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "summarize":
            directory = args.directory.resolve()
            if not directory.is_relative_to(ROOT):
                raise ValueError("Run directory must stay inside the repository")
            summarize(directory)
            return 0
        if len(args.retrievals) != len(set(args.retrievals)) or len(args.reviews) != len(set(args.reviews)):
            raise ValueError("Duplicate switch values")
        return run(args)
    except Exception as error:
        # Do not print model configuration/exception details, which might contain secrets.
        parser.exit(1, f"Ablation failed ({type(error).__name__}); check dependencies and required environment variables.\n")


if __name__ == "__main__":
    raise SystemExit(main())
