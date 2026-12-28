"""EA-067: reverse links from the fixed memory preview to loaded memory cards."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.memory import SQLiteMemoryStore

from test_memory_context_path import QUERY as EA044_QUERY, _create_thread, _seed
from test_workbench_api import (
    ANALYST_TOKEN as REAL_ANALYST_TOKEN,
    WorkbenchHarness,
    _FakeRedisFactory,
)
from test_workbench_memory import (
    ANALYST_TOKEN as FAKE_ANALYST_TOKEN,
    VIEWER_TOKEN as FAKE_VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _all_text,
    _assert_no_memory_writes,
    _click,
    _context_item,
    _enter_token,
    _memory_item,
    _open_app,
    _report,
    _semantic_item,
)


def _block_text(block) -> str:
    chunks = []
    for attribute in ("caption", "markdown", "text", "warning", "info", "error", "json"):
        for element in getattr(block, attribute, []):
            value = getattr(element, "value", None)
            if value is not None:
                chunks.append(str(value))
    return "\n".join(chunks)


def _memory_card(app, tier_label: str, index: int):
    marker = f"**{tier_label} {index}**"
    blocks = [
        block for block in app.container
        if any(
            str(getattr(markdown, "value", "")).startswith(marker)
            for markdown in getattr(block, "markdown", [])
        )
    ]
    assert len(blocks) == 1, f"expected one card for {marker}, got {len(blocks)}"
    return blocks[0]


def _card_text(app, tier_label: str, index: int) -> str:
    return _block_text(_memory_card(app, tier_label, index))


def _run(run_id: str) -> dict:
    return {
        "run_id": run_id,
        "task": {"kind": "overview"},
        "report": _report(f"report-{run_id}"),
    }


@pytest.fixture
def real_preview_harness(monkeypatch, tmp_path):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = WorkbenchHarness(monkeypatch)
    h.memory_store.close()
    h.memory_store = SQLiteMemoryStore(tmp_path / "ea067_preview_links.sqlite3")
    app = h.build_app()
    with TestClient(app) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def test_apptest_real_route_reverse_annotation_on_misaligned_loaded_row(
    real_preview_harness,
):
    h = real_preview_harness
    token = REAL_ANALYST_TOKEN
    thread_id = _create_thread(h.client, token)
    _seed(
        h.client,
        token,
        thread_id="preview_links_older_match",
        run_id="preview_links_older_run",
        messages=[{
            "role": "user",
            "content": "仓库盘点差异登记时限是 24 小时，值班负责人是李雷。",
        }],
        occurred_at="2026-06-01T09:00:00+00:00",
    )
    _seed(
        h.client,
        token,
        thread_id="preview_links_newer_unrelated",
        run_id="preview_links_newer_run",
        messages=[{"role": "user", "content": "周末计划去徒步旅行并拍摄风景。"}],
        occurred_at="2026-06-02T09:00:00+00:00",
    )

    auth = {"Authorization": f"Bearer {token}"}
    loaded = h.client.get(
        "/agent/memories",
        headers=auth,
        params={"include_inactive": "true", "thread_id": thread_id},
    )
    assert loaded.status_code == 200, loaded.text
    episodic = loaded.json()["episodic"]
    assert [item["content"] for item in episodic] == [
        "1条消息；用户：周末计划去徒步旅行并拍摄风景。",
        "1条消息；用户：仓库盘点差异登记时限是 24 小时，值班负责人是李雷。",
    ]
    context = h.client.get(
        "/agent/memories/context",
        headers=auth,
        params={"query": EA044_QUERY, "thread_id": thread_id, "limit": 8},
    )
    assert context.status_code == 200, context.text
    returned = context.json()["items"]
    assert len(returned) == 1 and returned[0]["tier"] == "episodic"
    assert returned[0]["memory_id"] == episodic[1]["memory_id"]

    app = h.open_app()
    app.text_input[0].input(token).run()
    assert not app.exception and not app.error
    next(box for box in app.selectbox if box.label == "当前会话").select(thread_id).run()
    _click(app, "加载记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error

    text = _all_text(app)
    assert "服务实际返回 1 条（按返回顺序展示）。" in text
    assert "返回项关联：已关联 1 条，未关联 0 条。" in text
    assert "第 1 条 · 情景记忆 · 对应已加载列表第 2 条" in text
    assert "本次示例召回第 1 条" in _card_text(app, "情景记忆", 2)
    assert "本次示例召回" not in _card_text(app, "情景记忆", 1)
    assert "来源：会话结束摘要（其他历史会话） · 归属范围：本人历史会话 · 仅当前身份可见" in text
    assert "来源不属于当前会话，不可跨会话定位。" in text
    assert text.count("本次示例召回") == 1

    assert len(h.requests("GET", "/agent/memories")) == 1
    assert len(h.requests("GET", "/agent/memories/context")) == 1
    assert not h.requests("POST", "/agent/memories/sessions")
    assert not h.requests("POST", "/agent/tasks")
    assert not any(
        entry["method"] != "GET" and (
            entry["path"].startswith("/agent/memories")
            or entry["path"].startswith("/agent/tasks")
            or "/runs" in entry["path"]
        )
        for entry in h.http_log
    )


def test_apptest_reverse_links_handle_order_cross_tier_duplicates_and_unmatched(
    monkeypatch,
):
    loaded = {
        "working": [
            _memory_item(
                "working", "工作一", memory_id="hidden-w1",
                thread_id="thread-a", run_id="run-a1",
            ),
            _memory_item(
                "working", "工作二", memory_id="hidden-w2",
                thread_id="thread-a", run_id="run-a1",
            ),
        ],
        "episodic": [
            _memory_item(
                "episodic", "情景一", memory_id="hidden-e1",
                thread_id="thread-a", run_id="run-a1",
            ),
            _memory_item(
                "episodic", "情景二", memory_id="hidden-e2",
                thread_id="thread-a", run_id="run-a1",
            ),
        ],
        "semantic": [
            _semantic_item(
                "hidden-sem-old", "A100 安全库存为 10 件",
                fact_key="fact:a100",
                occurred_at="2026-06-01T09:00:00+00:00",
                active=False,
                reason="superseded",
                superseded_by="hidden-sem-new",
            ),
            _semantic_item(
                "hidden-sem-new", "A100 安全库存为 12 件",
                fact_key="fact:a100",
                occurred_at="2026-06-02T09:00:00+00:00",
                active=True,
                supersedes="hidden-sem-old",
            ),
        ],
    }
    loaded["semantic"][0]["run_id"] = "run-a1"
    loaded["semantic"][1]["run_id"] = "run-a1"
    context = {
        "query": EA044_QUERY,
        "items": [
            _context_item("working", "hidden-w2", "工作二"),
            _context_item("episodic", "hidden-e2", "情景二"),
            _context_item("semantic", "hidden-sem-new", "A100 安全库存为 12 件"),
            _context_item("episodic", "hidden-e2", "情景二"),
            _context_item("working", "hidden-w1", "内容不一致"),
            _context_item(
                "semantic", "hidden-sem-old", "A100 安全库存为 10 件",
                active=False, invalidation_reason="superseded",
            ),
        ],
    }
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        memories={FAKE_ANALYST_TOKEN: loaded},
        contexts={FAKE_ANALYST_TOKEN: context},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, FAKE_ANALYST_TOKEN)
    _click(app, "加载记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error

    text = _all_text(app)
    assert "服务实际返回 6 条（按返回顺序展示）。" in text
    assert "返回项关联：已关联 4 条，未关联 2 条。" in text
    assert "未关联仅表示未与当前已加载列表严格对应，不等于未召回，也不代表进入历史载荷或模型采纳。" in text
    for line in (
        "第 1 条 · 工作记忆 · 对应已加载列表第 2 条",
        "第 2 条 · 情景记忆 · 对应已加载列表第 2 条",
        "第 3 条 · 语义记忆 · 对应已加载列表第 2 条",
        "第 4 条 · 情景记忆 · 对应已加载列表第 2 条",
        "第 5 条 · 工作记忆 · 未关联",
        "第 6 条 · 语义记忆 · 未关联",
    ):
        assert line in text

    assert "本次示例召回第 1 条" in _card_text(app, "工作记忆", 2)
    assert "本次示例召回" not in _card_text(app, "工作记忆", 1)
    assert "本次示例召回第 2、4 条" in _card_text(app, "情景记忆", 2)
    assert "本次示例召回" not in _card_text(app, "情景记忆", 1)
    assert "本次示例召回第 3 条" in _card_text(app, "语义记忆", 2)
    assert "本次示例召回" not in _card_text(app, "语义记忆", 1)

    assert "替代关系：本行已被第 2 条直接替代（该条状态：有效；双向关系）。" in text
    assert "替代关系：本行直接替代第 1 条（该条状态：已失效（被新事实替代）；双向关系）。" in text
    assert "来源：抽取的事实/偏好（当前会话） · 归属范围：当前会话 · 仅当前身份可见" in text
    assert sum(button.label == "定位来源运行" for button in app.button) == 6

    _click(app, "定位来源运行")
    assert not app.exception and not app.error
    assert "本次示例召回第 1 条" in _card_text(app, "工作记忆", 2)
    assert "本次示例召回第 2、4 条" in _card_text(app, "情景记忆", 2)
    assert len(fake.context_requests) == 1

    for hidden in (
        FAKE_ANALYST_TOKEN, "hidden-w1", "hidden-w2", "hidden-e1", "hidden-e2",
        "hidden-sem-old", "hidden-sem-new",
    ):
        assert hidden not in _all_text(app)
    _assert_no_memory_writes(fake)
    assert not any(
        method != "GET" and (path.startswith("/agent/tasks") or "/runs" in path)
        for method, path in fake.requests
    )


def test_apptest_reverse_links_clear_on_empty_errors_refresh_invalid_identity_thread_and_downgrade(
    monkeypatch,
):
    loaded = {
        "working": [_memory_item(
            "working", "工作一", memory_id="hidden-w1",
            thread_id="thread-a", run_id="run-a1",
        )],
        "episodic": [],
        "semantic": [],
    }
    matched_context = {
        "query": EA044_QUERY,
        "items": [_context_item("working", "hidden-w1", "工作一")],
    }
    viewer_loaded = {"working": [], "episodic": [], "semantic": []}
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={"thread-a": [_run("run-a1")], "thread-b": [_run("run-b1")]},
        memories={FAKE_ANALYST_TOKEN: loaded, FAKE_VIEWER_TOKEN: viewer_loaded},
        contexts={
            FAKE_ANALYST_TOKEN: matched_context,
            FAKE_VIEWER_TOKEN: {"query": EA044_QUERY, "items": []},
        },
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, FAKE_ANALYST_TOKEN)
    next(box for box in app.selectbox if box.label == "当前会话").select("thread-a").run()
    _click(app, "加载记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert "本次示例召回第 1 条" in _card_text(app, "工作记忆", 1)
    assert len(fake.context_requests) == 1

    fake.contexts[FAKE_ANALYST_TOKEN] = {"query": EA044_QUERY, "items": []}
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert len(fake.context_requests) == 2
    text = _all_text(app)
    assert "本次示例问题未召回记忆。" in text
    assert "返回项关联：已关联 0 条，未关联 0 条。" in text
    assert "本次示例召回" not in _card_text(app, "工作记忆", 1)

    fake.contexts[FAKE_ANALYST_TOKEN] = {"query": EA044_QUERY, "items": "bad"}
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert len(fake.context_requests) == 3
    assert "召回预览数据未知。" in _all_text(app)
    assert "服务实际返回" not in _all_text(app)
    assert "本次示例召回" not in _card_text(app, "工作记忆", 1)

    fake.contexts[FAKE_ANALYST_TOKEN] = matched_context
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert len(fake.context_requests) == 4
    assert "本次示例召回第 1 条" in _card_text(app, "工作记忆", 1)

    fake.context_errors[FAKE_ANALYST_TOKEN] = httpx.ReadTimeout("raw-timeout-secret")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert len(fake.context_requests) == 5
    text = _all_text(app)
    assert "召回预览失败：记忆服务暂不可用。" in text
    assert "raw-timeout-secret" not in text
    assert "本次示例召回" not in _card_text(app, "工作记忆", 1)

    fake.context_errors.pop(FAKE_ANALYST_TOKEN, None)
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert len(fake.context_requests) == 6
    assert "本次示例召回第 1 条" in _card_text(app, "工作记忆", 1)

    memory_requests = len(fake.memory_requests)
    _click(app, "刷新记忆")
    assert len(fake.memory_requests) == memory_requests + 1
    assert len(fake.context_requests) == 6
    assert "服务实际返回" not in _all_text(app)
    assert "本次示例召回" not in _card_text(app, "工作记忆", 1)

    loaded["working"][0]["active"] = False
    _click(app, "刷新记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    text = _all_text(app)
    assert "返回项关联：已关联 0 条，未关联 1 条。" in text
    assert "本次示例召回" not in _card_text(app, "工作记忆", 1)

    loaded["working"][0]["active"] = True
    _click(app, "刷新记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert "本次示例召回第 1 条" in _card_text(app, "工作记忆", 1)

    fake.role_overrides[FAKE_ANALYST_TOKEN] = "viewer"
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert len(fake.context_requests) == 8
    assert workbench_ui.MEMORY_PREVIEW_BUTTON not in [
        button.label for button in app.button
    ]
    assert "服务实际返回" not in _all_text(app)
    assert "本次示例召回" not in _card_text(app, "工作记忆", 1)

    fake.role_overrides[FAKE_ANALYST_TOKEN] = "analyst"
    app.run()
    assert workbench_ui.MEMORY_PREVIEW_BUTTON in [
        button.label for button in app.button
    ]
    assert len(fake.context_requests) == 8
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert len(fake.context_requests) == 9
    assert "本次示例召回第 1 条" in _card_text(app, "工作记忆", 1)

    app.text_input[0].input(FAKE_VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    assert len(fake.context_requests) == 9
    assert "服务实际返回" not in _all_text(app)
    assert "本次示例召回" not in _all_text(app)
    assert workbench_ui.MEMORY_PREVIEW_BUTTON not in [
        button.label for button in app.button
    ]

    app.text_input[0].input(FAKE_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    next(box for box in app.selectbox if box.label == "当前会话").select("thread-a").run()
    _click(app, "加载记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert len(fake.context_requests) == 10
    assert "本次示例召回第 1 条" in _card_text(app, "工作记忆", 1)

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-b").run()
    assert not app.exception and not app.error
    assert len(fake.context_requests) == 10
    assert "服务实际返回" not in _all_text(app)
    assert "本次示例召回" not in _all_text(app)
    assert "加载记忆" in [button.label for button in app.button]

    _assert_no_memory_writes(fake)
    assert not any(
        method != "GET" and (path.startswith("/agent/tasks") or "/runs" in path)
        for method, path in fake.requests
    )


def test_apptest_reverse_links_refuse_ambiguous_duplicate_loaded_rows(monkeypatch):
    loaded = {
        "working": [
            _memory_item(
                "working", "重复工作记忆", memory_id="hidden-dup",
                thread_id="thread-a", run_id="run-a1",
            ),
            _memory_item(
                "working", "重复工作记忆", memory_id="hidden-dup",
                thread_id="thread-a", run_id="run-a1",
            ),
        ],
        "episodic": [],
        "semantic": [],
    }
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        memories={FAKE_ANALYST_TOKEN: loaded},
        contexts={FAKE_ANALYST_TOKEN: {
            "query": EA044_QUERY,
            "items": [_context_item("working", "hidden-dup", "重复工作记忆")],
        }},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, FAKE_ANALYST_TOKEN)
    _click(app, "加载记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error

    text = _all_text(app)
    assert "服务实际返回 1 条（按返回顺序展示）。" in text
    assert "返回项关联：已关联 0 条，未关联 1 条。" in text
    assert "第 1 条 · 工作记忆 · 未关联" in text
    assert "本次示例召回" not in _card_text(app, "工作记忆", 1)
    assert "本次示例召回" not in _card_text(app, "工作记忆", 2)
    assert "hidden-dup" not in text
    _assert_no_memory_writes(fake)
