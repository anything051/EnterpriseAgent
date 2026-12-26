"""EA-032: verify the single canonical EnterpriseAgent mainline and module attribution."""

from __future__ import annotations

import ast
from contextlib import contextmanager
from datetime import datetime, timezone
import importlib.util
import inspect
from pathlib import Path
import sys
import types
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest

from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.apps.enterprise_agent.agents.state_store import AgentThread, SessionRun, STATE_VERSION
from enterprise_rag.apps.enterprise_agent.contracts import (
    AgentReport,
    SQLEvidence,
    SalesData,
    TaskInput,
    sales_summary,
)
from enterprise_rag.apps.enterprise_agent.tool_calling.agent import ToolQueryResponse
from enterprise_rag.apps.enterprise_agent.tools import content_digest
from enterprise_rag.config import Settings

ANALYST = "canonical-analyst-fixture-token"
VIEWER = "canonical-viewer-fixture-token"
AGENT_DIR = Path(__file__).resolve().parents[2] / "src/enterprise_rag/apps/enterprise_agent"
AGENT_ROOT = "enterprise_rag.apps.enterprise_agent"


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql://unused",
        app_id="canonical-mainline-test",
        collection_tokens={"operator": ANALYST},
        chat_provider="ollama",
        chat_model="unused",
        embedding_provider="ollama",
        embedding_model="unused",
        embedding_revision="a" * 64,
        embedding_dimension=3,
    )


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _paths(app) -> set[str]:
    paths: set[str] = set()

    def walk(routes):
        for route in routes:
            path = getattr(route, "path", None)
            if path:
                paths.add(path)
            original = getattr(route, "original_router", None)
            if original is not None:
                walk(original.routes)

    walk(app.routes)
    return paths


def _report(run_id: UUID) -> AgentReport:
    return AgentReport(
        task_id=run_id,
        status="completed",
        stop_reason="done",
        sections=[],
        evidence=[],
        missing_tools=[],
        audit=[],
        model_calls=1,
        dropped_calls=0,
        elapsed_ms=1.0,
        input_tokens=None,
        output_tokens=None,
    )


class _RecordingToolCalling:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def run(self, question: str, *, role: str) -> ToolQueryResponse:
        self.calls.append((question, role))
        return ToolQueryResponse(
            question=question,
            role=role,
            selected_tools=["knowledge_search"],
            results=[],
            audit=[],
            model_calls=1,
            stop_reason="no_tool_calls",
        )


class _RouteStore:
    def __init__(self):
        self.threads: list[AgentThread] = []
        self.created: list[dict] = []
        self.history_calls: list[tuple[str, UUID]] = []

    def create_thread(self, owner: str, role: str) -> AgentThread:
        thread = AgentThread(thread_id=uuid4(), created_at=datetime.now(timezone.utc))
        self.threads.append(thread)
        self.created.append({"owner": owner, "role": role, "thread_id": thread.thread_id})
        return thread

    def list_threads(self, owner: str) -> list[AgentThread]:
        return list(self.threads)

    def history(self, owner: str, thread: UUID) -> list[SessionRun]:
        self.history_calls.append((owner, thread))
        return []


class _FakeSessionService:
    instances: list["_FakeSessionService"] = []

    def __init__(self, store, planner, tools, *, retry: bool = True, memory_service=None):
        self.store = store
        self.planner = planner
        self.tools = tools
        self.retry = retry
        self.memory_service = memory_service
        self.start_calls: list[tuple] = []
        self.resume_calls: list[tuple] = []
        _FakeSessionService.instances.append(self)

    def start(self, owner, role, thread, run, task):
        self.start_calls.append((owner, role, thread, run, task))
        return SessionRun(
            run_id=run,
            task=task,
            started_at=datetime.now(timezone.utc),
            report=_report(run),
        )

    def resume(self, owner, role, thread, run):
        self.resume_calls.append((owner, role, thread, run))
        task = TaskInput(kind="sales", question="合成恢复任务")
        return SessionRun(
            run_id=run,
            task=task,
            started_at=datetime.now(timezone.utc),
            report=_report(run),
        )


def test_default_app_exposes_e1_control_and_hides_conditional_routes():
    app = create_enterprise_app(
        _settings(),
        object(),
        tools=object(),
        planner=lambda *_: None,
        analyst_token=ANALYST,
        viewer_token=VIEWER,
        enable_sessions=True,
        include_policy=True,
        enable_memory=False,
    )
    paths = _paths(app)
    assert "/agent/tasks" in paths
    assert "/agent/session" in paths
    assert "/agent/tool-query" not in paths
    assert not any(path.startswith("/agent/threads") for path in paths)
    with TestClient(app) as client:
        response = client.get("/agent/session", headers=_auth(ANALYST))
    assert response.status_code == 200
    assert response.json() == {"role": "analyst", "threads_enabled": False}


def test_tool_query_is_opt_in_and_receives_authenticated_role():
    agent = _RecordingToolCalling()
    app = create_enterprise_app(
        _settings(),
        object(),
        tools=object(),
        planner=lambda *_: None,
        analyst_token=ANALYST,
        viewer_token=VIEWER,
        enable_sessions=False,
        include_policy=False,
        enable_memory=False,
        tool_calling=agent,
    )
    paths = _paths(app)
    assert "/agent/tool-query" in paths
    assert not any(path.startswith("/agent/threads") for path in paths)
    with TestClient(app) as client:
        first = client.post(
            "/agent/tool-query", headers=_auth(ANALYST), json={"question": "合成制度问题"},
        )
        second = client.post(
            "/agent/tool-query", headers=_auth(VIEWER), json={"question": "合成制度问题"},
        )
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert agent.calls == [("合成制度问题", "analyst"), ("合成制度问题", "viewer")]
    assert first.json()["selected_tools"] == ["knowledge_search"]


def test_default_injection_boundaries_are_explicit():
    params = inspect.signature(create_enterprise_app).parameters
    assert params["tool_calling"].default is None
    assert params["session_store"].default is None
    assert params["enable_sessions"].default is True
    assert params["include_policy"].default is True


@pytest.mark.parametrize(
    ("include_policy", "enable_sessions"),
    [(True, False), (False, True)],
)
def test_thread_routes_require_policy_and_sessions_enabled(include_policy, enable_sessions):
    app = create_enterprise_app(
        _settings(),
        object(),
        tools=object(),
        planner=lambda *_: None,
        analyst_token=ANALYST,
        viewer_token=VIEWER,
        include_policy=include_policy,
        enable_sessions=enable_sessions,
        enable_memory=False,
        session_store=object(),
    )
    paths = _paths(app)
    assert "/agent/tasks" in paths
    assert not any(path.startswith("/agent/threads") for path in paths)
    with TestClient(app) as client:
        body = client.get("/agent/session", headers=_auth(ANALYST)).json()
    assert body["threads_enabled"] is False


def test_thread_routes_delegate_to_session_service(monkeypatch):
    module = types.ModuleType("enterprise_rag.apps.enterprise_agent.agents.sessions")
    module.SessionService = _FakeSessionService
    monkeypatch.setitem(sys.modules, module.__name__, module)
    _FakeSessionService.instances.clear()
    store = _RouteStore()
    app = create_enterprise_app(
        _settings(),
        object(),
        tools=object(),
        planner=lambda *_: None,
        analyst_token=ANALYST,
        viewer_token=VIEWER,
        session_store=store,
        enable_sessions=True,
        include_policy=True,
        enable_memory=False,
        session_retry=False,
    )
    paths = _paths(app)
    assert "/agent/tasks" in paths
    assert "/agent/tool-query" not in paths
    assert "/agent/threads" in paths
    assert "/agent/threads/{thread_id}/runs" in paths
    assert "/agent/threads/{thread_id}/runs/{run_id}" in paths
    assert "/agent/threads/{thread_id}/runs/{run_id}/resume" in paths
    with TestClient(app) as client:
        session = client.get("/agent/session", headers=_auth(ANALYST))
        created = client.post("/agent/threads", headers=_auth(ANALYST))
        assert created.status_code == 201, created.text
        thread_id = created.json()["thread_id"]
        run_id = str(uuid4())
        payload = {
            "kind": "sales",
            "question": "合成销售问题",
            "day": "2026-06-01",
            "region": "华东",
        }
        started = client.put(
            f"/agent/threads/{thread_id}/runs/{run_id}",
            headers=_auth(ANALYST),
            json=payload,
        )
        resumed = client.post(
            f"/agent/threads/{thread_id}/runs/{run_id}/resume", headers=_auth(ANALYST),
        )
        listed = client.get("/agent/threads", headers=_auth(ANALYST))
        history = client.get(f"/agent/threads/{thread_id}/runs", headers=_auth(ANALYST))
    assert session.json() == {"role": "analyst", "threads_enabled": True}
    assert started.status_code == 200, started.text
    assert started.json()["report"]["status"] == "completed"
    assert resumed.status_code == 200, resumed.text
    assert listed.status_code == 200 and history.status_code == 200
    service = _FakeSessionService.instances[-1]
    owner = store.created[-1]["owner"]
    assert store.created[-1]["role"] == "analyst"
    assert len(owner) == 64
    assert service.start_calls[0][0:2] == (owner, "analyst")
    assert str(service.start_calls[0][2]) == thread_id
    assert str(service.start_calls[0][3]) == run_id
    assert service.start_calls[0][4].kind == "sales"
    assert service.resume_calls[0][0:2] == (owner, "analyst")
    assert str(service.resume_calls[0][3]) == run_id
    assert store.history_calls == [(owner, UUID(thread_id))]


class _PlannerDouble:
    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, messages, tools):
        from langchain_core.messages import AIMessage

        self.calls.append([tool.__name__ for tool in tools])
        return AIMessage(
            content="",
            tool_calls=[{
                "id": "call-sales-1",
                "name": "sales_summary",
                "args": {"day": "2026-06-01", "region": "华东"},
            }],
            usage_metadata={"input_tokens": 7, "output_tokens": 3, "total_tokens": 10},
        )


class _SalesTools:
    def __init__(self):
        self.calls: list[str] = []

    def execute(self, params):
        assert isinstance(params, sales_summary)
        self.calls.append("sales_summary")
        data = SalesData(order_count=2, units=12, revenue_cents=145000)
        return SQLEvidence(
            evidence_id=uuid4().hex,
            parameters=params,
            data=data,
            content_hash=content_digest(data),
        )


class _InMemorySessionStore:
    def __init__(self, saver):
        self.saver = saver
        self.conn = object()
        self.threads: dict[UUID, dict] = {}
        self.runs: dict[tuple[UUID, UUID], dict] = {}
        self.attempt_rows: list[dict] = []
        self.save_calls = 0

    def checkpointer(self, conn):
        return self.saver

    @contextmanager
    def lock_run(self, owner, role, thread):
        record = self.threads[thread]
        assert record["owner"] == owner
        assert record["role"] == role
        yield self.conn

    def create_thread(self, owner, role):
        thread = uuid4()
        created_at = datetime.now(timezone.utc)
        self.threads[thread] = {"owner": owner, "role": role, "created_at": created_at}
        return AgentThread(thread_id=thread, created_at=created_at)

    def list_threads(self, owner):
        return [
            AgentThread(thread_id=thread, created_at=record["created_at"])
            for thread, record in self.threads.items()
            if record["owner"] == owner
        ]

    def history(self, owner, thread):
        return [
            SessionRun.model_validate(row)
            for row in self.runs.values()
            if row["thread_id"] == thread
        ]

    def prepare(self, conn, thread, run, task, retry=True):
        key = (thread, run)
        if key not in self.runs:
            assert task is not None
            self.runs[key] = {
                "thread_id": thread,
                "run_id": run,
                "state_version": STATE_VERSION,
                "task": task.model_dump(mode="json"),
                "retry_enabled": retry,
                "model_calls": 0,
                "started_at": datetime.now(timezone.utc),
                "report": None,
            }
        return dict(self.runs[key])

    def memory(self, conn, thread):
        return []

    def working_memory(self, owner, thread):
        return []

    def reserve_model(self, conn, thread, run, limit):
        row = self.runs[(thread, run)]
        if row["model_calls"] >= limit:
            return False
        row["model_calls"] += 1
        return True

    def model_count(self, conn, thread, run):
        return self.runs[(thread, run)]["model_calls"]

    def attempts(self, conn, thread, run, key):
        return [dict(row) for row in self.attempt_rows if row["execution_key"] == key]

    def reserve_attempt(self, conn, thread, run, key, attempt, call_id, tool):
        self.attempt_rows.append({
            "execution_key": key,
            "attempt": attempt,
            "call_id": call_id,
            "tool": tool,
            "audit": None,
            "evidence": None,
        })

    def finish_attempt(self, conn, thread, run, key, entry, evidence):
        for row in self.attempt_rows:
            if row["execution_key"] == key and row["attempt"] == entry.attempt:
                row["audit"] = entry.model_dump(mode="json")
                row["evidence"] = evidence
                return
        raise AssertionError("attempt row missing")

    def save_report(self, conn, thread, run, report):
        self.save_calls += 1
        self.runs[(thread, run)]["report"] = report.model_dump(mode="json")


def test_canonical_thread_chain_runs_and_resumes_through_session_service():
    pytest.importorskip("langgraph.graph")
    from langgraph.checkpoint.memory import InMemorySaver

    planner = _PlannerDouble()
    tools = _SalesTools()
    store = _InMemorySessionStore(InMemorySaver())
    app = create_enterprise_app(
        _settings(),
        object(),
        tools=tools,
        planner=planner,
        analyst_token=ANALYST,
        viewer_token=VIEWER,
        session_store=store,
        enable_sessions=True,
        include_policy=True,
        enable_memory=False,
        session_retry=True,
    )
    with TestClient(app) as client:
        created = client.post("/agent/threads", headers=_auth(ANALYST))
        assert created.status_code == 201, created.text
        thread_id = created.json()["thread_id"]
        run_id = str(uuid4())
        payload = {
            "kind": "sales",
            "question": "合成销售问题",
            "day": "2026-06-01",
            "region": "华东",
        }
        started = client.put(
            f"/agent/threads/{thread_id}/runs/{run_id}",
            headers=_auth(ANALYST),
            json=payload,
        )
        assert started.status_code == 200, started.text
        body = started.json()
        assert body["report"]["status"] == "completed"
        assert body["report"]["stop_reason"] == "done"
        assert [item["source_type"] for item in body["report"]["evidence"]] == ["sql"]
        audit = body["report"]["audit"]
        assert audit[0]["tool"] == "sales_summary"
        assert audit[0]["status"] == "ok"
        assert audit[0]["evidence_id"] == body["report"]["evidence"][0]["evidence_id"]
        assert [step["name"] for step in body["report"]["agent_steps"]] == [
            "supervisor", "data_agent", "report_agent",
        ]
        assert planner.calls == [["sales_summary"]]
        assert len(store.attempt_rows) == 1
        assert store.attempt_rows[0]["evidence"]["source_type"] == "sql"
        resumed = client.post(
            f"/agent/threads/{thread_id}/runs/{run_id}/resume", headers=_auth(ANALYST),
        )
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["report"] == body["report"]
        history = client.get(f"/agent/threads/{thread_id}/runs", headers=_auth(ANALYST))
        assert history.status_code == 200
        assert history.json()[0]["run_id"] == run_id
    assert planner.calls == [["sales_summary"]]
    assert store.save_calls == 1


def _module_name(path: Path) -> str:
    rel = path.relative_to(AGENT_DIR)
    parts = list(rel.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join([AGENT_ROOT, *parts])


def _import_targets(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    module = _module_name(path)
    package = module.split(".") if path.name == "__init__.py" else module.split(".")[:-1]
    targets: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                targets.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - (node.level - 1)]
                target = ".".join([*base, *(node.module.split(".") if node.module else [])])
            else:
                target = node.module or ""
            targets.add(target)
            for alias in node.names:
                targets.add(f"{target}.{alias.name}" if target else alias.name)
    return targets


def _area(target: str) -> str:
    if not target.startswith(AGENT_ROOT + "."):
        return ""
    return target[len(AGENT_ROOT) + 1:].split(".")[0]


def test_canonical_modules_do_not_import_experiment_layers():
    files = sorted(AGENT_DIR.rglob("*.py"))
    canonical_files = []
    for path in files:
        rel = path.relative_to(AGENT_DIR).as_posix()
        if rel in {"api.py", "ui.py"}:
            canonical_files.append(path)
        elif rel.startswith(("agents/", "tools/", "memory/")) and not rel.endswith("/evaluate.py"):
            canonical_files.append(path)
    assert canonical_files
    for path in canonical_files:
        areas = {_area(target) for target in _import_targets(path)}
        assert "orchestration" not in areas, path.relative_to(AGENT_DIR)
        if path.name != "api.py":
            assert "tool_calling" not in areas, path.relative_to(AGENT_DIR)
    tool_calling_importers = {
        path.relative_to(AGENT_DIR).as_posix()
        for path in canonical_files
        if "tool_calling" in {_area(target) for target in _import_targets(path)}
    }
    assert tool_calling_importers == {"api.py"}


def test_experiment_layers_are_one_way_and_not_wired_to_canonical_api():
    for path in sorted((AGENT_DIR / "tool_calling").glob("*.py")):
        targets = _import_targets(path)
        assert not any(target.startswith(AGENT_ROOT + ".orchestration") for target in targets)
        assert not any(target.startswith(AGENT_ROOT + ".agents.sessions") for target in targets)
        assert not any(target.startswith(AGENT_ROOT + ".agents.workflow") for target in targets)
    for name in ("agent.py", "model.py"):
        targets = _import_targets(AGENT_DIR / "tool_calling" / name)
        assert any(target.startswith(AGENT_ROOT + ".agents.planner") for target in targets)
    for name in ("agents.py", "orchestrator.py", "router.py", "evaluate.py"):
        targets = _import_targets(AGENT_DIR / "orchestration" / name)
        assert any(target.startswith(AGENT_ROOT + ".tool_calling") for target in targets)
    for path in sorted(AGENT_DIR.rglob("*.py")):
        rel = path.relative_to(AGENT_DIR).as_posix()
        if rel.startswith("orchestration/"):
            continue
        targets = _import_targets(path)
        assert not any(target.startswith(AGENT_ROOT + ".orchestration") for target in targets), rel
    api_source = (AGENT_DIR / "api.py").read_text(encoding="utf-8")
    ui_source = (AGENT_DIR / "ui.py").read_text(encoding="utf-8")
    assert "MultiAgentOrchestrator" not in api_source
    assert "orchestration" not in api_source
    assert "/agent/tool-query" not in ui_source
    assert "orchestration" not in ui_source


def test_ui_entry_uses_thread_routes_with_e1_fallback():
    tree = ast.parse((AGENT_DIR / "ui.py").read_text(encoding="utf-8"))
    strings = {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    assert "/agent/session" in strings
    assert "/agent/threads" in strings
    assert "/agent/tasks" in strings
    assert "/agent/threads/" in strings
    assert "/runs" in strings
    assert "/resume" in strings


def _literal_assignment(path: Path, name: str):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return ast.literal_eval(node.value)
    raise AssertionError(f"missing assignment {name}")


def test_evaluation_groups_follow_canonical_and_control_routes():
    from enterprise_rag.apps.enterprise_agent import evaluate

    assert evaluate.GROUPS == ("E0", "E1")
    evaluate_source = Path(evaluate.__file__).read_text(encoding="utf-8")
    assert "/agent/tasks" in evaluate_source
    reliability_path = AGENT_DIR / "evaluate_reliability.py"
    assert _literal_assignment(reliability_path, "GROUPS") == ("E1", "E2", "E2-no-retry")
    execution = _literal_assignment(reliability_path, "GROUP_EXECUTION")
    assert execution["E1"]["route"] == "/agent/tasks"
    assert execution["E1"]["method"] == "POST"
    assert execution["E1"]["enable_sessions"] is False
    assert execution["E2"]["route"] == "/agent/threads/{thread_id}/runs/{run_id}"
    assert execution["E2"]["method"] == "PUT"
    assert execution["E2"]["enable_sessions"] is True
    assert execution["E2-no-retry"]["session_retry"] is False
    if importlib.util.find_spec("langgraph") is None:
        return
    from enterprise_rag.apps.enterprise_agent import evaluate_reliability

    configs = evaluate_reliability.group_configs()
    assert configs["E1"]["session_retry_effective"] is False
    assert configs["E2"]["session_retry_effective"] is True
    assert configs["E2-no-retry"]["session_retry_effective"] is False


def test_tool_calling_and_orchestration_evaluators_stay_separate():
    tool_calling_eval = (AGENT_DIR / "tool_calling" / "evaluate.py").read_text(encoding="utf-8")
    orchestration_eval = (AGENT_DIR / "orchestration" / "evaluate.py").read_text(encoding="utf-8")
    assert "ToolCallingAgent" in tool_calling_eval
    assert "MultiAgentOrchestrator" not in tool_calling_eval
    assert "create_enterprise_app" not in tool_calling_eval
    assert "MultiAgentOrchestrator" in orchestration_eval
    assert "ToolCallingAgent" in orchestration_eval
    assert "create_enterprise_app" not in orchestration_eval
