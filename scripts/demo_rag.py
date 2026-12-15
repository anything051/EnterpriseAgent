#!/usr/bin/env python3
"""Replay two verified examples from the checked-in CourseRAG evaluation archive."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "docs/evaluation_runs/course-dev-20261120"
DATASET = ROOT / "data/course_rag/evaluation/v0.3.0"
REQUIRED = {"config.json", "samples.jsonl", "metrics.json", "report.md", "failures.md"}


class DemoError(Exception):
    pass


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise DemoError(f"cannot read {path.relative_to(ROOT)}: {error}") from error
    if not isinstance(value, dict):
        raise DemoError(f"expected JSON object in {path.relative_to(ROOT)}")
    return value


def verify_archive() -> int:
    manifest = read_json(RUN / "artifacts.json")
    files = manifest.get("files")
    if manifest.get("run_id") != RUN.name or not isinstance(files, dict) or not REQUIRED <= files.keys():
        raise DemoError("archive manifest is incomplete or has the wrong run ID")
    for name, expected in sorted(files.items()):
        if Path(name).name != name or not isinstance(expected, dict):
            raise DemoError(f"invalid archive entry: {name!r}")
        path = RUN / name
        if path.is_symlink():
            raise DemoError(f"archive file must not be a symlink: {name}")
        try:
            data = path.read_bytes()
        except OSError as error:
            raise DemoError(f"cannot read archived file {name}: {error}") from error
        if len(data) != expected.get("bytes") or digest(data) != expected.get("sha256"):
            raise DemoError(f"archive integrity check failed: {name}")
    return len(files)


def read_rows() -> dict[tuple[str, str], dict]:
    rows = {}
    try:
        lines = (RUN / "samples.jsonl").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as error:
        raise DemoError(f"cannot read sample rows: {error}") from error
    for line_number, line in enumerate(lines, 1):
        try:
            row = json.loads(line)
            key = (row["group"], row["question"]["id"])
        except (json.JSONDecodeError, KeyError, TypeError) as error:
            raise DemoError(f"invalid sample row at line {line_number}") from error
        if not all(isinstance(part, str) for part in key) or key in rows:
            raise DemoError(f"invalid or duplicate sample key at line {line_number}")
        rows[key] = row
    return rows


def source_slice(evidence: dict, row: dict) -> tuple[str, str, dict]:
    config = read_json(RUN / "config.json")
    dataset = read_json(DATASET / "manifest.json")
    if config.get("dataset", {}).get("version") != dataset.get("version"):
        raise DemoError("source dataset version differs from archived configuration")
    locator = evidence.get("locator")
    ranked = next((item for item in row.get("ranked", [])
                   if item.get("id") == evidence.get("evidence_id")), None)
    span = ranked.get("span") if isinstance(ranked, dict) else None
    if not isinstance(locator, dict) or not isinstance(span, dict):
        raise DemoError("archived evidence has no ranked source locator")
    document = next((item for item in dataset.get("documents", [])
                     if item.get("id") == span.get("document")), None)
    if document not in config.get("dataset", {}).get("documents", []):
        raise DemoError("source document is missing from archived config")
    relative = Path(document["path"])
    path = (DATASET / relative).resolve()
    if relative.is_absolute() or ".." in relative.parts or not path.is_relative_to(DATASET.resolve()):
        raise DemoError("unsafe source path in dataset manifest")
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeError) as error:
        raise DemoError(f"cannot read source document {relative}: {error}") from error
    source_hash = digest(raw)
    if source_hash != document.get("sha256"):
        raise DemoError(f"source document hash mismatch: {relative}")
    start_line, end_line = locator.get("start_line"), locator.get("end_line")
    start, end = locator.get("start"), locator.get("end")
    if not all(type(value) is int for value in (start_line, end_line, start, end)):
        raise DemoError("archived locator has invalid offsets")
    lines = text.splitlines()
    if start_line < 1 or end_line < start_line or end_line > len(lines):
        raise DemoError("archived line locator is outside the source document")
    unit = "\n".join(lines[start_line - 1:end_line])
    content = evidence.get("content")
    if (not 0 <= start < end <= len(unit) or start != span.get("start") or end != span.get("end")
            or unit[start:end] != content or digest(content.encode("utf-8")) != evidence.get("content_hash")):
        raise DemoError("archived evidence does not match its source slice")
    quote = row["answer"]["citations"][0].get("quote_span")
    if quote is not None and (unit[quote["start"]:quote["end"]] != quote.get("excerpt")):
        raise DemoError("citation quote does not match the source")
    return unit[start:end], source_hash, locator | {"document": span["document"], "unit": span["unit"]}


def main() -> int:
    try:
        verified = verify_archive()
        rows = read_rows()
        answered = rows.get(("D", "os-lru"))
        refused = rows.get(("D", "neg-unknown"))
        if answered is None or refused is None:
            raise DemoError("required archived examples are missing")
        answer = answered.get("answer")
        refusal = refused.get("answer")
        if not isinstance(answer, dict) or answer.get("answer_status") != "answered":
            raise DemoError("D/os-lru is not an answered sample")
        evidence, = answer.get("evidence", [])
        citation, = answer.get("citations", [])
        if citation.get("evidence_id") != evidence.get("evidence_id"):
            raise DemoError("citation is not bound to the archived evidence")
        excerpt, source_hash, loc = source_slice(evidence, answered)
        if not isinstance(refusal, dict) or refusal.get("answer_status") != "insufficient_evidence":
            raise DemoError("D/neg-unknown is not a refusal sample")
        print("CourseRAG offline archive replay (no API, model, or database calls)")
        print(f"Run: {RUN.name} | verified archived files: {verified}")
        print(f"Dataset: {DATASET.relative_to(ROOT)}/ (source SHA-256 verified)")
        print()
        print("[D / os-lru]")
        print(f"Q: {answered['question']['question']}")
        print(f"A: {answer['answer']}")
        print(f"Citation: {loc['document']} / {loc['unit']} / lines {loc['start_line']}–{loc['end_line']} ({citation['support_status']})")
        print(f"Source slice: {excerpt}")
        print(f"Evidence content SHA-256: {evidence['content_hash']} (verified)")
        print(f"Source document SHA-256: {source_hash} (verified)")
        print()
        print("[D / neg-unknown]")
        print(f"Q: {refused['question']['question']}")
        print(f"A: {refusal['answer']}")
        print(f"Status: {refusal['answer_status']} | refusal reason: {refusal['refusal_reason']}")
        print()
        print("Replay only: these are archived 2026-11-20 evaluation outputs, not a current live inference.")
        return 0
    except (DemoError, KeyError, TypeError, ValueError) as error:
        print(f"Offline demo failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
