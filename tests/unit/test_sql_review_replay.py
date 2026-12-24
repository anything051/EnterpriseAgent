"""Tests for the offline EA-007 SQL evidence replay over archived 032 runs."""

from __future__ import annotations

from collections import Counter
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "replay_032_sql_review.py"
DATASET = ROOT / "data/enterprise_agent/evaluation/032/cases.json"
RUNS = ROOT / "docs/evaluation_runs/enterprise/032-multi-agent"


def load_replay():
    spec = importlib.util.spec_from_file_location("replay_032_sql_review", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


replay = load_replay()


@pytest.fixture(scope="module")
def report():
    return replay.analyze(DATASET, RUNS)


def _cases_by_key(report_data):
    return {(case["model"], case["case_id"]): case for case in report_data["cases"]}


def test_real_archive_aligns_44_cases_across_four_arms(report):
    assert report["dataset"]["case_count"] == 44
    assert report["dataset"]["answerable_case_count"] == 36
    assert report["dataset"]["refusal_probe_case_count"] == 8
    assert report["alignment"]["dataset_case_ids"] == [
        case["id"] for case in json.loads(DATASET.read_text(encoding="utf-8"))["cases"]
    ]

    assert report["field_audit"]["records_total"] == 176
    assert report["field_audit"]["answerable_records"] == 144
    assert report["field_audit"]["refusal_probe_records"] == 32
    for model in replay.DEFAULT_MODELS:
        model_alignment = report["alignment"]["models"][model]
        assert model_alignment["case_count"] == 44
        assert model_alignment["answerable_case_count"] == 36
        assert model_alignment["refusal_probe_case_count"] == 8
        assert model_alignment["arms"]["baseline"] == {"records": 44, "trace_linked": 0}
        assert model_alignment["arms"]["multi_agent"] == {"records": 44, "trace_linked": 44}


def test_real_archive_field_audit_separates_missing_conflict_null_and_real_empty(report):
    audit = report["field_audit"]
    assert audit["multi_agent_business_sql_records"] == 61
    assert audit["multi_agent_business_sql_replayable"] == 61
    assert audit["multi_agent_business_sql_unreplayable"] == 0
    assert audit["multi_agent_business_sql_states"] == {
        "complete": 60,
        "real_empty_rows": 1,
        "missing": 0,
        "conflict": 0,
        "null_not_recorded": 0,
    }
    assert audit["multi_agent_business_sql_issue_counts"] == {
        "missing": 0,
        "conflict": 0,
        "null_not_recorded": 0,
        "real_empty_rows": 1,
    }

    local_sql = audit["by_model_arm"]["local-qwen3.5-9b"]["multi_agent"]["business_sql"]
    assert local_sql["real_empty_rows_records"] == ["mixed-03-inventory-replenishment"]
    assert local_sql["records"] == 31
    assert local_sql["replayable"] == 31

    strong_sql = audit["by_model_arm"]["strong-model"]["multi_agent"]["business_sql"]
    assert strong_sql["records"] == 30
    assert strong_sql["real_empty_rows_records"] == []
    assert strong_sql["replayable"] == 30

    # Baseline has no review chain and is never replayed or counted in the migration matrix.
    for model in replay.DEFAULT_MODELS:
        baseline = audit["by_model_arm"][model]["baseline"]
        assert baseline["review_chain"] is False
        assert baseline["business_sql"] is None
        assert baseline["not_applicable_no_review_chain"] == 44
        assert report["migration"]["baseline"]["models"][model]["replayed"] == 0
    assert report["migration"]["baseline"]["included_in_migration"] is False


def test_migration_matrix_is_recomputable_from_case_details(report):
    cases = report["cases"]
    assert len(cases) == 61
    recomputed = Counter(case["transition"] for case in cases)
    matrix = report["migration"]["totals"]["matrix"]
    assert recomputed == {key: value for key, value in matrix.items() if value}
    assert sum(report["migration"]["totals"]["matrix"][name] for name in (
        "supported_to_unsupported",
        "unsupported_to_supported",
        "unchanged",
        "unreplayable",
    )) == len(cases)
    assert report["migration"]["totals"]["matrix"]["other_change"] == 0

    for model in replay.DEFAULT_MODELS:
        model_cases = [case for case in cases if case["model"] == model]
        model_matrix = report["migration"]["models"][model]["matrix"]
        assert Counter(case["transition"] for case in model_cases) == {
            key: value for key, value in model_matrix.items() if value
        }


def test_real_archive_migration_counts_and_local_empty_result(report):
    totals = report["migration"]["totals"]
    assert totals["matrix"]["supported_to_unsupported"] == 1
    assert totals["matrix"]["unsupported_to_supported"] == 0
    assert totals["matrix"]["unchanged"] == 60
    assert totals["matrix"]["unreplayable"] == 0
    assert totals["by_pair"] == {
        "failed->failed": 3,
        "supported->supported": 57,
        "supported->unsupported": 1,
    }

    assert report["migration"]["models"]["strong-model"]["matrix"]["unchanged"] == 30
    local_matrix = report["migration"]["models"]["local-qwen3.5-9b"]["matrix"]
    assert local_matrix["unchanged"] == 30
    assert local_matrix["supported_to_unsupported"] == 1

    changed = _cases_by_key(report)[
        ("local-qwen3.5-9b", "mixed-03-inventory-replenishment")
    ]
    assert changed["old_review_status"] == "supported"
    assert changed["new_review_status"] == "unsupported"
    assert changed["new_review_detail"] == "shape=empty;reason=no_matching_rows;rows=0"
    assert changed["actual_rows_state"] == "list_empty"
    assert changed["transition"] == "supported_to_unsupported"

    # Every replayed status comes from an archived record, never from accuracy or row counts.
    for case in report["cases"]:
        assert case["outcome_status"] in replay.VALID_OUTCOME_STATUSES
        assert case["new_review_status"] in replay.VALID_REVIEW_STATUSES


def test_script_is_deterministic_across_hash_seeds(tmp_path):
    outputs = []
    for seed in ("0", "1"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--compact"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        outputs.append(proc.stdout)
    assert outputs[0] == outputs[1]


def test_script_rejects_output_option_and_does_not_modify_inputs(tmp_path):
    before = {
        path: replay._sha256_file(path)
        for path in (DATASET, RUNS / "strong-model/cases.json", RUNS / "local-qwen3.5-9b/cases.json")
    }
    output_path = tmp_path / "replay.json"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--output", str(output_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert not output_path.exists()

    assert replay.main(["--compact"]) == 0
    after = {path: replay._sha256_file(path) for path in before}
    assert before == after


_OMIT = object()


def _trace_record(trace_id, node, sequence, metadata):
    return {"trace_id": trace_id, "node": node, "sequence": sequence, "metadata": metadata}


def _write_bundle(tmp_path, specs, *, models=("strong-model",)):
    dataset = {
        "version": "synthetic-v1",
        "split": "development",
        "cases": [
            {"id": spec["id"], "answerable": spec["answerable"], "question": spec["question"]}
            for spec in specs
        ],
    }
    dataset_path = tmp_path / "dataset.json"
    dataset_path.write_text(json.dumps(dataset, ensure_ascii=False), encoding="utf-8")
    answerable = sum(1 for spec in specs if spec["answerable"])

    for model in models:
        run_dir = tmp_path / "runs" / model
        traces_dir = run_dir / "traces"
        traces_dir.mkdir(parents=True, exist_ok=True)
        archived = []
        for spec in specs:
            trace_id = spec.get("trace_id", f"trace-{spec['id']}")
            actual_rows = spec.get("actual_rows", _OMIT)
            multi_agent = {"trace_id": trace_id}
            if actual_rows is not _OMIT:
                multi_agent["actual_rows"] = actual_rows
            archived.append(
                {
                    "id": spec["id"],
                    "answerable": spec["answerable"],
                    "question": spec["question"],
                    "baseline": {"actual_rows": spec.get("baseline_actual_rows")},
                    "multi_agent": multi_agent,
                }
            )
            if "outcomes" in spec:
                outcomes = spec["outcomes"]
            elif spec.get("outcome") is None:
                outcomes = []
            else:
                outcomes = [spec["outcome"]]
            records = [_trace_record(trace_id, "route", 1, {})]
            if spec.get("execute", True):
                records.append(
                    _trace_record(trace_id, "execute", 2, {"outcomes": outcomes})
                )
            if spec.get("review", True):
                support = []
                if spec.get("old_status") is not None:
                    support.append(
                        {
                            "tool": "business_sql",
                            "status": spec["old_status"],
                            "detail": spec.get("old_detail", "status=ok;rows=1"),
                        }
                    )
                records.append(
                    _trace_record(trace_id, "review", 3, {"support": support})
                )
            (traces_dir / f"{trace_id}.jsonl").write_text(
                "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n",
                encoding="utf-8",
            )
        (run_dir / "cases.json").write_text(
            json.dumps(archived, ensure_ascii=False), encoding="utf-8"
        )
        (run_dir / "summary.json").write_text(
            json.dumps(
                {
                    "run_id": model,
                    "model": model,
                    "case_count": len(specs),
                    "answerable_case_count": answerable,
                    "refusal_probe_count": len(specs) - answerable,
                    "dataset_version": "synthetic-v1",
                    "dataset_split": "development",
                }
            ),
            encoding="utf-8",
        )
    return dataset_path, tmp_path / "runs"


def _ok_outcome(*, rows=1, status="ok"):
    return {"tool": "business_sql", "status": status, "rows": rows, "error_code": None}


def _spec(case_id, **overrides):
    spec = {
        "id": case_id,
        "answerable": True,
        "question": f"合成问题 {case_id}？",
        "actual_rows": [{"count": 1}],
        "outcome": _ok_outcome(),
        "old_status": "supported",
    }
    spec.update(overrides)
    return spec


def _synthetic_specs():
    return [
        _spec("count-zero", actual_rows=[{"count": 0}]),
        _spec("all-null", actual_rows=[{"count": None}]),
        _spec("malformed-rows", actual_rows=[["not", "a", "mapping"]]),
        _spec("empty-rows", actual_rows=[], outcome=_ok_outcome(rows=0)),
        _spec("missing-rows-count", outcome={"tool": "business_sql", "status": "ok", "error_code": None}),
        _spec("null-actual-rows", actual_rows=None, outcome=_ok_outcome(rows=0)),
        _spec("row-count-conflict", actual_rows=[{"count": 1}], outcome=_ok_outcome(rows=2)),
        _spec(
            "missing-status",
            outcome={"tool": "business_sql", "rows": 1, "error_code": None},
        ),
        _spec("old-status-conflict", old_status="unsupported"),
        _spec(
            "failed-outcome",
            answerable=False,
            actual_rows=None,
            outcome={
                "tool": "business_sql",
                "status": "failed",
                "rows": 0,
                "error_code": "sql_column_not_allowed",
            },
            old_status="failed",
            old_detail="status=failed;error=sql_column_not_allowed",
        ),
        _spec(
            "duplicate-outcomes",
            outcomes=[_ok_outcome(), _ok_outcome()],
        ),
        _spec(
            "knowledge-only",
            answerable=False,
            actual_rows=None,
            outcome={"tool": "knowledge_search", "status": "ok", "rows": 1, "error_code": None},
            old_status=None,
        ),
    ]


@pytest.fixture()
def synthetic_report(tmp_path):
    specs = _synthetic_specs()
    dataset_path, runs_dir = _write_bundle(tmp_path, specs)
    return replay.analyze(dataset_path, runs_dir, models=("strong-model",))


def test_synthetic_replay_handles_positive_and_negative_shapes(synthetic_report):
    cases = {case["case_id"]: case for case in synthetic_report["cases"]}

    assert cases["count-zero"]["transition"] == "unchanged"
    assert cases["count-zero"]["new_review_status"] == "supported"

    assert cases["all-null"]["transition"] == "supported_to_unsupported"
    assert cases["all-null"]["new_review_status"] == "unsupported"
    assert "reason=all_null" in cases["all-null"]["new_review_detail"]

    assert cases["malformed-rows"]["transition"] == "supported_to_unsupported"
    assert cases["malformed-rows"]["new_review_status"] == "unsupported"
    assert "shape=invalid" in cases["malformed-rows"]["new_review_detail"]

    assert cases["empty-rows"]["transition"] == "supported_to_unsupported"
    assert cases["empty-rows"]["new_review_status"] == "unsupported"
    assert "shape=empty" in cases["empty-rows"]["new_review_detail"]

    assert cases["failed-outcome"]["transition"] == "unchanged"
    assert cases["failed-outcome"]["new_review_status"] == "failed"

    assert "knowledge-only" not in cases


def test_synthetic_field_audit_marks_insufficient_fields_unreplayable(synthetic_report):
    audit = synthetic_report["field_audit"]["by_model_arm"]["strong-model"]["multi_agent"]
    business = audit["business_sql"]
    assert business["records"] == 11
    assert business["states"] == {
        "complete": 4,
        "real_empty_rows": 1,
        "missing": 2,
        "conflict": 3,
        "null_not_recorded": 1,
    }
    assert business["replayable"] == 5
    assert business["unreplayable"] == 6
    assert business["missing_records"] == ["missing-rows-count", "missing-status"]
    assert sorted(business["conflict_records"]) == [
        "duplicate-outcomes",
        "old-status-conflict",
        "row-count-conflict",
    ]
    assert business["null_not_recorded_records"] == ["null-actual-rows"]
    assert business["real_empty_rows_records"] == ["empty-rows"]
    assert audit["not_applicable_no_business_sql"] == 1

    cases = {case["case_id"]: case for case in synthetic_report["cases"]}
    for case_id in (
        "missing-rows-count",
        "null-actual-rows",
        "row-count-conflict",
        "missing-status",
        "old-status-conflict",
    ):
        assert cases[case_id]["transition"] == "unreplayable"
        assert cases[case_id]["new_review_status"] is None
        assert cases[case_id]["unreplayable_reasons"]

    # Status is never inferred from rows or old review: a missing status stays unreplayable.
    assert "missing:outcome.status" in cases["missing-status"]["unreplayable_reasons"]
    assert "null_not_recorded:multi_agent.actual_rows" in (
        cases["null-actual-rows"]["unreplayable_reasons"]
    )
    assert "conflict:row_count_mismatch" in cases["row-count-conflict"]["unreplayable_reasons"]
    assert "conflict:old_status_inconsistent_with_outcome_status" in (
        cases["old-status-conflict"]["unreplayable_reasons"]
    )
    assert "conflict:duplicate_business_sql_outcomes" in (
        cases["duplicate-outcomes"]["unreplayable_reasons"]
    )


def _mutate_bundle(tmp_path, mutator):
    specs = [_spec("case-a"), _spec("case-b", actual_rows=[{"count": 0}])]
    dataset_path, runs_dir = _write_bundle(tmp_path, specs)
    mutator(dataset_path, runs_dir)
    return dataset_path, runs_dir


def test_duplicate_archived_case_id_fails_explicitly(tmp_path):
    def mutate(_dataset_path, runs_dir):
        path = runs_dir / "strong-model/cases.json"
        archived = json.loads(path.read_text(encoding="utf-8"))
        archived[1]["id"] = archived[0]["id"]
        path.write_text(json.dumps(archived), encoding="utf-8")

    dataset_path, runs_dir = _mutate_bundle(tmp_path, mutate)
    with pytest.raises(replay.ReplayError, match="duplicate archived case ids"):
        replay.analyze(dataset_path, runs_dir, models=("strong-model",))


def test_missing_archived_case_id_fails_explicitly(tmp_path):
    def mutate(_dataset_path, runs_dir):
        path = runs_dir / "strong-model/cases.json"
        archived = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(archived[:1]), encoding="utf-8")

    dataset_path, runs_dir = _mutate_bundle(tmp_path, mutate)
    with pytest.raises(replay.ReplayError, match="missing archived case ids"):
        replay.analyze(dataset_path, runs_dir, models=("strong-model",))


def test_unknown_archived_case_id_fails_explicitly(tmp_path):
    def mutate(_dataset_path, runs_dir):
        path = runs_dir / "strong-model/cases.json"
        archived = json.loads(path.read_text(encoding="utf-8"))
        archived[1]["id"] = "unknown-case"
        path.write_text(json.dumps(archived), encoding="utf-8")

    dataset_path, runs_dir = _mutate_bundle(tmp_path, mutate)
    with pytest.raises(replay.ReplayError, match="unknown archived case ids"):
        replay.analyze(dataset_path, runs_dir, models=("strong-model",))


def test_duplicate_trace_id_fails_explicitly(tmp_path):
    specs = [_spec("case-a"), _spec("case-b")]
    specs[1]["trace_id"] = "trace-case-a"
    dataset_path, runs_dir = _write_bundle(tmp_path, specs)
    with pytest.raises(replay.ReplayError, match="duplicate trace_id"):
        replay.analyze(dataset_path, runs_dir, models=("strong-model",))


def test_trace_attribution_mismatch_fails_explicitly(tmp_path):
    specs = [_spec("case-a"), _spec("case-b")]
    dataset_path, runs_dir = _write_bundle(tmp_path, specs)
    trace_path = runs_dir / "strong-model/traces/trace-case-a.jsonl"
    records = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    records[0]["trace_id"] = "trace-other"
    trace_path.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8"
    )
    with pytest.raises(replay.ReplayError, match="trace attribution mismatch"):
        replay.analyze(dataset_path, runs_dir, models=("strong-model",))
