"""Synthetic Streamlit workbench scenarios for EA-040."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from langchain_core.messages import AIMessage

from enterprise_rag.apps.enterprise_agent.contracts import (
    AgentReport, APIEvidence, InventoryData, PolicyEvidence, SQLEvidence, SalesData,
    TaskInput, inventory_status, sales_summary, warehouse_policy,
)
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure, content_digest
from enterprise_rag.core.citations import DocumentLocator, Evidence

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "src/enterprise_rag/apps/enterprise_agent/ui.py"
ENDPOINT = "http://workbench-scenarios.test"
ANALYST_TOKEN = "analyst-scenarios-token"
VIEWER_TOKEN = "viewer-scenarios-token"
FORBIDDEN_TOKEN = "forbidden-scenarios-token"
SALES_ID = "ev-sales-a"
STOCK_ID = "ev-stock-a"
POLICY_ID = "ev-policy-a"
HIDDEN_EXECUTION_KEY = "hidden-exec-key"
HIDDEN_CALL_ID = "hidden-call-id"
HIDDEN_VALUE = "hidden-business-value"
HIDDEN_QUERY_TOKEN = "hidden-query-token"
HIDDEN_MEMORY_ID = "hidden-memory-id"
SALES_TEXT = "2026-06-01 华东：4 笔订单，共 11 件，销售额 ¥2,380.00。"
STOCK_TEXT = "A100 在库 24 件，预留 7 件，可用 17 件，安全库存 10 件。"
POLICY_TEXT = "盘点差异须在 24 小时内登记。"
C300_STOCK_ID = "ev-stock-c300"
C300_STOCK_TEXT = "C300 在库 11 件，预留 1 件，可用 10 件，安全库存 9 件。"
C300_COMPARISON = (
    "安全库存对比：C300 · 可用量 10 · 安全库存 9 · 高于安全库存 1 · 固定快照 qh-2026-06-v1"
)
MISSING_INVENTORY_CONFLICT = (
    "安全库存对比：未形成肯定结论（库存依据声明缺失，与已展示快照冲突，需核对，不给出阈值结论）。"
)
EMPTY_MEMORY = {"working": [], "episodic": [], "semantic": []}


def _sales_evidence() -> dict:
    return {
        "source_type": "sql",
        "evidence_id": SALES_ID,
        "snapshot": "qh-2026-06-v1",
        "query_id": "daily_sales_v1",
        "parameters": {"day": "2026-06-01", "region": "华东"},
        "data": {
            "order_count": 4,
            "units": 11,
            "revenue_cents": 238000,
            "unknown_field": HIDDEN_VALUE,
        },
        "content_hash": HIDDEN_VALUE,
        "execution_key": HIDDEN_EXECUTION_KEY,
    }


def _stock_evidence() -> dict:
    return {
        "source_type": "api",
        "evidence_id": STOCK_ID,
        "snapshot": "qh-2026-06-v1",
        "endpoint": f"/inventory/A100?token={HIDDEN_QUERY_TOKEN}",
        "data": {
            "sku": "A100",
            "snapshot": "qh-2026-06-v1",
            "on_hand": 24,
            "reserved": 7,
            "safety_stock": 10,
            "unknown_field": HIDDEN_VALUE,
        },
        "content_hash": HIDDEN_VALUE,
        "execution_key": HIDDEN_EXECUTION_KEY,
    }


def _policy_evidence() -> dict:
    return {
        "source_type": "document",
        "evidence_id": POLICY_ID,
        "document": {
            "source_id": "doc-policy-a",
            "locator": {
                "version_id": "ver-policy-a",
                "unit_id": "unit-policy-a",
                "start_line": 1,
                "end_line": 2,
                "heading_path": ["盘点差异"],
            },
        },
        "unknown_field": HIDDEN_VALUE,
    }


def _valid_c300_evidence() -> dict:
    data = {
        "sku": "C300",
        "snapshot": "qh-2026-06-v1",
        "on_hand": 11,
        "reserved": 1,
        "safety_stock": 9,
    }
    return {
        "source_type": "api",
        "evidence_id": C300_STOCK_ID,
        "snapshot": "qh-2026-06-v1",
        "endpoint": "/inventory/C300",
        "data": data,
        "content_hash": content_digest(InventoryData.model_validate(data)),
    }


def _sections() -> list[dict]:
    return [
        {"title": "销售汇总", "text": SALES_TEXT, "evidence_id": SALES_ID},
        {"title": "库存快照", "text": STOCK_TEXT, "evidence_id": STOCK_ID},
        {"title": "仓库制度原文", "text": POLICY_TEXT, "evidence_id": POLICY_ID},
    ]


def _audit(tool: str, evidence_id: str, call_id: str) -> dict:
    return {
        "call_id": call_id,
        "tool": tool,
        "status": "ok",
        "code": "ok",
        "elapsed_ms": 12.5,
        "attempt": 1,
        "evidence_id": evidence_id,
        "execution_key": HIDDEN_EXECUTION_KEY,
    }


def _report(task_id: str, *, status: str = "completed", stop_reason: str = "done",
            sections=None, evidence=None, missing_tools=None,
            audit=None) -> dict:
    return {
        "task_id": task_id,
        "status": status,
        "stop_reason": stop_reason,
        "sections": _sections() if sections is None else sections,
        "evidence": [_sales_evidence(), _stock_evidence(), _policy_evidence()]
        if evidence is None else evidence,
        "missing_tools": [] if missing_tools is None else missing_tools,
        "audit": (
            [
                _audit("sales_summary", SALES_ID, HIDDEN_CALL_ID),
                _audit("inventory_status", STOCK_ID, HIDDEN_CALL_ID),
                _audit("warehouse_policy", POLICY_ID, HIDDEN_CALL_ID),
            ]
            if audit is None else audit
        ),
        "model_calls": 2,
        "dropped_calls": 0,
        "elapsed_ms": 1500.0,
        "input_tokens": 10,
        "output_tokens": 20,
        "agent_steps": [],
        "retries": 0,
        "reused_results": 0,
    }


def _report_for_kind(kind: str, task_id: str) -> dict:
    if kind == "sales":
        return _report(
            task_id,
            sections=[_sections()[0]],
            evidence=[_sales_evidence()],
            audit=[_audit("sales_summary", SALES_ID, HIDDEN_CALL_ID)],
        )
    if kind == "policy":
        return _report(
            task_id,
            sections=[_sections()[2]],
            evidence=[_policy_evidence()],
            audit=[_audit("warehouse_policy", POLICY_ID, HIDDEN_CALL_ID)],
        )
    return _report(task_id)


def _denied_report(task_id: str) -> dict:
    return _report(
        task_id,
        status="denied",
        stop_reason="permission_denied",
        sections=[],
        evidence=[],
        missing_tools=["sales_summary", "inventory_status", "warehouse_policy"],
        audit=[{
            "call_id": HIDDEN_CALL_ID,
            "tool": "authorize_task",
            "status": "rejected",
            "code": "permission_denied",
            "elapsed_ms": 0.0,
            "attempt": 1,
            "execution_key": HIDDEN_EXECUTION_KEY,
        }],
    )


def _c300_report(task_id: str, *, status: str = "completed", stop_reason: str = "done",
                 missing_tools=None) -> dict:
    return _report(
        task_id,
        status=status,
        stop_reason=stop_reason,
        sections=[
            _sections()[0],
            {"title": "库存快照", "text": C300_STOCK_TEXT, "evidence_id": C300_STOCK_ID},
            _sections()[2],
        ],
        evidence=[_sales_evidence(), _valid_c300_evidence(), _policy_evidence()],
        missing_tools=[] if missing_tools is None else missing_tools,
        audit=[
            _audit("sales_summary", SALES_ID, HIDDEN_CALL_ID),
            _audit("inventory_status", C300_STOCK_ID, HIDDEN_CALL_ID),
            _audit("warehouse_policy", POLICY_ID, HIDDEN_CALL_ID),
        ],
    )


def _memory_item(tier: str, content: str, thread_id: str, run_id: str) -> dict:
    return {
        "memory_id": HIDDEN_MEMORY_ID,
        "tier": tier,
        "content": content,
        "thread_id": thread_id,
        "run_id": run_id,
        "active": True,
        "invalidation_reason": None,
        "valid_until": None,
        "created_at": "2026-06-01T09:00:00+00:00",
        "occurred_at": "2026-06-01T09:00:00+00:00",
        "unknown_field": HIDDEN_VALUE,
    }


class ScenarioAPI:
    """In-memory HTTP stand-in for the workbench's threaded API."""

    def __init__(self, *, runs: dict | None = None, resume_reports: dict | None = None,
                 memories=None, deny_viewer: bool = False):
        analyst_runs = runs if runs is not None else {"thread-a": []}
        self.runs = {
            "analyst": {thread_id: list(items) for thread_id, items in analyst_runs.items()},
            "viewer": {"thread-viewer": []},
        }
        self.threads = {
            role: [
                {"thread_id": thread_id, "created_at": "2026-06-01T09:00:00"}
                for thread_id in role_runs
            ]
            for role, role_runs in self.runs.items()
        }
        self.resume_reports = dict(resume_reports or {})
        self.memories = memories
        self.deny_viewer = deny_viewer
        self.requests: list[tuple[str, str]] = []
        self.memory_requests: list[dict] = []
        self.put_payloads: list[dict] = []

    def _role(self, headers: dict) -> str | None:
        token = str(headers.get("Authorization", "")).removeprefix("Bearer ")
        if token == ANALYST_TOKEN:
            return "analyst"
        if token == VIEWER_TOKEN:
            return "viewer"
        if token == FORBIDDEN_TOKEN:
            return "forbidden"
        return None

    def _memory_payload(self, role: str, params: dict):
        if callable(self.memories):
            return self.memories(role, params)
        if isinstance(self.memories, dict):
            return self.memories.get(role, EMPTY_MEMORY)
        return EMPTY_MEMORY

    def __call__(self, method: str, url: str, **kwargs) -> httpx.Response:
        path = url.removeprefix(ENDPOINT)
        self.requests.append((method, path))
        role = self._role(kwargs.get("headers") or {})
        if path == "/agent/session":
            if role == "forbidden":
                return httpx.Response(403, json={})
            if role is None:
                return httpx.Response(401, json={})
            return httpx.Response(200, json={"role": role, "threads_enabled": True})
        if role is None:
            return httpx.Response(401, json={})
        if path == "/agent/threads" and method == "GET":
            return httpx.Response(200, json=self.threads[role])
        if path == "/agent/threads" and method == "POST":
            if "thread-new" not in self.runs[role]:
                self.runs[role]["thread-new"] = []
                self.threads[role].append({
                    "thread_id": "thread-new", "created_at": "2026-06-01T09:00:00",
                })
            return httpx.Response(200, json={"thread_id": "thread-new"})
        if path == "/agent/memories" and method == "GET":
            params = dict(kwargs.get("params") or {})
            self.memory_requests.append({"role": role, "params": params})
            return httpx.Response(200, json=self._memory_payload(role, params))
        if path == "/agent/demo/policy" and method == "POST":
            return httpx.Response(200, json={})
        if path.startswith("/agent/sources/") and method == "GET":
            _empty, _agent, _sources, source_id, version_id, unit_id = path.split("/")
            return httpx.Response(200, json={
                "document_id": source_id,
                "version_id": version_id,
                "unit_id": unit_id,
                "parser_profile_id": "parser-scenario",
                "source_text": POLICY_TEXT,
                "text_sha256": sha256(POLICY_TEXT.encode("utf-8")).hexdigest(),
                "page": None,
                "page_label": None,
                "heading_path": [],
                "start_line": None,
                "end_line": None,
                "paragraphs": [],
            })
        if path == "/agent/tasks" and method == "POST":
            return httpx.Response(500, json={})
        parts = path.strip("/").split("/")
        if len(parts) >= 4 and parts[:2] == ["agent", "threads"] and parts[3] == "runs":
            thread_id = parts[2]
            if thread_id not in self.runs[role]:
                return httpx.Response(403, json={})
            if method == "GET" and len(parts) == 4:
                return httpx.Response(200, json=self.runs[role][thread_id])
            if method == "PUT" and len(parts) == 5:
                run_id = parts[4]
                payload = dict(kwargs.get("json") or {})
                self.put_payloads.append({
                    "role": role, "thread_id": thread_id, "run_id": run_id, "payload": payload,
                })
                report = (
                    _denied_report(run_id)
                    if role == "viewer" and self.deny_viewer
                    else _report_for_kind(str(payload.get("kind") or "overview"), run_id)
                )
                self.runs[role][thread_id].insert(0, {
                    "run_id": run_id,
                    "task": payload,
                    "report": report,
                })
                return httpx.Response(200, json={})
            if method == "POST" and len(parts) == 6 and parts[5] == "resume":
                run_id = parts[4]
                report = self.resume_reports.get(run_id)
                if report is None:
                    return httpx.Response(404, json={})
                for run in self.runs[role][thread_id]:
                    if run["run_id"] == run_id:
                        run["report"] = report
                        return httpx.Response(200, json={})
                return httpx.Response(404, json={})
        return httpx.Response(404, json={})


def _rendered_text(app) -> str:
    chunks = []
    for attribute in (
        "title", "header", "subheader", "markdown", "caption", "text", "json",
        "success", "warning", "info", "error", "code",
    ):
        for element in getattr(app, attribute, []):
            value = getattr(element, "value", None)
            if value is not None:
                if attribute == "json" and isinstance(value, str):
                    try:
                        value = json.dumps(json.loads(value), ensure_ascii=False)
                    except ValueError:
                        pass
                elif isinstance(value, (dict, list)):
                    value = json.dumps(value, ensure_ascii=False)
                chunks.append(str(value))
    return "\n".join(chunks)


def _expander_text(expander) -> str:
    chunks = []
    for attribute in ("caption", "text", "warning", "json", "markdown", "info", "error", "code"):
        for element in getattr(expander, attribute, []):
            value = getattr(element, "value", None)
            if value is not None:
                if isinstance(value, (dict, list)):
                    value = json.dumps(value, ensure_ascii=False)
                chunks.append(str(value))
    return "\n".join(chunks)


def _all_text(app) -> str:
    chunks = [_rendered_text(app)]
    chunks.extend(_expander_text(expander) for expander in app.expander)
    chunks.extend(button.label for button in app.button)
    return "\n".join(chunks)


def _json_objects(app) -> list[dict]:
    objects = []
    for element in app.json:
        value = element.value
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                continue
        if isinstance(value, dict):
            objects.append(value)
    return objects


def _all_json_objects(app) -> list[dict]:
    objects = list(_json_objects(app))
    for expander in app.expander:
        for element in getattr(expander, "json", []):
            value = element.value
            if isinstance(value, str):
                try:
                    value = json.loads(value)
                except ValueError:
                    continue
            if isinstance(value, dict):
                objects.append(value)
    return objects


def _block_text(block) -> str:
    chunks = []
    for attribute in ("caption", "markdown", "text", "warning", "info", "error", "json"):
        for element in getattr(block, attribute, []):
            value = getattr(element, "value", None)
            if value is not None:
                if isinstance(value, (dict, list)):
                    value = json.dumps(value, ensure_ascii=False)
                chunks.append(str(value))
    return "\n".join(chunks)


def _call_entry_block(app):
    return next(
        block for block in app.container
        if any(markdown.value.startswith("**第 ") for markdown in block.markdown)
    )


def _section_blocks(app) -> list:
    return [
        block for block in app.container
        if any(
            caption.value.startswith("关联工具调用：")
            or caption.value.startswith("未匹配到唯一工具调用：")
            for caption in block.caption
        )
    ]


def _assert_no_affirmative_threshold(text: str) -> None:
    cleaned = text.replace("无法判断是否低于安全库存", "")
    assert "安全库存对比：C300" not in cleaned
    assert C300_COMPARISON not in cleaned
    for phrase in ("高于安全库存", "低于安全库存", "等于安全库存"):
        assert phrase not in cleaned


def _open_app(monkeypatch, fake: ScenarioAPI):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    monkeypatch.setenv("ENTERPRISE_AGENT_API_URL", ENDPOINT)
    monkeypatch.setattr(httpx.Client, "request", fake)
    return AppTest.from_file(str(APP)).run()


def _select(app, label: str, value):
    next(box for box in app.selectbox if box.label == label).select(value).run()


def _select_index(app, label: str, index: int):
    next(box for box in app.selectbox if box.label == label).select_index(index).run()


def _set_question(app, question: str):
    next(area for area in app.text_area if area.label == "问题").input(question)


def _submit_report(app, question: str | None = None):
    if question is not None:
        _set_question(app, question)
    _click(app, "生成报告")
    return app


def _click(app, label: str, index: int = 0):
    buttons = [button for button in app.button if button.label == label]
    buttons[index].click().run()
    return app


def _assert_no_task_writes(fake: ScenarioAPI) -> None:
    assert not any(method == "POST" and path == "/agent/tasks" for method, path in fake.requests)
    assert not any(path.endswith("/resume") for _method, path in fake.requests)


def _expected_read_window() -> list[tuple[str, str]]:
    return [
        ("GET", "/agent/session"),
        ("GET", "/agent/threads"),
        ("GET", "/agent/threads/thread-a/runs"),
    ]


def _assert_single_read_window(fake: ScenarioAPI, before: int) -> None:
    window = fake.requests[before:]
    assert window == _expected_read_window()
    for method, path in _expected_read_window():
        assert window.count((method, path)) == 1


def test_apptest_same_thread_two_rounds_evidence_switch_and_demo_flow(monkeypatch):
    def memory_for(role: str, params: dict):
        if role != "analyst" or params.get("thread_id") != "thread-a":
            return EMPTY_MEMORY
        runs = fake.runs["analyst"].get("thread-a", [])
        if len(runs) < 2:
            return EMPTY_MEMORY
        first_run = runs[-1]["run_id"]
        latest_run = runs[0]["run_id"]
        return {
            "working": [
                _memory_item("working", "首轮销售任务记忆", "thread-a", first_run),
            ],
            "episodic": [
                _memory_item("episodic", "综合追问摘要", "thread-a", latest_run),
            ],
            "semantic": [],
        }

    fake = ScenarioAPI(memories=memory_for)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()

    assert not app.exception
    assert not app.error
    assert fake.requests == [
        ("GET", "/agent/session"),
        ("GET", "/agent/threads"),
        ("GET", "/agent/threads/thread-a/runs"),
    ]
    assert fake.memory_requests == []
    assert "加载记忆" in [button.label for button in app.button]
    assert "提交任务后查看报告、引用与工具调用记录。" in _all_text(app)

    _select(app, "任务类型", "sales")
    _submit_report(app, "首轮：查询 2026-06-01 华东销售汇总。")
    assert not app.exception
    assert not app.error
    assert len(fake.put_payloads) == 1
    first = fake.put_payloads[0]
    assert first["payload"] == {
        "kind": "sales",
        "question": "首轮：查询 2026-06-01 华东销售汇总。",
        "day": "2026-06-01",
        "region": "华东",
    }
    first_text = _all_text(app)
    assert "销售额 ¥2,380.00" in first_text
    assert STOCK_TEXT not in first_text
    assert POLICY_TEXT not in first_text
    assert fake.requests.count(("PUT", f"/agent/threads/thread-a/runs/{first['run_id']}")) == 1

    _select(app, "任务类型", "overview")
    _submit_report(app, "综合追问：结合首轮销售，核对 A100 库存并引用盘点差异制度。")
    assert not app.exception
    assert not app.error
    assert len(fake.put_payloads) == 2
    second = fake.put_payloads[1]
    assert second["payload"] == {
        "kind": "overview",
        "question": "综合追问：结合首轮销售，核对 A100 库存并引用盘点差异制度。",
        "day": "2026-06-01",
        "region": "华东",
        "sku": "A100",
    }
    assert fake.requests.count(("PUT", f"/agent/threads/thread-a/runs/{second['run_id']}")) == 1
    assert next(box for box in app.selectbox if box.label == "会话记录").value == second["run_id"]

    comprehensive = _all_text(app)
    assert "已完成" in comprehensive
    assert SALES_TEXT in comprehensive
    assert STOCK_TEXT in comprehensive
    assert POLICY_TEXT in comprehensive
    captions = [caption.value for caption in app.caption]
    assert "共 3 条审计记录 · 成功 3 · 拒绝 0 · 失败 0 · 其中已确认复用 0 条" in captions
    assert "结果摘要：销售汇总结果已纳入报告" in captions
    assert "结果摘要：库存快照结果已纳入报告" in captions
    assert "结果摘要：仓库制度结果已纳入报告" in captions
    details = [expander for expander in app.expander if expander.label == "调用细节"]
    assert len(details) == 3
    assert "第 1 次尝试 · 状态码 正常" in [caption.value for caption in details[0].caption]
    assert "报告采纳：已纳入报告" in [caption.value for caption in details[1].caption]

    assert "对应依据：PostgreSQL 销售汇总" in _all_text(app)
    _select_index(app, "查看单次调用依据", 1)
    assert "对应报告章节：第 2 节 · 库存快照" in _all_text(app)
    assert "对应依据：库存 HTTP API" in _all_text(app)
    assert "数据快照 qh-2026-06-v1" in _all_text(app)
    assert any(
        payload.get("业务数据", {}).get("可用量") == 17
        for payload in _json_objects(app)
    )
    assert HIDDEN_QUERY_TOKEN not in _all_text(app)

    _select_index(app, "查看单次调用依据", 2)
    assert "对应报告章节：第 3 节 · 仓库制度原文" in _all_text(app)
    assert "对应依据：仓库制度原文" in _all_text(app)
    assert "原文第 1–2 行" in _all_text(app)
    assert "读取完整原文单元" in [button.label for button in app.button]

    before_call_locate = len(fake.requests)
    _click(app, "定位对应调用", 1)
    assert not app.exception
    assert not app.error
    _assert_single_read_window(fake, before_call_locate)
    assert fake.memory_requests == []
    assert next(box for box in app.selectbox if box.label == "查看单次调用依据").value == 1
    assert "对应报告章节：第 2 节 · 库存快照" in _all_text(app)
    before_section_locate = len(fake.requests)
    _click(app, "定位对应章节")
    assert not app.exception
    assert not app.error
    _assert_single_read_window(fake, before_section_locate)
    assert fake.memory_requests == []
    assert "▶ 当前定位章节" in [caption.value for caption in app.caption]
    stock_expander = next(expander for expander in app.expander if expander.label == "库存 HTTP API")
    assert stock_expander.proto.expanded is True
    assert any(
        payload.get("业务数据", {}).get("销售额（元）") == "¥2,380.00"
        for payload in _json_objects(app)
    )

    _select(app, "会话记录", first["run_id"])
    assert not app.exception
    assert not app.error
    assert SALES_TEXT in _all_text(app)
    assert STOCK_TEXT not in _all_text(app)
    assert POLICY_TEXT not in _all_text(app)
    _select(app, "会话记录", second["run_id"])
    assert next(box for box in app.selectbox if box.label == "查看单次调用依据").value == 0
    assert SALES_TEXT in _all_text(app)
    assert STOCK_TEXT in _all_text(app)
    assert POLICY_TEXT in _all_text(app)

    assert fake.memory_requests == []
    _click(app, "加载记忆")
    assert len(fake.memory_requests) == 1
    assert fake.memory_requests[0]["params"] == {
        "include_inactive": "true", "thread_id": "thread-a",
    }
    memory_text = _all_text(app)
    assert "首轮销售任务记忆" in memory_text
    assert "综合追问摘要" in memory_text
    assert HIDDEN_MEMORY_ID not in memory_text
    locate_buttons = [button for button in app.button if button.label == "定位来源运行"]
    assert len(locate_buttons) == 2
    locate_buttons[0].click().run()
    assert not app.exception
    assert not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == first["run_id"]
    assert SALES_TEXT in _all_text(app)
    assert STOCK_TEXT not in _all_text(app)
    assert len(fake.memory_requests) == 1

    puts = [path for method, path in fake.requests if method == "PUT"]
    assert puts == [
        f"/agent/threads/thread-a/runs/{first['run_id']}",
        f"/agent/threads/thread-a/runs/{second['run_id']}",
    ]
    assert fake.requests.count(("GET", "/agent/memories")) == 1
    assert not any(
        method in {"POST", "PUT", "PATCH", "DELETE"} and path.startswith("/agent/memories")
        for method, path in fake.requests
    )
    _assert_no_task_writes(fake)
    expected_requests = Counter({
        ("GET", "/agent/session"): 15,
        ("GET", "/agent/threads"): 15,
        ("GET", "/agent/threads/thread-a/runs"): 15,
        ("GET", "/agent/memories"): 1,
        ("PUT", f"/agent/threads/thread-a/runs/{first['run_id']}"): 1,
        ("PUT", f"/agent/threads/thread-a/runs/{second['run_id']}"): 1,
    })
    assert Counter(fake.requests) == expected_requests
    assert len(fake.requests) == 48
    assert len(fake.requests) == sum(expected_requests.values())
    assert fake.requests.count(("GET", "/agent/session")) == 15
    assert fake.requests.count(("GET", "/agent/threads")) == 15
    assert fake.requests.count(("GET", "/agent/threads/thread-a/runs")) == 15
    assert fake.requests.count(("GET", "/agent/memories")) == 1
    assert sum(1 for method, _path in fake.requests if method == "PUT") == 2


def test_apptest_permission_denied_does_not_leak_prior_data(monkeypatch):
    analyst_run = {
        "run_id": "run-analyst",
        "task": {"kind": "overview"},
        "report": _report("run-analyst"),
    }
    fake = ScenarioAPI(runs={"thread-a": [analyst_run]}, deny_viewer=True)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()

    assert not app.exception
    assert not app.error
    analyst_text = _all_text(app)
    assert SALES_TEXT in analyst_text
    assert STOCK_TEXT in analyst_text
    assert POLICY_TEXT in analyst_text
    for hidden in (
        ANALYST_TOKEN, HIDDEN_EXECUTION_KEY, HIDDEN_CALL_ID, HIDDEN_VALUE,
        HIDDEN_QUERY_TOKEN, SALES_ID, STOCK_ID, POLICY_ID,
    ):
        assert hidden not in analyst_text

    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception
    assert not app.error
    viewer_text = _all_text(app)
    assert SALES_TEXT not in viewer_text
    assert STOCK_TEXT not in viewer_text
    assert POLICY_TEXT not in viewer_text
    assert "制度查阅" in viewer_text
    assert next(box for box in app.selectbox if box.label == "任务类型").options == ["仓库制度"]
    assert "加载记忆" in [button.label for button in app.button]

    _click(app, "生成报告")
    assert not app.exception
    assert not app.error
    denied_text = _all_text(app)
    assert "当前角色无权执行。该任务超出当前角色的权限。" in denied_text
    assert "缺少依据：销售汇总、库存快照、仓库制度" in denied_text
    assert "审计序号" not in denied_text
    assert "缺失依据关联" not in denied_text
    assert "**1. 权限校验** · 已拒绝 · 0.00 ms" in [item.value for item in app.markdown]
    assert SALES_TEXT not in denied_text
    assert STOCK_TEXT not in denied_text
    assert POLICY_TEXT not in denied_text
    for hidden in (
        ANALYST_TOKEN, VIEWER_TOKEN, HIDDEN_EXECUTION_KEY, HIDDEN_CALL_ID,
        HIDDEN_VALUE, HIDDEN_QUERY_TOKEN, SALES_ID, STOCK_ID, POLICY_ID,
    ):
        assert hidden not in denied_text

    app.text_input[0].input(FORBIDDEN_TOKEN).run()
    assert not app.exception
    assert any("当前角色无权执行此操作。" in item.value for item in app.error)
    assert not any("权限校验" in item.value for item in app.markdown)
    assert SALES_TEXT not in _all_text(app)
    assert STOCK_TEXT not in _all_text(app)
    assert FORBIDDEN_TOKEN not in _all_text(app)

    viewer_puts = [
        path for method, path in fake.requests
        if method == "PUT" and path.startswith("/agent/threads/thread-viewer/runs/")
    ]
    assert len(viewer_puts) == 1
    assert not any(
        method == "PUT" and path.startswith("/agent/threads/thread-a/runs/")
        for method, path in fake.requests
    )
    _assert_no_task_writes(fake)
    assert len(fake.requests) == 14
    assert fake.requests.count(("GET", "/agent/session")) == 5
    assert fake.requests.count(("GET", "/agent/threads")) == 4
    assert fake.requests.count(("GET", "/agent/threads/thread-a/runs")) == 1
    assert fake.requests.count(("GET", "/agent/threads/thread-viewer/runs")) == 3
    assert fake.memory_requests == []


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def read(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def service_clock(monkeypatch):
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent.agents import sessions, workflow

    clock = _Clock()
    monkeypatch.setattr(sessions, "time", clock.read)
    monkeypatch.setattr(sessions, "perf_counter", clock.read)
    monkeypatch.setattr(sessions, "sleep", clock.sleep)
    monkeypatch.setattr(workflow, "perf_counter", clock.read)
    return clock


class _RecordingStore:
    def __init__(self):
        self.rows: dict[str, list[dict]] = {}
        self.events: list[tuple] = []
        self.model_calls = 0

    def attempts(self, _conn, _thread, _run, key):
        return [dict(row) for row in self.rows.get(key, [])]

    def reserve_attempt(self, _conn, _thread, _run, key, attempt, call_id, tool):
        self.events.append(("reserve", attempt, call_id, tool))
        self.rows.setdefault(key, []).append({
            "attempt": attempt, "call_id": call_id, "tool": tool,
            "audit": None, "evidence": None,
        })

    def finish_attempt(self, _conn, _thread, _run, key, entry, evidence):
        self.events.append((
            "finish", entry.attempt, entry.status, entry.code,
            entry.evidence_id, evidence is not None,
        ))
        for row in self.rows.get(key, []):
            if row["attempt"] == entry.attempt and row["audit"] is None:
                row["audit"] = entry.model_dump(mode="json")
                row["evidence"] = evidence
                return
        raise AssertionError("attempt row missing or already finished")

    def reserve_model(self, _conn, _thread, _run, limit):
        if self.model_calls >= limit:
            return False
        self.model_calls += 1
        return True

    def model_count(self, _conn, _thread, _run):
        return self.model_calls


class _PlannerDouble:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def __call__(self, _messages, _tools):
        self.calls += 1
        return AIMessage(
            content="",
            tool_calls=self.responses.pop(0),
            usage_metadata={"input_tokens": 7, "output_tokens": 3, "total_tokens": 10},
        )


class _SyntheticTools:
    def __init__(self, inventory_failures=()):
        self.inventory_failures = list(inventory_failures)
        self.calls: list[str] = []

    def execute(self, params):
        if isinstance(params, sales_summary):
            self.calls.append("sales_summary")
            data = SalesData(order_count=4, units=11, revenue_cents=238000)
            return SQLEvidence(
                evidence_id=SALES_ID, parameters=params, data=data,
                content_hash=content_digest(data),
            )
        if isinstance(params, inventory_status):
            self.calls.append("inventory_status")
            if self.inventory_failures:
                raise ToolFailure(self.inventory_failures.pop(0))
            data = InventoryData(
                sku=params.sku, snapshot="qh-2026-06-v1", on_hand=24,
                reserved=7, safety_stock=10,
            )
            return APIEvidence(
                evidence_id=STOCK_ID, endpoint=f"/inventory/{params.sku}", data=data,
                content_hash=content_digest(data),
            )
        if isinstance(params, warehouse_policy):
            self.calls.append("warehouse_policy")
            locator = DocumentLocator(
                version_id=uuid4(), parser_profile_id="parser-scenario",
                unit_id=uuid4(), start_line=1, end_line=2,
                paragraph_id="para-scenario", start=0, end=len(POLICY_TEXT),
                chunk_id=uuid4(), heading_path=["盘点差异"],
            )
            document = Evidence(
                evidence_id=POLICY_ID, scope_id="scope-scenario", source_id=uuid4(),
                locator=locator, content=POLICY_TEXT,
                content_hash=sha256(POLICY_TEXT.encode()).hexdigest(),
            )
            return PolicyEvidence(evidence_id=POLICY_ID, document=document)
        raise AssertionError("unexpected tool parameters")


def _coordinated_run(planner, tools, store, clock):
    from enterprise_rag.apps.enterprise_agent.agents.sessions import CoordinatedRun

    run = object.__new__(CoordinatedRun)
    run.store = store
    run.conn = object()
    run.thread = uuid4()
    run.run = uuid4()
    run.role = "analyst"
    run.started = clock.read()
    run.planner = planner
    run.tools = tools
    run.retry = True
    return run


def _service_state(workflow, state_version, task):
    return {
        "version": state_version,
        "task": task.model_dump(mode="json"),
        "memory": [],
        "memory_context": [],
        "required": list(workflow.REQUIRED[task.kind]),
        "audit": [],
        "evidence": {},
        "usage": [],
        "steps": [],
        "pending": [],
        "specialist": "",
        "dropped": 0,
        "reason": "",
        "report": None,
    }


def _service_report(task: TaskInput, responses, tools: _SyntheticTools, clock):
    from enterprise_rag.apps.enterprise_agent.agents import sessions, workflow
    from enterprise_rag.apps.enterprise_agent.agents.state_store import STATE_VERSION

    store = _RecordingStore()
    planner = _PlannerDouble(responses)
    run = _coordinated_run(planner, tools, store, clock)
    state = _service_state(workflow, STATE_VERSION, task)
    state = {**state, **run.plan(state, "data_agent", sessions.DATA_PROMPT, sessions.DATA_TOOLS)}
    while state["pending"]:
        state = {**state, **run.execute(state)}
    if run.after_specialist(state) == "knowledge_agent":
        state = {
            **state,
            **run.plan(state, "knowledge_agent", sessions.KNOWLEDGE_PROMPT, (sessions.POLICY_TOOL,)),
        }
        while state["pending"]:
            state = {**state, **run.execute(state)}
    assert run.after_specialist(state) == "report_agent"
    report = AgentReport.model_validate(run.report_agent(state)["report"])
    return report, planner, store


def test_apptest_inventory_timeout_recovery_contract_and_resume(monkeypatch, service_clock):
    task = TaskInput(kind="overview", question="合成库存瞬时超时恢复核查")
    tools = _SyntheticTools(["inventory_timeout"])
    report, planner, store = _service_report(
        task,
        [
            [
                {"id": "call-sales-a", "name": "sales_summary", "args": {"day": task.day, "region": task.region}},
                {"id": "call-stock-a", "name": "inventory_status", "args": {"sku": task.sku}},
                {"id": "call-sales-dup", "name": "sales_summary", "args": {"day": task.day, "region": task.region}},
            ],
            [
                {"id": "call-policy-a", "name": "warehouse_policy", "args": {"topic": "discrepancy"}},
            ],
        ],
        tools,
        service_clock,
    )

    assert report.status == "completed"
    assert report.stop_reason == "done"
    assert report.missing_tools == []
    assert [section.title for section in report.sections] == ["销售汇总", "库存快照", "仓库制度原文"]
    assert [item.evidence_id for item in report.evidence] == [SALES_ID, STOCK_ID, POLICY_ID]
    assert [
        (entry.tool, entry.status, entry.code, entry.attempt, entry.reused)
        for entry in report.audit
    ] == [
        ("sales_summary", "ok", "ok", 1, False),
        ("inventory_status", "failed", "inventory_timeout", 1, False),
        ("inventory_status", "ok", "ok", 2, False),
        ("sales_summary", "rejected", "already_obtained", 1, False),
        ("warehouse_policy", "ok", "ok", 1, False),
    ]
    assert tools.calls == ["sales_summary", "inventory_status", "inventory_status", "warehouse_policy"]
    assert planner.calls == 2
    assert report.retries == 1
    assert report.reused_results == 0
    assert store.model_calls == 2

    run_id = str(report.task_id)
    fake = ScenarioAPI(
        runs={"thread-a": [{"run_id": run_id, "task": {"kind": "overview"}, "report": None}]},
        resume_reports={run_id: report.model_dump(mode="json")},
    )
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception
    assert not app.error
    assert "这次任务尚未生成报告。继续时会复用已保存的工具结果。" in _all_text(app)
    assert "继续任务" in [button.label for button in app.button]

    _click(app, "继续任务")
    assert not app.exception
    assert not app.error
    assert fake.requests.count(("POST", f"/agent/threads/thread-a/runs/{run_id}/resume")) == 1
    recovered = _all_text(app)
    assert "已完成" in recovered
    assert SALES_TEXT in recovered
    assert STOCK_TEXT in recovered
    assert POLICY_TEXT in recovered
    assert "缺少依据：" not in recovered
    assert "缺失依据关联" not in recovered
    assert "库存依据缺失" not in recovered
    assert "需核对" not in recovered
    captions = [caption.value for caption in app.caption]
    assert "共 5 条审计记录 · 成功 3 · 拒绝 1 · 失败 1 · 其中已确认复用 0 条" in captions
    assert "结果摘要：销售汇总结果已纳入报告" in captions
    assert "结果摘要：库存服务超时，未取得有效结果" in captions
    assert "结果摘要：库存快照结果已纳入报告" in captions
    assert "结果摘要：该依据已取得，未重复运行" in captions
    assert "结果摘要：仓库制度结果已纳入报告" in captions

    _select_index(app, "查看单次调用依据", 0)
    assert "对应依据：PostgreSQL 销售汇总" in _all_text(app)
    _select_index(app, "查看单次调用依据", 1)
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in _all_text(app)
    _select_index(app, "查看单次调用依据", 2)
    assert "对应依据：库存 HTTP API" in _all_text(app)
    _select_index(app, "查看单次调用依据", 3)
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in _all_text(app)
    _select_index(app, "查看单次调用依据", 4)
    assert "对应依据：仓库制度原文" in _all_text(app)

    assert fake.requests.count(("POST", f"/agent/threads/thread-a/runs/{run_id}/resume")) == 1
    assert not any(method == "PUT" for method, _path in fake.requests)
    assert not any(method == "POST" and path == "/agent/tasks" for method, path in fake.requests)
    assert len(fake.requests) == 25
    assert fake.requests.count(("GET", "/agent/session")) == 8
    assert fake.requests.count(("GET", "/agent/threads")) == 8
    assert fake.requests.count(("GET", "/agent/threads/thread-a/runs")) == 8


def test_apptest_permanent_inventory_failure_keeps_partial_and_missing(monkeypatch, service_clock):
    task = TaskInput(kind="overview", question="合成库存永久失败部分结果核查")
    tools = _SyntheticTools(["inventory_invalid"])
    report, planner, _store = _service_report(
        task,
        [
            [
                {"id": "call-sales-a", "name": "sales_summary", "args": {"day": task.day, "region": task.region}},
                {"id": "call-stock-a", "name": "inventory_status", "args": {"sku": task.sku}},
            ],
            [
                {"id": "call-policy-a", "name": "warehouse_policy", "args": {"topic": "discrepancy"}},
            ],
        ],
        tools,
        service_clock,
    )

    assert report.status == "partial"
    assert report.stop_reason == "missing_evidence"
    assert report.missing_tools == ["inventory_status"]
    assert [item.evidence_id for item in report.evidence] == [SALES_ID, POLICY_ID]
    assert [section.title for section in report.sections] == ["销售汇总", "仓库制度原文"]
    assert [
        (entry.tool, entry.status, entry.code, entry.attempt)
        for entry in report.audit
    ] == [
        ("sales_summary", "ok", "ok", 1),
        ("inventory_status", "failed", "inventory_invalid", 1),
        ("warehouse_policy", "ok", "ok", 1),
    ]
    assert tools.calls == ["sales_summary", "inventory_status", "warehouse_policy"]
    assert planner.calls == 2
    assert report.retries == 0

    fake = ScenarioAPI(runs={"thread-a": [{
        "run_id": str(report.task_id),
        "task": {"kind": "overview"},
        "report": report.model_dump(mode="json"),
    }]})
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception
    assert not app.error
    partial = _all_text(app)
    assert "已取得部分结果。部分工具未能提供可核查的证据。" in partial
    assert "缺少依据：库存快照" in partial
    assert "缺失依据关联：库存快照" in partial
    assert "审计序号 2 · 失败 · 库存结果无效" in partial
    assert "没有可核记录" not in partial
    assert "全局停止原因仅描述任务整体，不等同于某个具体工具失败" in partial
    assert "库存依据缺失：无法判断是否低于安全库存，不给出补货结论" in partial
    assert SALES_TEXT in partial
    assert POLICY_TEXT in partial
    assert STOCK_TEXT not in partial
    assert "可用 17 件" not in partial
    for hidden in (
        ANALYST_TOKEN, HIDDEN_EXECUTION_KEY, HIDDEN_CALL_ID, HIDDEN_VALUE,
        HIDDEN_QUERY_TOKEN, SALES_ID, STOCK_ID, POLICY_ID,
    ):
        assert hidden not in partial
    captions = [caption.value for caption in app.caption]
    assert "共 3 条审计记录 · 成功 2 · 拒绝 0 · 失败 1 · 其中已确认复用 0 条" in captions
    assert "结果摘要：销售汇总结果已纳入报告" in captions
    assert "结果摘要：执行失败，未取得有效结果" in captions
    assert "结果摘要：仓库制度结果已纳入报告" in captions
    details = [expander for expander in app.expander if expander.label == "调用细节"]
    assert "第 1 次尝试 · 状态码 库存结果无效" in [caption.value for caption in details[1].caption]

    _select_index(app, "查看单次调用依据", 0)
    assert "对应依据：PostgreSQL 销售汇总" in _all_text(app)
    _select_index(app, "查看单次调用依据", 1)
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in _all_text(app)
    _select_index(app, "查看单次调用依据", 2)
    assert "对应依据：仓库制度原文" in _all_text(app)
    assert not any(
        method in {"POST", "PUT", "PATCH", "DELETE"} for method, _path in fake.requests
    )
    assert len(fake.requests) == 12
    assert fake.requests.count(("GET", "/agent/session")) == 4
    assert fake.requests.count(("GET", "/agent/threads")) == 4
    assert fake.requests.count(("GET", "/agent/threads/thread-a/runs")) == 4


def test_apptest_missing_evidence_links_no_record_order_and_safe_degrade(monkeypatch):
    report = _report(
        "run-missing-links",
        status="partial",
        stop_reason="call_budget",
        sections=[_sections()[0]],
        evidence=[_sales_evidence()],
        missing_tools=["inventory_status", "warehouse_policy", HIDDEN_VALUE],
        audit=[
            _audit("sales_summary", SALES_ID, HIDDEN_CALL_ID),
            {
                "call_id": HIDDEN_CALL_ID,
                "tool": "inventory_status",
                "status": "failed",
                "code": "inventory_timeout",
                "elapsed_ms": 300.0,
                "attempt": 1,
                "execution_key": HIDDEN_EXECUTION_KEY,
            },
            {
                "call_id": HIDDEN_CALL_ID,
                "tool": "inventory_status",
                "status": "rejected",
                "code": HIDDEN_VALUE,
                "elapsed_ms": 0.0,
                "attempt": 2,
            },
            "malformed-audit-row",
        ],
    )
    fake = ScenarioAPI(runs={"thread-a": [{
        "run_id": "run-missing-links",
        "task": {"kind": "overview"},
        "report": report,
    }]})
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    _select(app, "会话记录", "run-missing-links")

    assert not app.exception
    assert not app.error
    text = _all_text(app)
    assert "缺少依据：库存快照、仓库制度、未知工具" in text
    assert "缺失依据关联：库存快照" in text
    assert "审计序号 2 · 失败 · 库存查询超时" in text
    assert "审计序号 3 · 已拒绝 · 其他状态码" in text
    assert text.index("审计序号 2") < text.index("审计序号 3")
    assert "缺失依据关联：仓库制度" in text
    assert "没有可核记录，无法确认失败或拒绝原因。" in text
    assert "缺失依据关联：未知工具 · 无法确认对应审计记录" in text
    assert "全局停止原因仅描述任务整体，不等同于某个具体工具失败" in text
    assert "库存依据缺失：无法判断是否低于安全库存，不给出补货结论" in text
    assert SALES_TEXT in text
    assert STOCK_TEXT not in text
    assert POLICY_TEXT not in text
    for hidden in (
        ANALYST_TOKEN, HIDDEN_EXECUTION_KEY, HIDDEN_CALL_ID, HIDDEN_VALUE,
        HIDDEN_QUERY_TOKEN, SALES_ID, STOCK_ID, POLICY_ID, "malformed-audit-row",
    ):
        assert hidden not in text
    assert not any(
        method in {"POST", "PUT", "PATCH", "DELETE"} for method, _path in fake.requests
    )


def test_apptest_missing_evidence_contradiction_and_history_switch(monkeypatch):
    partial = _report(
        "run-contradiction",
        status="partial",
        stop_reason="missing_evidence",
        sections=[_sections()[0], _sections()[2]],
        evidence=[_sales_evidence(), _policy_evidence()],
        missing_tools=["inventory_status"],
        audit=[
            _audit("sales_summary", SALES_ID, HIDDEN_CALL_ID),
            {
                "call_id": HIDDEN_CALL_ID,
                "tool": "inventory_status",
                "status": "ok",
                "code": "ok",
                "elapsed_ms": 12.0,
                "attempt": 1,
            },
            _audit("warehouse_policy", POLICY_ID, HIDDEN_CALL_ID),
        ],
    )
    complete = _report(
        "run-complete-retry",
        status="completed",
        stop_reason="done",
        missing_tools=[],
        audit=[
            _audit("sales_summary", SALES_ID, HIDDEN_CALL_ID),
            {
                "call_id": HIDDEN_CALL_ID,
                "tool": "inventory_status",
                "status": "failed",
                "code": "inventory_timeout",
                "elapsed_ms": 300.0,
                "attempt": 1,
            },
            {
                "call_id": HIDDEN_CALL_ID,
                "tool": "inventory_status",
                "status": "ok",
                "code": "ok",
                "elapsed_ms": 15.0,
                "attempt": 2,
                "evidence_id": STOCK_ID,
            },
            _audit("warehouse_policy", POLICY_ID, HIDDEN_CALL_ID),
        ],
    )
    completed_missing = _report(
        "run-completed-missing",
        status="completed",
        stop_reason="done",
        sections=[_sections()[0], _sections()[2]],
        evidence=[_sales_evidence(), _policy_evidence()],
        missing_tools=["inventory_status"],
        audit=[
            _audit("sales_summary", SALES_ID, HIDDEN_CALL_ID),
            {
                "call_id": HIDDEN_CALL_ID,
                "tool": "inventory_status",
                "status": "ok",
                "code": "ok",
                "elapsed_ms": 12.0,
                "attempt": 1,
            },
            _audit("warehouse_policy", POLICY_ID, HIDDEN_CALL_ID),
        ],
    )
    fake = ScenarioAPI(runs={"thread-a": [
        {"run_id": "run-contradiction", "task": {"kind": "overview"}, "report": partial},
        {"run_id": "run-complete-retry", "task": {"kind": "overview"}, "report": complete},
        {"run_id": "run-completed-missing", "task": {"kind": "overview"}, "report": completed_missing},
    ]})
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()

    _select(app, "会话记录", "run-contradiction")
    assert not app.exception
    assert not app.error
    contradiction = _all_text(app)
    assert "缺失依据关联：库存快照" in contradiction
    assert "审计序号 2 · 成功 · 成功记录与缺失声明矛盾，需核对，不认定失败" in contradiction
    captions = [caption.value for caption in app.caption]
    assert "审计序号 2 · 成功 · 成功记录与缺失声明矛盾，需核对，不认定失败" in captions
    assert not any("审计序号 2 · 失败" in caption for caption in captions)

    _select(app, "会话记录", "run-complete-retry")
    assert not app.exception
    assert not app.error
    recovered = _all_text(app)
    assert "缺少依据：" not in recovered
    assert "缺失依据关联" not in recovered
    assert "库存依据缺失" not in recovered
    assert "需核对" not in recovered
    assert SALES_TEXT in recovered
    assert STOCK_TEXT in recovered
    assert POLICY_TEXT in recovered

    _select(app, "会话记录", "run-completed-missing")
    assert not app.exception
    assert not app.error
    completed_text = _all_text(app)
    assert "报告标记已完成但声明缺少依据，需核对，不认定失败。" in completed_text
    assert "审计序号 2 · 成功 · 成功记录与缺失声明矛盾，需核对，不认定失败" in completed_text
    assert "库存依据缺失：无法判断是否低于安全库存，不给出补货结论" in completed_text

    _select(app, "会话记录", "run-contradiction")
    assert "审计序号 2 · 成功 · 成功记录与缺失声明矛盾，需核对，不认定失败" in _all_text(app)
    assert not any(
        method in {"POST", "PUT", "PATCH", "DELETE"} for method, _path in fake.requests
    )


def test_apptest_missing_inventory_declaration_suppresses_threshold_in_section_and_trace(monkeypatch):
    partial = _c300_report(
        "run-partial-c300",
        status="partial",
        stop_reason="missing_evidence",
        missing_tools=["inventory_status"],
    )
    completed_missing = _c300_report(
        "run-completed-c300",
        status="completed",
        stop_reason="done",
        missing_tools=["inventory_status"],
    )
    fake = ScenarioAPI(runs={"thread-a": [
        {"run_id": "run-partial-c300", "task": {"kind": "overview"}, "report": partial},
        {"run_id": "run-completed-c300", "task": {"kind": "overview"}, "report": completed_missing},
    ]})
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()

    for run_id, expected_status_text in (
        ("run-partial-c300", "已取得部分结果。部分工具未能提供可核查的证据。"),
        ("run-completed-c300", "报告标记已完成但声明缺少依据，需核对，不认定失败。"),
    ):
        _select(app, "会话记录", run_id)
        assert not app.exception
        assert not app.error
        text = _all_text(app)
        assert expected_status_text in text
        assert "库存依据缺失：无法判断是否低于安全库存，不给出补货结论" in text
        assert "审计序号 2 · 成功 · 成功记录与缺失声明矛盾，需核对，不认定失败" in text
        assert MISSING_INVENTORY_CONFLICT in text
        _assert_no_affirmative_threshold(text)
        assert not [
            item for item in _all_json_objects(app)
            if "安全库存对比" in (item.get("业务数据") or {})
        ]
        assert any(
            (item.get("业务数据") or {}).get("商品") == "C300"
            and (item.get("业务数据") or {}).get("在库") == 11
            for item in _all_json_objects(app)
        )

        stock_block = next(
            block for block in _section_blocks(app) if C300_STOCK_TEXT in _block_text(block)
        )
        stock_text = _block_text(stock_block)
        assert "关联工具调用：第 2 条 · 库存快照 · 成功" in stock_text
        assert C300_STOCK_TEXT in stock_text
        assert MISSING_INVENTORY_CONFLICT in stock_text
        _assert_no_affirmative_threshold(stock_text)
        assert "安全库存对比" not in stock_text.replace(MISSING_INVENTORY_CONFLICT, "")
        assert "在库" in stock_text

        sales_block = next(
            block for block in _section_blocks(app) if SALES_TEXT in _block_text(block)
        )
        sales_text = _block_text(sales_block)
        assert "关联工具调用：第 1 条 · 销售汇总 · 成功" in sales_text
        assert MISSING_INVENTORY_CONFLICT not in sales_text

        _select_index(app, "查看单次调用依据", 1)
        assert not app.exception
        assert not app.error
        call_text = _block_text(_call_entry_block(app))
        assert "对应依据：库存 HTTP API" in call_text
        assert "对应报告章节：第 2 节 · 库存快照" in call_text
        assert "C300" in call_text
        assert "数据快照 qh-2026-06-v1" in call_text
        assert MISSING_INVENTORY_CONFLICT in call_text
        _assert_no_affirmative_threshold(call_text)
        assert "安全库存对比" not in call_text.replace(MISSING_INVENTORY_CONFLICT, "")

    assert not any(
        method in {"POST", "PUT", "PATCH", "DELETE"} for method, _path in fake.requests
    )


def test_apptest_missing_inventory_declaration_history_switch_and_recovery(monkeypatch):
    partial = _c300_report(
        "run-part-switch",
        status="partial",
        stop_reason="missing_evidence",
        missing_tools=["inventory_status"],
    )
    complete = _c300_report(
        "run-good-switch",
        status="completed",
        stop_reason="done",
        missing_tools=[],
    )
    completed_missing = _c300_report(
        "run-conflict-switch",
        status="completed",
        stop_reason="done",
        missing_tools=["inventory_status"],
    )
    original = json.loads(json.dumps([partial, complete, completed_missing]))
    fake = ScenarioAPI(runs={"thread-a": [
        {"run_id": "run-part-switch", "task": {"kind": "overview"}, "report": partial},
        {"run_id": "run-good-switch", "task": {"kind": "overview"}, "report": complete},
        {
            "run_id": "run-conflict-switch",
            "task": {"kind": "overview"},
            "report": completed_missing,
        },
    ]})
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()

    for run_id in (
        "run-part-switch",
        "run-good-switch",
        "run-conflict-switch",
        "run-good-switch",
        "run-part-switch",
    ):
        _select(app, "会话记录", run_id)
        assert not app.exception
        assert not app.error
        text = _all_text(app)
        if run_id == "run-good-switch":
            assert C300_COMPARISON in text
            assert MISSING_INVENTORY_CONFLICT not in text
            assert "库存依据缺失" not in text
            assert "缺少依据：" not in text
            assert "需核对" not in text
            _select_index(app, "查看单次调用依据", 1)
            call_text = _block_text(_call_entry_block(app))
            assert C300_COMPARISON in call_text
            assert MISSING_INVENTORY_CONFLICT not in call_text
        else:
            assert MISSING_INVENTORY_CONFLICT in text
            _assert_no_affirmative_threshold(text)
            _select_index(app, "查看单次调用依据", 1)
            call_text = _block_text(_call_entry_block(app))
            assert MISSING_INVENTORY_CONFLICT in call_text
            assert C300_COMPARISON not in call_text

    assert json.loads(json.dumps([partial, complete, completed_missing])) == original
    assert not any(
        method in {"POST", "PUT", "PATCH", "DELETE"} for method, _path in fake.requests
    )

    recovered = _c300_report(
        "run-recovery-c300",
        status="completed",
        stop_reason="done",
        missing_tools=[],
    )
    recovery_fake = ScenarioAPI(
        runs={"thread-a": [
            {"run_id": "run-recovery-c300", "task": {"kind": "overview"}, "report": None},
            {
                "run_id": "run-part-switch",
                "task": {"kind": "overview"},
                "report": partial,
            },
        ]},
        resume_reports={"run-recovery-c300": recovered},
    )
    recovery_app = _open_app(monkeypatch, recovery_fake)
    recovery_app.text_input[0].input(ANALYST_TOKEN).run()
    assert not recovery_app.exception
    assert not recovery_app.error
    assert "继续任务" in [button.label for button in recovery_app.button]

    _click(recovery_app, "继续任务")
    assert not recovery_app.exception
    assert not recovery_app.error
    recovered_text = _all_text(recovery_app)
    assert "已完成" in recovered_text
    assert C300_COMPARISON in recovered_text
    assert MISSING_INVENTORY_CONFLICT not in recovered_text
    assert "库存依据缺失" not in recovered_text
    assert "缺少依据：" not in recovered_text
    _select_index(recovery_app, "查看单次调用依据", 1)
    assert C300_COMPARISON in _block_text(_call_entry_block(recovery_app))

    _select(recovery_app, "会话记录", "run-part-switch")
    assert MISSING_INVENTORY_CONFLICT in _all_text(recovery_app)
    assert C300_COMPARISON not in _all_text(recovery_app)

    _select(recovery_app, "会话记录", "run-recovery-c300")
    assert C300_COMPARISON in _all_text(recovery_app)
    assert MISSING_INVENTORY_CONFLICT not in _all_text(recovery_app)
    assert recovery_fake.requests.count(
        ("POST", "/agent/threads/thread-a/runs/run-recovery-c300/resume")
    ) == 1
    assert not any(method == "PUT" for method, _path in recovery_fake.requests)
    assert not any(
        method == "POST" and path == "/agent/tasks" for method, path in recovery_fake.requests
    )
