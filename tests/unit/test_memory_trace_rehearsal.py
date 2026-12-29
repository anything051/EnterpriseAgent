"""EA-075F: offline rehearsal from episodic recall to trace retry navigation.

Reuses EA-048/EA-070F's OverviewFailureHarness so the workbench runs through
the real AppTest UI, in-process FastAPI routes, bearer authentication, thread
ownership, session store, SQLite memory store and LangGraph graph. Only the
model planner, business tools, RAG boundary and Redis limiter are synthetic;
the fixed demo seed is read by the harness and no report or memory payload is
preloaded.
"""

from __future__ import annotations

from hashlib import sha256

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent.contracts import inventory_status
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure
from enterprise_rag.apps.enterprise_agent.ui import (
    MEMORY_PENDING_RUN_KEY,
    MEMORY_PREVIEW_BUTTON,
    MEMORY_PREVIEW_LIMIT,
    MEMORY_PREVIEW_QUERY,
)

from test_comparison_rehearsal import _submit
from test_demo_rehearsal import (
    POLICY_PASSAGE,
    SALES_FIRST_TEXT,
    SALES_SECOND_TEXT,
    STOCK_C300_TEXT,
    _memory_api,
    _work_snapshot,
)
from test_overview_failure_rehearsal import (
    OVERVIEW_QUESTION,
    OverviewFailureHarness,
    _runs,
)
from test_workbench_api import (
    ANALYST_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _assert_no_leak,
    _click,
    _evidence_hidden,
    _memory_values,
    _select,
)
from test_workbench_scenarios import _block_text, _call_entry_block, _section_blocks

FIRST_QUESTION = "汇总 2026-06-01 华东销售。"
HISTORICAL_INVENTORY_ABSENT = "库存快照"


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = OverviewFailureHarness(monkeypatch)
    app = h.build_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def _flaky_inventory(harness, monkeypatch) -> dict:
    original_execute = harness.tools.execute
    failed_once = {"value": False}

    def flaky_execute(params):
        if isinstance(params, inventory_status) and not failed_once["value"]:
            failed_once["value"] = True
            raise ToolFailure("inventory_timeout")
        return original_execute(params)

    monkeypatch.setattr(harness.tools, "execute", flaky_execute)
    return failed_once


def _button_labels(app) -> list[str]:
    return [button.label for button in app.button]


def _button_with_key(app, key: str):
    matches = [button for button in app.button if button.key == key]
    assert len(matches) == 1, f"expected one button with key {key!r}, got {len(matches)}"
    return matches[0]


def _click_key(app, key: str):
    _button_with_key(app, key).click().run()
    return app


def _unique_visible_index(items: list[dict], *, run_id: str) -> int:
    matches = [
        index for index, item in enumerate(items, start=1)
        if isinstance(item, dict) and item.get("run_id") == run_id
    ]
    assert len(matches) == 1, f"expected one visible memory row for {run_id}, got {matches}"
    return matches[0]


def _report_key_hash(thread_id: str, run_id: str, report: dict) -> str:
    task_id = str(report.get("task_id") or "")
    return sha256(f"{thread_id}:{run_id}|{task_id}".encode()).hexdigest()[:16]


def _selected_call_index(app) -> int:
    return next(box for box in app.selectbox if box.label == "查看单次调用依据").value


def _selected_record(app) -> str:
    return next(box for box in app.selectbox if box.label == "会话记录").value


def _assert_read_only(harness, baseline: dict, memory_before: dict) -> None:
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, _thread_id(harness)) == memory_before


def _thread_id(harness) -> str:
    puts = harness.requests("PUT")
    assert puts
    return puts[0]["path"].split("/")[3]


def _prepare_two_runs(harness, monkeypatch):
    failed_once = _flaky_inventory(harness, monkeypatch)
    app = harness.open_app()
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    assert "分析员" in _all_text(app)
    _click(app, "载入演示制度")
    _click(app, "新建会话")
    assert not app.exception and not app.error

    _submit(
        app, kind="overview", day="2026-06-02", region="华南",
        question=OVERVIEW_QUESTION, sku="C300",
    )
    assert not app.exception and not app.error
    assert failed_once["value"] is True
    first_put = harness.requests("PUT")[0]
    thread_id = first_put["path"].split("/")[3]
    first_run = first_put["path"].split("/")[5]

    _submit(app, kind="sales", day="2026-06-01", region="华东", question=FIRST_QUESTION)
    assert not app.exception and not app.error
    puts = harness.requests("PUT")
    assert len(puts) == 2
    assert {entry["path"].split("/")[3] for entry in puts} == {thread_id}
    second_run = puts[1]["path"].split("/")[5]
    assert second_run != first_run
    return app, thread_id, first_run, second_run


def test_apptest_episodic_recall_to_trace_retry_chain_is_read_only(harness, monkeypatch):
    app, thread_id, first_run, second_run = _prepare_two_runs(harness, monkeypatch)
    current_text = _all_text(app)
    assert SALES_FIRST_TEXT in current_text
    assert STOCK_C300_TEXT not in current_text
    assert POLICY_PASSAGE not in current_text
    assert SALES_SECOND_TEXT not in current_text
    assert _selected_record(app) == second_run

    runs = _runs(harness, thread_id)
    by_id = {run["run_id"]: run for run in runs}
    assert set(by_id) == {first_run, second_run}
    first_report = by_id[first_run]["report"]
    second_report = by_id[second_run]["report"]

    assert first_report["status"] == "completed"
    assert first_report["retries"] == 1
    assert first_report["reused_results"] == 0
    assert [
        (step["tool"], step["status"], step["code"], step["attempt"], step["reused"])
        for step in first_report["audit"]
    ] == [
        ("sales_summary", "ok", "ok", 1, False),
        ("inventory_status", "failed", "inventory_timeout", 1, False),
        ("inventory_status", "ok", "ok", 2, False),
        ("warehouse_policy", "ok", "ok", 1, False),
    ]
    assert [item["source_type"] for item in first_report["evidence"]] == [
        "sql", "api", "document",
    ]
    assert [section["title"] for section in first_report["sections"]] == [
        "销售汇总", "库存快照", "仓库制度原文",
    ]
    assert [section["text"] for section in first_report["sections"]] == [
        SALES_SECOND_TEXT, STOCK_C300_TEXT, POLICY_PASSAGE,
    ]
    overview_sales_evidence = next(
        item for item in first_report["evidence"] if item["source_type"] == "sql"
    )
    overview_inventory_evidence = next(
        item for item in first_report["evidence"] if item["source_type"] == "api"
    )
    assert overview_sales_evidence["data"] == {
        "order_count": 1, "units": 6, "revenue_cents": 48000,
    }
    assert overview_inventory_evidence["data"] == {
        "sku": "C300", "snapshot": "qh-2026-06-v1",
        "on_hand": 11, "reserved": 1, "safety_stock": 9,
    }

    assert second_report["status"] == "completed"
    assert second_report["retries"] == 0
    assert second_report["reused_results"] == 0
    assert [
        (step["tool"], step["status"], step["code"], step["attempt"], step["reused"])
        for step in second_report["audit"]
    ] == [("sales_summary", "ok", "ok", 1, False)]
    assert [item["source_type"] for item in second_report["evidence"]] == ["sql"]
    assert [section["title"] for section in second_report["sections"]] == ["销售汇总"]
    assert [section["text"] for section in second_report["sections"]] == [
        SALES_FIRST_TEXT,
    ]
    assert second_report["evidence"][0]["data"] == {
        "order_count": 2, "units": 12, "revenue_cents": 145000,
    }

    first_evidence_ids = {item["evidence_id"] for item in first_report["evidence"]}
    second_evidence_ids = {item["evidence_id"] for item in second_report["evidence"]}
    assert first_evidence_ids.isdisjoint(second_evidence_ids)
    first_audit_keys = {step["execution_key"] for step in first_report["audit"]}
    second_audit_keys = {step["execution_key"] for step in second_report["audit"]}
    assert first_audit_keys.isdisjoint(second_audit_keys)

    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 2, "thread_posts": 1, "resumes": 0,
        "planner": 3, "tools": 4, "attempts": 5, "runs": 2,
    }
    memory_before = _memory_api(harness, thread_id)
    assert [item["run_id"] for item in memory_before["working"]] == [
        first_run, second_run,
    ]
    assert {item["run_id"] for item in memory_before["episodic"]} == {
        first_run, second_run,
    }
    first_episodic = next(
        item for item in memory_before["episodic"] if item["run_id"] == first_run
    )
    assert STOCK_C300_TEXT in first_episodic["content"]
    assert SALES_SECOND_TEXT in first_episodic["content"]
    assert SALES_FIRST_TEXT not in first_episodic["content"]

    _select(app, "会话记录", first_run)
    assert not app.exception and not app.error
    historical_text = _all_text(app)
    assert SALES_SECOND_TEXT in historical_text
    assert STOCK_C300_TEXT in historical_text
    assert POLICY_PASSAGE in historical_text
    assert SALES_FIRST_TEXT not in historical_text
    historical_sections = _section_blocks(app)
    assert len(historical_sections) == 3
    assert HISTORICAL_INVENTORY_ABSENT in _block_text(historical_sections[1])
    _assert_read_only(harness, baseline, memory_before)

    _click(app, "加载记忆")
    assert not app.exception and not app.error
    memory_gets = harness.requests("GET", "/agent/memories")
    assert len(memory_gets) == 1
    assert memory_gets[0]["params"] == {
        "include_inactive": "true", "thread_id": thread_id,
    }
    loaded_payload = _memory_api(harness, thread_id)
    assert loaded_payload == memory_before
    loaded_text = _all_text(app)
    assert "工作记忆 2 条" in loaded_text
    assert "情景记忆 2 条" in loaded_text
    assert STOCK_C300_TEXT in loaded_text
    assert SALES_SECOND_TEXT in loaded_text
    assert "定位来源运行" in _button_labels(app)
    _assert_read_only(harness, baseline, memory_before)

    _click(app, MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    context_gets = harness.requests("GET", "/agent/memories/context")
    assert len(context_gets) == 1
    assert context_gets[0]["params"] == {
        "query": MEMORY_PREVIEW_QUERY,
        "thread_id": thread_id,
        "limit": MEMORY_PREVIEW_LIMIT,
    }
    preview_text = _all_text(app)
    assert (
        "服务实际返回" in preview_text
        or "本次示例问题未召回记忆。" in preview_text
    )
    _assert_read_only(harness, baseline, memory_before)

    working_items = loaded_payload["working"]
    assert all(item["thread_id"] == thread_id for item in working_items)
    working_index = _unique_visible_index(working_items, run_id=second_run)
    assert f"工作记忆 {working_index}" in loaded_text
    _click_key(app, f"memory-locate-working-{working_index}")
    assert not app.exception and not app.error
    assert _selected_record(app) == second_run
    assert MEMORY_PENDING_RUN_KEY not in app.session_state
    working_sections = _section_blocks(app)
    assert len(working_sections) == 1
    working_section_text = _block_text(working_sections[0])
    assert SALES_FIRST_TEXT in working_section_text
    assert STOCK_C300_TEXT not in working_section_text
    assert POLICY_PASSAGE not in working_section_text
    assert HISTORICAL_INVENTORY_ABSENT not in [section.value for section in app.subheader]
    assert "查看首次失败" not in _button_labels(app)
    assert "查看重试记录" not in _button_labels(app)
    _assert_read_only(harness, baseline, memory_before)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert len(harness.requests("GET", "/agent/memories/context")) == 1

    assert _selected_record(app) == second_run
    episodic_items = loaded_payload["episodic"]
    episodic_index = _unique_visible_index(episodic_items, run_id=first_run)
    target_episodic = episodic_items[episodic_index - 1]
    assert target_episodic["thread_id"] == thread_id
    assert STOCK_C300_TEXT in target_episodic["content"]
    assert SALES_SECOND_TEXT in target_episodic["content"]
    assert SALES_FIRST_TEXT not in target_episodic["content"]
    assert f"情景记忆 {episodic_index}" in loaded_text
    assert len([button for button in app.button if button.label == "定位来源运行"]) == (
        len(working_items) + len(episodic_items)
    )
    _click_key(app, f"memory-locate-episodic-{episodic_index}")
    assert not app.exception and not app.error
    assert _selected_record(app) == first_run
    assert MEMORY_PENDING_RUN_KEY not in app.session_state
    _assert_read_only(harness, baseline, memory_before)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert len(harness.requests("GET", "/agent/memories/context")) == 1

    section_blocks = _section_blocks(app)
    assert len(section_blocks) == 3
    inventory_section = _block_text(section_blocks[1])
    assert "库存快照" in inventory_section
    assert STOCK_C300_TEXT in inventory_section
    assert "关联工具调用：第 3 条 · 库存快照 · 成功" in inventory_section
    assert "关联工具调用：第 2 条" not in inventory_section

    first_key_hash = _report_key_hash(thread_id, first_run, first_report)
    _click_key(app, f"jump-call-{first_key_hash}-1")
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 2
    success_text = _all_text(app)
    assert "**第 3 条调用依据** · 库存快照 · 成功" in success_text
    assert "对应报告章节：第 2 节 · 库存快照" in success_text
    assert "对应依据：库存 HTTP API" in success_text
    assert "查看首次失败" in _button_labels(app)
    assert "查看重试记录" not in _button_labels(app)
    assert "定位对应章节" in _button_labels(app)
    _assert_read_only(harness, baseline, memory_before)

    _click(app, "查看首次失败")
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 1
    failed_text = _all_text(app)
    assert "**第 2 条调用依据** · 库存快照 · 失败" in failed_text
    assert "第 1 次尝试 · 状态码 库存查询超时" in failed_text
    assert "采纳判定：未采纳（该次调用未成功）" in failed_text
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in failed_text
    assert "对应依据：库存 HTTP API" not in failed_text
    assert "对应报告章节：第 2 节 · 库存快照" not in failed_text
    assert "重试关联：首次失败（审计序号 2 · 失败 · 库存查询超时）；后续重试审计序号 3（成功 · 正常）" in failed_text
    assert "查看重试记录" in _button_labels(app)
    assert "查看首次失败" not in _button_labels(app)
    assert "定位对应章节" not in _button_labels(app)
    _assert_read_only(harness, baseline, memory_before)

    _click(app, "查看重试记录")
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 2
    retry_text = _all_text(app)
    assert "**第 3 条调用依据** · 库存快照 · 成功" in retry_text
    assert "重试关联：首次失败审计序号 2（失败 · 库存查询超时）；本次重试审计序号 3（成功 · 正常）" in retry_text
    assert "对应报告章节：第 2 节 · 库存快照" in retry_text
    assert "对应依据：库存 HTTP API" in retry_text
    assert "定位对应章节" in _button_labels(app)
    _assert_read_only(harness, baseline, memory_before)

    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    assert "▶ 当前定位章节" in [caption.value for caption in app.caption]
    assert next(
        expander for expander in app.expander if expander.label == "库存 HTTP API"
    ).proto.expanded is True
    assert app.session_state.get(f"section-focus-{first_key_hash}") == 1
    _assert_read_only(harness, baseline, memory_before)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert len(harness.requests("GET", "/agent/memories/context")) == 1
    assert not harness.requests("POST", "/agent/tasks")

    _select(app, "会话记录", second_run)
    assert not app.exception and not app.error
    assert _selected_record(app) == second_run
    back_sections = _section_blocks(app)
    assert len(back_sections) == 1
    back_section_text = _block_text(back_sections[0])
    assert SALES_FIRST_TEXT in back_section_text
    assert STOCK_C300_TEXT not in back_section_text
    assert POLICY_PASSAGE not in back_section_text
    assert HISTORICAL_INVENTORY_ABSENT not in [section.value for section in app.subheader]
    assert "▶ 当前定位章节" not in [caption.value for caption in app.caption]
    assert all(expander.label != "库存 HTTP API" for expander in app.expander)
    assert "查看首次失败" not in _button_labels(app)
    assert "查看重试记录" not in _button_labels(app)
    assert "重试关联" not in _all_text(app)
    assert _selected_call_index(app) == 0
    call_text = _block_text(_call_entry_block(app))
    assert "**第 1 条调用依据** · 销售汇总 · 成功" in call_text
    assert "库存快照" not in call_text
    assert "重试关联" not in call_text
    assert not any(first_key_hash in str(key) for key in app.session_state.keys())
    assert not any(
        isinstance(key, str) and key.startswith(("source-", "section-focus-", "trace-nav-"))
        for key in app.session_state.keys()
    )
    assert "情景记忆 2 条" in _all_text(app)
    _assert_read_only(harness, baseline, memory_before)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert len(harness.requests("GET", "/agent/memories/context")) == 1
    assert not harness.requests("POST", "/agent/tasks")

    hidden = [
        ANALYST_TOKEN,
        thread_id,
        *_evidence_hidden(runs),
        *_memory_values(memory_before),
    ]
    _assert_no_leak(app, [value for value in hidden if value])
