"""Create a compact, answer-free score summary from a completed A–D run."""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import shutil

from enterprise_rag.evaluation.schema import Record
from enterprise_rag.evaluation.scoring import aggregate, score


def _canonical_json(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def summarize(run_dir: Path, output_dir: Path) -> None:
    run_dir = run_dir.resolve()
    output_dir = output_dir.resolve()
    if not run_dir.is_dir() or run_dir.is_symlink():
        raise ValueError("Run input must be a regular directory")
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError("Refusing to overwrite a nonempty output directory")
    output_dir.mkdir(parents=True, exist_ok=True)

    config_path = run_dir / "config.json"
    source_path = run_dir / "samples.jsonl"
    metrics_path = run_dir / "metrics.json"
    if any(path.is_symlink() or not path.is_file() for path in (config_path, source_path, metrics_path)):
        raise ValueError("Run must contain regular config.json, samples.jsonl, and metrics.json files")

    config_bytes = config_path.read_bytes()
    source_bytes = source_path.read_bytes()
    expected_metrics_bytes = metrics_path.read_bytes()
    config = json.loads(config_bytes)
    if config.get("split") != "development" or config.get("groups") not in (["A", "B", "C", "D"], ["D"]):
        raise ValueError("Only the task's development A–D or D run is accepted")
    if len(config.get("question_ids", [])) != 120 or len(set(config["question_ids"])) != 120:
        raise ValueError("Expected 120 unique question IDs in the run configuration")

    records = [Record.model_validate_json(line) for line in source_bytes.splitlines() if line.strip()]
    expected = {(group, question_id) for group in config["groups"] for question_id in config["question_ids"]}
    seen = {(row.group, row.question.id) for row in records}
    if expected != seen or len(records) != len(expected):
        raise ValueError("Run records do not match the configured 120-question groups")
    if any(row.question.split != "development" for row in records):
        raise ValueError("A non-development record was found")

    output_dir.mkdir(parents=True, exist_ok=True)
    for name in ("config.json", "metrics.json", "report.md", "failures.md"):
        artifact = run_dir / name
        if artifact.is_symlink() or not artifact.is_file():
            raise ValueError(f"Run is missing regular {name}")
        shutil.copyfile(artifact, output_dir / name)
    scores_path = output_dir / "scored-summary.jsonl"
    with scores_path.open("x", encoding="utf-8") as stream:
        for row in records:
            summary = {
                "question_id": row.question.id,
                "split": row.question.split,
                "group": row.group,
                "answerable": row.question.answerable,
                "expected_refusal": row.question.expected_refusal,
                "status": row.status,
                "error_code": row.error_code,
                "latency_ms": row.latency_ms,
                "phases_ms": row.phases_ms,
                "strategy": row.strategy,
                "usage": {key: value.model_dump(mode="json") for key, value in row.usage.items()},
                "query_embedding_calls": row.query_embedding_calls,
                "rerank_pairs": row.rerank_pairs,
                "scores": score(row),
            }
            stream.write(json.dumps(summary, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n")

    recomputed = _canonical_json(aggregate(records))
    if recomputed != expected_metrics_bytes:
        scores_path.unlink(missing_ok=True)
        raise ValueError("Re-aggregated metrics differ from the run's archived metrics.json")

    groups = Counter(row.group for row in records)
    status = Counter(row.status for row in records)
    verification = {
        "run_id": config["run_id"],
        "split": "development",
        "rows": len(records),
        "groups": dict(sorted(groups.items())),
        "statuses": dict(sorted(status.items())),
        "source_config_sha256": sha256(config_bytes).hexdigest(),
        "source_samples_sha256": sha256(source_bytes).hexdigest(),
        "source_samples_bytes": len(source_bytes),
        "source_metrics_sha256": sha256(expected_metrics_bytes).hexdigest(),
        "reaggregated_metrics_sha256": sha256(recomputed).hexdigest(),
        "metrics_match": True,
        "summary_sha256": sha256(scores_path.read_bytes()).hexdigest(),
        "summary_bytes": scores_path.stat().st_size,
        "summary_excludes": ["question text", "gold answer", "generated answer", "source passages", "credentials"],
    }
    (output_dir / "verification.json").write_bytes(_canonical_json(verification))
    files = {}
    for path in sorted(output_dir.iterdir()):
        if path.is_file():
            content = path.read_bytes()
            files[path.name] = {"bytes": len(content), "sha256": sha256(content).hexdigest()}
    manifest = {
        "run_id": config["run_id"],
        "split": "development",
        "rows": len(records),
        "groups": dict(sorted(groups.items())),
        "archived_files": files,
        "raw_samples": {
            "archived": False,
            "bytes": len(source_bytes),
            "sha256": sha256(source_bytes).hexdigest(),
            "reason": "Source samples exceed the repository's 1 MB single-file limit and include full question/answer/source text.",
        },
    }
    (output_dir / "artifacts.json").write_bytes(_canonical_json(manifest))
    if any(path.stat().st_size >= 1_000_000 for path in output_dir.iterdir() if path.is_file()):
        raise ValueError("A generated summary artifact exceeds 1 MB")
    print(f"verified {config['run_id']}: {len(records)} development records; metrics match; "
          f"score summary {scores_path.stat().st_size} bytes")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path, help="Existing ignored runs/<run-id> directory")
    parser.add_argument("output_dir", type=Path, help="New, empty compact archive directory")
    args = parser.parse_args()
    summarize(args.run_dir, args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
