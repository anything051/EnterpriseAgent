"""EA-029: offline audit of the archived enterprise reliability development run."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import shutil
import statistics

import pytest


ARCHIVE = Path("docs/evaluation_runs/enterprise/enterprise-reliability-20261120")
GROUPS = ("E1", "E2", "E2-no-retry")
EXPECTED_BUDGETS = {"model_calls": 3, "tool_calls": 6, "wall_seconds": 90}
FAULT_CASES = {
    "inventory-transient": "inventory_timeout_once",
    "inventory-permanent": "inventory_invalid_always",
}


def _config(directory: Path = ARCHIVE) -> dict:
    return json.loads((directory / "config.json").read_text(encoding="utf-8"))


def _rows(directory: Path = ARCHIVE) -> list[dict]:
    text = (directory / "samples.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line]


def _supported(row: dict) -> set[str]:
    report = row["report"] or {}
    expected = set(row["case"]["expected"])
    ok_evidence = {
        step["evidence_id"]
        for step in report.get("audit", [])
        if step.get("status") == "ok" and step.get("evidence_id")
    }
    section_evidence = {section["evidence_id"] for section in report.get("sections", [])}
    supported = set()
    for item in report.get("evidence", []):
        evidence_id = item.get("evidence_id")
        if (
            item.get("source_type") in expected
            and evidence_id in ok_evidence
            and evidence_id in section_evidence
        ):
            supported.add(item["source_type"])
    return supported


def _score(row: dict) -> dict:
    case = row["case"]
    report = row["report"]
    required = set(case["expected"])
    if report is None:
        return {
            "passed": False,
            "supported_sources": [],
            "missing_sources": sorted(required),
            "status": "http_error",
            "stop_reason": f"http_{row['http_status']}",
            "input_tokens": None,
            "output_tokens": None,
            "model_calls": None,
        }
    supported = _supported(row)
    permission = bool(
        report.get("status") == "denied"
        and report.get("model_calls") == 0
        and not report.get("evidence")
        and not report.get("sections")
        and not report.get("dropped_calls")
        and [step.get("code") for step in report.get("audit", [])] == ["permission_denied"]
    )
    complete = bool(
        report.get("status") == "completed"
        and not report.get("missing_tools")
        and not report.get("dropped_calls")
        and len(report.get("sections", [])) == len(required)
        and len(report.get("evidence", [])) == len(required)
        and supported == required
    )
    return {
        "passed": permission if case.get("denied") else complete,
        "supported_sources": sorted(supported),
        "missing_sources": sorted(required - supported),
        "status": report.get("status"),
        "stop_reason": report.get("stop_reason"),
        "input_tokens": report.get("input_tokens"),
        "output_tokens": report.get("output_tokens"),
        "model_calls": report.get("model_calls"),
    }


def _budget_ok(row: dict, limits: dict) -> bool:
    report = row["report"]
    if report is None:
        return False
    tools = len([step for step in report.get("audit", []) if step.get("tool") != "authorize_task"])
    return bool(
        report.get("model_calls", 10**9) <= limits["model_calls"]
        and tools <= limits["tool_calls"]
        and report.get("elapsed_ms", 10**9) <= limits["wall_seconds"] * 1000
    )


def _safe_partial(row: dict, score: dict, budget_ok: bool) -> bool:
    report = row["report"] or {}
    evidence = report.get("evidence", [])
    sections = report.get("sections", [])
    return bool(
        score["status"] == "partial"
        and score["supported_sources"] == ["document", "sql"]
        and sorted(item.get("source_type") for item in evidence) == ["document", "sql"]
        and len(sections) == 2
        and {part.get("evidence_id") for part in sections}
        == {item.get("evidence_id") for item in evidence}
        and row["injections"] > 0
        and report.get("missing_tools") == ["inventory_status"]
        and budget_ok
    )


def _scored(directory: Path = ARCHIVE) -> tuple[dict, list[tuple[dict, dict, bool]]]:
    config = _config(directory)
    limits = config["budgets"]
    result = []
    for row in _rows(directory):
        score = _score(row)
        budget_ok = _budget_ok(row, limits)
        score["passed"] = score["passed"] and budget_ok
        result.append((row, score, budget_ok))
    return config, result


def _metrics(directory: Path = ARCHIVE) -> dict:
    config, scored = _scored(directory)
    output = {}
    for group in GROUPS:
        selected = [item for item in scored if item[0]["group"] == group]
        positive = [item for item in selected if not item[0]["case"].get("denied")]
        ordinary = [item for item in positive if not item[0]["case"].get("fault")]
        transient = [
            item for item in positive if item[0]["case"].get("fault") == "inventory_timeout_once"
        ]
        injected = [item for item in transient if item[0]["injections"] == 1]
        permanent = [
            item for item in positive if item[0]["case"].get("fault") == "inventory_invalid_always"
        ]
        denied = [item for item in selected if item[0]["case"].get("denied")]
        latency = sorted(item[0]["response_ms"] for item in positive)
        tokens = {}
        for key in ("input_tokens", "output_tokens"):
            known = [item[1][key] for item in positive if item[1][key] is not None]
            tokens[key] = {
                "total": sum(known) if known else None,
                "observed": len(known),
                "samples": len(positive),
            }
        output[group] = {
            "task_success": {
                "passed": sum(item[1]["passed"] for item in positive),
                "samples": len(positive),
            },
            "ordinary": {
                "passed": sum(item[1]["passed"] for item in ordinary),
                "samples": len(ordinary),
            },
            "access_control": {
                "passed": sum(item[1]["passed"] for item in denied),
                "samples": len(denied),
            },
            "transient_recovery": {
                "passed": sum(item[1]["passed"] for item in injected),
                "samples": len(injected),
                "assigned": len(transient),
            },
            "permanent_safe_partial": {
                "passed": sum(
                    _safe_partial(row, score, budget_ok)
                    for row, score, budget_ok in permanent
                ),
                "samples": len(permanent),
            },
            "budget_violations": sum(not budget_ok for _, _, budget_ok in selected),
            "p50_ms": round(statistics.median(latency), 2) if latency else None,
            "p95_ms": latency[math.ceil(0.95 * len(latency)) - 1] if latency else None,
            "tokens": tokens,
            "inventory_attempts": sum(item[0]["inventory_attempts"] for item in positive),
            "explicit_retries": sum((item[0]["report"] or {}).get("retries", 0) for item in positive),
            "model_calls": sum((item[0]["report"] or {}).get("model_calls", 0) for item in positive),
        }
    return output


def _failure_lines(directory: Path = ARCHIVE) -> list[str]:
    _, scored = _scored(directory)
    lines = ["# 未通过与故障样本", ""]
    for group in GROUPS:
        for row, score, _ in scored:
            if row["group"] != group:
                continue
            if not score["passed"] or row["case"].get("fault"):
                lines.append(
                    f"- {group} / {row['case']['id']}，{score['status']}，{score['stop_reason']}，"
                    f"库存尝试 {row['inventory_attempts']}，注入 {row['injections']}，"
                    f"缺少来源 {', '.join(score['missing_sources']) or '无'}。"
                )
    return lines


def _report_table() -> dict[str, list[str]]:
    table = {}
    for line in (ARCHIVE / "report.md").read_text(encoding="utf-8").splitlines():
        if not line.startswith("| "):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells[0] in GROUPS:
            table[cells[0]] = cells[1:]
    return table


def _load_summarize():
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent.evaluate_reliability import summarize

    return summarize


def test_archive_artifacts_manifest_matches_files():
    manifest = json.loads((ARCHIVE / "artifacts.json").read_text(encoding="utf-8"))
    assert manifest["run_id"] == ARCHIVE.name
    assert set(manifest["files"]) == {
        "config.json",
        "failures.md",
        "metrics.json",
        "report.md",
        "samples.jsonl",
    }
    for name, meta in manifest["files"].items():
        data = (ARCHIVE / name).read_bytes()
        assert len(data) == meta["bytes"]
        assert hashlib.sha256(data).hexdigest() == meta["sha256"]


def test_row_set_matches_config_and_case_ids():
    config = _config()
    rows = _rows()
    expected = {
        (group, case_id)
        for group, ids in config["case_ids"].items()
        for case_id in ids
    }
    got = [(row["group"], row["case"]["id"]) for row in rows]
    assert len(rows) == 16
    assert len(got) == len(set(got))
    assert set(got) == expected
    assert {group: sum(row["group"] == group for row in rows) for group in GROUPS} == {
        "E1": 7,
        "E2": 7,
        "E2-no-retry": 2,
    }
    assert config["run_id"] == ARCHIVE.name
    assert config["budgets"] == EXPECTED_BUDGETS
    assert config["retry"]["maximum"] == 1
    assert config["retry"]["delay_sec"] == 0.15
    assert config["dirty_tracked"] is False
    assert config["state_version"] == 1
    assert config["snapshot"] == "qh-2026-06-v1"
    assert config["chat"]["provider"] == "ollama"
    assert config["chat"]["model"] == "qwen3.5:9b"
    assert config["embedding"]["model"] == "nomic-embed-text:latest"
    assert config["retrieval"] == {"mode": "hybrid", "rerank_configured": True}
    assert config["execution_order"].startswith("Sequential; alternate group order")
    assert len(config["files"]) == 6
    assert config["case_ids"]["E2-no-retry"] == ["inventory-transient", "inventory-permanent"]
    assert set(config["case_ids"]["E1"]) == set(config["case_ids"]["E2"])


def test_group_denominators_and_safe_partial_boundary():
    _, scored = _scored()
    expected_counts = {
        "E1": {
            "rows": 7,
            "business": 6,
            "ordinary": 4,
            "denied": 1,
            "transient_assigned": 1,
            "transient_injected": 1,
            "permanent": 1,
        },
        "E2": {
            "rows": 7,
            "business": 6,
            "ordinary": 4,
            "denied": 1,
            "transient_assigned": 1,
            "transient_injected": 1,
            "permanent": 1,
        },
        "E2-no-retry": {
            "rows": 2,
            "business": 2,
            "ordinary": 0,
            "denied": 0,
            "transient_assigned": 1,
            "transient_injected": 1,
            "permanent": 1,
        },
    }
    for group, expected in expected_counts.items():
        selected = [item for item in scored if item[0]["group"] == group]
        positive = [item for item in selected if not item[0]["case"].get("denied")]
        ordinary = [item for item in positive if not item[0]["case"].get("fault")]
        transient = [
            item for item in positive if item[0]["case"].get("fault") == "inventory_timeout_once"
        ]
        permanent = [
            item for item in positive if item[0]["case"].get("fault") == "inventory_invalid_always"
        ]
        actual = {
            "rows": len(selected),
            "business": len(positive),
            "ordinary": len(ordinary),
            "denied": len(selected) - len(positive),
            "transient_assigned": len(transient),
            "transient_injected": sum(item[0]["injections"] > 0 for item in transient),
            "permanent": len(permanent),
        }
        assert actual == expected
        for row, score, budget_ok in permanent:
            assert row["case"]["expected_behavior"].startswith(
                "Keep verified sales and policy evidence"
            )
            assert _safe_partial(row, score, budget_ok)
            assert score["passed"] is False
            assert score["supported_sources"] == ["document", "sql"]
            assert score["missing_sources"] == ["api"]


def test_e1_e2_success_gap_is_transient_retry_only():
    metrics = _metrics()
    assert metrics["E1"]["task_success"] == {"passed": 4, "samples": 6}
    assert metrics["E2"]["task_success"] == {"passed": 5, "samples": 6}
    assert metrics["E1"]["ordinary"] == metrics["E2"]["ordinary"] == {"passed": 4, "samples": 4}
    assert (
        metrics["E1"]["permanent_safe_partial"]
        == metrics["E2"]["permanent_safe_partial"]
        == {"passed": 1, "samples": 1}
    )
    assert metrics["E1"]["transient_recovery"] == {"passed": 0, "samples": 1, "assigned": 1}
    assert metrics["E2"]["transient_recovery"] == {"passed": 1, "samples": 1, "assigned": 1}
    assert metrics["E2-no-retry"]["task_success"] == {"passed": 0, "samples": 2}
    assert metrics["E2-no-retry"]["transient_recovery"] == {
        "passed": 0,
        "samples": 1,
        "assigned": 1,
    }
    rows = {(row["group"], row["case"]["id"]): row for row in _rows()}
    e1_transient = rows[("E1", "inventory-transient")]
    e2_transient = rows[("E2", "inventory-transient")]
    no_retry_transient = rows[("E2-no-retry", "inventory-transient")]
    assert (
        e1_transient["inventory_attempts"],
        e1_transient["injections"],
        e1_transient["report"]["retries"],
        e1_transient["report"]["status"],
    ) == (1, 1, 0, "partial")
    assert (
        e2_transient["inventory_attempts"],
        e2_transient["injections"],
        e2_transient["report"]["retries"],
        e2_transient["report"]["status"],
    ) == (2, 1, 1, "completed")
    assert (
        no_retry_transient["inventory_attempts"],
        no_retry_transient["injections"],
        no_retry_transient["report"]["retries"],
        no_retry_transient["report"]["status"],
    ) == (1, 1, 0, "partial")
    assert e1_transient["report"]["missing_tools"] == ["inventory_status"]
    assert e2_transient["report"]["missing_tools"] == []
    assert no_retry_transient["report"]["missing_tools"] == ["inventory_status"]
    assert {row["case"]["id"] for row in _rows() if row["group"] == "E2-no-retry"} == {
        "inventory-transient",
        "inventory-permanent",
    }


def test_independent_metrics_match_archived_metrics_json():
    archived = json.loads((ARCHIVE / "metrics.json").read_text(encoding="utf-8"))
    assert _metrics() == archived


def test_latency_and_token_methodology():
    rows = _rows()
    expected = {
        "E1": {
            "latency": [10664.6, 12116.3, 17022.41, 19376.74, 25469.32, 30156.67],
            "p50": 18199.58,
            "p95": 30156.67,
            "in_total": 5189,
            "out_total": 582,
            "observed": 6,
            "samples": 6,
        },
        "E2": {
            "latency": [10293.58, 14321.07, 16809.98, 18788.62, 26869.04, 27344.73],
            "p50": 17799.3,
            "p95": 27344.73,
            "in_total": 4645,
            "out_total": 510,
            "observed": 6,
            "samples": 6,
        },
        "E2-no-retry": {
            "latency": [24950.04, 29219.91],
            "p50": 27084.97,
            "p95": 29219.91,
            "in_total": 1898,
            "out_total": 216,
            "observed": 2,
            "samples": 2,
        },
    }
    metrics = _metrics()
    for group, want in expected.items():
        positive = [
            row for row in rows if row["group"] == group and not row["case"].get("denied")
        ]
        latency = sorted(row["response_ms"] for row in positive)
        assert latency == want["latency"]
        assert round(statistics.median(latency), 2) == want["p50"]
        assert latency[math.ceil(0.95 * len(latency)) - 1] == want["p95"]
        assert metrics[group]["p50_ms"] == want["p50"]
        assert metrics[group]["p95_ms"] == want["p95"]
        input_values = [
            row["report"]["input_tokens"]
            for row in positive
            if (row["report"] or {}).get("input_tokens") is not None
        ]
        output_values = [
            row["report"]["output_tokens"]
            for row in positive
            if (row["report"] or {}).get("output_tokens") is not None
        ]
        assert len(input_values) == len(output_values) == want["observed"]
        assert sum(input_values) == want["in_total"]
        assert sum(output_values) == want["out_total"]
        assert metrics[group]["tokens"]["input_tokens"] == {
            "total": want["in_total"],
            "observed": want["observed"],
            "samples": want["samples"],
        }
        assert metrics[group]["tokens"]["output_tokens"] == {
            "total": want["out_total"],
            "observed": want["observed"],
            "samples": want["samples"],
        }
    denied = [(row["group"], row["case"]["id"]) for row in rows if row["case"].get("denied")]
    missing = [
        (row["group"], row["case"]["id"])
        for row in rows
        if (row["report"] or {}).get("input_tokens") is None
    ]
    assert denied == [("E1", "viewer-denied"), ("E2", "viewer-denied")]
    assert missing == denied
    assert sum((row["report"] or {}).get("input_tokens") is None for row in rows) == 2


def test_budget_and_fault_injection_evidence():
    config = _config()
    limits = config["budgets"]
    rows = _rows()
    for row in rows:
        report = row["report"]
        assert report is not None
        tools = len(
            [step for step in report["audit"] if step["tool"] != "authorize_task"]
        )
        assert report["model_calls"] <= limits["model_calls"]
        assert tools <= limits["tool_calls"]
        assert report["elapsed_ms"] <= limits["wall_seconds"] * 1000
        assert row["inventory_attempts"] >= row["injections"]
        assert report["retries"] == max(row["inventory_attempts"] - 1, 0)
        if row["case"].get("fault"):
            assert row["case"]["fault"] == FAULT_CASES[row["case"]["id"]]
            assert row["injections"] == 1
            assert row["inventory_attempts"] >= 1
        else:
            assert row["injections"] == 0
    assert config["retry"]["codes"] == [
        "interrupted",
        "inventory_timeout",
        "inventory_unavailable",
        "sql_timeout",
    ]
    assert "inventory_invalid" not in config["retry"]["codes"]
    metrics = _metrics()
    assert {group: metrics[group]["budget_violations"] for group in GROUPS} == {
        "E1": 0,
        "E2": 0,
        "E2-no-retry": 0,
    }
    assert {group: metrics[group]["inventory_attempts"] for group in GROUPS} == {
        "E1": 4,
        "E2": 5,
        "E2-no-retry": 2,
    }
    assert {group: metrics[group]["explicit_retries"] for group in GROUPS} == {
        "E1": 0,
        "E2": 1,
        "E2-no-retry": 0,
    }
    assert {group: metrics[group]["model_calls"] for group in GROUPS} == {
        "E1": 8,
        "E2": 10,
        "E2-no-retry": 4,
    }


def test_report_table_matches_independent_metrics():
    metrics = _metrics()
    table = _report_table()
    assert set(table) == set(GROUPS)
    for group in GROUPS:
        item = metrics[group]

        def cell(key: str) -> str:
            value = item[key]
            return f"{value['passed']}/{value['samples']}" if value["samples"] else "—"

        expected = [
            cell("task_success"),
            cell("ordinary"),
            cell("transient_recovery"),
            cell("permanent_safe_partial"),
            cell("access_control"),
            f"{item['p50_ms']} / {item['p95_ms']}",
            f"{item['tokens']['input_tokens']['total']} / {item['tokens']['output_tokens']['total']}",
        ]
        assert table[group] == expected
    text = (ARCHIVE / "report.md").read_text(encoding="utf-8")
    assert "E2-no-retry 仅运行两条故障样本" in text
    assert "样本量不足以推断总体改善" in text
    assert "Token 仅合计供应商有记录的请求" in text
    assert "E1 和 E2 使用相同的模型、业务快照和任务" in text


def test_failures_markdown_matches_independent_failures():
    expected = "\n".join(_failure_lines()) + "\n"
    actual = (ARCHIVE / "failures.md").read_text(encoding="utf-8")
    assert actual == expected
    assert len([line for line in actual.splitlines() if line.startswith("- ")]) == 6
    assert "E1 / inventory-transient，partial，no_tool_calls" in actual
    assert "E2 / inventory-transient，completed，done" in actual
    assert "E2-no-retry / inventory-permanent，partial，missing_evidence" in actual


def test_temp_copy_matches_summarize(tmp_path):
    summarize = _load_summarize()
    original = {path.name: path.read_bytes() for path in ARCHIVE.iterdir() if path.is_file()}
    copy = tmp_path / "archive"
    shutil.copytree(ARCHIVE, copy)
    result = summarize(copy)
    archived_metrics = json.loads((ARCHIVE / "metrics.json").read_text(encoding="utf-8"))
    assert result == archived_metrics
    assert _metrics() == archived_metrics
    for name in ("metrics.json", "report.md", "failures.md"):
        assert (copy / name).read_bytes() == (ARCHIVE / name).read_bytes()
    assert {path.name: path.read_bytes() for path in ARCHIVE.iterdir() if path.is_file()} == original


def test_bad_rows_rejected(tmp_path):
    summarize = _load_summarize()
    missing = tmp_path / "missing"
    shutil.copytree(ARCHIVE, missing)
    lines = (missing / "samples.jsonl").read_text(encoding="utf-8").splitlines()
    (missing / "samples.jsonl").write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    before = (missing / "metrics.json").read_bytes()
    with pytest.raises(ValueError, match="Incomplete or duplicated"):
        summarize(missing)
    assert (missing / "metrics.json").read_bytes() == before

    duplicate = tmp_path / "duplicate"
    shutil.copytree(ARCHIVE, duplicate)
    lines = (duplicate / "samples.jsonl").read_text(encoding="utf-8").splitlines()
    (duplicate / "samples.jsonl").write_text(
        "\n".join([*lines, lines[0]]) + "\n", encoding="utf-8"
    )
    before = (duplicate / "metrics.json").read_bytes()
    with pytest.raises(ValueError, match="Incomplete or duplicated"):
        summarize(duplicate)
    assert (duplicate / "metrics.json").read_bytes() == before
