"""EA-050: read-only same-thread sales comparison in the workbench."""

from __future__ import annotations

import copy
from pathlib import Path
import re

import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import SNAPSHOT, SalesData
from enterprise_rag.apps.enterprise_agent.tools import content_digest

from test_workbench_evidence import (
    ANALYST_TOKEN,
    VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _open_app,
    _rendered_text,
    _report,
)

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_SQL = ROOT / "migrations/enterprise_agent/005_business_snapshot.sql"
ROW_RE = re.compile(
    r"\('([^']+)',\s*'([^']+)',\s*'([^']+)',\s*'([^']+)',\s*(\d+),\s*(\d+),\s*'([^']+)'\)"
)


def _seed_rows() -> list[dict]:
    text = SNAPSHOT_SQL.read_text(encoding="utf-8")
    rows = []
    for match in ROW_RE.finditer(text):
        order_id, day, region, sku, units, price, snapshot = match.groups()
        rows.append({
            "order_id": order_id,
            "day": day,
            "region": region,
            "sku": sku,
            "units": int(units),
            "unit_price_cents": int(price),
            "snapshot": snapshot,
        })
    assert rows
    return rows


def _aggregate_sales(rows: list[dict], day: str, region: str) -> dict:
    matched = [
        row for row in rows
        if row["day"] == day and row["region"] == region and row["snapshot"] == SNAPSHOT
    ]
    return {
        "order_count": len(matched),
        "units": sum(row["units"] for row in matched),
        "revenue_cents": sum(row["units"] * row["unit_price_cents"] for row in matched),
    }


def _sales_item(
    *,
    evidence_id: str = "ev-sales",
    day: str = "2026-06-01",
    region: str = "华东",
    order_count: int = 2,
    units: int = 12,
    revenue_cents: int = 145000,
) -> dict:
    values = SalesData(
        order_count=order_count,
        units=units,
        revenue_cents=revenue_cents,
    )
    return {
        "source_type": "sql",
        "evidence_id": evidence_id,
        "snapshot": SNAPSHOT,
        "query_id": "daily_sales_v1",
        "parameters": {"day": day, "region": region},
        "data": values.model_dump(mode="json"),
        "content_hash": content_digest(values),
    }


def _audit(*, evidence_id: str = "ev-sales", status: str = "ok") -> dict:
    return {
        "tool": "sales_summary",
        "status": status,
        "code": "ok" if status == "ok" else "sql_execution_failed",
        "elapsed_ms": 1.0,
        "evidence_id": evidence_id,
    }


def _section(*, title: str = "销售汇总", evidence_id: str = "ev-sales") -> dict:
    return {"title": title, "text": "合成销售章节", "evidence_id": evidence_id}


def _sales_run(
    run_id: str,
    *,
    day: str,
    region: str,
    order_count: int,
    units: int,
    revenue_cents: int,
    kind: str = "overview",
    evidence_id: str = "ev-sales",
) -> dict:
    report = _report(
        task_id=run_id,
        sections=[_section(evidence_id=evidence_id)],
        evidence=[_sales_item(
            evidence_id=evidence_id,
            day=day,
            region=region,
            order_count=order_count,
            units=units,
            revenue_cents=revenue_cents,
        )],
        audit=[_audit(evidence_id=evidence_id)],
        missing_tools=[],
    )
    return {
        "run_id": run_id,
        "task": {"kind": kind, "day": day, "region": region, "question": "合成销售问题"},
        "report": report,
    }


def _seed_runs() -> dict[str, dict]:
    rows = _seed_rows()
    scopes = [
        ("run-east-0601", "2026-06-01", "华东"),
        ("run-east-0602", "2026-06-02", "华东"),
        ("run-south-0601", "2026-06-01", "华南"),
        ("run-south-0602", "2026-06-02", "华南"),
    ]
    runs = {}
    for run_id, day, region in scopes:
        aggregate = _aggregate_sales(rows, day, region)
        runs[run_id] = _sales_run(
            run_id,
            day=day,
            region=region,
            order_count=aggregate["order_count"],
            units=aggregate["units"],
            revenue_cents=aggregate["revenue_cents"],
        )
    return runs


def _open_analyst(monkeypatch, fake: FakeWorkbenchAPI):
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception
    assert not app.error
    return app


def _comparison_box(app):
    return next(box for box in app.selectbox if box.label == "选择另一条历史记录")


def _select_comparison(app, run_id: str) -> None:
    _comparison_box(app).select(run_id).run()


def _select_current_run(app, run_id: str) -> None:
    next(box for box in app.selectbox if box.label == "会话记录").select(run_id).run()


def _select_thread(app, thread_id: str) -> None:
    next(box for box in app.selectbox if box.label == "当前会话").select(thread_id).run()


def _assert_no_business_writes(requests: list[tuple[str, str]]) -> None:
    assert not [
        (method, path) for method, path in requests
        if method != "GET"
        or path.startswith("/agent/tasks")
        or path.endswith("/resume")
        or path == "/agent/memories"
        or path.startswith("/agent/sources/")
    ]


def _anomaly_pair(case: str) -> tuple[dict, dict]:
    runs = _seed_runs()
    current = copy.deepcopy(runs["run-east-0601"])
    other = copy.deepcopy(runs["run-east-0602"])
    if case == "different_region":
        other = copy.deepcopy(runs["run-south-0602"])
    elif case == "same_day":
        other = _sales_run(
            "run-east-0601-other",
            day="2026-06-01",
            region="华东",
            order_count=2,
            units=12,
            revenue_cents=145000,
        )
    elif case == "snapshot":
        other["report"]["evidence"][0]["snapshot"] = "other-snapshot"
    elif case == "query_version":
        other["report"]["evidence"][0]["query_id"] = "daily_sales_v2"
    elif case == "task_day_mismatch":
        other["task"]["day"] = "2026-06-01"
    elif case == "task_region_mismatch":
        other["task"]["region"] = "华南"
    elif case == "report_task_mismatch":
        other["report"]["task_id"] = "run-other"
    elif case == "missing_evidence":
        other["report"]["sections"] = []
        other["report"]["evidence"] = []
        other["report"]["audit"] = []
    elif case == "missing_sql":
        other["report"]["evidence"] = []
    elif case == "unbound_section":
        other["report"]["sections"] = []
    elif case == "ambiguous_sql":
        other["report"]["evidence"].append(copy.deepcopy(other["report"]["evidence"][0]))
    elif case == "ambiguous_calls":
        other["report"]["audit"].append(copy.deepcopy(other["report"]["audit"][0]))
    elif case == "invalid_negative":
        other["report"]["evidence"][0]["data"]["revenue_cents"] = -1
    elif case == "invalid_bool":
        other["report"]["evidence"][0]["data"]["units"] = True
    elif case == "invalid_string":
        other["report"]["evidence"][0]["data"]["order_count"] = "1"
    elif case == "extra_data":
        other["report"]["evidence"][0]["data"]["sku"] = "B200"
    elif case == "extra_parameters":
        other["report"]["evidence"][0]["parameters"]["sku"] = "B200"
    elif case == "incomplete":
        other["report"]["status"] = "partial"
        other["report"]["missing_tools"] = ["sales_summary"]
    elif case == "missing_report":
        other["report"] = None
    elif case == "wrong_task_kind":
        other["task"]["kind"] = "inventory"
    elif case == "missing_task_day":
        other["task"].pop("day")
    elif case == "current_incomplete":
        current["report"]["status"] = "partial"
        current["report"]["missing_tools"] = ["sales_summary"]
    else:
        raise AssertionError(f"unknown anomaly case {case}")
    return current, other


ANOMALY_REASONS = {
    "different_region": "地区不同",
    "same_day": "销售日期相同",
    "snapshot": "固定快照不一致",
    "query_version": "daily_sales_v1",
    "task_day_mismatch": "任务日期或地区与销售证据不一致",
    "task_region_mismatch": "任务日期或地区与销售证据不一致",
    "report_task_mismatch": "任务标识不一致",
    "missing_evidence": "未找到成功绑定的销售证据",
    "missing_sql": "未找到销售 SQL 证据",
    "unbound_section": "未成功唯一绑定",
    "ambiguous_sql": "多条 SQL 证据",
    "ambiguous_calls": "多次成功调用",
    "invalid_negative": "销售数据不符合严格契约",
    "invalid_bool": "销售数据不符合严格契约",
    "invalid_string": "销售数据不符合严格契约",
    "extra_data": "销售数据不符合严格契约",
    "extra_parameters": "销售查询参数不符合严格契约",
    "incomplete": "已取得部分结果（缺少依据：销售汇总）",
    "missing_report": "报告尚未生成",
    "wrong_task_kind": "任务类型不是销售或业务概览",
    "missing_task_day": "任务缺少有效销售日期或地区",
    "current_incomplete": "当前记录：已取得部分结果（缺少依据：销售汇总）",
}


def test_seed_sales_points_match_ea048_fixture():
    rows = _seed_rows()
    assert {row["snapshot"] for row in rows} == {SNAPSHOT}
    assert _aggregate_sales(rows, "2026-06-01", "华东") == {
        "order_count": 2,
        "units": 12,
        "revenue_cents": 145000,
    }
    assert _aggregate_sales(rows, "2026-06-02", "华东") == {
        "order_count": 1,
        "units": 4,
        "revenue_cents": 60000,
    }
    assert _aggregate_sales(rows, "2026-06-01", "华南") == {
        "order_count": 1,
        "units": 3,
        "revenue_cents": 30000,
    }
    assert _aggregate_sales(rows, "2026-06-02", "华南") == {
        "order_count": 1,
        "units": 6,
        "revenue_cents": 48000,
    }


@pytest.mark.parametrize(
    (
        "current_id",
        "other_id",
        "region",
        "order_delta",
        "unit_delta",
        "revenue_delta",
        "revenue_yuan",
    ),
    [
        ("run-east-0601", "run-east-0602", "华东", -1, -8, -85000, "-¥850.00"),
        ("run-east-0602", "run-east-0601", "华东", -1, -8, -85000, "-¥850.00"),
        ("run-south-0601", "run-south-0602", "华南", 0, 3, 18000, "¥180.00"),
        ("run-south-0602", "run-south-0601", "华南", 0, 3, 18000, "¥180.00"),
    ],
)
def test_sales_comparison_uses_integer_cents_and_keeps_later_minus_earlier(
    current_id, other_id, region, order_delta, unit_delta, revenue_delta, revenue_yuan,
):
    runs = _seed_runs()
    result = workbench_ui._sales_comparison(runs[current_id], runs[other_id])

    assert result["status"] == "ready"
    assert result["region"] == region
    assert result["earlier"]["day"] == "2026-06-01"
    assert result["later"]["day"] == "2026-06-02"
    assert result["earlier"]["section_number"] == 1
    assert result["later"]["call_number"] == 1
    assert result["difference"] == {
        "order_count": order_delta,
        "units": unit_delta,
        "revenue_cents": revenue_delta,
        "revenue_yuan": revenue_yuan,
    }


@pytest.mark.parametrize("reverse", [False, True])
def test_apptest_explicit_comparison_uses_seed_and_reverse_order(monkeypatch, reverse):
    runs = _seed_runs()
    ordered = (
        [runs["run-east-0602"], runs["run-east-0601"]]
        if reverse else [runs["run-east-0601"], runs["run-east-0602"]]
    )
    fake = FakeWorkbenchAPI(threads_enabled=True, runs={"thread-demo": ordered})
    app = _open_analyst(monkeypatch, fake)

    before = _rendered_text(app)
    assert "销售报告只读比较" in before
    assert "请显式选择另一条历史记录" in before
    assert "差额（后日−前日）" not in before
    requests_before = list(fake.requests)

    target = "run-east-0601" if reverse else "run-east-0602"
    _select_comparison(app, target)

    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "比较口径：同地区 华东 · 2026-06-01 → 2026-06-02（后日减前日）。" in rendered
    assert (
        "前日 2026-06-01 华东：2 笔订单，12 件，销售额 ¥1,450.00 · "
        "对应第 1 节「销售汇总」 / 第 1 条调用（sales_summary）"
    ) in rendered
    assert (
        "后日 2026-06-02 华东：1 笔订单，4 件，销售额 ¥600.00 · "
        "对应第 1 节「销售汇总」 / 第 1 条调用（sales_summary）"
    ) in rendered
    assert "差额（后日−前日）：订单笔数 -1 笔 · 件数 -8 件 · 金额 -¥850.00" in rendered
    assert "仅比较同地区日销售汇总（不按 SKU）" in rendered
    assert "不推断趋势、库存变化或因果关系，不发起业务请求" in rendered
    _assert_no_business_writes(fake.requests)
    assert fake.requests[len(requests_before):] == [
        ("GET", "/agent/session"),
        ("GET", "/agent/threads"),
        ("GET", "/agent/threads/thread-demo/runs"),
    ]


def test_apptest_south_seed_comparison_shows_300_to_480(monkeypatch):
    runs = _seed_runs()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={"thread-demo": [runs["run-south-0601"], runs["run-south-0602"]]},
    )
    app = _open_analyst(monkeypatch, fake)
    _select_comparison(app, "run-south-0602")

    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "前日 2026-06-01 华南：1 笔订单，3 件，销售额 ¥300.00" in rendered
    assert "后日 2026-06-02 华南：1 笔订单，6 件，销售额 ¥480.00" in rendered
    assert "差额（后日−前日）：订单笔数 0 笔 · 件数 +3 件 · 金额 ¥180.00" in rendered
    _assert_no_business_writes(fake.requests)


@pytest.mark.parametrize(("case", "expected"), ANOMALY_REASONS.items())
def test_sales_comparison_rejects_anomalies_without_difference(case, expected):
    current, other = _anomaly_pair(case)
    result = workbench_ui._sales_comparison(current, other)

    assert result["status"] == "unavailable"
    assert expected in result["reason"]
    assert "difference" not in result


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("different_region", "地区不同"),
        ("same_day", "销售日期相同"),
        ("snapshot", "固定快照不一致"),
        ("task_day_mismatch", "任务日期或地区与销售证据不一致"),
        ("missing_evidence", "未找到成功绑定的销售证据"),
        ("ambiguous_sql", "多条 SQL 证据"),
        ("invalid_negative", "销售数据不符合严格契约"),
        ("incomplete", "已取得部分结果（缺少依据：销售汇总）"),
        ("missing_report", "报告尚未生成"),
    ],
)
def test_apptest_anomalies_show_reason_and_never_a_difference(monkeypatch, case, expected):
    current, other = _anomaly_pair(case)
    fake = FakeWorkbenchAPI(threads_enabled=True, runs={"thread-demo": [current, other]})
    app = _open_analyst(monkeypatch, fake)
    assert "差额（后日−前日）" not in _rendered_text(app)

    _select_comparison(app, other["run_id"])

    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "销售报告比较：不出差额" in rendered
    assert expected in rendered
    assert "差额（后日−前日）" not in rendered
    _assert_no_business_writes(fake.requests)


def test_apptest_identity_thread_run_and_data_changes_clear_selection(monkeypatch):
    runs = _seed_runs()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={
            "thread-a": [runs["run-east-0601"], runs["run-east-0602"]],
            "thread-b": [runs["run-south-0601"], runs["run-south-0602"]],
        },
    )
    app = _open_analyst(monkeypatch, fake)

    _select_comparison(app, "run-east-0602")
    assert "差额（后日−前日）" in _rendered_text(app)

    _select_thread(app, "thread-b")
    assert not app.exception
    assert not app.error
    assert "差额（后日−前日）" not in _rendered_text(app)
    assert _comparison_box(app).value is None

    _select_comparison(app, "run-south-0602")
    assert "金额 ¥180.00" in _rendered_text(app)

    _select_thread(app, "thread-a")
    assert "差额（后日−前日）" not in _rendered_text(app)
    assert _comparison_box(app).value is None

    _select_comparison(app, "run-east-0602")
    assert "金额 -¥850.00" in _rendered_text(app)
    _select_current_run(app, "run-east-0602")
    assert not app.exception
    assert not app.error
    assert "差额（后日−前日）" not in _rendered_text(app)
    assert _comparison_box(app).value is None

    _select_comparison(app, "run-east-0601")
    assert "金额 -¥850.00" in _rendered_text(app)

    for row in fake.runs["thread-a"]:
        if row["run_id"] == "run-east-0601":
            row["report"]["evidence"][0]["data"]["revenue_cents"] = 145100
    app.run()
    assert not app.exception
    assert not app.error
    assert "差额（后日−前日）" not in _rendered_text(app)
    assert _comparison_box(app).value is None

    _select_comparison(app, "run-east-0601")
    assert not app.exception
    assert not app.error
    assert "销售报告比较：不出差额" in _rendered_text(app)
    assert "证据摘要与数据不一致" in _rendered_text(app)
    assert "差额（后日−前日）" not in _rendered_text(app)

    for row in fake.runs["thread-a"]:
        if row["run_id"] == "run-east-0601":
            item = row["report"]["evidence"][0]
            item["content_hash"] = content_digest(SalesData.model_validate(item["data"]))
    app.run()
    assert not app.exception
    assert not app.error
    assert "差额（后日−前日）" not in _rendered_text(app)
    assert _comparison_box(app).value is None

    _select_comparison(app, "run-east-0601")
    assert "金额 -¥851.00" in _rendered_text(app)

    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception
    assert not app.error
    viewer_text = _rendered_text(app)
    assert "销售报告只读比较" not in viewer_text
    assert not [box for box in app.selectbox if box.label == "选择另一条历史记录"]

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception
    assert not app.error
    assert "差额（后日−前日）" not in _rendered_text(app)
    assert _comparison_box(app).value is None
    _assert_no_business_writes(fake.requests)


def test_apptest_comparison_selection_preserves_evidence_location_without_execution(monkeypatch):
    runs = _seed_runs()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={"thread-demo": [runs["run-east-0601"], runs["run-east-0602"]]},
    )
    app = _open_analyst(monkeypatch, fake)
    _select_comparison(app, "run-east-0602")
    assert "差额（后日−前日）" in _rendered_text(app)

    locate = next(button for button in app.button if button.label == "定位对应章节")
    locate.click().run()

    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "▶ 当前定位章节" in rendered
    assert "差额（后日−前日）" in rendered
    assert _comparison_box(app).value == "run-east-0602"
    _assert_no_business_writes(fake.requests)
