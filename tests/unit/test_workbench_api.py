"""EA-043: AppTest workbench end-to-end through in-process EnterpriseAgent routes.

The Streamlit app talks to a real FastAPI app from create_enterprise_app via an
in-process TestClient transport. Only storage, model planner, business tools and
Redis rate-limit backing are synthetic; routing, bearer authentication,
ownership checks and JSON serialization are the production implementations.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import threading
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import httpx
from langchain_core.messages import AIMessage, HumanMessage
import pytest

from enterprise_rag.apps.enterprise_agent.agents.state_store import (
    STATE_VERSION, AgentThread, SessionConflict, SessionRun,
)
from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.apps.enterprise_agent.contracts import (
    APIEvidence, InventoryData, PolicyEvidence, SQLEvidence, SalesData,
    inventory_status, sales_summary, warehouse_policy,
)
from enterprise_rag.apps.enterprise_agent.memory.store import SQLiteMemoryStore
from enterprise_rag.apps.enterprise_agent.tools import content_digest
from enterprise_rag.config import Settings
from enterprise_rag.core.citations import DocumentLocator, Evidence
from enterprise_rag.core.documents import DocumentNotFound, SourceView

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "src/enterprise_rag/apps/enterprise_agent/ui.py"
ENDPOINT = "http://workbench-e2e.test"
ANALYST_TOKEN = "ea043-analyst-workbench-fixture-token"
VIEWER_TOKEN = "ea043-viewer-workbench-fixture-token"
BAD_TOKEN = "ea043-invalid-workbench-fixture-token"
SALES_TEXT = "2026-06-01 华东：4 笔订单，共 11 件，销售额 ¥2,380.00。"
FIRST_SALES_TEXT = "2026-06-02 华南：4 笔订单，共 11 件，销售额 ¥2,380.00。"
STOCK_TEXT = "A100 在库 24 件，预留 7 件，可用 17 件，安全库存 10 件。"
POLICY_TEXT = "盘点差异须在 24 小时内登记。"
POLICY_SOURCE_TEXT = "盘点差异须在 24 小时内登记。\n补充：由仓库负责人复核。"
HIDDEN_QUERY_TOKEN = "ea043-hidden-query-token"


class _FakeRedis:
    def __init__(self):
        self.counts: dict[str, int] = {}
        self.closed = False

    def eval(self, _script, _numkeys, key, ttl):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key], ttl

    def close(self):
        self.closed = True


class _FakeRedisFactory:
    @staticmethod
    def from_url(*_args, **_kwargs):
        return _FakeRedis()


class _SyntheticRAG:
    """Not a RAGService, so create_app never builds real model adapters."""


class InMemorySessionStore:
    """SessionStore double with real LangGraph checkpoints and ownership rules."""

    def __init__(self):
        from langgraph.checkpoint.memory import InMemorySaver

        self.saver = InMemorySaver()
        self.guard = threading.RLock()
        self.threads: dict[UUID, dict] = {}
        self.runs: dict[tuple[UUID, UUID], dict] = {}
        self.attempt_rows: list[dict] = []
        self.conn = object()

    @staticmethod
    def _uuid(value) -> UUID:
        return value if isinstance(value, UUID) else UUID(str(value))

    def checkpointer(self, _conn):
        return self.saver

    def create_thread(self, owner: str, role: str) -> AgentThread:
        thread_id = uuid4()
        now = datetime.now(timezone.utc)
        with self.guard:
            self.threads[thread_id] = {
                "thread_id": thread_id, "owner_id": owner, "role": role, "created_at": now,
            }
        return AgentThread(thread_id=thread_id, created_at=now)

    def list_threads(self, owner: str) -> list[AgentThread]:
        with self.guard:
            rows = [
                AgentThread(thread_id=row["thread_id"], created_at=row["created_at"])
                for row in self.threads.values() if row["owner_id"] == owner
            ]
        rows.sort(key=lambda item: (item.created_at, item.thread_id), reverse=True)
        return rows[:50]

    def _require_thread(self, owner: str, thread: UUID) -> dict:
        row = self.threads.get(thread)
        if row is None or row["owner_id"] != owner:
            raise DocumentNotFound()
        return row

    @contextmanager
    def lock_run(self, owner: str, role: str, thread: UUID):
        thread = self._uuid(thread)
        with self.guard:
            row = self._require_thread(owner, thread)
            if row["role"] != role:
                raise DocumentNotFound()
        yield self.conn

    def prepare(self, _conn, thread, run, task, retry: bool = True):
        thread, run = self._uuid(thread), self._uuid(run)
        with self.guard:
            row = self.runs.get((thread, run))
            if row is not None:
                if task is not None and row["task"] != task.model_dump(mode="json"):
                    raise SessionConflict("This run ID already belongs to a different task.")
                return dict(row)
            if task is None:
                raise DocumentNotFound()
            if any(
                other_thread == thread and other["report"] is None
                for (other_thread, _), other in self.runs.items()
            ):
                raise SessionConflict("Resume the active run before starting another task in this thread.")
            row = {
                "run_id": run,
                "task": task.model_dump(mode="json"),
                "started_at": datetime.now(timezone.utc),
                "report": None,
                "state_version": STATE_VERSION,
                "retry_enabled": retry,
                "model_calls": 0,
            }
            self.runs[(thread, run)] = row
            return dict(row)

    def memory(self, _conn, thread) -> list[dict]:
        thread = self._uuid(thread)
        with self.guard:
            rows = [
                row for (run_thread, _), row in self.runs.items()
                if run_thread == thread and row["report"] is not None
            ]
        rows.sort(key=lambda row: (row["started_at"], row["run_id"]), reverse=True)
        return [
            {
                "run_id": str(row["run_id"]),
                "started_at": row["started_at"].isoformat(),
                "task": {**row["task"], "question": row["task"]["question"][:160]},
                "status": row["report"]["status"],
            }
            for row in reversed(rows[:3])
        ]

    def working_memory(self, owner: str, thread) -> list[dict]:
        thread = self._uuid(thread)
        with self.guard:
            self._require_thread(owner, thread)
        return self.memory(self.conn, thread)

    def history(self, owner: str, thread) -> list[SessionRun]:
        thread = self._uuid(thread)
        with self.guard:
            self._require_thread(owner, thread)
            rows = [
                SessionRun.model_validate(row) for (run_thread, _), row in self.runs.items()
                if run_thread == thread
            ]
        rows.sort(key=lambda row: (row.started_at, row.run_id), reverse=True)
        return rows[:25]

    def save_report(self, _conn, thread, run, report) -> None:
        thread, run = self._uuid(thread), self._uuid(run)
        with self.guard:
            self.runs[(thread, run)]["report"] = report.model_dump(mode="json")

    def model_count(self, _conn, thread, run) -> int:
        return self.runs[(self._uuid(thread), self._uuid(run))]["model_calls"]

    def reserve_model(self, _conn, thread, run, limit: int) -> bool:
        with self.guard:
            row = self.runs[(self._uuid(thread), self._uuid(run))]
            if row["model_calls"] >= limit:
                return False
            row["model_calls"] += 1
            return True

    def attempts(self, _conn, thread, run, key: str) -> list[dict]:
        thread, run = self._uuid(thread), self._uuid(run)
        with self.guard:
            return [
                {name: row[name] for name in ("attempt", "call_id", "tool", "audit", "evidence")}
                for row in self.attempt_rows
                if row["thread"] == thread and row["run"] == run and row["execution_key"] == key
            ]

    def reserve_attempt(self, _conn, thread, run, key, attempt, call_id, tool) -> None:
        with self.guard:
            self.attempt_rows.append({
                "thread": self._uuid(thread), "run": self._uuid(run), "execution_key": key,
                "attempt": attempt, "call_id": call_id, "tool": tool,
                "audit": None, "evidence": None,
            })

    def finish_attempt(self, _conn, thread, run, key, entry, evidence) -> None:
        thread, run = self._uuid(thread), self._uuid(run)
        with self.guard:
            for row in self.attempt_rows:
                if (row["thread"] == thread and row["run"] == run
                        and row["execution_key"] == key and row["attempt"] == entry.attempt
                        and row["audit"] is None):
                    row["audit"] = entry.model_dump(mode="json")
                    row["evidence"] = evidence
                    return
            raise AssertionError("attempt row missing or already finished")


class SyntheticPlanner:
    def __init__(self):
        self.calls: list[list[str]] = []
        self.histories: list[list[dict]] = []

    def __call__(self, messages, tools):
        scope: dict = {}
        history: list[dict] = []
        for message in reversed(messages):
            if isinstance(message, HumanMessage):
                try:
                    payload = json.loads(message.content)
                except ValueError:
                    payload = {}
                scope = payload.get("scope") or {}
                history = payload.get("thread_history") or []
                break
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
        self.histories.append(history)
        return AIMessage(
            content="", tool_calls=calls,
            usage_metadata={"input_tokens": 11, "output_tokens": 7, "total_tokens": 18},
        )


class SyntheticTools:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.policy_source_calls: list[tuple[UUID, UUID, UUID]] = []
        self.source_id = uuid4()
        self.version_id = uuid4()
        self.unit_id = uuid4()

    def execute(self, params):
        if isinstance(params, sales_summary):
            self.calls.append(("sales_summary", params.model_dump(mode="json")))
            data = SalesData(order_count=4, units=11, revenue_cents=238000)
            return SQLEvidence(
                evidence_id="ev-sales-e2e", parameters=params, data=data,
                content_hash=content_digest(data),
            )
        if isinstance(params, inventory_status):
            self.calls.append(("inventory_status", params.model_dump(mode="json")))
            data = InventoryData(
                sku=params.sku, snapshot="qh-2026-06-v1", on_hand=24,
                reserved=7, safety_stock=10,
            )
            return APIEvidence(
                evidence_id="ev-stock-e2e",
                endpoint=f"/inventory/{params.sku}?token={HIDDEN_QUERY_TOKEN}",
                data=data, content_hash=content_digest(data),
            )
        if isinstance(params, warehouse_policy):
            self.calls.append(("warehouse_policy", params.model_dump(mode="json")))
            locator = DocumentLocator(
                version_id=self.version_id, parser_profile_id="parser-e2e",
                unit_id=self.unit_id, start_line=1, end_line=2,
                paragraph_id="para-e2e", start=0, end=len(POLICY_TEXT),
                chunk_id=uuid4(), heading_path=["盘点差异"],
            )
            document = Evidence(
                evidence_id="ev-policy-e2e", scope_id="scope-e2e",
                source_id=self.source_id, locator=locator, content=POLICY_TEXT,
                content_hash=sha256(POLICY_TEXT.encode()).hexdigest(),
            )
            return PolicyEvidence(evidence_id="ev-policy-e2e", document=document)
        raise AssertionError(f"unexpected tool parameters {type(params).__name__}")

    def policy_source(self, document_id, version_id, unit_id):
        self.policy_source_calls.append((document_id, version_id, unit_id))
        if (document_id, version_id, unit_id) != (self.source_id, self.version_id, self.unit_id):
            raise DocumentNotFound()
        return SourceView(
            document_id=document_id, version_id=version_id, unit_id=unit_id,
            parser_profile_id="parser-e2e", source_text=POLICY_SOURCE_TEXT,
            text_sha256=sha256(POLICY_SOURCE_TEXT.encode()).hexdigest(),
            page=None, page_label=None, heading_path=["盘点差异"],
            start_line=1, end_line=3, paragraphs=[],
        )


class WorkbenchHarness:
    def __init__(self, monkeypatch):
        self.monkeypatch = monkeypatch
        self.store = InMemorySessionStore()
        self.memory_store = SQLiteMemoryStore(":memory:")
        self.planner = SyntheticPlanner()
        self.tools = SyntheticTools()
        self.http_log: list[dict] = []
        self.client: TestClient | None = None

    def settings(self) -> Settings:
        return Settings(
            _env_file=None,
            database_url="postgresql://unused:unused@127.0.0.1:1/unused",
            app_id="ea043-workbench-e2e",
            collection_tokens={"operator": ANALYST_TOKEN},
            trace_dir=None,
            chat_provider="ollama", chat_model="synthetic-chat",
            embedding_provider="ollama", embedding_model="synthetic-embedding",
            embedding_revision="0" * 64, embedding_dimension=3,
            rate_limit_requests=10000, rate_limit_window_seconds=60,
        )

    def build_app(self):
        return create_enterprise_app(
            self.settings(), _SyntheticRAG(),
            tools=self.tools, planner=self.planner,
            analyst_token=ANALYST_TOKEN, viewer_token=VIEWER_TOKEN,
            session_store=self.store, memory_store=self.memory_store,
        )

    def redirect(self, original):
        def routed(self_client, method, url, **kwargs):
            text = str(url)
            if text.startswith(ENDPOINT + "/") or text == ENDPOINT:
                path = text[len(ENDPOINT):] or "/"
                response = self.client.request(method, path, **kwargs)
                self.http_log.append({
                    "method": method, "path": path, "status": response.status_code,
                    "json": kwargs.get("json"), "params": kwargs.get("params"),
                })
                return response
            return original(self_client, method, url, **kwargs)
        return routed

    def open_app(self):
        from streamlit.testing.v1 import AppTest

        self.monkeypatch.setenv("ENTERPRISE_AGENT_API_URL", ENDPOINT)
        return AppTest.from_file(str(APP)).run()

    def requests(self, method: str | None = None, path: str | None = None) -> list[dict]:
        return [
            entry for entry in self.http_log
            if (method is None or entry["method"] == method)
            and (path is None or entry["path"] == path)
        ]

    def paths(self, method: str | None = None) -> list[str]:
        return [entry["path"] for entry in self.requests(method)]


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = WorkbenchHarness(monkeypatch)
    app = h.build_app()
    with TestClient(app) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def _rendered_text(app) -> str:
    chunks = []
    for attribute in (
        "title", "header", "subheader", "markdown", "caption", "text", "json",
        "success", "warning", "info", "error", "code",
    ):
        for element in getattr(app, attribute, []):
            value = getattr(element, "value", None)
            if value is None:
                continue
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            chunks.append(str(value))
    return "\n".join(chunks)


def _expander_text(expander) -> str:
    chunks = []
    for attribute in ("caption", "text", "warning", "json", "markdown", "info", "error", "code"):
        for element in getattr(expander, attribute, []):
            value = getattr(element, "value", None)
            if value is None:
                continue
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


def _select(app, label: str, value):
    next(box for box in app.selectbox if box.label == label).select(value).run()
    return app


def _click(app, label: str, index: int = 0):
    buttons = [button for button in app.button if button.label == label]
    buttons[index].click().run()
    return app


def _set_question(app, question: str):
    next(area for area in app.text_area if area.label == "问题").input(question)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _memory_values(payload: dict) -> list[str]:
    hidden = []
    for tier in ("working", "episodic", "semantic"):
        for item in payload.get(tier, []):
            for key in ("memory_id", "source", "source_session", "fact_key", "supersedes", "superseded_by"):
                value = item.get(key)
                if isinstance(value, str) and value:
                    hidden.append(value)
    return hidden


def _evidence_hidden(runs: list[dict]) -> list[str]:
    hidden = []
    for run in runs:
        report = run.get("report") or {}
        for step in report.get("audit", []):
            for key in ("call_id", "execution_key"):
                value = step.get(key)
                if isinstance(value, str) and value:
                    hidden.append(value)
        for item in report.get("evidence", []):
            if isinstance(item.get("evidence_id"), str):
                hidden.append(item["evidence_id"])
            if isinstance(item.get("content_hash"), str):
                hidden.append(item["content_hash"])
            document = item.get("document")
            if isinstance(document, dict) and isinstance(document.get("content_hash"), str):
                hidden.append(document["content_hash"])
    return hidden


def _assert_no_leak(app, hidden: list[str]):
    text = _all_text(app)
    for value in hidden:
        assert value not in text, f"leaked internal value: {value}"


def test_apptest_real_routes_two_rounds_history_evidence_memory_and_rerun(harness):
    app = harness.open_app()
    assert not app.exception and not app.error
    assert "输入分析员或制度查阅令牌。" in _all_text(app)
    assert harness.http_log == []

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    assert "分析员" in _all_text(app)
    assert harness.requests("GET", "/agent/session")[-1]["status"] == 200
    assert harness.requests("GET", "/agent/threads")[-1]["status"] == 200
    assert "加载记忆" in [button.label for button in app.button]
    assert not harness.requests("GET", "/agent/memories")

    _select(app, "任务类型", "sales")
    next(box for box in app.selectbox if box.label == "销售日期").select("2026-06-02")
    next(box for box in app.selectbox if box.label == "区域").select("华南")
    _set_question(app, "首轮：查询 2026-06-02 华南销售汇总。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert FIRST_SALES_TEXT in _all_text(app)
    assert STOCK_TEXT not in _all_text(app)
    assert POLICY_TEXT not in _all_text(app)
    assert len(harness.requests("PUT")) == 1
    assert len(harness.requests("POST", "/agent/threads")) == 1
    assert not harness.requests("POST", "/agent/tasks")
    first_put = harness.requests("PUT")[0]
    first_thread = first_put["path"].split("/")[3]
    first_run = first_put["path"].split("/")[5]
    assert next(box for box in app.selectbox if box.label == "会话记录").value == first_run
    assert harness.planner.calls == [["sales_summary"]]
    assert [name for name, _ in harness.tools.calls] == ["sales_summary"]
    assert harness.tools.calls[0][1] == {"day": "2026-06-02", "region": "华南"}

    _select(app, "任务类型", "overview")
    _set_question(app, "综合追问：结合首轮销售，核对 A100 库存并引用盘点差异制度。我偏好简洁回答。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    text = _all_text(app)
    assert SALES_TEXT in text
    assert STOCK_TEXT in text
    assert POLICY_TEXT in text
    assert len(harness.requests("PUT")) == 2
    assert len(harness.requests("POST", "/agent/threads")) == 1
    assert {entry["path"].split("/")[3] for entry in harness.requests("PUT")} == {first_thread}
    second_run = harness.requests("PUT")[1]["path"].split("/")[5]
    assert second_run != first_run
    assert next(box for box in app.selectbox if box.label == "会话记录").value == second_run
    assert harness.planner.calls == [["sales_summary"], ["sales_summary", "inventory_status"], ["warehouse_policy"]]
    assert [name for name, _ in harness.tools.calls] == [
        "sales_summary", "sales_summary", "inventory_status", "warehouse_policy",
    ]
    assert harness.tools.calls[1][1] == {"day": "2026-06-01", "region": "华东"}
    assert harness.tools.calls[2][1] == {"sku": "A100"}
    assert harness.planner.histories[1], "second round must receive same-thread history"
    assert harness.planner.histories[1][0]["run_id"] == first_run

    _select(app, "会话记录", first_run)
    assert not app.exception and not app.error
    first_text = _all_text(app)
    assert FIRST_SALES_TEXT in first_text
    assert STOCK_TEXT not in first_text
    assert POLICY_TEXT not in first_text
    _select(app, "会话记录", second_run)
    assert not app.exception and not app.error

    assert "对应报告章节：第 1 节 · 销售汇总" in _all_text(app)
    assert "对应依据：PostgreSQL 销售汇总" in _all_text(app)
    assert any(
        payload.get("业务数据", {}).get("销售额（元）") == "¥2,380.00"
        for payload in _json_objects(app)
    )
    put_count = len(harness.requests("PUT"))
    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    assert "▶ 当前定位章节" in [caption.value for caption in app.caption]
    assert next(expander for expander in app.expander if expander.label == "PostgreSQL 销售汇总").proto.expanded is True
    assert len(harness.requests("PUT")) == put_count

    _click(app, "定位对应调用", index=2)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "查看单次调用依据").value == 2
    assert "对应报告章节：第 3 节 · 仓库制度原文" in _all_text(app)
    assert "对应依据：仓库制度原文" in _all_text(app)
    assert "原文第 1–2 行" in _all_text(app)
    _click(app, "读取完整原文单元")
    assert not app.exception and not app.error
    assert POLICY_SOURCE_TEXT in _all_text(app)
    source_path = (
        f"/agent/sources/{harness.tools.source_id}/"
        f"{harness.tools.version_id}/{harness.tools.unit_id}"
    )
    assert harness.requests("GET", source_path)[-1]["status"] == 200
    assert harness.tools.policy_source_calls == [
        (harness.tools.source_id, harness.tools.version_id, harness.tools.unit_id)
    ]
    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    assert "▶ 当前定位章节" in [caption.value for caption in app.caption]
    assert next(expander for expander in app.expander if expander.label == "仓库制度原文").proto.expanded is True
    assert len(harness.requests("PUT")) == put_count
    assert len(harness.planner.calls) == 3
    assert [name for name, _ in harness.tools.calls] == [
        "sales_summary", "sales_summary", "inventory_status", "warehouse_policy",
    ]
    assert len(harness.store.runs) == 2

    assert not harness.requests("GET", "/agent/memories")
    assert "尚未读取" in _all_text(app)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    memory_gets = harness.requests("GET", "/agent/memories")
    assert len(memory_gets) == 1
    assert memory_gets[0]["params"] == {"include_inactive": "true", "thread_id": first_thread}
    memory_text = _all_text(app)
    assert "工作记忆 2 条 · 情景记忆 2 条 · 语义记忆 1 条" in memory_text
    assert "简洁回答" in memory_text
    assert "首轮：查询 2026-06-02 华南销售汇总。" in memory_text
    assert "来源：当前会话最近任务" in memory_text
    assert "来源：会话结束摘要" in memory_text
    assert "来源：抽取的事实/偏好" in memory_text

    locate_buttons = [button for button in app.button if button.label == "定位来源运行"]
    assert len(locate_buttons) == 5
    _click(app, "定位来源运行", index=0)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == first_run
    assert f"任务 ID {first_run}" in _all_text(app)
    first_subheaders = [item.value for item in app.subheader]
    assert "销售汇总" in first_subheaders
    assert "库存快照" not in first_subheaders
    assert "仓库制度原文" not in first_subheaders
    _click(app, "定位来源运行", index=2)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == second_run
    assert f"任务 ID {second_run}" in _all_text(app)
    second_subheaders = [item.value for item in app.subheader]
    assert {"销售汇总", "库存快照", "仓库制度原文"} <= set(second_subheaders)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert len(harness.requests("PUT")) == put_count
    assert len(harness.planner.calls) == 3
    assert len(harness.tools.calls) == 4
    assert len(harness.store.runs) == 2

    planner_calls = len(harness.planner.calls)
    tool_calls = len(harness.tools.calls)
    run_count = len(harness.store.runs)
    for _ in range(2):
        app.run()
        assert not app.exception and not app.error
    assert len(harness.requests("PUT")) == put_count
    assert len(harness.planner.calls) == planner_calls
    assert len(harness.tools.calls) == tool_calls
    assert len(harness.store.runs) == run_count
    assert not harness.requests("POST", "/agent/tasks")
    assert "已完成" in _all_text(app)

    runs = harness.client.get(
        f"/agent/threads/{first_thread}/runs", headers=_auth(ANALYST_TOKEN),
    )
    assert runs.status_code == 200
    runs_json = runs.json()
    audit_fields = [step for run in runs_json for step in run["report"]["audit"]]
    assert any(step.get("execution_key") and step.get("call_id") for step in audit_fields)
    evidence_fields = [item for run in runs_json for item in run["report"]["evidence"]]
    assert any(
        item.get("content_hash") or (item.get("document") or {}).get("content_hash")
        for item in evidence_fields
    )
    assert any(HIDDEN_QUERY_TOKEN in str(item.get("endpoint") or "") for item in evidence_fields)
    memories = harness.client.get(
        "/agent/memories", headers=_auth(ANALYST_TOKEN),
        params={"include_inactive": "true", "thread_id": first_thread},
    )
    assert memories.status_code == 200
    memory_payload = memories.json()
    assert any(
        item.get("memory_id") and item.get("source")
        for tier in ("working", "episodic", "semantic") for item in memory_payload.get(tier, [])
    )
    hidden = [
        ANALYST_TOKEN, VIEWER_TOKEN, HIDDEN_QUERY_TOKEN,
        str(harness.tools.source_id), str(harness.tools.version_id), str(harness.tools.unit_id),
        *_evidence_hidden(runs_json), *_memory_values(memory_payload),
    ]
    _assert_no_leak(app, hidden)
    assert "?token" not in _all_text(app)
    for payload in _json_objects(app):
        assert set(payload) <= {"查询", "查询参数", "业务数据", "接口"}


def test_apptest_identity_switch_rejects_and_does_not_leak(harness):
    app = harness.open_app()
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error

    _select(app, "任务类型", "overview")
    _set_question(app, "分析员：汇总销售、库存与制度。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert SALES_TEXT in _all_text(app)
    assert STOCK_TEXT in _all_text(app)
    assert POLICY_TEXT in _all_text(app)
    analyst_puts = harness.requests("PUT")
    assert len(analyst_puts) == 1
    analyst_thread = analyst_puts[0]["path"].split("/")[3]
    analyst_run = analyst_puts[0]["path"].split("/")[5]

    switch_start = len(harness.http_log)
    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    viewer_text = _all_text(app)
    assert "制度查阅" in viewer_text
    assert SALES_TEXT not in viewer_text
    assert STOCK_TEXT not in viewer_text
    assert "查看单次调用依据" not in [box.label for box in app.selectbox]
    assert next(box for box in app.selectbox if box.label == "任务类型").options == ["仓库制度"]
    assert harness.requests("GET", "/agent/threads")[-1]["status"] == 200
    assert not any(
        entry["path"].startswith(f"/agent/threads/{analyst_thread}")
        for entry in harness.http_log[switch_start:]
    )

    assert harness.client.get(f"/agent/threads/{analyst_thread}/runs", headers=_auth(VIEWER_TOKEN)).status_code == 404
    assert harness.client.put(
        f"/agent/threads/{analyst_thread}/runs/{uuid4()}",
        headers=_auth(VIEWER_TOKEN), json={"kind": "policy", "question": "越权提交"},
    ).status_code == 404
    assert harness.client.get(f"/agent/threads/{analyst_thread}/runs").status_code == 401
    assert harness.client.get("/agent/threads", headers=_auth(VIEWER_TOKEN)).json() == []
    assert [row["thread_id"] for row in harness.client.get(
        "/agent/threads", headers=_auth(ANALYST_TOKEN),
    ).json()] == [analyst_thread]

    denied = harness.client.post(
        "/agent/tasks", headers=_auth(VIEWER_TOKEN),
        json={"kind": "overview", "question": "越权执行综合任务"},
    )
    assert denied.status_code == 200
    assert denied.json()["status"] == "denied"
    assert denied.json()["audit"][0]["code"] == "permission_denied"
    assert not denied.json()["sections"]

    _set_question(app, "查阅员：仅核对盘点差异登记时限。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    viewer_report = _all_text(app)
    assert POLICY_TEXT in viewer_report
    assert SALES_TEXT not in viewer_report
    assert STOCK_TEXT not in viewer_report
    assert len(harness.requests("PUT")) == 2
    assert len(harness.requests("POST", "/agent/threads")) == 2
    viewer_thread = harness.requests("PUT")[1]["path"].split("/")[3]
    assert viewer_thread != analyst_thread
    assert len(harness.store.runs) == 2
    analyst_runs = harness.client.get(
        f"/agent/threads/{analyst_thread}/runs", headers=_auth(ANALYST_TOKEN),
    ).json()
    assert [row["run_id"] for row in analyst_runs] == [analyst_run]

    app.text_input[0].input(BAD_TOKEN).run()
    assert not app.exception
    assert any("访问令牌无效。" in item.value for item in app.error)
    bad_text = _all_text(app)
    assert POLICY_TEXT not in bad_text
    assert SALES_TEXT not in bad_text
    assert STOCK_TEXT not in bad_text

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    restored = _all_text(app)
    assert SALES_TEXT in restored
    assert STOCK_TEXT in restored
    assert POLICY_TEXT in restored
    assert next(box for box in app.selectbox if box.label == "会话记录").value == analyst_run
    assert analyst_thread not in harness.paths("PUT")[2:]
    assert len(harness.requests("PUT")) == 2
    assert len(harness.store.runs) == 2
