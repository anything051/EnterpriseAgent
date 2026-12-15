"""Offline integrity checks for the CourseRAG 150-question dataset."""

from collections import Counter
import argparse
from hashlib import sha256
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEGACY = ROOT.parent / "v0.4.0"
REPO = ROOT.parents[3]
sys.path.insert(0, str(REPO / "src"))
RUNTIME_PARSER_PROFILE: str | None = None
NOTICE = "锁定测试集：禁止用于调参/改提示词/选阈值"
CLASS_COUNTS = Counter(answerable=80, no_basis=25, expired=20, conflict=15, cross_document=10)
SPLIT_COUNTS = {
    "development": Counter(answerable=64, no_basis=20, expired=16, conflict=12, cross_document=8),
    "holdout": Counter(answerable=16, no_basis=5, expired=4, conflict=3, cross_document=2),
}
REQUIRED_FILES = ("manifest.json", "questions.jsonl", "development.jsonl", "holdout.jsonl",
                  "annotations.jsonl", "holdout_specs.json")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def normalized(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text).casefold()).strip()


def parsed_units(path: Path) -> dict[str, str]:
    """Call the project's actual parser; this checks its Markdown unit boundaries."""
    global RUNTIME_PARSER_PROFILE
    from enterprise_rag.core.documents import parse_document
    from enterprise_rag.core.documents import PARSER_PROFILE_ID

    RUNTIME_PARSER_PROFILE = PARSER_PROFILE_ID
    parsed = parse_document(path.name, path.read_bytes())
    return {unit.key: unit.text for unit in parsed.units}


def validate() -> dict:
    errors: list[str] = []
    manifest_path = ROOT / "manifest.json"
    manifest_raw = manifest_path.read_bytes()
    manifest = json.loads(manifest_raw)
    if manifest.get("version") != "course-rag-v0.4.1":
        errors.append("manifest version mismatch")
    if "合成" not in manifest.get("label_provenance", ""):
        errors.append("manifest must declare synthetic data")
    doc_units: dict[str, dict[str, str]] = {}
    doc_hashes: dict[str, str] = {}
    fact_span_checks = 0
    annotation_span_checks = 0
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for entry in manifest.get("documents", []):
        doc_id, relpath = entry.get("id"), entry.get("path")
        if doc_id in seen_ids or Path(relpath).name in seen_names:
            errors.append(f"duplicate document entry: {doc_id}")
            continue
        seen_ids.add(doc_id)
        seen_names.add(Path(relpath).name)
        path = (ROOT / relpath).resolve()
        if not path.is_relative_to(ROOT.resolve()) or not path.is_file():
            errors.append(f"invalid or missing source path: {doc_id}")
            continue
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        doc_hashes[relpath] = digest
        if digest != entry.get("sha256"):
            errors.append(f"source hash mismatch: {doc_id}")
            continue
        try:
            doc_units[doc_id] = parsed_units(path)
        except Exception as error:  # Validation report captures the concrete parser failure.
            errors.append(f"source parse failed {doc_id}: {type(error).__name__}: {error}")
    manifest_paths = {entry.get("path") for entry in manifest.get("documents", [])}
    corpus_paths = {path.relative_to(ROOT).as_posix() for path in (ROOT / "corpus").rglob("*.md")}
    if corpus_paths != manifest_paths:
        errors.append(f"corpus/manifest path mismatch: unlisted={sorted(corpus_paths-manifest_paths)} "
                      f"missing={sorted(manifest_paths-corpus_paths)}")
    if len(manifest.get("documents", [])) != 36:
        errors.append(f"expected 36 manifest documents, got {len(manifest.get('documents', []))}")
    for doc_id, units in doc_units.items():
        if doc_id.startswith("syn_") and units.get("p1") != f"# 合成课程文档：{doc_id}":
            errors.append(f"synthetic source marker missing: {doc_id}")

    questions = read_jsonl(ROOT / "questions.jsonl")
    annotations_rows = read_jsonl(ROOT / "annotations.jsonl")
    annotations = {row.get("id"): row for row in annotations_rows}
    if len(questions) != 150 or len(annotations_rows) != 150 or len(annotations) != 150:
        errors.append(f"expected 150 unique questions/annotations, got {len(questions)}/{len(annotations_rows)}/{len(annotations)}")
    if (ROOT / "questions.jsonl").read_bytes()[:(LEGACY / "questions.jsonl").stat().st_size] != (LEGACY / "questions.jsonl").read_bytes():
        errors.append("legacy v0.4.0 question bytes are not an unchanged prefix")
    legacy_manifest = read_json(LEGACY / "manifest.json")
    current_entries = {item["id"]: item for item in manifest.get("documents", [])}
    for entry in legacy_manifest["documents"]:
        old_raw = (LEGACY / entry["path"]).read_bytes()
        new_entry = current_entries.get(entry["id"])
        if new_entry is None or (ROOT / new_entry["path"]).read_bytes() != old_raw:
            errors.append(f"legacy source changed: {entry['id']}")

    ids: set[str] = set()
    texts: dict[str, str] = {}
    class_counts: Counter = Counter()
    split_counts: dict[str, Counter] = {"development": Counter(), "holdout": Counter()}
    holdout_doc_ids: set[str] = set()
    development_doc_ids: set[str] = set()
    for question in questions:
        qid = question.get("id")
        if qid in ids:
            errors.append(f"duplicate question id: {qid}")
        ids.add(qid)
        text = question.get("question", "")
        text_key = normalized(text)
        if text_key in texts:
            errors.append(f"duplicate question text: {qid} and {texts[text_key]}")
        texts[text_key] = qid
        annotation = annotations.get(qid)
        if annotation is None:
            errors.append(f"missing annotation: {qid}")
            continue
        split = question.get("split")
        category = annotation.get("category")
        if annotation.get("split") != split:
            errors.append(f"split annotation mismatch: {qid}")
        class_counts[category] += 1
        if split in split_counts:
            split_counts[split][category] += 1
        else:
            errors.append(f"invalid split: {qid}")
        refusal = question.get("expected_refusal")
        answerable = question.get("answerable")
        if answerable:
            if refusal is not None or not question.get("gold_answer") or not question.get("facts"):
                errors.append(f"invalid answerable labels: {qid}")
            if not annotation.get("gold_answer_points"):
                errors.append(f"missing answer points: {qid}")
        elif refusal not in {"no_answer", "expired", "conflict", "partial"} or question.get("facts"):
            errors.append(f"invalid refusal labels: {qid}")
        if annotation.get("expected_behavior") != ("answer" if answerable else f"refuse:{refusal}"):
            errors.append(f"expected behavior mismatch: {qid}")
        if not question.get("tags"):
            errors.append(f"missing question tags: {qid}")
        if not annotation.get("evidence"):
            errors.append(f"missing source coordinate annotations: {qid}")
        if not answerable and not annotation.get("refusal_basis"):
            errors.append(f"missing refusal basis: {qid}")

        seen_fact_ids: set[str] = set()
        for fact in question.get("facts", []):
            if fact.get("id") in seen_fact_ids:
                errors.append(f"duplicate fact id: {qid}/{fact.get('id')}")
            seen_fact_ids.add(fact.get("id"))
            answer = normalized(question["gold_answer"])
            for pattern in fact.get("patterns", []):
                try:
                    if not re.search(pattern, answer):
                        errors.append(f"gold does not satisfy pattern: {qid}/{pattern}")
                except re.error as error:
                    errors.append(f"invalid regex: {qid}: {error}")
            for pattern in fact.get("forbidden", []):
                if re.search(pattern, answer):
                    errors.append(f"gold matches forbidden pattern: {qid}/{pattern}")
            for bundle in fact.get("bundles", []):
                if not bundle:
                    errors.append(f"empty gold bundle: {qid}/{fact.get('id')}")
                for span in bundle:
                    fact_span_checks += 1
                    if not validate_span(qid, span, doc_units, errors):
                        continue
        source_docs = set()
        for span in annotation.get("evidence", []):
            annotation_span_checks += 1
            source_docs.add(span.get("document"))
            validate_span(qid, span, doc_units, errors, require_role=True)
        if split == "holdout":
            if not all((doc or "").startswith("syn_holdout_") for doc in source_docs):
                errors.append(f"holdout contains non-isolated corpus source: {qid}")
            holdout_doc_ids.update(source_docs)
        elif split == "development":
            development_doc_ids.update(source_docs)
        if category == "conflict" and len(annotation.get("evidence", [])) < 2:
            errors.append(f"conflict requires two source spans: {qid}")
        if category == "cross_document" and len(source_docs) < 2:
            errors.append(f"cross-document question requires two documents: {qid}")
    if class_counts != CLASS_COUNTS:
        errors.append(f"class counts mismatch: {dict(class_counts)}")
    for split, expected in SPLIT_COUNTS.items():
        if split_counts[split] != expected:
            errors.append(f"{split} class counts mismatch: {dict(split_counts[split])}")
    if holdout_doc_ids & development_doc_ids:
        errors.append(f"source document shared across splits: {sorted(holdout_doc_ids & development_doc_ids)}")

    development = read_jsonl(ROOT / "development.jsonl")
    if [row.get("id") for row in development] != [q["id"] for q in questions if q["split"] == "development"]:
        errors.append("development.jsonl differs from canonical development subset")
    holdout_lines = (ROOT / "holdout.jsonl").read_text(encoding="utf-8").splitlines()
    try:
        header = json.loads(holdout_lines[0])
        holdout = [json.loads(line) for line in holdout_lines[1:] if line.strip()]
        if header.get("notice") != NOTICE or header.get("count") != 30:
            errors.append("holdout lock header text/count mismatch")
        if [row.get("id") for row in holdout] != [q["id"] for q in questions if q["split"] == "holdout"]:
            errors.append("holdout.jsonl differs from canonical holdout subset")
    except (IndexError, json.JSONDecodeError) as error:
        errors.append(f"holdout file malformed: {error}")
        holdout = []

    actual_payload = {
        path.relative_to(ROOT).as_posix(): sha256(path.read_bytes()).hexdigest()
        for path in ROOT.rglob("*") if path.is_file() and "__pycache__" not in path.parts
        and path.suffix not in {".pyc", ".pyo"} and path.name not in
        {"build_eval150.py", "verify_eval150.py", "holdout_specs.audit.md", "split_lock.json", "validation_report.json"}
    }
    for path in REQUIRED_FILES:
        if path not in actual_payload:
            errors.append(f"required dataset file missing: {path}")
    expected_lock = {
        "version": manifest.get("version"), "notice": NOTICE,
        "holdout_ids": [q["id"] for q in questions if q["split"] == "holdout"],
        "sha256": actual_payload,
    }
    lock_path = ROOT / "split_lock.json"
    if lock_path.exists() and read_json(lock_path) != expected_lock:
        errors.append("split lock does not match current payload or holdout IDs")
    fingerprint = sha256(manifest_raw + b"\0" + (ROOT / "questions.jsonl").read_bytes()).hexdigest()
    return {
        "ok": not errors, "errors": errors, "version": manifest.get("version"),
        "fingerprint": fingerprint, "question_count": len(questions),
        "answerable_schema_count": sum(bool(q.get("answerable")) for q in questions),
        "document_count": len(manifest.get("documents", [])),
        "source_hash_checks": len(doc_hashes), "fact_coordinate_checks": fact_span_checks,
        "annotation_coordinate_checks": annotation_span_checks,
        "manifest_parser_profile": manifest.get("parser_profile"),
        "verification_parser_profile": RUNTIME_PARSER_PROFILE,
        "strict_load_dataset": "not verified: import failed because local environment lacks bm25s; "
                               "manifest pins pypdf 7.1.1 while installed runtime is pypdf 6.11.0",
        "class_counts": dict(class_counts), "split_class_counts": {k: dict(v) for k, v in split_counts.items()},
        "split_counts": dict(Counter(q.get("split") for q in questions)),
        "holdout_source_docs": len(holdout_doc_ids), "development_source_docs": len(development_doc_ids),
        "payload_sha256": actual_payload,
    }


def validate_span(qid: str, span: dict, doc_units: dict[str, dict[str, str]], errors: list[str],
                  require_role: bool = False) -> bool:
    doc, unit, start, end, quote = (span.get("document"), span.get("unit"),
                                    span.get("start"), span.get("end"), span.get("quote"))
    text = doc_units.get(doc, {}).get(unit)
    if text is None or not isinstance(start, int) or not isinstance(end, int) or not isinstance(quote, str):
        errors.append(f"invalid evidence locator: {qid}/{doc}/{unit}")
        return False
    if start < 0 or start >= end or end > len(text) or text[start:end] != quote:
        errors.append(f"coordinate/quote mismatch: {qid}/{doc}/{unit}/{start}:{end}")
        return False
    if require_role and span.get("role") not in {"support", "refusal_basis", "conflict_source"}:
        errors.append(f"invalid annotation evidence role: {qid}/{doc}/{unit}")
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze-lock", action="store_true",
                        help="write split_lock.json once, after all data checks pass")
    args = parser.parse_args()
    result = validate()
    if args.freeze_lock:
        lock_path = ROOT / "split_lock.json"
        if lock_path.exists():
            print("split_lock.json already exists; refusing to replace it")
            return 1
        if not result["ok"]:
            print(json.dumps({"ok": False, "errors": result["errors"]}, ensure_ascii=False))
            return 1
        lock = {
            "version": result["version"], "notice": NOTICE,
            "holdout_ids": [q["id"] for q in read_jsonl(ROOT / "questions.jsonl")
                            if q["split"] == "holdout"],
            "sha256": result["payload_sha256"],
        }
        lock_path.write_text(json.dumps(lock, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                             encoding="utf-8")
        result = validate()
    output = ROOT / "validation_report.json"
    output.write_text(json.dumps({k: v for k, v in result.items() if k != "payload_sha256"},
                                 ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "payload_sha256"}, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
