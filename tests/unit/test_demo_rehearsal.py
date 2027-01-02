"""EA-048: offline rehearsal of the EnterpriseAgent demo and seed reconciliation.

The workbench test reuses EA-043's in-process FastAPI TestClient transport,
real bearer authentication, thread ownership, SessionService and LangGraph
graph, plus AppTest against the real Streamlit UI. Only external services and
the model/tool layer are synthetic; the synthetic business values are parsed
read-only from the fixed demo seed files. No HTTP report payload is preloaded.
"""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
from langchain_core.messages import AIMessage, HumanMessage
import pytest

from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.apps.enterprise_agent.contracts import (
    APIEvidence, InventoryData, PolicyEvidence, SQLEvidence, SalesData,
    inventory_status, sales_summary, warehouse_policy,
)
from enterprise_rag.apps.enterprise_agent.tools import content_digest
from enterprise_rag.apps.enterprise_agent.ui import SOURCE_EXCERPT_VERIFIED_NOTE
from enterprise_rag.core.citations import DocumentLocator, Evidence
from enterprise_rag.core.documents import DocumentNotFound, IngestResult, SourceView

from test_workbench_api import (
    ANALYST_TOKEN, VIEWER_TOKEN, WorkbenchHarness, _FakeRedisFactory,
    _all_text, _assert_no_leak, _auth, _click, _evidence_hidden,
    _json_objects, _memory_values, _select, _set_question,
)

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_SQL = ROOT / "migrations/enterprise_agent/005_business_snapshot.sql"
INVENTORY_JSON = ROOT / "data/enterprise_agent/demo/inventory.json"
POLICY_MD = ROOT / "data/samples/enterprise_inventory.md"

HIDDEN_QUERY_TOKEN = "ea048-hidden-query-token"
SNAPSHOT = "qh-2026-06-v1"
POLICY_HEADING = "盘点异常"
SALES_FIRST_TEXT = "2026-06-01 华东：2 笔订单，共 12 件，销售额 ¥1,450.00。"
SALES_SECOND_TEXT = "2026-06-02 华南：1 笔订单，共 6 件，销售额 ¥480.00。"
STOCK_C300_TEXT = "C300 在库 11 件，预留 1 件，可用 10 件，安全库存 9 件。"

ROW_RE = re.compile(
    r"\('([^']+)',\s*'([^']+)',\s*'([^']+)',\s*'([^']+)',\s*(\d+),\s*(\d+),\s*'([^']+)'\)"
)


def _snapshot_rows() -> list[dict]:
    text = SNAPSHOT_SQL.read_text(encoding="utf-8")
    rows = []
    for match in ROW_RE.finditer(text):
        order_id, day, region, sku, units, price, snapshot = match.groups()
        rows.append({
            "order_id": order_id,
            "sales_day": day,
            "region": region,
            "sku": sku,
            "units": int(units),
            "unit_price_cents": int(price),
            "snapshot": snapshot,
        })
    assert rows, "005 business snapshot rows were not parsed"
    return rows


def _aggregate_sales(rows: list[dict], day: str, region: str) -> dict:
    matched = [
        row for row in rows
        if row["sales_day"] == day and row["region"] == region and row["snapshot"] == SNAPSHOT
    ]
    return {
        "order_count": len(matched),
        "units": sum(row["units"] for row in matched),
        "revenue_cents": sum(row["units"] * row["unit_price_cents"] for row in matched),
        "skus": sorted({row["sku"] for row in matched}),
    }


def _sales_by_scope() -> dict[tuple[str, str], dict]:
    rows = _snapshot_rows()
    return {
        ("2026-06-01", "华东"): _aggregate_sales(rows, "2026-06-01", "华东"),
        ("2026-06-02", "华南"): _aggregate_sales(rows, "2026-06-02", "华南"),
    }


def _inventory_items() -> dict[str, dict]:
    payload = json.loads(INVENTORY_JSON.read_text(encoding="utf-8"))
    assert payload["snapshot"] == SNAPSHOT
    return {item["sku"]: item for item in payload["items"]}


def _policy_passage() -> str:
    lines = [line.strip() for line in POLICY_MD.read_text(encoding="utf-8").splitlines() if line.strip()]
    return next(line for line in lines if "24 小时内登记差异" in line)


def _policy_source_text() -> str:
    text = POLICY_MD.read_text(encoding="utf-8")
    match = re.search(rf"^## {POLICY_HEADING}\s*\n(.*?)(?=^## |\Z)", text, flags=re.MULTILINE | re.DOTALL)
    assert match is not None, "policy section was not found"
    return match.group(1).strip()


POLICY_PASSAGE = _policy_passage()
POLICY_SOURCE_TEXT = _policy_source_text()


class DemoRAG:
    """Synthetic RAG boundary for the policy seed route."""

    def __init__(self, tools: "DemoTools"):
        self.tools = tools
        self.ingested: list[tuple[object, str, bytes]] = []

    def ingest(self, scope, filename: str, data: bytes) -> IngestResult:
        self.ingested.append((scope, filename, data))
        return IngestResult(
            document_id=self.tools.source_id,
            version_id=self.tools.version_id,
            index_id=self.tools.index_id,
            chunk_count=1,
            created=True,
            skipped_pages=(),
        )


class DemoPlanner:
    def __init__(self):
        self.calls: list[list[str]] = []
        self.histories: list[list[dict]] = []
        self.payloads: list[dict] = []

    def __call__(self, messages, tools):
        payload: dict = {}
        for message in reversed(messages):
            if isinstance(message, HumanMessage):
                try:
                    payload = json.loads(message.content)
                except ValueError:
                    payload = {}
                break
        scope = payload.get("scope") or {}
        self.histories.append(payload.get("thread_history") or [])
        self.payloads.append(payload)
        names = [tool.__name__ for tool in tools]
        calls = []
        for index, name in enumerate(names):
            if name == "sales_summary":
                args = {"day": scope.get("day", "2026-06-01"), "region": scope.get("region", "华东")}
            elif name == "inventory_status":
                args = {"sku": scope.get("sku", "A100")}
            elif name == "warehouse_policy":
                args = {"topic": "discrepancy"}
            else:
                raise AssertionError(f"unexpected tool {name}")
            calls.append({
                "id": f"call-{len(self.calls) + 1}-{index}-{name}",
                "name": name,
                "args": args,
            })
        self.calls.append(names)
        return AIMessage(
            content="", tool_calls=calls,
            usage_metadata={"input_tokens": 11, "output_tokens": 7, "total_tokens": 18},
        )


class DemoTools:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.policy_source_calls: list[tuple] = []
        self.source_id = uuid4()
        self.version_id = uuid4()
        self.unit_id = uuid4()
        self.index_id = uuid4()
        self.sales = _sales_by_scope()
        self.inventory = _inventory_items()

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
                evidence_id="ev-sales-demo", parameters=params, data=data,
                content_hash=content_digest(data),
            )
        if isinstance(params, inventory_status):
            self.calls.append(("inventory_status", params.model_dump(mode="json")))
            item = self.inventory[params.sku]
            data = InventoryData(
                sku=params.sku, snapshot=SNAPSHOT, on_hand=item["on_hand"],
                reserved=item["reserved"], safety_stock=item["safety_stock"],
            )
            return APIEvidence(
                evidence_id="ev-stock-demo",
                endpoint=f"/inventory/{params.sku}?token={HIDDEN_QUERY_TOKEN}",
                data=data, content_hash=content_digest(data),
            )
        if isinstance(params, warehouse_policy):
            self.calls.append(("warehouse_policy", params.model_dump(mode="json")))
            locator = DocumentLocator(
                version_id=self.version_id, parser_profile_id="parser-demo",
                unit_id=self.unit_id, start_line=1, end_line=2,
                paragraph_id="para-demo", start=0, end=len(POLICY_PASSAGE),
                chunk_id=uuid4(), heading_path=[POLICY_HEADING],
            )
            document = Evidence(
                evidence_id="ev-policy-demo", scope_id="scope-demo",
                source_id=self.source_id, locator=locator, content=POLICY_PASSAGE,
                content_hash=sha256(POLICY_PASSAGE.encode()).hexdigest(),
            )
            return PolicyEvidence(evidence_id="ev-policy-demo", document=document)
        raise AssertionError(f"unexpected tool parameters {type(params).__name__}")

    def policy_source(self, document_id, version_id, unit_id):
        self.policy_source_calls.append((document_id, version_id, unit_id))
        if (document_id, version_id, unit_id) != (self.source_id, self.version_id, self.unit_id):
            raise DocumentNotFound()
        return SourceView(
            document_id=document_id, version_id=version_id, unit_id=unit_id,
            parser_profile_id="parser-demo", source_text=POLICY_SOURCE_TEXT,
            text_sha256=sha256(POLICY_SOURCE_TEXT.encode()).hexdigest(),
            page=None, page_label=None, heading_path=[POLICY_HEADING],
            start_line=1, end_line=3, paragraphs=[],
        )


class DemoHarness(WorkbenchHarness):
    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.tools = DemoTools()
        self.planner = DemoPlanner()
        self.rag = DemoRAG(self.tools)

    def build_app(self):
        return create_enterprise_app(
            self.settings(), self.rag,
            tools=self.tools, planner=self.planner,
            analyst_token=ANALYST_TOKEN, viewer_token=VIEWER_TOKEN,
            session_store=self.store, memory_store=self.memory_store,
        )


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = DemoHarness(monkeypatch)
    app = h.build_app()
    with TestClient(app) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def _work_snapshot(harness: DemoHarness) -> dict:
    return {
        "puts": len(harness.requests("PUT")),
        "thread_posts": len(harness.requests("POST", "/agent/threads")),
        "resumes": len([
            entry for entry in harness.requests("POST") if entry["path"].endswith("/resume")
        ]),
        "planner": len(harness.planner.calls),
        "tools": len(harness.tools.calls),
        "attempts": len(harness.store.attempt_rows),
        "runs": len(harness.store.runs),
    }


def _memory_api(harness: DemoHarness, thread_id: str, *, token: str = ANALYST_TOKEN) -> dict:
    response = harness.client.get(
        "/agent/memories", headers=_auth(token),
        params={"include_inactive": "true", "thread_id": thread_id},
    )
    assert response.status_code == 200
    return response.json()


def _select_option(app, label: str, value: str):
    next(box for box in app.selectbox if box.label == label).select(value)
    return app


def _labels(app) -> list[str]:
    return [button.label for button in app.button]


def _source_requests(harness: DemoHarness) -> list[dict]:
    return [
        entry for entry in harness.requests("GET")
        if entry["path"].startswith("/agent/sources/")
    ]


def _section_blocks(app) -> list:
    return [
        block for block in app.container
        if any(
            caption.value.startswith("关联工具调用：")
            or caption.value.startswith("未匹配到唯一工具调用：")
            for caption in block.caption
        )
    ]


def _call_entry_block(app):
    blocks = [
        block for block in app.container
        if any(markdown.value.startswith("**第 ") for markdown in block.markdown)
    ]
    assert len(blocks) == 1, f"expected one selected call block, got {len(blocks)}"
    return blocks[0]


def _block_text(block) -> str:
    chunks = []
    for attribute in ("caption", "markdown", "text", "warning", "info", "error", "json"):
        for element in getattr(block, attribute, []):
            value = getattr(element, "value", None)
            if value is None:
                continue
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            chunks.append(str(value))
    return "\n".join(chunks)


def _text_values(block) -> list[str]:
    return [str(element.value) for element in block.text]


def _policy_expander(app):
    matches = [expander for expander in app.expander if expander.label == "仓库制度原文"]
    assert len(matches) == 1, f"expected one policy expander, got {len(matches)}"
    return matches[0]


def _assert_policy_read_cleared(app) -> None:
    call_block = _call_entry_block(app)
    assert _text_values(call_block) == []
    call_text = _block_text(call_block)
    assert POLICY_SOURCE_TEXT not in call_text
    assert "引用片段位置：字符区间" not in call_text
    assert "引用片段（纯文本）：" not in call_text
    assert SOURCE_EXCERPT_VERIFIED_NOTE not in call_text
    expander = _policy_expander(app)
    assert _text_values(expander) == []
    expander_text = _block_text(expander)
    assert "引用片段位置：字符区间" not in expander_text
    assert "引用片段（纯文本）：" not in expander_text
    assert SOURCE_EXCERPT_VERIFIED_NOTE not in expander_text
    for section in _section_blocks(app):
        section_text = _block_text(section)
        assert "引用片段位置：字符区间" not in section_text
        assert "引用片段（纯文本）：" not in section_text
        assert SOURCE_EXCERPT_VERIFIED_NOTE not in section_text


def test_seed_snapshot_reconciles_demo_numbers_read_only():
    rows = _snapshot_rows()
    assert len(rows) == 5
    assert {row["snapshot"] for row in rows} == {SNAPSHOT}

    first = _aggregate_sales(rows, "2026-06-01", "华东")
    assert first == {
        "order_count": 2,
        "units": 12,
        "revenue_cents": 145000,
        "skus": ["A100", "B200"],
    }
    second = _aggregate_sales(rows, "2026-06-02", "华南")
    assert second == {
        "order_count": 1,
        "units": 6,
        "revenue_cents": 48000,
        "skus": ["C300"],
    }
    assert len(rows) != first["order_count"]
    assert len(rows) != second["order_count"]

    inventory = _inventory_items()
    c300 = inventory["C300"]
    assert c300 == {"sku": "C300", "on_hand": 11, "reserved": 1, "safety_stock": 9}
    assert c300["on_hand"] - c300["reserved"] == 10

    policy = POLICY_MD.read_text(encoding="utf-8")
    assert POLICY_HEADING in policy
    assert "24 小时内登记差异" in policy
    assert "24 小时" in POLICY_PASSAGE


def test_apptest_demo_rehearsal_buttons_seed_values_and_blank_viewer(harness):
    app = harness.open_app()
    assert not app.exception and not app.error
    assert "输入分析员或制度查阅令牌。" in _all_text(app)
    assert harness.http_log == []

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    assert "分析员" in _all_text(app)
    assert harness.requests("GET", "/agent/session")[-1]["status"] == 200
    assert harness.requests("GET", "/agent/threads")[-1]["status"] == 200
    assert not harness.requests("GET", "/agent/memories")

    _click(app, "载入演示制度")
    assert not app.exception and not app.error
    assert "演示制度已可检索。" in _all_text(app)
    assert len(harness.rag.ingested) == 1
    _, filename, payload = harness.rag.ingested[0]
    assert filename == "warehouse-policy.md"
    assert payload == POLICY_MD.read_bytes()
    assert harness.requests("POST", "/agent/demo/policy")[-1]["status"] == 201

    _click(app, "新建会话")
    assert not app.exception and not app.error
    assert len(harness.requests("POST", "/agent/threads")) == 1
    first_thread = next(box for box in app.selectbox if box.label == "当前会话").value

    _select(app, "任务类型", "sales")
    _select_option(app, "销售日期", "2026-06-01")
    _select_option(app, "区域", "华东")
    _set_question(app, "汇总 2026-06-01 华东销售。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    first_text = _all_text(app)
    assert "业务报告" in first_text
    assert "已完成" in first_text
    assert SALES_FIRST_TEXT in first_text
    assert STOCK_C300_TEXT not in first_text
    assert POLICY_PASSAGE not in first_text
    assert len(harness.requests("PUT")) == 1
    assert len(harness.requests("POST", "/agent/threads")) == 1
    assert not harness.requests("POST", "/agent/tasks")
    first_run = harness.requests("PUT")[0]["path"].split("/")[5]
    assert next(box for box in app.selectbox if box.label == "会话记录").value == first_run
    assert harness.planner.calls == [["sales_summary"]]
    assert harness.tools.calls == [
        ("sales_summary", {"day": "2026-06-01", "region": "华东"}),
    ]

    _select(app, "任务类型", "overview")
    _select_option(app, "销售日期", "2026-06-02")
    _select_option(app, "区域", "华南")
    _select_option(app, "商品", "C300")
    _set_question(app, "核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    second_text = _all_text(app)
    assert SALES_SECOND_TEXT in second_text
    assert STOCK_C300_TEXT in second_text
    assert POLICY_PASSAGE in second_text
    assert len(harness.requests("PUT")) == 2
    assert len(harness.requests("POST", "/agent/threads")) == 1
    assert {entry["path"].split("/")[3] for entry in harness.requests("PUT")} == {first_thread}
    second_run = harness.requests("PUT")[1]["path"].split("/")[5]
    assert second_run != first_run
    assert next(box for box in app.selectbox if box.label == "会话记录").value == second_run
    assert harness.planner.calls == [
        ["sales_summary"], ["sales_summary", "inventory_status"], ["warehouse_policy"],
    ]
    assert harness.tools.calls == [
        ("sales_summary", {"day": "2026-06-01", "region": "华东"}),
        ("sales_summary", {"day": "2026-06-02", "region": "华南"}),
        ("inventory_status", {"sku": "C300"}),
        ("warehouse_policy", {"topic": "discrepancy"}),
    ]
    assert harness.planner.histories[1]
    assert harness.planner.histories[1][0]["run_id"] == first_run

    _select(app, "会话记录", first_run)
    assert not app.exception and not app.error
    first_history_text = _all_text(app)
    assert SALES_FIRST_TEXT in first_history_text
    assert STOCK_C300_TEXT not in first_history_text
    assert POLICY_PASSAGE not in first_history_text
    _select(app, "会话记录", second_run)
    assert not app.exception and not app.error

    switch_start = len(harness.http_log)
    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    viewer_text = _all_text(app)
    assert "制度查阅" in viewer_text
    assert "当前会话" not in [box.label for box in app.selectbox]
    assert "会话记录" not in [box.label for box in app.selectbox]
    assert "查看单次调用依据" not in [box.label for box in app.selectbox]
    assert next(box for box in app.selectbox if box.label == "任务类型").options == ["仓库制度"]
    assert "业务报告" not in viewer_text
    assert SALES_FIRST_TEXT not in viewer_text
    assert SALES_SECOND_TEXT not in viewer_text
    assert STOCK_C300_TEXT not in viewer_text
    assert not any(first_thread in entry["path"] for entry in harness.http_log[switch_start:])

    assert harness.client.get(
        f"/agent/threads/{first_thread}/runs", headers=_auth(VIEWER_TOKEN),
    ).status_code == 404
    assert harness.client.put(
        f"/agent/threads/{first_thread}/runs/{uuid4()}",
        headers=_auth(VIEWER_TOKEN), json={"kind": "policy", "question": "越权提交"},
    ).status_code == 404
    assert harness.client.get(f"/agent/threads/{first_thread}/runs").status_code == 401
    assert harness.client.get("/agent/threads", headers=_auth(VIEWER_TOKEN)).json() == []
    assert [row["thread_id"] for row in harness.client.get(
        "/agent/threads", headers=_auth(ANALYST_TOKEN),
    ).json()] == [first_thread]
    denied = harness.client.post(
        "/agent/tasks", headers=_auth(VIEWER_TOKEN),
        json={"kind": "overview", "question": "越权执行综合任务"},
    )
    assert denied.status_code == 200
    assert denied.json()["status"] == "denied"
    assert denied.json()["audit"][0]["code"] == "permission_denied"
    assert not denied.json()["sections"]

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    restored = _all_text(app)
    assert "分析员" in restored
    assert SALES_SECOND_TEXT in restored
    assert STOCK_C300_TEXT in restored
    assert POLICY_PASSAGE in restored
    assert next(box for box in app.selectbox if box.label == "会话记录").value == second_run
    assert len(harness.requests("PUT")) == 2
    assert len(harness.store.runs) == 2
    assert not harness.requests("GET", "/agent/memories")
    assert "尚未读取" in restored

    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 2, "thread_posts": 1, "resumes": 0,
        "planner": 3, "tools": 4, "attempts": 4, "runs": 2,
    }
    assert "对应报告章节：第 1 节 · 销售汇总" in _all_text(app)
    assert "对应依据：PostgreSQL 销售汇总" in _all_text(app)
    assert any(
        payload.get("查询参数") == {"销售日期": "2026-06-02", "区域": "华南"}
        and payload.get("业务数据", {}).get("订单数") == 1
        and payload.get("业务数据", {}).get("销售件数") == 6
        and payload.get("业务数据", {}).get("销售额（元）") == "¥480.00"
        for payload in _json_objects(app)
    )

    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    assert "▶ 当前定位章节" in [caption.value for caption in app.caption]
    assert next(
        expander for expander in app.expander if expander.label == "PostgreSQL 销售汇总"
    ).proto.expanded is True
    assert _work_snapshot(harness) == baseline

    _click(app, "定位对应调用", index=2)
    assert not app.exception and not app.error
    call_box = next(box for box in app.selectbox if box.label == "查看单次调用依据")
    assert call_box.value == 2
    assert call_box.options == [
        "第 1 条 · 销售汇总 · 成功",
        "第 2 条 · 库存快照 · 成功",
        "第 3 条 · 仓库制度 · 成功",
    ]
    sections = _section_blocks(app)
    assert len(sections) == 3
    assert "关联工具调用：第 3 条 · 仓库制度 · 成功" in _block_text(sections[2])
    call_block = _call_entry_block(app)
    call_text = _block_text(call_block)
    assert "**第 3 条调用依据** · 仓库制度 · 成功" in call_text
    assert "对应报告章节：第 3 节 · 仓库制度原文" in call_text
    assert "对应依据：仓库制度原文" in call_text
    assert "原文第 1–2 行" in call_text
    evidence_text = _all_text(app)
    assert "对应报告章节：第 3 节 · 仓库制度原文" in evidence_text
    assert "对应依据：仓库制度原文" in evidence_text
    assert "原文第 1–2 行" in evidence_text

    expected_key_hash = sha256(
        f"{first_thread}:{second_run}|{second_run}".encode()
    ).hexdigest()[:16]
    source_buttons = [
        button for button in app.button if button.label == "读取完整原文单元"
    ]
    assert [button.key for button in source_buttons] == [
        f"source-{expected_key_hash}-2",
        f"source-{expected_key_hash}-call-3",
    ]
    call_read_buttons = [
        button for button in call_block.button
        if button.label == "读取完整原文单元"
    ]
    assert len(call_read_buttons) == 1
    assert call_read_buttons[0].key == f"source-{expected_key_hash}-call-3"
    assert call_read_buttons[0].key != source_buttons[0].key
    assert _source_requests(harness) == []
    assert harness.tools.policy_source_calls == []

    call_read_buttons[0].click().run()
    assert not app.exception and not app.error
    assert POLICY_SOURCE_TEXT in _all_text(app)
    source_path = (
        f"/agent/sources/{harness.tools.source_id}/"
        f"{harness.tools.version_id}/{harness.tools.unit_id}"
    )
    source_gets = _source_requests(harness)
    assert len(source_gets) == 1
    assert source_gets[0]["path"] == source_path
    assert source_gets[0]["status"] == 200
    assert harness.tools.policy_source_calls == [
        (harness.tools.source_id, harness.tools.version_id, harness.tools.unit_id)
    ]

    assert POLICY_SOURCE_TEXT == POLICY_PASSAGE
    call_block = _call_entry_block(app)
    call_text = _block_text(call_block)
    call_texts = _text_values(call_block)
    assert call_texts == [POLICY_SOURCE_TEXT, POLICY_PASSAGE]
    assert call_texts[0] == call_texts[1]
    range_caption = (
        f"引用片段位置：字符区间 [0, {len(POLICY_SOURCE_TEXT)})"
        f"（从 0 起、左闭右开），换算为可读第 1–{len(POLICY_SOURCE_TEXT)} 个字符"
    )
    assert call_text.count(range_caption) == 1
    assert call_text.count("引用片段（纯文本）：") == 1
    assert call_text.count(SOURCE_EXCERPT_VERIFIED_NOTE) == 1
    expander = _policy_expander(app)
    assert _text_values(expander) == []
    expander_text = _block_text(expander)
    assert "引用片段位置：字符区间" not in expander_text
    assert "引用片段（纯文本）：" not in expander_text
    assert SOURCE_EXCERPT_VERIFIED_NOTE not in expander_text
    for index, section in enumerate(_section_blocks(app)):
        section_text = _block_text(section)
        assert "引用片段位置：字符区间" not in section_text
        assert "引用片段（纯文本）：" not in section_text
        assert SOURCE_EXCERPT_VERIFIED_NOTE not in section_text
        if index == 0:
            assert _text_values(section) == [SALES_SECOND_TEXT]
        elif index == 1:
            assert _text_values(section) == [STOCK_C300_TEXT]
        else:
            assert _text_values(section) == [POLICY_PASSAGE]
    for block in app.container:
        if any(markdown.value.startswith("**第 ") for markdown in block.markdown):
            continue
        other_text = _block_text(block)
        assert "引用片段位置：字符区间" not in other_text
        assert "引用片段（纯文本）：" not in other_text
        assert SOURCE_EXCERPT_VERIFIED_NOTE not in other_text

    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    assert "▶ 当前定位章节" in [caption.value for caption in app.caption]
    assert next(
        expander for expander in app.expander if expander.label == "仓库制度原文"
    ).proto.expanded is True
    assert _work_snapshot(harness) == baseline
    assert not harness.requests("GET", "/agent/memories")
    source_gets = _source_requests(harness)
    assert len(source_gets) == 1
    assert source_gets[0]["path"] == source_path
    assert harness.tools.policy_source_calls == [
        (harness.tools.source_id, harness.tools.version_id, harness.tools.unit_id)
    ]
    _assert_policy_read_cleared(app)

    memory_before = _memory_api(harness, first_thread)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    memory_gets = harness.requests("GET", "/agent/memories")
    assert len(memory_gets) == 1
    assert memory_gets[0]["params"] == {"include_inactive": "true", "thread_id": first_thread}
    memory_text = _all_text(app)
    assert "工作记忆 2 条" in memory_text
    assert "情景记忆 2 条" in memory_text
    assert "来源：当前会话最近任务" in memory_text
    assert "来源：会话结束摘要" in memory_text
    assert "汇总 2026-06-01 华东销售。" in memory_text
    assert _work_snapshot(harness) == baseline
    source_gets = _source_requests(harness)
    assert len(source_gets) == 1
    assert source_gets[0]["path"] == source_path
    assert harness.tools.policy_source_calls == [
        (harness.tools.source_id, harness.tools.version_id, harness.tools.unit_id)
    ]
    _assert_policy_read_cleared(app)

    locate_buttons = [button for button in app.button if button.label == "定位来源运行"]
    assert len(locate_buttons) >= 4
    _click(app, "定位来源运行", index=0)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == first_run
    first_located_text = _all_text(app)
    assert SALES_FIRST_TEXT in first_located_text
    assert f"任务 ID {first_run}" in first_located_text
    assert any(
        payload.get("查询参数") == {"销售日期": "2026-06-01", "区域": "华东"}
        for payload in _json_objects(app)
    )
    assert not any("接口" in payload for payload in _json_objects(app))
    first_subheaders = [item.value for item in app.subheader]
    assert "销售汇总" in first_subheaders
    assert "库存快照" not in first_subheaders
    assert "仓库制度原文" not in first_subheaders
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, first_thread) == memory_before

    runs = harness.client.get(
        f"/agent/threads/{first_thread}/runs", headers=_auth(ANALYST_TOKEN),
    )
    assert runs.status_code == 200
    runs_json = runs.json()
    hidden = [
        ANALYST_TOKEN, VIEWER_TOKEN, HIDDEN_QUERY_TOKEN,
        str(harness.tools.source_id), str(harness.tools.version_id), str(harness.tools.unit_id),
        *_evidence_hidden(runs_json), *_memory_values(memory_before),
    ]
    _assert_no_leak(app, hidden)
    assert "?token" not in _all_text(app)
    for payload in _json_objects(app):
        assert set(payload) <= {"查询", "查询参数", "业务数据", "接口"}

    for _ in range(2):
        app.run()
        assert not app.exception and not app.error
    assert _work_snapshot(harness) == baseline
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert "刷新记忆" in _labels(app)
    assert "加载记忆" not in _labels(app)
    assert SALES_FIRST_TEXT in _all_text(app)


def test_apptest_viewer_existing_own_session_shows_two_runs_without_analyst_data(harness):
    app = harness.open_app()
    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    assert "制度查阅" in _all_text(app)
    assert "载入演示制度" not in _labels(app)
    assert next(box for box in app.selectbox if box.label == "任务类型").options == ["仓库制度"]

    _click(app, "新建会话")
    assert not app.exception and not app.error
    viewer_thread = next(box for box in app.selectbox if box.label == "当前会话").value
    assert len(harness.requests("POST", "/agent/threads")) == 1

    for index in (1, 2):
        _set_question(app, f"查阅员：核对盘点差异登记时限（{index}）。")
        _click(app, "生成报告")
        assert not app.exception and not app.error
        assert POLICY_PASSAGE in _all_text(app)
    viewer_puts = harness.requests("PUT")
    assert len(viewer_puts) == 2
    viewer_runs = [entry["path"].split("/")[5] for entry in viewer_puts]
    assert all(entry["path"].split("/")[3] == viewer_thread for entry in viewer_puts)
    assert len(set(viewer_runs)) == 2
    viewer_record = next(box for box in app.selectbox if box.label == "会话记录")
    assert viewer_record.value == viewer_runs[1]
    assert len(viewer_record.options) == 2

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    analyst_switch = _all_text(app)
    assert "分析员" in analyst_switch
    assert POLICY_PASSAGE not in analyst_switch
    assert SALES_FIRST_TEXT not in analyst_switch
    assert STOCK_C300_TEXT not in analyst_switch
    assert "当前会话" not in [box.label for box in app.selectbox]
    assert "会话记录" not in [box.label for box in app.selectbox]

    _click(app, "载入演示制度")
    assert not app.exception and not app.error
    _click(app, "新建会话")
    assert not app.exception and not app.error
    _select(app, "任务类型", "sales")
    _select_option(app, "销售日期", "2026-06-01")
    _select_option(app, "区域", "华东")
    _set_question(app, "汇总 2026-06-01 华东销售。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    _select(app, "任务类型", "overview")
    _select_option(app, "销售日期", "2026-06-02")
    _select_option(app, "区域", "华南")
    _select_option(app, "商品", "C300")
    _set_question(app, "核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert SALES_SECOND_TEXT in _all_text(app)
    assert STOCK_C300_TEXT in _all_text(app)
    analyst_puts = harness.requests("PUT")[2:]
    assert len(analyst_puts) == 2
    analyst_thread = analyst_puts[0]["path"].split("/")[3]
    assert analyst_thread != viewer_thread
    assert all(entry["path"].split("/")[3] == analyst_thread for entry in analyst_puts)

    before_switch = _work_snapshot(harness)
    switch_start = len(harness.http_log)
    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    viewer_restored = _all_text(app)
    assert "制度查阅" in viewer_restored
    assert next(box for box in app.selectbox if box.label == "当前会话").value == viewer_thread
    viewer_record = next(box for box in app.selectbox if box.label == "会话记录")
    assert viewer_record.value == viewer_runs[1]
    assert len(viewer_record.options) == 2
    assert POLICY_PASSAGE in viewer_restored
    assert SALES_FIRST_TEXT not in viewer_restored
    assert SALES_SECOND_TEXT not in viewer_restored
    assert STOCK_C300_TEXT not in viewer_restored
    assert "销售汇总" not in viewer_restored
    assert "库存快照" not in viewer_restored
    assert "汇总 2026-06-01 华东销售。" not in viewer_restored
    assert "核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。" not in viewer_restored
    assert not any(analyst_thread in entry["path"] for entry in harness.http_log[switch_start:])
    assert _work_snapshot(harness) == before_switch

    assert harness.client.get(
        f"/agent/threads/{analyst_thread}/runs", headers=_auth(VIEWER_TOKEN),
    ).status_code == 404
    assert [row["thread_id"] for row in harness.client.get(
        "/agent/threads", headers=_auth(VIEWER_TOKEN),
    ).json()] == [viewer_thread]
    assert [row["thread_id"] for row in harness.client.get(
        "/agent/threads", headers=_auth(ANALYST_TOKEN),
    ).json()] == [analyst_thread]
