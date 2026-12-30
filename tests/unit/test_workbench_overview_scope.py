"""EA-080: business-overview scope notice and same-thread evidence isolation."""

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

from test_comparison_rehearsal import THRESHOLD_CAPTION, _select_record, _submit
from test_demo_rehearsal import (
    DemoHarness,
    DemoRAG,
    DemoTools,
    POLICY_HEADING,
    POLICY_PASSAGE,
    SALES_SECOND_TEXT,
    SNAPSHOT,
    STOCK_C300_TEXT,
    _aggregate_sales,
    _snapshot_rows,
    _work_snapshot,
)
from test_workbench_api import (
    ANALYST_TOKEN,
    VIEWER_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _auth,
    _click,
    _json_objects,
    _select,
)
from test_workbench_scenarios import (
    ANALYST_TOKEN as SCENARIO_ANALYST_TOKEN,
    ScenarioAPI,
    _audit,
    _open_app,
    _report,
    _report_for_kind,
    _sales_evidence,
    _select_index,
)

C300_SCOPE_NOTICE = (
    "口径提示：销售为 2026-06-02 华南的日地区汇总（不是商品明细）；"
    "库存为 C300 的独立商品快照（可用 10，安全库存 9）。"
    "不能据销售汇总归因到 C300；低于安全库存本身不证明账实不符，也不触发盘点差异登记。"
)
B200_SCOPE_NOTICE = (
    "口径提示：销售为 2026-06-02 华南的日地区汇总（不是商品明细）；"
    "库存为 B200 的独立商品快照（可用 5，安全库存 8）。"
    "不能据销售汇总归因到 B200；低于安全库存本身不证明账实不符，也不触发盘点差异登记。"
)
B200_STOCK_TEXT = "B200 在库 7 件，预留 2 件，可用 5 件，安全库存 8 件。"
B200_THRESHOLD_CAPTION = (
    "安全库存对比：B200 · 可用量 5 · 安全库存 8 · 低于安全库存 3 · 固定快照 qh-2026-06-v1"
)
MISSING_INVENTORY_CAPTION = (
    "库存依据缺失：无法判断是否低于安全库存，不给出补货结论；"
    "报告中已有的销售与制度证据仍按原样保留。"
)


class OverviewScopeTools(DemoTools):
    """Demo tools with per-run evidence IDs and a switchable inventory failure."""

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
                evidence_id=f"ev-sales-scope-{len(self.calls)}",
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
                evidence_id=f"ev-stock-scope-{len(self.calls)}",
                endpoint=f"/inventory/{params.sku}",
                data=data,
                content_hash=content_digest(data),
            )
        if isinstance(params, warehouse_policy):
            self.calls.append(("warehouse_policy", params.model_dump(mode="json")))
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
                evidence_id=f"ev-policy-scope-{len(self.calls)}",
                scope_id="scope-demo",
                source_id=self.source_id,
                locator=locator,
                content=POLICY_PASSAGE,
                content_hash=sha256(POLICY_PASSAGE.encode()).hexdigest(),
            )
            return PolicyEvidence(
                evidence_id=f"ev-policy-scope-{len(self.calls)}",
                document=document,
            )
        raise AssertionError("unexpected tool parameters")


class OverviewScopeHarness(DemoHarness):
    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.tools = OverviewScopeTools()
        self.rag = DemoRAG(self.tools)
        rows = _snapshot_rows()
        self.tools.sales = {
            (day, region): _aggregate_sales(rows, day, region)
            for day in ("2026-06-01", "2026-06-02")
            for region in ("华东", "华南")
        }


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = OverviewScopeHarness(monkeypatch)
    app = h.build_app()
    with TestClient(app) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def _scope_captions(app) -> list[str]:
    return [
        caption.value
        for caption in app.caption
        if isinstance(caption.value, str) and caption.value.startswith("口径提示：")
    ]


def _threshold_payloads(app) -> list[dict]:
    payloads = []
    for payload in _json_objects(app):
        business = payload.get("业务数据")
        if not isinstance(business, dict):
            continue
        summary = business.get("安全库存对比")
        if isinstance(summary, dict):
            payloads.append(summary)
    return payloads


def _open_analyst_harness(harness):
    app = harness.open_app()
    assert not app.exception and not app.error
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    _click(app, "载入演示制度")
    assert not app.exception and not app.error
    _click(app, "新建会话")
    assert not app.exception and not app.error
    return app


def _runs(harness, thread_id: str) -> dict[str, dict]:
    response = harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(ANALYST_TOKEN),
    )
    assert response.status_code == 200
    return {row["run_id"]: row for row in response.json()}


def test_apptest_same_thread_overview_scope_switches_c300_to_b200(harness):
    app = _open_analyst_harness(harness)
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value

    _submit(
        app,
        kind="overview",
        day="2026-06-02",
        region="华南",
        sku="C300",
        question="核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。",
    )
    assert not app.exception and not app.error
    c300_run = harness.requests("PUT")[-1]["path"].split("/")[5]
    c300_text = _all_text(app)
    assert SALES_SECOND_TEXT in c300_text
    assert STOCK_C300_TEXT in c300_text
    assert THRESHOLD_CAPTION in c300_text
    assert B200_STOCK_TEXT not in c300_text
    assert B200_THRESHOLD_CAPTION not in c300_text
    assert _scope_captions(app) == [C300_SCOPE_NOTICE]

    _submit(
        app,
        kind="overview",
        day="2026-06-02",
        region="华南",
        sku="B200",
        question="核对 2026-06-02 华南销售与 B200 库存，并引用盘点差异制度。",
    )
    assert not app.exception and not app.error
    b200_run = harness.requests("PUT")[-1]["path"].split("/")[5]
    assert b200_run != c300_run
    b200_text = _all_text(app)
    assert SALES_SECOND_TEXT in b200_text
    assert B200_STOCK_TEXT in b200_text
    assert B200_THRESHOLD_CAPTION in b200_text
    assert STOCK_C300_TEXT not in b200_text
    assert THRESHOLD_CAPTION not in b200_text
    assert _scope_captions(app) == [B200_SCOPE_NOTICE]
    for forbidden in ("B200 实销", "B200 售出", "B200 销量", "建议采购", "应采购", "需采购"):
        assert forbidden not in b200_text

    _select_index(app, "查看单次调用依据", 1)
    assert not app.exception and not app.error
    assert {item["SKU"] for item in _threshold_payloads(app)} == {"B200"}
    assert "对应依据：库存 HTTP API" in _all_text(app)

    _select_record(app, c300_run)
    assert not app.exception and not app.error
    c300_switched = _all_text(app)
    assert C300_SCOPE_NOTICE in [caption.value for caption in app.caption]
    assert STOCK_C300_TEXT in c300_switched
    assert B200_STOCK_TEXT not in c300_switched
    assert B200_THRESHOLD_CAPTION not in c300_switched
    _select_index(app, "查看单次调用依据", 1)
    assert {item["SKU"] for item in _threshold_payloads(app)} == {"C300"}

    _select_record(app, b200_run)
    assert not app.exception and not app.error
    b200_switched = _all_text(app)
    assert B200_SCOPE_NOTICE in [caption.value for caption in app.caption]
    assert B200_STOCK_TEXT in b200_switched
    assert STOCK_C300_TEXT not in b200_switched
    assert THRESHOLD_CAPTION not in b200_switched
    _select_index(app, "查看单次调用依据", 1)
    assert {item["SKU"] for item in _threshold_payloads(app)} == {"B200"}

    runs = _runs(harness, thread_id)
    c300_report = runs[c300_run]["report"]
    b200_report = runs[b200_run]["report"]
    assert runs[c300_run]["task"]["sku"] == "C300"
    assert runs[b200_run]["task"]["sku"] == "B200"
    c300_inventory = next(item for item in c300_report["evidence"] if item["source_type"] == "api")
    b200_inventory = next(item for item in b200_report["evidence"] if item["source_type"] == "api")
    assert c300_inventory["endpoint"] == "/inventory/C300"
    assert b200_inventory["endpoint"] == "/inventory/B200"
    assert c300_inventory["evidence_id"] != b200_inventory["evidence_id"]
    assert {
        item["evidence_id"] for item in c300_report["evidence"]
    }.isdisjoint({item["evidence_id"] for item in b200_report["evidence"]})

    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 2,
        "thread_posts": 1,
        "resumes": 0,
        "planner": 4,
        "tools": 6,
        "attempts": 6,
        "runs": 2,
    }
    assert not harness.requests("GET", "/agent/memories")
    assert not harness.requests("POST", "/agent/tasks")

    switch_start = len(harness.http_log)
    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    viewer_text = _all_text(app)
    assert "制度查阅" in viewer_text
    assert "当前会话" not in [box.label for box in app.selectbox]
    assert "会话记录" not in [box.label for box in app.selectbox]
    assert "业务概览" not in next(box for box in app.selectbox if box.label == "任务类型").options
    assert C300_SCOPE_NOTICE not in viewer_text
    assert B200_SCOPE_NOTICE not in viewer_text
    assert STOCK_C300_TEXT not in viewer_text
    assert B200_STOCK_TEXT not in viewer_text
    assert not any(thread_id in entry["path"] for entry in harness.http_log[switch_start:])
    assert harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(VIEWER_TOKEN),
    ).status_code == 404

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    restored_text = _all_text(app)
    assert "分析员" in restored_text
    assert B200_SCOPE_NOTICE in restored_text
    assert next(box for box in app.selectbox if box.label == "会话记录").value == b200_run
    assert _work_snapshot(harness) == baseline
    assert not harness.requests("GET", "/agent/memories")


def test_apptest_inventory_failure_does_not_show_scope_notice_or_reuse_old_threshold(harness):
    app = _open_analyst_harness(harness)
    _submit(
        app,
        kind="overview",
        day="2026-06-02",
        region="华南",
        sku="C300",
        question="核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。",
    )
    assert not app.exception and not app.error
    assert _scope_captions(app) == [C300_SCOPE_NOTICE]

    harness.tools.fail_inventory = True
    _submit(
        app,
        kind="overview",
        day="2026-06-02",
        region="华南",
        sku="B200",
        question="核对 2026-06-02 华南销售与 B200 库存，并引用盘点差异制度。",
    )
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "已取得部分结果。部分工具未能提供可核查的证据。" in text
    assert "缺少依据：库存快照" in text
    assert MISSING_INVENTORY_CAPTION in text
    assert _scope_captions(app) == []
    assert "口径提示：" not in text
    assert B200_STOCK_TEXT not in text
    assert STOCK_C300_TEXT not in text
    assert B200_THRESHOLD_CAPTION not in text
    assert THRESHOLD_CAPTION not in text
    assert SALES_SECOND_TEXT in text

    _select_index(app, "查看单次调用依据", 1)
    assert not app.exception and not app.error
    failed_text = _all_text(app)
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in failed_text
    assert "对应依据：库存 HTTP API" not in failed_text

    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 2,
        "thread_posts": 1,
        "resumes": 0,
        "planner": 4,
        "tools": 7,
        "attempts": 7,
        "runs": 2,
    }
    assert not harness.requests("GET", "/agent/memories")
    assert not harness.requests("POST", "/agent/tasks")


def _inventory_evidence(sku: str, evidence_id: str, *, endpoint: str | None = None) -> dict:
    values = {
        "B200": (7, 2, 8),
        "C300": (11, 1, 9),
    }
    on_hand, reserved, safety_stock = values[sku]
    data = InventoryData(
        sku=sku,
        snapshot=SNAPSHOT,
        on_hand=on_hand,
        reserved=reserved,
        safety_stock=safety_stock,
    )
    return {
        "source_type": "api",
        "evidence_id": evidence_id,
        "snapshot": SNAPSHOT,
        "endpoint": endpoint or f"/inventory/{sku}",
        "data": data.model_dump(mode="json"),
        "content_hash": content_digest(data),
    }


def test_apptest_single_modes_and_unverified_inventory_do_not_show_scope_notice(monkeypatch):
    sales = _sales_evidence()
    sales["evidence_id"] = "ev-sales-scope-negative"
    sales_section = {"title": "销售汇总", "text": "2026-06-01 华东：4 笔订单，共 11 件，销售额 ¥2,380.00。", "evidence_id": sales["evidence_id"]}
    sales_audit = _audit("sales_summary", sales["evidence_id"], "call-sales-negative")

    inventory_only = _inventory_evidence("B200", "ev-stock-only")
    inventory_only_report = _report(
        "run-inventory-only",
        sections=[{"title": "库存快照", "text": B200_STOCK_TEXT, "evidence_id": "ev-stock-only"}],
        evidence=[inventory_only],
        audit=[_audit("inventory_status", "ev-stock-only", "call-stock-only")],
    )

    mismatch = _inventory_evidence(
        "B200", "ev-stock-mismatch", endpoint="/inventory/C300",
    )
    mismatch_report = _report(
        "run-inventory-mismatch",
        sections=[
            sales_section,
            {"title": "库存快照", "text": B200_STOCK_TEXT, "evidence_id": mismatch["evidence_id"]},
        ],
        evidence=[sales, mismatch],
        audit=[
            sales_audit,
            _audit("inventory_status", mismatch["evidence_id"], "call-stock-mismatch"),
        ],
    )

    missing = _inventory_evidence("B200", "ev-stock-missing")
    missing_report = _report(
        "run-inventory-missing",
        sections=[
            sales_section,
            {"title": "库存快照", "text": B200_STOCK_TEXT, "evidence_id": missing["evidence_id"]},
        ],
        evidence=[sales, missing],
        missing_tools=["inventory_status"],
        audit=[
            sales_audit,
            _audit("inventory_status", missing["evidence_id"], "call-stock-missing"),
        ],
    )

    task_mismatch = _inventory_evidence("C300", "ev-stock-task-mismatch")
    task_mismatch_report = _report(
        "run-task-mismatch",
        sections=[
            sales_section,
            {"title": "库存快照", "text": STOCK_C300_TEXT, "evidence_id": task_mismatch["evidence_id"]},
        ],
        evidence=[sales, task_mismatch],
        audit=[
            sales_audit,
            _audit("inventory_status", task_mismatch["evidence_id"], "call-stock-task-mismatch"),
        ],
    )

    fake = ScenarioAPI(runs={"thread-a": [
        {
            "run_id": "run-sales-only",
            "task": {"kind": "sales"},
            "report": _report_for_kind("sales", "run-sales-only"),
        },
        {
            "run_id": "run-inventory-only",
            "task": {"kind": "inventory"},
            "report": inventory_only_report,
        },
        {
            "run_id": "run-policy-only",
            "task": {"kind": "policy"},
            "report": _report_for_kind("policy", "run-policy-only"),
        },
        {
            "run_id": "run-inventory-mismatch",
            "task": {"kind": "overview"},
            "report": mismatch_report,
        },
        {
            "run_id": "run-inventory-missing",
            "task": {"kind": "overview"},
            "report": missing_report,
        },
        {
            "run_id": "run-task-mismatch",
            "task": {
                "kind": "overview",
                "day": "2026-06-01",
                "region": "华东",
                "sku": "B200",
            },
            "report": task_mismatch_report,
        },
    ]})
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(SCENARIO_ANALYST_TOKEN).run()
    assert not app.exception and not app.error

    _select(app, "会话记录", "run-sales-only")
    assert not app.exception and not app.error
    assert _scope_captions(app) == []
    assert "2026-06-01 华东：4 笔订单，共 11 件，销售额 ¥2,380.00。" in _all_text(app)

    _select(app, "会话记录", "run-inventory-only")
    assert not app.exception and not app.error
    assert _scope_captions(app) == []
    assert B200_THRESHOLD_CAPTION in _all_text(app)

    _select(app, "会话记录", "run-policy-only")
    assert not app.exception and not app.error
    assert _scope_captions(app) == []
    assert "盘点差异须在 24 小时内登记。" in _all_text(app)

    _select(app, "会话记录", "run-inventory-mismatch")
    assert not app.exception and not app.error
    mismatch_text = _all_text(app)
    assert _scope_captions(app) == []
    assert "未形成肯定结论（库存接口不匹配）" in mismatch_text
    assert B200_THRESHOLD_CAPTION not in mismatch_text

    _select(app, "会话记录", "run-inventory-missing")
    assert not app.exception and not app.error
    missing_text = _all_text(app)
    assert _scope_captions(app) == []
    assert "库存依据声明缺失" in missing_text
    assert B200_THRESHOLD_CAPTION not in missing_text

    _select(app, "会话记录", "run-task-mismatch")
    assert not app.exception and not app.error
    assert _scope_captions(app) == []
    assert "口径提示：" not in _all_text(app)
    assert not any(
        method in {"POST", "PUT", "PATCH", "DELETE"} and path != "/agent/session"
        for method, path in fake.requests
    )
