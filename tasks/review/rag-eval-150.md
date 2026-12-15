# rag-eval-150 review record

Branch: `sol/rag-eval-150b` (base: `course-rag/evidence-eval-review`).

## Delivery

`data/course_rag/evaluation/v0.4.1/` contains 150 questions, 36 manifest documents, 120 development questions and 30 locked holdout questions. Mutually exclusive class counts are answerable 80, no-basis 25, expired 20, conflict 15, cross-document 10. The schema's `answerable=true` count is 90 because cross-document questions are answerable.

`holdout.jsonl` begins with `锁定测试集：禁止用于调参/改提示词/选阈值`. `split_lock.json` pins 30 ordered holdout IDs and payload hashes. The verifier reports 21 holdout source documents and 15 development source documents with no overlap. It also verifies the original 30 questions and 10 source documents remain byte-for-byte unchanged.

## Verification in this card worktree

The earlier session left the deliverables in the main clone. Under the card's explicit recovery instruction, the existing dataset directory, handoff and review record were copied into this worktree; no questions were regenerated.

```text
python data/course_rag/evaluation/v0.4.1/verify_eval150.py
{"ok": true, "errors": [], "version": "course-rag-v0.4.1", "fingerprint": "a72ef9ea9c60a665293f18a0510241a461b6c41772cafd40b647f73e6e2ef645", "question_count": 150, "answerable_schema_count": 90, "document_count": 36, "source_hash_checks": 36, "fact_coordinate_checks": 102, "annotation_coordinate_checks": 177, "class_counts": {"answerable": 80, "no_basis": 25, "conflict": 15, "expired": 20, "cross_document": 10}, "split_counts": {"development": 120, "holdout": 30}, "holdout_source_docs": 21, "development_source_docs": 15}
```

The holdout notice and JSONL counts were checked in this worktree: questions 150, development 120, holdout 30, annotations 150. `git diff --check` passed. Secret-pattern scan found no matches.

The required `uv run pytest -q` did not reach pytest because uv could not initialize `/Users/anything/.cache/uv` (`Operation not permitted`). Retrying with `UV_CACHE_DIR=/private/tmp/codex-uv-cache UV_OFFLINE=true` stopped because `pdfminer-six==20260107` is not cached and network is disabled. `python -m pytest -q` also did not run because the system Python has no pytest. The official `load_dataset` remains unverified: the recorded environment lacks `bm25s` and has pypdf 6.11.0 while the manifest pins 7.1.1. The independent verifier uses the project's Markdown parser and validates source hashes and coordinates, but does not replace the official loader or pytest.

No push or merge was performed. Commit status: pending runner collection.
