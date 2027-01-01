"""EA-106: offline synthetic cost checks for full-window inventory comparison."""

from __future__ import annotations

from collections import Counter
import copy
import json
import math
import platform
import statistics
import time
import warnings

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import (
    InventoryData,
    SalesData,
    SNAPSHOT,
)
from enterprise_rag.apps.enterprise_agent.tools import content_digest

DAY = "2026-06-02"
REGION = "华南"
OTHER_REGION = "华东"
SNAPSHOT_NAME = "qh-2026-06-v1"
assert SNAPSHOT == SNAPSHOT_NAME
SOUTH_SALES = {"order_count": 1, "units": 6, "revenue_cents": 48000}
INVENTORY_DATA = {
    "A100": {
        "sku": "A100", "snapshot": SNAPSHOT_NAME,
        "on_hand": 18, "reserved": 5, "safety_stock": 10,
    },
    "B200": {
        "sku": "B200", "snapshot": SNAPSHOT_NAME,
        "on_hand": 7, "reserved": 2, "safety_stock": 8,
    },
    "C300": {
        "sku": "C300", "snapshot": SNAPSHOT_NAME,
        "on_hand": 11, "reserved": 1, "safety_stock": 9,
    },
}
REASON_DOUBLE_TIMEOUT = "该次库存连续超时"
REASON_BAD_DIGEST = "完整报告依据未通过核验"
REASON_REVIEW = "待核对"
PROTOCOL = "ea-106-inventory-comparison-cost-v1"
SAMPLES_PER_GROUP = 30
WARMUP_PER_GROUP = 3


def _report(task_id: str) -> dict:
    return {
        "task_id": task_id,
        "status": "completed",
        "stop_reason": "done",
        "sections": [],
        "evidence": [],
        "missing_tools": [],
        "audit": [],
        "model_calls": 0,
        "dropped_calls": 0,
        "elapsed_ms": 1.0,
        "input_tokens": 0,
        "output_tokens": 0,
        "agent_steps": [],
        "retries": 0,
        "reused_results": 0,
    }


def _ok_step(tool: str, evidence_id: str, call_id: str, execution_key: str) -> dict:
    return {
        "tool": tool, "status": "ok", "code": "ok", "attempt": 1,
        "evidence_id": evidence_id, "reused": False,
        "execution_key": execution_key, "call_id": call_id,
    }


def _sales_evidence(
    evidence_id: str = "ev-sales", *, day: str = DAY, region: str = REGION,
    data: dict | None = None,
) -> dict:
    values = dict(SOUTH_SALES if data is None else data)
    try:
        digest = content_digest(SalesData.model_validate(values))
    except Exception:
        digest = "0" * 64
    return {
        "source_type": "sql",
        "evidence_id": evidence_id,
        "snapshot": SNAPSHOT_NAME,
        "query_id": "daily_sales_v1",
        "parameters": {"day": day, "region": region},
        "data": values,
        "content_hash": digest,
    }


def _inventory_evidence(
    evidence_id: str = "ev-stock", *, sku: str = "C300", data: dict | None = None,
) -> dict:
    values = dict(INVENTORY_DATA[sku] if data is None else data)
    try:
        digest = content_digest(InventoryData.model_validate(values))
    except Exception:
        digest = "0" * 64
    return {
        "source_type": "api",
        "evidence_id": evidence_id,
        "snapshot": SNAPSHOT_NAME,
        "endpoint": f"/inventory/{values.get('sku', sku)}",
        "data": values,
        "content_hash": digest,
    }


def _completed_report(
    run_id: str, sku: str, *, day: str = DAY, region: str = REGION,
    inventory_overrides: dict | None = None,
) -> dict:
    values = dict(INVENTORY_DATA[sku])
    if inventory_overrides:
        values.update(inventory_overrides)
    report = _report(run_id)
    report.update({
        "status": "completed",
        "stop_reason": "done",
        "missing_tools": [],
        "sections": [
            {"title": "销售汇总", "text": "销售汇总正文", "evidence_id": "ev-sales"},
            {"title": "库存快照", "text": "库存快照正文", "evidence_id": "ev-stock"},
        ],
        "evidence": [
            _sales_evidence(day=day, region=region),
            _inventory_evidence(sku=sku, data=values),
        ],
        "audit": [
            _ok_step("sales_summary", "ev-sales", "call-sales", "exec-sales"),
            _ok_step("inventory_status", "ev-stock", "call-stock", "exec-stock"),
        ],
    })
    return report


def _double_timeout_report(
    run_id: str, sku: str, *, day: str = DAY, region: str = REGION,
) -> dict:
    report = _report(run_id)
    report.update({
        "status": "partial",
        "stop_reason": "missing_evidence",
        "missing_tools": ["inventory_status"],
        "sections": [{
            "title": "销售汇总",
            "text": "销售汇总正文",
            "evidence_id": "ev-sales",
        }],
        "evidence": [_sales_evidence(day=day, region=region)],
        "audit": [
            _ok_step("sales_summary", "ev-sales", "call-sales", "exec-sales"),
            {
                "tool": "inventory_status", "status": "failed",
                "code": "inventory_timeout", "attempt": 1,
                "evidence_id": None, "reused": False,
                "execution_key": "exec-stock", "call_id": "call-stock",
            },
            {
                "tool": "inventory_status", "status": "failed",
                "code": "inventory_timeout", "attempt": 2,
                "evidence_id": None, "reused": False,
                "execution_key": "exec-stock", "call_id": "call-stock",
            },
        ],
        "retries": 1,
        "reused_results": 0,
    })
    return report


def _inner_exception_report(
    run_id: str, sku: str, variant: str, *, day: str = DAY, region: str = REGION,
) -> dict:
    sales = _sales_evidence(day=day, region=region)
    audit_step = _ok_step("sales_summary", "ev-sales", "call-sales", "exec-sales")
    if variant == "list_source":
        sales["source_type"] = ["sql"]
    elif variant == "dict_tool":
        audit_step["tool"] = {"nested": "value"}
    else:
        raise AssertionError(f"unknown inner exception variant: {variant}")
    report = _report(run_id)
    report.update({
        "status": "partial",
        "stop_reason": "missing_evidence",
        "missing_tools": ["inventory_status"],
        "sections": [{
            "title": "销售汇总",
            "text": "销售汇总正文",
            "evidence_id": "ev-sales",
        }],
        "evidence": [sales],
        "audit": [audit_step],
        "retries": 0,
        "reused_results": 0,
    })
    return report


def _bad_digest_report(run_id: str, sku: str, *, day: str = DAY, region: str = REGION) -> dict:
    report = _completed_report(run_id, sku, day=day, region=region)
    report["evidence"][1]["content_hash"] = "0" * 64
    return report


def _run(
    index: int, sku: str, *, day: str = DAY, region: str = REGION,
    report: dict | None = None,
) -> dict:
    run_id = f"run-{index:02d}"
    return {
        "run_id": run_id,
        "started_at": f"2026-06-02T01:{index:02d}:00+00:00",
        "task": {
            "kind": "overview", "question": "合成问题不得回显",
            "day": day, "region": region, "sku": sku,
        },
        "report": report if report is not None else _completed_report(
            run_id, sku, day=day, region=region,
        ),
    }


GROUP_SPECS = {
    "window4_ea104_final": {
        "window": 4,
        "composition": (
            "第1条 B200 可信（当前）；第2条 C300 可信；"
            "第3条 A100 严格双超时部分报告；第4条 A100 可信（恢复后）"
        ),
        "current_run_id": "run-01",
        "status": "ready",
        "trusted_skus": ("A100", "B200", "C300"),
        "trusted_positions": {"A100": (4,), "B200": (1,), "C300": (2,)},
        "total": 3,
        "missing": [],
        "failed": ((3, "A100", REASON_DOUBLE_TIMEOUT),),
        "conflict": None,
        "evidence_links": 3,
        "scope_lines": "ready",
        "parsed_once_positions": (1, 2, 4),
        "zero_parse_positions": (3,),
        "out_of_scope_positions": (),
    },
    "window4_trusted_duplicate": {
        "window": 4,
        "composition": (
            "第1条 B200 可信（当前）；第2条 C300 可信；"
            "第3条 A100 可信；第4条 A100 可信重复快照"
        ),
        "current_run_id": "run-01",
        "status": "ready",
        "trusted_skus": ("A100", "B200", "C300"),
        "trusted_positions": {"A100": (3, 4), "B200": (1,), "C300": (2,)},
        "total": 3,
        "missing": [],
        "failed": (),
        "conflict": None,
        "evidence_links": 4,
        "scope_lines": "ready",
        "parsed_once_positions": (1, 2, 3, 4),
        "zero_parse_positions": (),
        "out_of_scope_positions": (),
    },
    "window25_trusted_duplicate": {
        "window": 25,
        "composition": (
            "第1条 B200 可信（当前）；第2条 C300 可信；"
            "第3-25条 23 条 A100 可信重复快照"
        ),
        "current_run_id": "run-01",
        "status": "ready",
        "trusted_skus": ("A100", "B200", "C300"),
        "trusted_positions": {
            "A100": tuple(range(3, 26)), "B200": (1,), "C300": (2,),
        },
        "total": 3,
        "missing": [],
        "failed": (),
        "conflict": None,
        "evidence_links": 25,
        "scope_lines": "ready",
        "parsed_once_positions": tuple(range(1, 26)),
        "zero_parse_positions": (),
        "out_of_scope_positions": (),
    },
    "window25_mixed_failures": {
        "window": 25,
        "composition": (
            "第1条 B200 可信（当前）；第2条 C300 可信；"
            "第3条 A100 严格双超时；第4条 A100 坏摘要；"
            "第5条 A100 内层异常（source_type 列表）；"
            "第6条 A100 内层异常（audit tool 字典）；"
            "第7-8条 华东异范围 A100/B200；"
            "第9-25条 17 条 A100 可信重复快照"
        ),
        "current_run_id": "run-01",
        "status": "ready",
        "trusted_skus": ("A100", "B200", "C300"),
        "trusted_positions": {
            "A100": tuple(range(9, 26)), "B200": (1,), "C300": (2,),
        },
        "total": 3,
        "missing": [],
        "failed": (
            (3, "A100", REASON_DOUBLE_TIMEOUT),
            (4, "A100", REASON_BAD_DIGEST),
            (5, "A100", REASON_REVIEW),
            (6, "A100", REASON_REVIEW),
        ),
        "conflict": None,
        "evidence_links": 20,
        "scope_lines": "ready",
        "parsed_once_positions": (1, 2, 4) + tuple(range(9, 26)),
        "zero_parse_positions": (3, 5, 6, 7, 8),
        "out_of_scope_positions": (7, 8),
    },
    "window25_conflict_priority": {
        "window": 25,
        "composition": (
            "第1条 B200 可信（当前）；第2条 C300 可信；"
            "第3条 A100 可信（在库 18）；第4条 A100 可信冲突快照（在库 19）；"
            "第5条 A100 严格双超时；第6条 华东异范围 C300；"
            "第7-25条 19 条 A100 可信重复快照（在库 18）"
        ),
        "current_run_id": "run-01",
        "status": "conflict",
        "trusted_skus": ("A100", "B200", "C300"),
        "trusted_positions": {
            "A100": (3,) + tuple(range(7, 26)), "B200": (1,), "C300": (2,),
        },
        "total": 3,
        "missing": [],
        "failed": (),
        "conflict": {
            "sales": (),
            "inventory": ((
                "A100", "在库", ((3,) + tuple(range(7, 26)), (4,)),
            ),),
        },
        "evidence_links": 23,
        "scope_lines": "none",
        "parsed_once_positions": (1, 2, 3, 4) + tuple(range(7, 26)),
        "zero_parse_positions": (5, 6),
        "out_of_scope_positions": (6,),
    },
    "window25_insufficient_single_trusted": {
        "window": 25,
        "composition": (
            "第1条 B200 可信（当前）；第2条 A100 严格双超时；第3条 A100 坏摘要；"
            "第4条 A100 内层异常（source_type 列表）；"
            "第5条 A100 内层异常（audit tool 字典）；"
            "第6条 华东异范围 A100；第7-25条 19 条 A100 严格双超时"
        ),
        "current_run_id": "run-01",
        "status": "insufficient",
        "trusted_skus": ("B200",),
        "trusted_positions": {"B200": (1,)},
        "total": 2,
        "missing": ["A100"],
        "failed": (
            (2, "A100", REASON_DOUBLE_TIMEOUT),
            (3, "A100", REASON_BAD_DIGEST),
            (4, "A100", REASON_REVIEW),
            (5, "A100", REASON_REVIEW),
        ) + tuple(
            (position, "A100", REASON_DOUBLE_TIMEOUT)
            for position in range(7, 26)
        ),
        "conflict": None,
        "evidence_links": 2,
        "scope_lines": "insufficient",
        "parsed_once_positions": (1, 3),
        "zero_parse_positions": (2, 4, 5, 6) + tuple(range(7, 26)),
        "out_of_scope_positions": (6,),
    },
}


def _build_runs(group_name: str) -> list[dict]:
    if group_name == "window4_ea104_final":
        return [
            _run(1, "B200"),
            _run(2, "C300"),
            _run(3, "A100", report=_double_timeout_report("run-03", "A100")),
            _run(4, "A100"),
        ]
    if group_name == "window4_trusted_duplicate":
        return [
            _run(1, "B200"),
            _run(2, "C300"),
            _run(3, "A100"),
            _run(4, "A100"),
        ]
    if group_name == "window25_trusted_duplicate":
        return [_run(1, "B200"), _run(2, "C300")] + [
            _run(index, "A100") for index in range(3, 26)
        ]
    if group_name == "window25_mixed_failures":
        runs = [
            _run(1, "B200"),
            _run(2, "C300"),
            _run(3, "A100", report=_double_timeout_report("run-03", "A100")),
            _run(4, "A100", report=_bad_digest_report("run-04", "A100")),
            _run(
                5, "A100",
                report=_inner_exception_report("run-05", "A100", "list_source"),
            ),
            _run(
                6, "A100",
                report=_inner_exception_report("run-06", "A100", "dict_tool"),
            ),
            _run(7, "A100", region=OTHER_REGION),
            _run(8, "B200", region=OTHER_REGION),
        ]
        runs += [_run(index, "A100") for index in range(9, 26)]
        return runs
    if group_name == "window25_conflict_priority":
        runs = [
            _run(1, "B200"),
            _run(2, "C300"),
            _run(3, "A100"),
            _run(
                4, "A100",
                report=_completed_report(
                    "run-04", "A100", inventory_overrides={"on_hand": 19},
                ),
            ),
            _run(5, "A100", report=_double_timeout_report("run-05", "A100")),
            _run(6, "C300", region=OTHER_REGION),
        ]
        runs += [_run(index, "A100") for index in range(7, 26)]
        return runs
    if group_name == "window25_insufficient_single_trusted":
        runs = [
            _run(1, "B200"),
            _run(2, "A100", report=_double_timeout_report("run-02", "A100")),
            _run(3, "A100", report=_bad_digest_report("run-03", "A100")),
            _run(
                4, "A100",
                report=_inner_exception_report("run-04", "A100", "list_source"),
            ),
            _run(
                5, "A100",
                report=_inner_exception_report("run-05", "A100", "dict_tool"),
            ),
            _run(6, "A100", region=OTHER_REGION),
        ]
        runs += [
            _run(
                index, "A100",
                report=_double_timeout_report(f"run-{index:02d}", "A100"),
            )
            for index in range(7, 26)
        ]
        return runs
    raise AssertionError(f"unknown group: {group_name}")


def _expected_row(sku: str, positions: tuple[int, ...]) -> dict:
    values = INVENTORY_DATA[sku]
    available = values["on_hand"] - values["reserved"]
    safety = values["safety_stock"]
    difference = available - safety
    return {
        "商品": sku,
        "可用量": available,
        "安全库存": safety,
        "差额（可用量−安全库存）": f"{difference:+d}" if difference else "0",
        "阈值关系": ("低于" if difference < 0 else "高于") + "安全库存",
        "来源序号": "第 " + "、".join(str(position) for position in positions) + " 条",
    }


def _applicable_scope_lines(summary: dict, spec: dict) -> list[str]:
    mode = spec["scope_lines"]
    if mode == "ready":
        return workbench_ui._inventory_scope_lines(summary)
    if mode == "insufficient":
        return workbench_ui._inventory_scope_lines(summary, insufficient=True)
    return []


def _check_group_result(group_name: str, summary: dict, lines: list[str]) -> None:
    spec = GROUP_SPECS[group_name]
    assert summary["status"] == spec["status"]
    if spec["status"] == "ready":
        expected_rows = [
            _expected_row(sku, spec["trusted_positions"][sku])
            for sku in workbench_ui.INVENTORY_SKUS
            if sku in spec["trusted_positions"]
        ]
        assert summary["rows"] == expected_rows
        assert summary["scope"] == {
            "day": DAY,
            "region": REGION,
            "trusted": len(spec["trusted_skus"]),
            "total": spec["total"],
            "missing": list(spec["missing"]),
            "failed": list(spec["failed"]),
        }
        assert len(lines) == 2
        text = "\n".join(lines)
        for position, sku, reason in spec["failed"]:
            assert f"{sku}（第 {position} 条：{reason}）" in text
        for sku in spec["missing"]:
            assert f"缺少可信报告的商品：{sku}" in text
        if not spec["failed"]:
            assert "未通过核验" not in text
        if not spec["missing"]:
            assert "缺少可信报告" not in text
    elif spec["status"] == "insufficient":
        assert summary["reason"] == "不足两个可信商品"
        assert "rows" not in summary
        assert summary["scope"] == {
            "day": DAY,
            "region": REGION,
            "trusted": len(spec["trusted_skus"]),
            "total": spec["total"],
            "missing": list(spec["missing"]),
            "failed": list(spec["failed"]),
        }
        assert len(lines) == 2
        text = "\n".join(lines)
        assert "核验不足" in text
        for position, sku, reason in spec["failed"]:
            assert f"{sku}（第 {position} 条：{reason}）" in text
        for sku in spec["missing"]:
            assert f"缺少可信报告的商品：{sku}" in text
    else:
        assert "rows" not in summary
        assert "scope" not in summary
        assert summary["sales"] == []
        expected_inventory = [
            {
                "sku": sku,
                "fields": [{
                    "field": field,
                    "groups": [list(group) for group in groups],
                }],
            }
            for sku, field, groups in spec["conflict"]["inventory"]
        ]
        assert summary["inventory"] == expected_inventory
        assert lines == []
        assert workbench_ui._inventory_scope_lines(summary) == []
        assert workbench_ui._inventory_scope_lines(summary, insufficient=True) == []


def _count_group(group_name: str) -> tuple[dict, list[int]]:
    spec = GROUP_SPECS[group_name]
    runs = _build_runs(group_name)
    snapshot = copy.deepcopy(runs)
    evidence_positions = {
        id(row["report"]["evidence"]): position
        for position, row in enumerate(runs, start=1)
        if isinstance(row.get("report"), dict)
    }
    calls: list[int] = []
    original = workbench_ui.evidence_links

    def counting(*args, **kwargs):
        evidence = args[1] if len(args) > 1 else kwargs.get("evidence")
        position = evidence_positions.get(id(evidence))
        assert position is not None, "evidence_links called with unknown evidence list"
        calls.append(position)
        return original(*args, **kwargs)

    workbench_ui.evidence_links = counting
    try:
        summary = workbench_ui._inventory_comparison(
            runs, current_run_id=spec["current_run_id"],
        )
        lines = _applicable_scope_lines(summary, spec)
    finally:
        workbench_ui.evidence_links = original
    assert runs == snapshot
    return summary, lines, calls


def test_group_specs_predeclare_composition_and_expectations():
    assert set(GROUP_SPECS) == {
        "window4_ea104_final",
        "window4_trusted_duplicate",
        "window25_trusted_duplicate",
        "window25_mixed_failures",
        "window25_conflict_priority",
        "window25_insufficient_single_trusted",
    }
    assert {spec["window"] for spec in GROUP_SPECS.values()} == {4, 25}
    for name, spec in GROUP_SPECS.items():
        assert spec["composition"]
        runs = _build_runs(name)
        assert len(runs) == spec["window"]
        assert runs[0]["run_id"] == spec["current_run_id"]
        trusted_positions = {
            position
            for positions in spec["trusted_positions"].values()
            for position in positions
        }
        parsed = set(spec["parsed_once_positions"])
        zero = set(spec["zero_parse_positions"])
        assert parsed.isdisjoint(zero)
        assert parsed | zero == set(range(1, spec["window"] + 1))
        assert set(spec["out_of_scope_positions"]) <= zero
        assert set(spec["out_of_scope_positions"]).isdisjoint(trusted_positions)
        assert spec["evidence_links"] == len(parsed)
        assert len(spec["failed"]) <= spec["window"]


def test_evidence_links_counted_once_per_candidate_and_out_of_scope_zero():
    for name, spec in GROUP_SPECS.items():
        summary, lines, calls = _count_group(name)
        _check_group_result(name, summary, lines)
        assert len(calls) == spec["evidence_links"]
        counts = Counter(calls)
        assert set(counts) == set(spec["parsed_once_positions"])
        assert all(count == 1 for count in counts.values())
        for position in spec["zero_parse_positions"]:
            assert counts.get(position, 0) == 0
        for position in spec["out_of_scope_positions"]:
            assert counts.get(position, 0) == 0
        payload = json.dumps(summary, ensure_ascii=False)
        for hidden in (
            "run-", "ev-", "0" * 64, "合成", "inventory_timeout",
            "missing_evidence", "inventory_status",
        ):
            assert hidden not in payload
        if spec["status"] != "conflict":
            text = "\n".join(lines)
            for hidden in (
                "run-", "ev-", "0" * 64, "合成", "inventory_timeout",
                "missing_evidence", "inventory_status",
            ):
                assert hidden not in text


def test_refresh_replaces_same_id_bad_evidence_immediately():
    runs = [
        _run(1, "B200"),
        _run(2, "C300"),
        _run(3, "A100"),
        _run(4, "B200"),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-01")
    assert summary["status"] == "ready"
    assert summary["scope"]["trusted"] == 3
    assert summary["scope"]["total"] == 3
    assert summary["scope"]["missing"] == []
    assert summary["scope"]["failed"] == []

    replacement = copy.deepcopy(runs[2]["report"])
    assert replacement["evidence"][1]["evidence_id"] == "ev-stock"
    replacement["evidence"][1]["content_hash"] = "0" * 64
    runs[2]["report"] = replacement
    bad = workbench_ui._inventory_comparison(runs, current_run_id="run-01")
    assert bad["status"] == "ready"
    assert bad["scope"] == {
        "day": DAY,
        "region": REGION,
        "trusted": 2,
        "total": 3,
        "missing": ["A100"],
        "failed": [(3, "A100", REASON_BAD_DIGEST)],
    }
    bad_text = "\n".join(workbench_ui._inventory_scope_lines(bad))
    assert "A100（第 3 条：完整报告依据未通过核验）" in bad_text
    assert "缺少可信报告的商品：A100。" in bad_text
    assert "0" * 64 not in bad_text

    runs[2]["report"] = _completed_report("run-03", "A100")
    restored = workbench_ui._inventory_comparison(runs, current_run_id="run-01")
    assert restored["status"] == "ready"
    assert restored["scope"]["trusted"] == 3
    assert restored["scope"]["missing"] == []
    assert restored["scope"]["failed"] == []
    assert [row["来源序号"] for row in restored["rows"]] == [
        "第 3 条", "第 1、4 条", "第 2 条",
    ]


def _nearest_rank_p95(values: list[float]) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1))
    return ordered[index]


def _time_group(group_name: str) -> list[float]:
    spec = GROUP_SPECS[group_name]
    runs = _build_runs(group_name)
    snapshot = copy.deepcopy(runs)
    for _ in range(WARMUP_PER_GROUP):
        summary = workbench_ui._inventory_comparison(
            runs, current_run_id=spec["current_run_id"],
        )
        _applicable_scope_lines(summary, spec)
    durations_ms: list[float] = []
    for _ in range(SAMPLES_PER_GROUP):
        started = time.perf_counter_ns()
        summary = workbench_ui._inventory_comparison(
            runs, current_run_id=spec["current_run_id"],
        )
        _applicable_scope_lines(summary, spec)
        durations_ms.append((time.perf_counter_ns() - started) / 1_000_000)
    assert runs == snapshot
    return durations_ms


def _measure_all_groups() -> dict:
    groups = []
    for name, spec in GROUP_SPECS.items():
        durations = _time_group(name)
        groups.append({
            "group": name,
            "window": spec["window"],
            "status": spec["status"],
            "trusted": len(spec["trusted_skus"]),
            "total": spec["total"],
            "failed_count": len(spec["failed"]),
            "evidence_links": spec["evidence_links"],
            "n": len(durations),
            "median_ms": round(statistics.median(durations), 3),
            "p95_ms": round(_nearest_rank_p95(durations), 3),
            "min_ms": round(min(durations), 3),
            "max_ms": round(max(durations), 3),
        })
    return {
        "protocol": PROTOCOL,
        "clock": "time.perf_counter_ns",
        "unit": "ms",
        "p50_definition": "statistics.median over independent samples",
        "p95_definition": "nearest-rank sorted[ceil(0.95*n)-1] over independent samples",
        "warmup": WARMUP_PER_GROUP,
        "samples_per_group": SAMPLES_PER_GROUP,
        "environment": {
            "python": platform.python_version(),
            "implementation": platform.python_implementation(),
            "platform": platform.system(),
            "machine": platform.machine(),
        },
        "groups": groups,
    }


def test_timing_uses_30_independent_samples_and_emits_readable_summary():
    summary = _measure_all_groups()
    assert summary["protocol"] == PROTOCOL
    assert summary["clock"] == "time.perf_counter_ns"
    assert summary["unit"] == "ms"
    assert summary["warmup"] == WARMUP_PER_GROUP
    assert summary["samples_per_group"] == SAMPLES_PER_GROUP
    assert [group["group"] for group in summary["groups"]] == list(GROUP_SPECS)
    for group in summary["groups"]:
        assert group["n"] == SAMPLES_PER_GROUP
        assert group["min_ms"] <= group["median_ms"] <= group["p95_ms"] <= group["max_ms"]
        assert group["median_ms"] >= 0
    payload = json.dumps(summary, ensure_ascii=False, sort_keys=True)
    for hidden in (
        "run-", "ev-", "0" * 64, "合成", "inventory_timeout",
        "missing_evidence", "inventory_status", "qh-2026",
    ):
        assert hidden not in payload
    warnings.warn(
        "EA-106 inventory comparison cost summary: " + payload,
        UserWarning,
        stacklevel=2,
    )
