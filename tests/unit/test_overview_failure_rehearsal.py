"""EA-070: offline same-thread overview rehearsal with persistent inventory failure.

Reuses EA-048/EA-052's DemoHarness so the workbench runs through the real
AppTest UI, in-process FastAPI routes, bearer authentication, thread ownership,
session store and LangGraph graph. Only the model planner, business tools, RAG
boundary and Redis limiter are synthetic. The first overview succeeds; the
second overview reuses the same thread, day, region and SKU while only the
inventory tool persistently fails. No report payload is preloaded and no
internal selection function replaces the UI flow.
"""

from __future__ import annotations

from hashlib import sha256
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent.contracts import (
    APIEvidence,
    InventoryData,
    PolicyEvidence,
    SQLEvidence,
    SalesData,
    inventory_status,
    sales_summary,
    warehouse_policy,
)
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure, content_digest
from enterprise_rag.core.citations import DocumentLocator, Evidence

from test_workbench_api import (
    ANALYST_TOKEN,
    VIEWER_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _assert_no_leak,
    _auth,
    _click,
    _evidence_hidden,
    _json_objects,
    _memory_values,
)
from test_workbench_scenarios import _block_text, _section_blocks, _select_index
from test_demo_rehearsal import (
    DemoRAG,
    POLICY_HEADING,
    POLICY_PASSAGE,
    SALES_SECOND_TEXT,
    SNAPSHOT,
    STOCK_C300_TEXT,
    _aggregate_sales,
    _memory_api,
    _snapshot_rows,
    _work_snapshot,
)
from test_comparison_rehearsal import (
    ComparisonHarness,
    ComparisonTools,
    THRESHOLD_CAPTION,
    _comparison_box,
    _select_record,
    _submit,
)

OVERVIEW_QUESTION = "核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。"
PARTIAL_STATUS = "已取得部分结果。部分工具未能提供可核查的证据。"
MISSING_INVENTORY_CAPTION = (
    "库存依据缺失：无法判断是否低于安全库存，不给出补货结论；"
    "报告中已有的销售与制度证据仍按原样保留。"
)


class OverviewFailureTools(ComparisonTools):
    """Production-shaped demo tools with a switchable persistent inventory failure."""

    def __init__(self):
        super().__init__()
        self.fail_inventory = False

    def execute(self, params):
        if isinstance(params, sales_summary):
            self.calls.append(("sales_summary", params.model_dump(mode="json")))
            aggregate = self.sales[(params.day, params.region)]
            data = SalesData(
                order_count=aggregate["order_count"],
                units=aggregate["units"],
                revenue_cents=aggregate["revenue_cents"],
            )
            return SQLEvidence(
                evidence_id=f"ev-sales-{len(self.calls)}",
                parameters=params,
                data=data,
                content_hash=content_digest(data),
            )
        if isinstance(params, inventory_status):
            self.calls.append(("inventory_status", params.model_dump(mode="json")))
            if self.fail_inventory:
                raise ToolFailure("inventory_unavailable")
            item = self.inventory[params.sku]
            data = InventoryData(
                sku=params.sku,
                snapshot=SNAPSHOT,
                on_hand=item["on_hand"],
                reserved=item["reserved"],
                safety_stock=item["safety_stock"],
            )
            return APIEvidence(
                evidence_id=f"ev-stock-{len(self.calls)}",
                endpoint=f"/inventory/{params.sku}",
                data=data,
                content_hash=content_digest(data),
            )
        if isinstance(params, warehouse_policy):
            self.calls.append(("warehouse_policy", params.model_dump(mode="json")))
            evidence_id = f"ev-policy-{len(self.calls)}"
            locator = DocumentLocator(
                version_id=self.version_id,
                parser_profile_id="parser-demo",
                unit_id=self.unit_id,
                start_line=1,
                end_line=2,
                paragraph_id="para-demo",
                start=0,
                end=len(POLICY_PASSAGE),
                chunk_id=uuid4(),
                heading_path=[POLICY_HEADING],
            )
            document = Evidence(
                evidence_id=evidence_id,
                scope_id="scope-demo",
                source_id=self.source_id,
                locator=locator,
                content=POLICY_PASSAGE,
                content_hash=sha256(POLICY_PASSAGE.encode()).hexdigest(),
            )
            return PolicyEvidence(evidence_id=evidence_id, document=document)
        raise AssertionError(f"unexpected tool parameters {type(params).__name__}")


class OverviewFailureHarness(ComparisonHarness):
    """EA-052 harness with four sales scopes and switchable inventory failure."""

    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.tools = OverviewFailureTools()
        rows = _snapshot_rows()
        self.tools.sales = {
            (day, region): _aggregate_sales(rows, day, region)
            for day in ("2026-06-01", "2026-06-02")
            for region in ("华东", "华南")
        }
        self.rag = DemoRAG(self.tools)


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = OverviewFailureHarness(monkeypatch)
    app = h.build_app()
    with TestClient(app) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def _runs(harness, thread_id: str) -> list[dict]:
    response = harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(ANALYST_TOKEN),
    )
    assert response.status_code == 200
    return response.json()


def _assert_first_report(report: dict) -> tuple[str, str]:
    assert report["status"] == "completed"
    assert report["stop_reason"] == "done"
    assert report["missing_tools"] == []
    assert [item["source_type"] for item in report["evidence"]] == [
        "sql", "api", "document",
    ]
    assert [section["title"] for section in report["sections"]] == [
        "销售汇总", "库存快照", "仓库制度原文",
    ]
    assert [
        (step["tool"], step["status"], step["attempt"], step["reused"])
        for step in report["audit"]
    ] == [
        ("sales_summary", "ok", 1, False),
        ("inventory_status", "ok", 1, False),
        ("warehouse_policy", "ok", 1, False),
    ]
    inventory = next(
        item for item in report["evidence"] if item["source_type"] == "api"
    )
    assert inventory["endpoint"] == "/inventory/C300"
    assert inventory["data"] == {
        "sku": "C300", "snapshot": SNAPSHOT,
        "on_hand": 11, "reserved": 1, "safety_stock": 9,
    }
    assert inventory["content_hash"] == content_digest(
        InventoryData.model_validate(inventory["data"])
    )
    inventory_step = next(
        step for step in report["audit"] if step["tool"] == "inventory_status"
    )
    assert inventory_step["evidence_id"] == inventory["evidence_id"]
    assert inventory_step["execution_key"]
    return inventory["evidence_id"], inventory_step["execution_key"]


def _assert_second_report(
    report: dict, *, first_inventory_id: str, first_inventory_key: str,
) -> str:
    assert report["status"] == "partial"
    assert report["stop_reason"] == "missing_evidence"
    assert report["missing_tools"] == ["inventory_status"]
    assert [item["source_type"] for item in report["evidence"]] == ["sql", "document"]
    assert [section["title"] for section in report["sections"]] == [
        "销售汇总", "仓库制度原文",
    ]
    assert [section["evidence_id"] for section in report["sections"]] == [
        item["evidence_id"] for item in report["evidence"]
    ]
    assert [
        (step["tool"], step["status"], step["code"], step["attempt"], step["reused"])
        for step in report["audit"]
    ] == [
        ("sales_summary", "ok", "ok", 1, False),
        ("inventory_status", "failed", "inventory_unavailable", 1, False),
        ("inventory_status", "failed", "inventory_unavailable", 2, False),
        ("warehouse_policy", "ok", "ok", 1, False),
    ]
    assert report["retries"] == 1
    assert report["reused_results"] == 0

    sales_evidence = next(
        item for item in report["evidence"] if item["source_type"] == "sql"
    )
    policy_evidence = next(
        item for item in report["evidence"] if item["source_type"] == "document"
    )
    sales_step = next(
        step for step in report["audit"] if step["tool"] == "sales_summary"
    )
    policy_step = next(
        step for step in report["audit"] if step["tool"] == "warehouse_policy"
    )
    assert sales_step["evidence_id"] == sales_evidence["evidence_id"]
    assert policy_step["evidence_id"] == policy_evidence["evidence_id"]

    inventory_steps = [
        step for step in report["audit"] if step["tool"] == "inventory_status"
    ]
    assert len(inventory_steps) == 2
    assert all(step["evidence_id"] is None for step in inventory_steps)
    assert inventory_steps[0]["execution_key"] == inventory_steps[1]["execution_key"]
    assert inventory_steps[0]["execution_key"] != first_inventory_key
    assert first_inventory_key not in {
        step["execution_key"] for step in report["audit"]
    }
    assert first_inventory_id not in {
        item["evidence_id"] for item in report["evidence"]
    }
    assert first_inventory_id not in {
        step["evidence_id"] for step in report["audit"]
    }
    assert not any(item["source_type"] == "api" for item in report["evidence"])
    return inventory_steps[0]["execution_key"]


def test_apptest_same_thread_same_sku_overview_inventory_failure_and_switch(harness):
    app = harness.open_app()
    assert not app.exception and not app.error
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    _click(app, "载入演示制度")
    assert not app.exception and not app.error
    _click(app, "新建会话")
    assert not app.exception and not app.error
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value
    assert harness.requests("POST", "/agent/threads")[-1]["status"] == 201

    _submit(
        app, kind="overview", day="2026-06-02", region="华南",
        question=OVERVIEW_QUESTION, sku="C300",
    )
    assert not app.exception and not app.error
    first_run = harness.requests("PUT")[0]["path"].split("/")[5]
    first_text = _all_text(app)
    assert SALES_SECOND_TEXT in first_text
    assert STOCK_C300_TEXT in first_text
    assert POLICY_PASSAGE in first_text
    assert THRESHOLD_CAPTION in first_text
    assert "缺少依据：" not in first_text
    assert len(_section_blocks(app)) == 3

    harness.tools.fail_inventory = True
    _submit(
        app, kind="overview", day="2026-06-02", region="华南",
        question=OVERVIEW_QUESTION, sku="C300",
    )
    assert not app.exception and not app.error
    second_run = harness.requests("PUT")[1]["path"].split("/")[5]
    assert first_run != second_run
    assert {entry["path"].split("/")[3] for entry in harness.requests("PUT")} == {thread_id}
    assert not harness.requests("POST", "/agent/tasks")
    assert not [entry for entry in harness.requests("POST") if entry["path"].endswith("/resume")]

    second_text = _all_text(app)
    assert PARTIAL_STATUS in second_text
    assert "缺少依据：库存快照" in second_text
    assert "缺失依据关联：库存快照" in second_text
    assert "审计序号 2 · 失败 · 库存服务不可用" in second_text
    assert "审计序号 3 · 失败 · 库存服务不可用" in second_text
    assert "说明：全局停止原因仅描述任务整体，不等同于某个具体工具失败。" in second_text
    assert MISSING_INVENTORY_CAPTION in second_text
    assert SALES_SECOND_TEXT in second_text
    assert POLICY_PASSAGE in second_text
    assert STOCK_C300_TEXT not in second_text
    assert THRESHOLD_CAPTION not in second_text
    assert "高于安全库存" not in second_text
    assert "共 4 条审计记录 · 成功 2 · 拒绝 0 · 失败 2 · 其中已确认复用 0 条" in second_text
    assert second_text.count("结果摘要：库存服务暂不可用，未取得有效结果") == 2
    assert "结果摘要：销售汇总结果已纳入报告" in second_text
    assert "结果摘要：仓库制度结果已纳入报告" in second_text
    assert "已复用 · 原记录耗时" not in second_text
    second_sections = [_block_text(block) for block in _section_blocks(app)]
    assert len(second_sections) == 2
    assert any("销售汇总" in text and SALES_SECOND_TEXT in text for text in second_sections)
    assert any("仓库制度" in text and POLICY_PASSAGE in text for text in second_sections)
    assert not any("库存快照" in text for text in second_sections)

    runs = _runs(harness, thread_id)
    by_id = {row["run_id"]: row for row in runs}
    assert set(by_id) == {first_run, second_run}
    first_inventory_id, first_inventory_key = _assert_first_report(by_id[first_run]["report"])
    second_inventory_key = _assert_second_report(
        by_id[second_run]["report"],
        first_inventory_id=first_inventory_id,
        first_inventory_key=first_inventory_key,
    )
    assert second_inventory_key not in {
        step["execution_key"] for step in by_id[first_run]["report"]["audit"]
    }

    run1_attempts = [
        row for row in harness.store.attempt_rows if str(row["run"]) == first_run
    ]
    run2_attempts = [
        row for row in harness.store.attempt_rows if str(row["run"]) == second_run
    ]
    assert [row["tool"] for row in run1_attempts] == [
        "sales_summary", "inventory_status", "warehouse_policy",
    ]
    assert all(row["evidence"] is not None for row in run1_attempts)
    assert [row["tool"] for row in run2_attempts] == [
        "sales_summary", "inventory_status", "inventory_status", "warehouse_policy",
    ]
    failed_inventory = [
        row for row in run2_attempts if row["tool"] == "inventory_status"
    ]
    assert [row["attempt"] for row in failed_inventory] == [1, 2]
    assert all(row["evidence"] is None for row in failed_inventory)
    assert all(row["audit"]["code"] == "inventory_unavailable" for row in failed_inventory)
    assert {row["execution_key"] for row in failed_inventory} == {second_inventory_key}

    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 2, "thread_posts": 1, "resumes": 0,
        "planner": 4, "tools": 7, "attempts": 7, "runs": 2,
    }
    assert not harness.requests("GET", "/agent/memories")

    _select_index(app, "查看单次调用依据", 1)
    assert not app.exception and not app.error
    failed_text = _all_text(app)
    assert "**第 2 条调用依据** · 库存快照 · 失败" in failed_text
    assert "采纳判定：未采纳（该次调用未成功）" in failed_text
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in failed_text
    assert "第 1 次尝试 · 状态码 库存服务不可用" in failed_text
    assert "报告采纳：未纳入（该次调用未成功，不参与报告采纳）" in failed_text
    assert "对应依据：库存 HTTP API" not in failed_text
    assert _work_snapshot(harness) == baseline

    _select_index(app, "查看单次调用依据", 2)
    assert not app.exception and not app.error
    failed_second_text = _all_text(app)
    assert "**第 3 条调用依据** · 库存快照 · 失败" in failed_second_text
    assert "采纳判定：未采纳（该次调用未成功）" in failed_second_text
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in failed_second_text
    assert "第 2 次尝试 · 状态码 库存服务不可用" in failed_second_text
    assert "报告采纳：未纳入（该次调用未成功，不参与报告采纳）" in failed_second_text
    assert _work_snapshot(harness) == baseline

    _select_index(app, "查看单次调用依据", 0)
    assert not app.exception and not app.error
    sales_text = _all_text(app)
    assert "对应报告章节：第 1 节 · 销售汇总" in sales_text
    assert "对应依据：PostgreSQL 销售汇总" in sales_text
    assert _work_snapshot(harness) == baseline

    _select_index(app, "查看单次调用依据", 3)
    assert not app.exception and not app.error
    policy_text = _all_text(app)
    assert "对应报告章节：第 2 节 · 仓库制度原文" in policy_text
    assert "对应依据：仓库制度原文" in policy_text
    assert "原文第 1–2 行" in policy_text
    assert _work_snapshot(harness) == baseline

    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    assert "▶ 当前定位章节" in [caption.value for caption in app.caption]
    assert next(
        expander for expander in app.expander if expander.label == "仓库制度原文"
    ).proto.expanded is True
    assert _work_snapshot(harness) == baseline

    _click(app, "定位对应调用", index=1)
    assert not app.exception and not app.error
    assert next(
        box for box in app.selectbox if box.label == "查看单次调用依据"
    ).value == 3
    assert "对应报告章节：第 2 节 · 仓库制度原文" in _all_text(app)
    assert _work_snapshot(harness) == baseline

    memory_before = _memory_api(harness, thread_id)
    hidden = [
        ANALYST_TOKEN, VIEWER_TOKEN, thread_id,
        str(harness.tools.source_id), str(harness.tools.version_id),
        str(harness.tools.unit_id),
        *_evidence_hidden(runs), *_memory_values(memory_before),
    ]
    _assert_no_leak(app, hidden)
    assert "?token" not in _all_text(app)
    for payload in _json_objects(app):
        assert set(payload) <= {"查询", "查询参数", "业务数据", "接口"}

    for target in (first_run, second_run, first_run, second_run):
        _select_record(app, target)
        assert not app.exception and not app.error
        text = _all_text(app)
        assert _comparison_box(app).value is None
        assert "差额（后日−前日）" not in text
        if target == first_run:
            assert SALES_SECOND_TEXT in text
            assert STOCK_C300_TEXT in text
            assert POLICY_PASSAGE in text
            assert THRESHOLD_CAPTION in text
            assert "缺少依据：" not in text
        else:
            assert SALES_SECOND_TEXT in text
            assert POLICY_PASSAGE in text
            assert STOCK_C300_TEXT not in text
            assert THRESHOLD_CAPTION not in text
            assert "缺少依据：库存快照" in text
        assert _work_snapshot(harness) == baseline
        _assert_no_leak(app, hidden)

    assert _memory_api(harness, thread_id) == memory_before
