"""EA-033: Text2SQL stays on the independent evaluation route, not canonical E2."""

from __future__ import annotations

import ast
import inspect
import logging
from pathlib import Path
from typing import get_args

from fastapi.testclient import TestClient
import pytest

from enterprise_rag.apps.enterprise_agent import tools as enterprise_tools
from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.apps.enterprise_agent.contracts import (
    SQLEvidence,
    ToolAudit,
    inventory_status,
    sales_summary,
    warehouse_policy,
)
from enterprise_rag.apps.enterprise_agent.tool_calling.knowledge import KnowledgeSearchTool
from enterprise_rag.apps.enterprise_agent.tool_calling.registry import (
    ToolCallRecord,
    ToolRegistry,
)
from enterprise_rag.apps.enterprise_agent.tool_calling.schema import DEFAULT_CATALOG, SchemaLinker
from enterprise_rag.apps.enterprise_agent.tool_calling.sql import (
    SQLExecutionResult,
    SQLValidationError,
    validate_sql,
)
from enterprise_rag.apps.enterprise_agent.tool_calling.text2sql import (
    Text2SQLResult,
    Text2SQLService,
)
from enterprise_rag.config import Settings

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "src/enterprise_rag/apps/enterprise_agent"
ANALYST = "text2sql-mainline-analyst-fixture-token"
VIEWER = "text2sql-mainline-viewer-fixture-token"


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql://unused",
        app_id="text2sql-mainline-test",
        collection_tokens={"operator": ANALYST},
        chat_provider="ollama",
        chat_model="unused",
        embedding_provider="ollama",
        embedding_model="unused",
        embedding_revision="a" * 64,
        embedding_dimension=3,
    )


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


def _workflow_tool_contracts() -> set[str]:
    tree = ast.parse((AGENT_DIR / "agents/workflow.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "TOOLS" for target in node.targets
        ):
            comprehension = node.value
            assert isinstance(comprehension, ast.DictComp)
            iter_node = comprehension.generators[0].iter
            assert isinstance(iter_node, ast.Tuple)
            return {element.id for element in iter_node.elts if isinstance(element, ast.Name)}
    raise AssertionError("missing workflow.TOOLS assignment")


class _RecordingGenerator:
    def __init__(self, generated: str, repaired: str | None = None):
        self.generated = generated
        self.repaired = repaired
        self.generate_calls: list[str] = []
        self.repair_calls: list[tuple[str, str]] = []

    def generate(self, question: str, schema_prompt: str) -> str:
        self.generate_calls.append(question)
        return self.generated

    def repair(self, question: str, schema_prompt: str, previous_sql: str, error_code: str) -> str:
        self.repair_calls.append((previous_sql, error_code))
        return self.repaired or self.generated


class _RecordingExecutor:
    def __init__(self):
        self.calls: list[str] = []

    def execute(self, validated):
        self.calls.append(validated.sql)
        return SQLExecutionResult(columns=("total",), rows=[{"total": 2}], row_count=1, truncated=False)


class _EmptyKnowledgeBackend:
    def search(self, query, k):
        return []


class _StaticText2SQL:
    def __init__(self, result: Text2SQLResult):
        self.result = result
        self.questions: list[str] = []

    def query(self, question: str) -> Text2SQLResult:
        self.questions.append(question)
        return self.result


class _RecordingSales:
    def __init__(self):
        self.params: list[sales_summary] = []

    def lookup(self, params: sales_summary):
        from enterprise_rag.apps.enterprise_agent.contracts import SalesData

        self.params.append(params)
        return SalesData(order_count=2, units=3, revenue_cents=100)


def test_canonical_modules_do_not_import_or_route_dynamic_sql():
    canonical_sources = (
        "agents/sessions.py",
        "agents/workflow.py",
        "agents/state_store.py",
        "tools/__init__.py",
        "contracts.py",
        "evaluate.py",
        "evaluate_reliability.py",
        "ui.py",
    )
    for relative in canonical_sources:
        source = (AGENT_DIR / relative).read_text(encoding="utf-8")
        for forbidden in ("Text2SQL", "business_sql", "tool_calling", "orchestration"):
            assert forbidden not in source, (relative, forbidden)

    assert _workflow_tool_contracts() == {"sales_summary", "inventory_status", "warehouse_policy"}
    workflow_source = (AGENT_DIR / "agents/workflow.py").read_text(encoding="utf-8")
    assert "if name not in TOOLS:" in workflow_source
    assert "if name not in ROLE_TOOLS[role]:" in workflow_source
    assert "outside_task" in workflow_source
    assert "TOOLS[name].model_validate(args)" in workflow_source
    execute_params = inspect.signature(enterprise_tools.BusinessTools.execute).parameters["params"]
    assert set(get_args(execute_params.annotation)) == {
        sales_summary,
        inventory_status,
        warehouse_policy,
    }
    execute_source = inspect.getsource(enterprise_tools.BusinessTools.execute)
    assert "Text2SQL" not in execute_source
    assert "business_sql" not in execute_source


def test_sales_repository_uses_fixed_parameterized_sql():
    assert isinstance(enterprise_tools.SALES_SQL, str)
    assert enterprise_tools.SALES_SQL.count("%s") == 3
    assert "{" not in enterprise_tools.SALES_SQL and "}" not in enterprise_tools.SALES_SQL
    lookup_source = inspect.getsource(enterprise_tools.SalesRepository.lookup)
    assert "SALES_SQL" in lookup_source
    assert "params.day, params.region, SNAPSHOT" in lookup_source
    assert ".format(" not in lookup_source


def test_default_factory_does_not_expose_tool_query_or_text2sql():
    params = inspect.signature(create_enterprise_app).parameters
    assert params["tool_calling"].default is None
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
    )
    paths = _paths(app)
    assert "/agent/tasks" in paths
    assert "/agent/tool-query" not in paths
    with TestClient(app) as client:
        response = client.get("/agent/session", headers={"Authorization": f"Bearer {ANALYST}"})
    assert response.status_code == 200
    assert response.json() == {"role": "analyst", "threads_enabled": False}

    api_source = (AGENT_DIR / "api.py").read_text(encoding="utf-8")
    guard = "if tool_calling is not None:"
    assert guard in api_source
    assert api_source.index(guard) < api_source.index('@router.post("/tool-query"')
    release = (ROOT / "compose.release.yaml").read_text(encoding="utf-8")
    assert "tool_calling" not in release


def test_text2sql_is_kept_on_independent_evaluation_route():
    tool_eval = (AGENT_DIR / "tool_calling" / "evaluate.py").read_text(encoding="utf-8")
    orchestration_eval = (AGENT_DIR / "orchestration" / "evaluate.py").read_text(encoding="utf-8")
    assert "Text2SQLService" in tool_eval
    assert "ToolCallingAgent" in tool_eval
    assert "create_enterprise_app" not in tool_eval
    assert "Text2SQLService" in orchestration_eval
    assert "MultiAgentOrchestrator" in orchestration_eval
    assert "create_enterprise_app" not in orchestration_eval


def test_synthetic_legal_text2sql_query_executes_once_and_redacts_literals():
    sql = (
        "SELECT count(*) AS total FROM enterprise_demo.sales_orders "
        "WHERE status = 'completed' AND region = '华东秘密值'"
    )
    generator = _RecordingGenerator(sql)
    executor = _RecordingExecutor()
    service = Text2SQLService(DEFAULT_CATALOG, SchemaLinker(DEFAULT_CATALOG), generator, executor)

    result = service.query("2026年6月已完成订单有多少笔？")

    assert result.status == "ok"
    assert result.linked_tables == ("sales_orders",)
    assert result.sql == sql
    assert result.columns == ("total",)
    assert result.rows == [{"total": 2}]
    assert result.row_count == 1
    assert result.attempts == 1
    assert result.repair_count == 0
    assert result.error_code is None
    assert executor.calls == [sql]
    assert generator.repair_calls == []
    assert "华东秘密值" not in result.parameter_summary
    assert "tables=enterprise_demo.sales_orders" in result.parameter_summary
    assert "columns=region,status" in result.parameter_summary
    assert "values=[REDACTED]" in result.parameter_summary


@pytest.mark.parametrize(
    "write_sql",
    [
        "DELETE FROM enterprise_demo.sales_orders",
        "UPDATE enterprise_demo.sales_orders SET status = 'cancelled'",
        "INSERT INTO enterprise_demo.sales_orders (order_id) VALUES ('O-1')",
        "DROP TABLE enterprise_demo.sales_orders",
        "TRUNCATE TABLE enterprise_demo.sales_orders",
    ],
)
def test_synthetic_write_sql_is_rejected_without_executor_calls(write_sql):
    generator = _RecordingGenerator(write_sql, write_sql)
    executor = _RecordingExecutor()
    service = Text2SQLService(DEFAULT_CATALOG, SchemaLinker(DEFAULT_CATALOG), generator, executor)

    result = service.query("2026年6月已完成订单有多少笔？")

    assert result.status == "failed"
    assert result.error_code == "sql_not_select"
    assert result.attempts == 2
    assert result.repair_count == 1
    assert result.rows is None
    assert result.row_count == 0
    assert result.parameter_summary == "statement=[REDACTED]"
    assert executor.calls == []
    assert generator.repair_calls == [(write_sql, "sql_not_select")]
    with pytest.raises(SQLValidationError) as caught:
        validate_sql(write_sql, DEFAULT_CATALOG)
    assert caught.value.code == "sql_not_select"


def test_business_tools_execute_accepts_only_typed_contracts(monkeypatch):
    monkeypatch.setattr(
        enterprise_tools,
        "POLICY_PATH",
        ROOT / "data/samples/enterprise_inventory.md",
    )
    sales = _RecordingSales()
    tools = enterprise_tools.BusinessTools(sales, inventory=None, rag=None, scope=None)
    params = sales_summary(day="2026-06-01", region="华东")

    evidence = tools.execute(params)

    assert isinstance(evidence, SQLEvidence)
    assert evidence.query_id == "daily_sales_v1"
    assert evidence.parameters == params
    assert sales.params == [params]


def test_tool_calling_audit_redacts_arguments_but_payload_keeps_sql(caplog):
    sql = (
        "SELECT count(*) AS total FROM enterprise_demo.sales_orders "
        "WHERE region = '华东秘密值'"
    )
    result = Text2SQLResult(
        status="ok",
        question="华东秘密值销售额",
        linked_tables=("sales_orders",),
        sql=sql,
        columns=("total",),
        rows=[{"total": 2}],
        row_count=1,
        attempts=1,
        repair_count=0,
        parameter_summary="tables=enterprise_demo.sales_orders;columns=region;values=[REDACTED]",
    )
    records: list[ToolCallRecord] = []
    registry = ToolRegistry(
        KnowledgeSearchTool(_EmptyKnowledgeBackend()),
        _StaticText2SQL(result),
        log_sink=records.append,
    )

    with caplog.at_level(
        logging.INFO,
        logger="enterprise_rag.apps.enterprise_agent.tool_calling.registry",
    ):
        outcome = registry.execute("call-sql-1", "business_sql", {"question": "华东秘密值销售额"})

    assert outcome.status == "ok"
    assert outcome.row_count == 1
    assert outcome.arguments_summary == result.parameter_summary
    assert outcome.data["sql"] == sql
    assert outcome.data["rows"] == [{"total": 2}]
    assert len(records) == 1
    assert records[0].arguments_summary == result.parameter_summary
    assert "tables=enterprise_demo.sales_orders" in records[0].arguments_summary
    assert "values=[REDACTED]" in records[0].arguments_summary
    assert "华东秘密值" not in records[0].arguments_summary
    assert "华东秘密值" not in caplog.text
    assert sql not in caplog.text
    assert set(ToolCallRecord.model_fields) == {
        "call_id",
        "tool_name",
        "arguments_summary",
        "duration_ms",
        "row_count",
        "status",
        "error_code",
    }
    assert set(ToolAudit.model_fields) == {
        "call_id",
        "tool",
        "status",
        "code",
        "elapsed_ms",
        "evidence_id",
        "execution_key",
        "attempt",
        "reused",
    }
