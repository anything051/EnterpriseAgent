import logging
from pathlib import Path

from langchain_core.messages import AIMessage
import pytest

from enterprise_rag.apps.enterprise_agent.tool_calling.agent import ToolCallingAgent
from enterprise_rag.apps.enterprise_agent.tool_calling.knowledge import KnowledgeHit, KnowledgeSearchTool, LocalKnowledgeSearch
from enterprise_rag.apps.enterprise_agent.tool_calling.registry import ToolRegistry
from enterprise_rag.apps.enterprise_agent.tool_calling.schema import DEFAULT_CATALOG, SchemaLinker
from enterprise_rag.apps.enterprise_agent.tool_calling.sql import (
    SQLExecutionResult, SQLExecutor, SQLValidationError, validate_sql,
)
from enterprise_rag.apps.enterprise_agent.tool_calling.text2sql import Text2SQLResult, Text2SQLService
from enterprise_rag.apps.enterprise_agent.tools.inventory import ToolFailure

ROOT = Path(__file__).resolve().parents[2]


class FakeGenerator:
    def __init__(self, generated: str, repaired: str | None = None):
        self.generated = generated
        self.repaired = repaired
        self.repair_calls = []

    def generate(self, question, schema_prompt):
        assert "TABLE enterprise_demo.sales_orders" in schema_prompt
        return self.generated

    def repair(self, question, schema_prompt, previous_sql, error_code):
        self.repair_calls.append((previous_sql, error_code))
        return self.repaired or self.generated


class FakeExecutor:
    def __init__(self, results=None, failures=0):
        self.results = results or [SQLExecutionResult(("count",), [{"count": 3}], 1, False)]
        self.failures = failures
        self.calls = []

    def execute(self, validated):
        self.calls.append(validated.sql)
        if len(self.calls) <= self.failures:
            raise ToolFailure("sql_execution_failed")
        return self.results[min(len(self.calls) - 1, len(self.results) - 1)]


class FakeKnowledgeBackend:
    def search(self, query, k):
        return [KnowledgeHit("E1", "盘点差异须在 24 小时内登记", "doc-1", {"paragraph": 0})]


class FakeText2SQL:
    def __init__(self, result=None):
        self.result = result or Text2SQLResult(
            status="ok", question="问题", linked_tables=("sales_orders",),
            sql="SELECT count(*) FROM enterprise_demo.sales_orders",
            columns=("count",), rows=[{"count": 3}], row_count=1,
            parameter_summary="tables=enterprise_demo.sales_orders;columns=none;values=[REDACTED]",
        )

    def query(self, question):
        return self.result


def test_schema_linking_only_exposes_relevant_tables():
    linker = SchemaLinker(DEFAULT_CATALOG)
    sales = linker.link("2026年6月已完成订单的销售额是多少？")
    assert sales.table_names == ("sales_orders",)
    assert "enterprise_demo.sales_orders" in sales.prompt
    assert "enterprise_demo.support_tickets" not in sales.prompt

    joined = linker.link("按产品类别统计2026年6月已完成订单的销售额")
    assert set(joined.table_names) == {"sales_orders", "products"}
    assert "enterprise_demo.customers" not in joined.prompt

    tickets = linker.link("按区域统计工单数量")
    assert tickets.table_names == ("support_tickets",)

    inventory = linker.link("2026-06-30上海仓A100的可用库存是多少？")
    assert set(inventory.table_names) == {"inventory_snapshots", "products"}

    assert linker.link("你好，今天天气如何？").table_names == ()


@pytest.mark.parametrize("sql,code", [
    ("DELETE FROM enterprise_demo.customers", "sql_not_select"),
    ("SELECT 1; SELECT 2", "sql_multi_statement"),
    ("SELECT 1 -- comment", "sql_comment"),
    ("SELECT /* comment */ 1", "sql_comment"),
    ("SELECT * FROM pg_catalog.pg_user", "sql_table_not_allowed"),
    ("SELECT password FROM enterprise_demo.customers", "sql_column_not_allowed"),
    ("SELECT pg_sleep(1)", "sql_forbidden_function"),
    ("SELECT * FROM enterprise_demo.customers FOR UPDATE", "sql_not_select"),
])
def test_static_sql_validation_rejects_unsafe_sql(sql, code):
    with pytest.raises(SQLValidationError) as caught:
        validate_sql(sql, DEFAULT_CATALOG)
    assert caught.value.code == code


def test_static_validation_accepts_cte_and_redacts_values():
    sql = (
        "WITH completed AS (SELECT * FROM enterprise_demo.sales_orders "
        "WHERE status = 'completed' AND region = '华东秘密值') "
        "SELECT count(*) AS total FROM completed"
    )
    validated = validate_sql(sql, DEFAULT_CATALOG)
    assert validated.tables == ("enterprise_demo.sales_orders",)
    assert "华东秘密值" not in validated.parameter_summary
    assert "tables=enterprise_demo.sales_orders" in validated.parameter_summary
    assert "values=[REDACTED]" in validated.parameter_summary


def test_text2sql_repairs_once_after_static_failure_without_executing_bad_sql():
    generator = FakeGenerator(
        "SELECT secret_column FROM enterprise_demo.sales_orders",
        "SELECT count(*) AS count FROM enterprise_demo.sales_orders WHERE status = 'completed'",
    )
    executor = FakeExecutor()
    service = Text2SQLService(DEFAULT_CATALOG, SchemaLinker(DEFAULT_CATALOG), generator, executor)
    result = service.query("2026年6月已完成订单有多少笔？")
    assert result.status == "ok"
    assert result.repair_count == 1
    assert result.attempts == 2
    assert generator.repair_calls[0][1] == "sql_column_not_allowed"
    assert executor.calls == ["SELECT count(*) AS count FROM enterprise_demo.sales_orders WHERE status = 'completed'"]


def test_text2sql_repairs_once_after_execution_failure_and_stops_after_one_repair():
    generator = FakeGenerator(
        "SELECT count(*) AS count FROM enterprise_demo.sales_orders",
        "SELECT count(*) AS count FROM enterprise_demo.sales_orders WHERE status = 'completed'",
    )
    executor = FakeExecutor(failures=1)
    service = Text2SQLService(DEFAULT_CATALOG, SchemaLinker(DEFAULT_CATALOG), generator, executor)
    result = service.query("2026年6月已完成订单有多少笔？")
    assert result.status == "ok"
    assert result.repair_count == 1
    assert generator.repair_calls[0][1] == "sql_execution_failed"
    assert len(executor.calls) == 2

    always_fail = FakeExecutor(failures=5)
    service = Text2SQLService(DEFAULT_CATALOG, SchemaLinker(DEFAULT_CATALOG), generator, always_fail)
    failed = service.query("2026年6月已完成订单有多少笔？")
    assert failed.status == "failed"
    assert failed.repair_count == 1
    assert len(always_fail.calls) == 2


def test_registry_logs_redacted_arguments_and_row_counts(caplog):
    registry = ToolRegistry(KnowledgeSearchTool(FakeKnowledgeBackend()), FakeText2SQL())
    with caplog.at_level(logging.INFO, logger="enterprise_rag.apps.enterprise_agent.tool_calling.registry"):
        knowledge = registry.execute("call-1", "knowledge_search", {"query": "华东秘密值盘点差异"})
        sql = registry.execute("call-2", "business_sql", {"question": "华东秘密值销售额"})
    assert knowledge.status == "ok"
    assert knowledge.row_count == 1
    assert "华东秘密值" not in knowledge.arguments_summary
    assert "华东秘密值" not in caplog.text
    assert "tool=knowledge_search" in caplog.text
    assert "row_count=1" in caplog.text
    assert sql.status == "ok"
    assert "tables=enterprise_demo.sales_orders" in caplog.text
    assert "duration_ms=" in caplog.text


def test_agent_selects_multiple_tools_and_enforces_viewer_permission():
    registry = ToolRegistry(KnowledgeSearchTool(FakeKnowledgeBackend()), FakeText2SQL())

    def planner(messages, tools):
        assert [tool.__name__ for tool in tools] == ["knowledge_search", "business_sql"]
        return AIMessage(content="", tool_calls=[
            {"id": "call-k", "name": "knowledge_search", "args": {"query": "盘点差异"}},
            {"id": "call-s", "name": "business_sql", "args": {"question": "销售额"}},
        ])

    agent = ToolCallingAgent(registry, planner, max_rounds=1)
    result = agent.run("销售额是多少，另外盘点差异多久登记？")
    assert result.selected_tools == ["knowledge_search", "business_sql"]
    assert [item.status for item in result.results] == ["ok", "ok"]
    assert len(result.audit) == 2

    viewer = agent.run("销售额是多少，另外盘点差异多久登记？", role="viewer")
    assert viewer.results[1].status == "rejected"
    assert viewer.results[1].error_code == "permission_denied"


def test_local_knowledge_search_returns_actual_committed_passage():
    search = LocalKnowledgeSearch(ROOT / "data/enterprise_agent/031/knowledge.md")
    hits = search.search("盘点差异多久内登记", 3)
    assert any("24 小时内登记差异" in hit.content for hit in hits)


class _Result:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class _Cursor:
    description = (("n",),)

    def __init__(self):
        self.rows = [{"n": index} for index in range(3)]
        self.sql = None

    def execute(self, sql):
        self.sql = sql

    def fetchmany(self, count):
        return self.rows[:count]


class _Connection:
    def __init__(self):
        self.statements = []
        self._cursor = _Cursor()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=None):
        self.statements.append(sql)
        if "SELECT current_user" in sql:
            return _Result({"role_ok": True, "flags_ok": True, "no_memberships": True,
                            "readonly_ok": True, "no_schema_create": True})
        if "has_table_privilege" in sql:
            return _Result({"can_select": True, "can_write": False})
        return _Result(None)

    def cursor(self):
        return self._cursor


def test_executor_sets_readonly_timeout_and_enforces_row_limit():
    connection = _Connection()
    executor = SQLExecutor("postgresql://unused", DEFAULT_CATALOG, max_rows=2, timeout_ms=1500,
                           connect=lambda *args, **kwargs: connection)
    validated = validate_sql(
        "SELECT count(*) AS n FROM enterprise_demo.sales_orders", DEFAULT_CATALOG)
    result = executor.execute(validated)
    assert result.truncated is True
    assert result.row_count == 2
    assert result.rows == [{"n": 0}, {"n": 1}]
    assert any("SET TRANSACTION READ ONLY" in statement for statement in connection.statements)
    assert any("statement_timeout = 1500" in statement for statement in connection.statements)
    assert "LIMIT 3" in connection._cursor.sql
