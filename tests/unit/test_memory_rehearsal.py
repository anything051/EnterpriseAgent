"""EA-066: offline memory rehearsal across explicit list, fixed preview and planner context.

Reuses EA-048's DemoHarness so the workbench runs through the real AppTest UI,
in-process FastAPI routes, bearer authentication, thread ownership, session
store, SQLite memory store and LangGraph graph. Only the model planner, business
tools, RAG boundary and Redis limiter are synthetic; the fixed demo seed is read
by DemoHarness. No report or memory payload is preloaded.
"""

from __future__ import annotations

import math

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent.ui import (
    MEMORY_PREVIEW_BUTTON,
    MEMORY_PREVIEW_LIMIT,
    MEMORY_PREVIEW_QUERY,
)

from test_workbench_api import (
    ANALYST_TOKEN,
    ENDPOINT,
    VIEWER_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _assert_no_leak,
    _auth,
    _click,
    _evidence_hidden,
    _memory_values,
    _select,
    _set_question,
)
from test_demo_rehearsal import (
    DemoHarness,
    HIDDEN_QUERY_TOKEN,
    POLICY_PASSAGE,
    SALES_FIRST_TEXT,
    SALES_SECOND_TEXT,
    STOCK_C300_TEXT,
    _memory_api,
    _select_option,
    _work_snapshot,
)

FIRST_QUESTION = "汇总 2026-06-01 华东销售。"
SECOND_QUESTION = "核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。"
TIER_LABELS = {"working": "工作记忆", "episodic": "情景记忆", "semantic": "语义记忆"}
TIERS = ("working", "episodic", "semantic")


class MemoryRehearsalHarness(DemoHarness):
    """DemoHarness that also captures real memory route response bodies."""

    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.responses: list[dict] = []

    def redirect(self, original):
        routed = super().redirect(original)

        def wrapper(self_client, method, url, **kwargs):
            response = routed(self_client, method, url, **kwargs)
            text = str(url)
            if text.startswith(ENDPOINT + "/") or text == ENDPOINT:
                try:
                    body = response.json()
                except ValueError:
                    body = None
                self.responses.append({
                    "method": method,
                    "path": text[len(ENDPOINT):] or "/",
                    "params": kwargs.get("params"),
                    "status": response.status_code,
                    "json": body,
                })
            return response

        return wrapper

    def memory_responses(self, path: str) -> list[dict]:
        return [
            entry for entry in self.responses
            if entry["method"] == "GET" and entry["path"] == path
        ]


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as module

    monkeypatch.setattr(module, "Redis", _FakeRedisFactory)
    h = MemoryRehearsalHarness(monkeypatch)
    app = h.build_app()
    with TestClient(app) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def _submit(app, *, kind: str, day: str, region: str, question: str, sku: str | None = None) -> None:
    _select(app, "任务类型", kind)
    _select_option(app, "销售日期", day)
    _select_option(app, "区域", region)
    if sku is not None:
        _select_option(app, "商品", sku)
    _set_question(app, question)
    _click(app, "生成报告")


def _loaded_items(payload: dict) -> list[tuple[str, dict]]:
    return [
        (tier, item)
        for tier in TIERS
        for item in payload.get(tier, [])
        if isinstance(item, dict)
    ]


def _expected_preview_lines(
    context_payload: dict, loaded_payload: dict, thread_id: str,
) -> list[str]:
    """Derive preview captions from the actual responses, not from hard-coded counts."""
    positions: dict[tuple[str, str], list[tuple[int, dict]]] = {}
    for tier in TIERS:
        for index, raw in enumerate(loaded_payload.get(tier, []), start=1):
            if isinstance(raw, dict) and isinstance(raw.get("memory_id"), str):
                positions.setdefault((tier, raw["memory_id"]), []).append((index, raw))
    lines = []
    for order, item in enumerate(context_payload.get("items", []), start=1):
        tier = item.get("tier") if isinstance(item, dict) else None
        label = TIER_LABELS.get(tier, "层级未知")
        candidates = positions.get((tier, item.get("memory_id")), []) if isinstance(item, dict) else []
        position = None
        if len(candidates) == 1:
            index, loaded = candidates[0]
            valid_pair = (
                loaded.get("active") is True
                and item.get("active") is True
                and not loaded.get("invalidation_reason")
                and not item.get("invalidation_reason")
                and loaded.get("valid_until") == item.get("valid_until")
                and isinstance(loaded.get("content"), str)
                and loaded.get("content")
                and loaded.get("content") == item.get("content")
                and (
                    tier != "working"
                    or (
                        loaded.get("thread_id") == thread_id
                        and item.get("thread_id") == thread_id
                    )
                )
            )
            if valid_pair:
                position = index
        if position is None:
            lines.append(f"第 {order} 条 · {label} · 未关联")
        else:
            line = f"第 {order} 条 · {label} · 对应已加载列表第 {position} 条"
            score = item.get("score")
            if (
                not isinstance(score, bool)
                and isinstance(score, (int, float))
                and math.isfinite(score)
                and 0 <= score <= 1
            ):
                line += f" · 词面相关分 {float(score):.4f}"
            lines.append(line)
    return lines


def _preview_lines(app) -> list[str]:
    return [
        line.strip() for line in _all_text(app).splitlines()
        if line.strip().startswith("第 ") and " 条 · " in line
    ]


def test_memory_rehearsal_connects_list_preview_and_planner_context(harness):
    """Submit two rounds before any UI load, then check list, preview and cleanup.

    The second-round planner payload is compared against the public read routes
    at submission time. A real empty memory_context is valid: the fixed demo
    questions extract no semantic facts, current-thread episodic is excluded
    from context(), and the only working candidate scores below the threshold.
    """
    app = harness.open_app()
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    assert "分析员" in _all_text(app)

    _click(app, "新建会话")
    assert not app.exception and not app.error
    assert harness.requests("GET", "/agent/memories") == []
    assert harness.requests("GET", "/agent/memories/context") == []

    _submit(app, kind="sales", day="2026-06-01", region="华东", question=FIRST_QUESTION)
    assert not app.exception and not app.error
    assert SALES_FIRST_TEXT in _all_text(app)
    first_put = harness.requests("PUT")[0]
    thread_id = first_put["path"].split("/")[3]
    first_run = first_put["path"].split("/")[5]
    assert len(harness.planner.payloads) == 1
    assert harness.planner.payloads[0]["question"] == FIRST_QUESTION
    assert harness.planner.payloads[0]["memory_context"] == []
    assert harness.planner.payloads[0]["thread_history"] == []

    assert harness.requests("GET", "/agent/memories") == []
    assert harness.requests("GET", "/agent/memories/context") == []
    visible_before_second = harness.client.get(
        "/agent/memories", headers=_auth(ANALYST_TOKEN),
        params={"include_inactive": "true", "thread_id": thread_id},
    ).json()
    expected_context = harness.client.get(
        "/agent/memories/context", headers=_auth(ANALYST_TOKEN),
        params={"query": SECOND_QUESTION, "thread_id": thread_id, "limit": 8},
    ).json()

    _submit(
        app, kind="overview", day="2026-06-02", region="华南",
        question=SECOND_QUESTION, sku="C300",
    )
    assert not app.exception and not app.error
    assert SALES_SECOND_TEXT in _all_text(app)
    assert STOCK_C300_TEXT in _all_text(app)
    assert POLICY_PASSAGE in _all_text(app)
    assert harness.requests("GET", "/agent/memories") == []
    assert harness.requests("GET", "/agent/memories/context") == []

    payloads = harness.planner.payloads
    assert len(payloads) == 3
    data_payload, knowledge_payload = payloads[1], payloads[2]
    for payload in (data_payload, knowledge_payload):
        assert payload["question"] == SECOND_QUESTION
        assert payload["memory_context"] == expected_context["items"]
        history = payload["thread_history"]
        assert len(history) == 1
        assert history[0]["run_id"] == first_run
        assert history[0]["task"]["kind"] == "sales"
        assert history[0]["task"]["question"] == FIRST_QUESTION
        assert history[0]["status"] == "completed"
        assert "tier" not in history[0] and "memory_id" not in history[0]
        assert all("tier" in item for item in payload["memory_context"])
        assert payload["memory_context"] != history

    visible_items = {
        (tier, item["memory_id"]): item
        for tier, item in _loaded_items(visible_before_second)
    }
    for item in data_payload["memory_context"]:
        key = (item["tier"], item["memory_id"])
        assert key in visible_items
        assert visible_items[key]["content"] == item["content"]

    if not data_payload["memory_context"]:
        assert expected_context["items"] == []
        assert visible_before_second["semantic"] == []
        assert [item["thread_id"] for item in visible_before_second["episodic"]] == [thread_id]
        assert len(visible_before_second["working"]) == 1

    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 2, "thread_posts": 1, "resumes": 0,
        "planner": 3, "tools": 4, "attempts": 4, "runs": 2,
    }
    assert MEMORY_PREVIEW_BUTTON not in [button.label for button in app.button]
    assert "尚未读取" in _all_text(app)

    _click(app, "加载记忆")
    assert not app.exception and not app.error
    memory_gets = harness.requests("GET", "/agent/memories")
    assert len(memory_gets) == 1
    assert memory_gets[0]["params"] == {"include_inactive": "true", "thread_id": thread_id}
    loaded_payload = harness.memory_responses("/agent/memories")[-1]["json"]
    assert len(loaded_payload["working"]) == 2
    assert len(loaded_payload["episodic"]) == 2
    assert loaded_payload["semantic"] == []
    memory_text = _all_text(app)
    assert "工作记忆 2 条" in memory_text
    assert "情景记忆 2 条" in memory_text
    serials = [
        memory_text.index("工作记忆 1"),
        memory_text.index("工作记忆 2"),
        memory_text.index("情景记忆 1"),
        memory_text.index("情景记忆 2"),
    ]
    assert serials == sorted(serials)
    for _, item in _loaded_items(loaded_payload):
        assert item["content"] in memory_text
    assert MEMORY_PREVIEW_BUTTON in [button.label for button in app.button]
    assert harness.requests("GET", "/agent/memories/context") == []

    before_preview = _work_snapshot(harness)
    memory_before_preview = _memory_api(harness, thread_id)

    _click(app, MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    context_gets = harness.requests("GET", "/agent/memories/context")
    assert len(context_gets) == 1
    assert context_gets[0]["params"] == {
        "query": MEMORY_PREVIEW_QUERY,
        "thread_id": thread_id,
        "limit": MEMORY_PREVIEW_LIMIT,
    }
    preview_payload = harness.memory_responses("/agent/memories/context")[-1]["json"]
    assert preview_payload["query"] == MEMORY_PREVIEW_QUERY
    preview_items = preview_payload["items"]
    assert preview_items, "fixed preview question should recall the overview working memory"
    assert len(preview_items) <= MEMORY_PREVIEW_LIMIT
    loaded_ids = [item["memory_id"] for _, item in _loaded_items(loaded_payload)]
    preview_ids = [item["memory_id"] for item in preview_items]
    assert preview_ids != loaded_ids, "preview response must not be assumed equal to the loaded list"

    expected_lines = _expected_preview_lines(preview_payload, loaded_payload, thread_id)
    preview_text = _all_text(app)
    assert f"服务实际返回 {len(preview_items)} 条（按返回顺序展示）。" in preview_text
    rendered_lines = _preview_lines(app)
    assert rendered_lines == expected_lines
    assert all("对应已加载列表第" in line for line in rendered_lines)
    positions = [preview_text.index(line) for line in expected_lines]
    assert positions == sorted(positions)

    assert _work_snapshot(harness) == before_preview
    assert _memory_api(harness, thread_id) == memory_before_preview
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert not harness.requests("POST", "/agent/memories/sessions")
    assert not harness.requests("POST", "/agent/tasks")

    runs_json = harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(ANALYST_TOKEN),
    ).json()
    hidden = [
        ANALYST_TOKEN, HIDDEN_QUERY_TOKEN,
        preview_payload.get("rendered") or "",
        *(_memory_values(loaded_payload)),
        *_evidence_hidden(runs_json),
        *(
            item.get(key) or ""
            for item in preview_items
            for key in ("memory_id", "source", "source_session", "fact_key")
        ),
    ]
    _assert_no_leak(app, [value for value in hidden if value])

    locate_buttons = [button for button in app.button if button.label == "定位来源运行"]
    assert len(locate_buttons) >= 4
    _click(app, "定位来源运行", index=0)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == first_run
    located_text = _all_text(app)
    assert SALES_FIRST_TEXT in located_text
    located_subheaders = [item.value for item in app.subheader]
    assert "销售汇总" in located_subheaders
    assert "库存快照" not in located_subheaders
    assert "仓库制度原文" not in located_subheaders
    assert _work_snapshot(harness) == before_preview
    assert _memory_api(harness, thread_id) == memory_before_preview
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _preview_lines(app) == expected_lines

    _click(app, "刷新记忆")
    assert not app.exception and not app.error
    assert len(harness.requests("GET", "/agent/memories")) == 2
    assert harness.requests("GET", "/agent/memories")[-1]["params"] == {
        "include_inactive": "true", "thread_id": thread_id,
    }
    refreshed_text = _all_text(app)
    assert "工作记忆 2 条" in refreshed_text
    assert "服务实际返回" not in refreshed_text
    assert _preview_lines(app) == []
    assert MEMORY_PREVIEW_BUTTON in [button.label for button in app.button]
    assert len(harness.requests("GET", "/agent/memories/context")) == 1
    assert _work_snapshot(harness) == before_preview

    switch_start = len(harness.http_log)
    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    viewer_text = _all_text(app)
    assert "制度查阅" in viewer_text
    assert "尚未读取" in viewer_text
    assert "加载记忆" in [button.label for button in app.button]
    assert MEMORY_PREVIEW_BUTTON not in [button.label for button in app.button]
    assert "工作记忆 2 条" not in viewer_text
    assert _preview_lines(app) == []
    assert len(harness.requests("GET", "/agent/memories")) == 2
    assert len(harness.requests("GET", "/agent/memories/context")) == 1

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    restored_text = _all_text(app)
    assert "分析员" in restored_text
    assert "尚未读取" in restored_text
    assert "加载记忆" in [button.label for button in app.button]
    assert MEMORY_PREVIEW_BUTTON not in [button.label for button in app.button]
    assert "工作记忆 2 条" not in restored_text
    assert len(harness.requests("GET", "/agent/memories")) == 2
    assert len(harness.requests("GET", "/agent/memories/context")) == 1
    assert _work_snapshot(harness) == before_preview
    assert not any(
        entry["method"] != "GET"
        for entry in harness.http_log[switch_start:]
    )

    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert len(harness.requests("GET", "/agent/memories")) == 3
    assert "工作记忆 2 条" in _all_text(app)
    assert MEMORY_PREVIEW_BUTTON in [button.label for button in app.button]
    assert len(harness.requests("GET", "/agent/memories/context")) == 1
    assert _work_snapshot(harness) == before_preview
    assert _memory_api(harness, thread_id) == memory_before_preview
