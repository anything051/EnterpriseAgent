"""Static SQL validation and bounded read-only PostgreSQL execution."""

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
import re
from typing import Any, Callable
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from ..tools.inventory import ToolFailure
from .schema import SCHEMA_NAME, SchemaCatalog

MAX_SQL_CHARS = 4000
FORBIDDEN_NODE_TYPES = tuple(
    node for name in (
        "Insert", "Update", "Delete", "Drop", "Alter", "Create", "TruncateTable", "Merge",
        "Command", "Copy", "Grant", "Revoke", "Transaction", "Commit", "Rollback", "Set",
        "Use", "Into", "Lock",
    ) if (node := getattr(exp, name, None)) is not None
)
FORBIDDEN_FUNCTIONS = {
    "pg_sleep", "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file",
    "set_config", "current_setting", "dblink", "lo_import", "lo_export", "query_to_xml",
    "query_to_xmlschema", "query_to_xml_and_xmlschema",
}


class SQLValidationError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ValidatedSQL:
    original_sql: str
    sql: str
    tables: tuple[str, ...]
    columns: tuple[str, ...]
    parameter_summary: str


@dataclass(frozen=True)
class SQLExecutionResult:
    columns: tuple[str, ...]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool


def _scan_sql(sql: str) -> None:
    """Reject comment injection and multiple statements before parsing."""
    if not sql or not sql.strip():
        raise SQLValidationError("sql_empty", "SQL must not be empty.")
    if len(sql) > MAX_SQL_CHARS:
        raise SQLValidationError("sql_too_long", "SQL exceeds the static length limit.")
    if "\x00" in sql:
        raise SQLValidationError("sql_parse_error", "SQL contains a NUL byte.")

    i = 0
    length = len(sql)
    state = "normal"
    dollar_tag = ""
    while i < length:
        char = sql[i]
        if state == "single":
            if char == "\\" and i + 1 < length:
                i += 2
                continue
            if char == "'":
                if i + 1 < length and sql[i + 1] == "'":
                    i += 2
                    continue
                state = "normal"
            i += 1
            continue
        if state == "double":
            if char == '"':
                if i + 1 < length and sql[i + 1] == '"':
                    i += 2
                    continue
                state = "normal"
            i += 1
            continue
        if state == "dollar":
            if sql.startswith(dollar_tag, i):
                i += len(dollar_tag)
                state = "normal"
                continue
            i += 1
            continue

        if sql.startswith("--", i) or sql.startswith("/*", i) or sql.startswith("*/", i):
            raise SQLValidationError("sql_comment", "SQL comments are not allowed.")
        if char == "'":
            state = "single"
            i += 1
            continue
        if char == '"':
            state = "double"
            i += 1
            continue
        if char == "$":
            match = re.match(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$", sql[i:])
            if match:
                dollar_tag = match.group(0)
                state = "dollar"
                i += len(dollar_tag)
                continue
        if char == ";":
            if sql[i + 1:].strip():
                raise SQLValidationError("sql_multi_statement", "Only one SQL statement is allowed.")
            i += 1
            continue
        i += 1
    if state != "normal":
        raise SQLValidationError("sql_parse_error", "SQL contains an unterminated quoted value.")


def _cte_names(tree: exp.Expression) -> set[str]:
    return {cte.alias_or_name for cte in tree.find_all(exp.CTE) if cte.alias_or_name}


def _validate_tables(tree: exp.Expression, catalog: SchemaCatalog) -> tuple[str, ...]:
    cte_names = _cte_names(tree)
    qualified: set[str] = set()
    for table in tree.find_all(exp.Table):
        name = table.name
        if not table.db and name in cte_names:
            continue
        if table.catalog or table.db != SCHEMA_NAME or name not in catalog.tables:
            raise SQLValidationError(
                "sql_table_not_allowed",
                f"Table {table.sql(dialect='postgres')} is outside the read-only business allowlist.",
            )
        qualified.add(f"{SCHEMA_NAME}.{name}")
    return tuple(sorted(qualified))


def _validate_columns(tree: exp.Expression, catalog: SchemaCatalog) -> tuple[str, ...]:
    allowed = catalog.all_allowed_column_names()
    aliases = {alias.alias for alias in tree.find_all(exp.Alias) if alias.alias}
    names: set[str] = set()
    for column in tree.find_all(exp.Column):
        name = column.name
        if name == "*":
            continue
        if name not in allowed and name not in aliases:
            raise SQLValidationError(
                "sql_column_not_allowed",
                f"Column {name!r} is outside the business schema allowlist.",
            )
        names.add(name)
    return tuple(sorted(names))


def _validate_functions(tree: exp.Expression) -> None:
    for node in tree.find_all(exp.Func):
        candidates = {
            str(getattr(node, "name", "") or "").lower(),
            str(node.sql_name() or "").lower(),
        }
        blocked = next((name for name in candidates if name in FORBIDDEN_FUNCTIONS), None)
        if blocked is not None:
            raise SQLValidationError("sql_forbidden_function", f"Function {blocked} is not allowed.")


def validate_sql(sql: str, catalog: SchemaCatalog) -> ValidatedSQL:
    """Validate a single read-only SELECT against the configured table/column allowlist."""
    _scan_sql(sql)
    text = sql.strip()
    if text.endswith(";"):
        text = text[:-1].rstrip()
    try:
        statements = [statement for statement in sqlglot.parse(text, read="postgres") if statement is not None]
    except (ParseError, ValueError, TypeError) as error:
        raise SQLValidationError("sql_parse_error", "SQL could not be parsed as PostgreSQL.") from error
    if len(statements) != 1:
        raise SQLValidationError("sql_multi_statement", "Only one SQL statement is allowed.")
    tree = statements[0]
    if not isinstance(tree, exp.Select):
        raise SQLValidationError("sql_not_select", "Only a single SELECT statement is allowed.")
    for node_type in FORBIDDEN_NODE_TYPES:
        if next(tree.find_all(node_type), None) is not None:
            raise SQLValidationError("sql_not_select", "The statement contains a write or control construct.")
    _validate_functions(tree)
    tables = _validate_tables(tree, catalog)
    columns = _validate_columns(tree, catalog)
    summary = f"tables={','.join(tables) or 'none'};columns={','.join(columns) or 'none'};values=[REDACTED]"
    return ValidatedSQL(original_sql=sql, sql=text, tables=tables, columns=columns, parameter_summary=summary)


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, tuple):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return value


def _row_value(row: Any, key: str, index: int) -> Any:
    if isinstance(row, dict):
        return row.get(key)
    return row[index]


class SQLExecutor:
    """Execute a statically validated SELECT in a read-only, time-limited transaction."""

    def __init__(self, dsn: str, catalog: SchemaCatalog, *, max_rows: int = 100,
                 timeout_ms: int = 2500, reader_role: str = "enterprise_reader",
                 connect: Callable[..., Any] = psycopg.connect):
        if not 1 <= max_rows <= 500:
            raise ValueError("max_rows must be between 1 and 500")
        if not 100 <= timeout_ms <= 10000:
            raise ValueError("timeout_ms must be between 100 and 10000")
        self.dsn = dsn
        self.catalog = catalog
        self.max_rows = max_rows
        self.timeout_ms = timeout_ms
        self.reader_role = reader_role
        self._connect = connect

    def _check_role(self, conn) -> None:
        row = conn.execute(
            """SELECT current_user = %s AS role_ok,
                      NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls) AS flags_ok,
                      NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid) AS no_memberships,
                      current_setting('transaction_read_only') = 'on' AS readonly_ok,
                      NOT has_schema_privilege(current_user, %s, 'CREATE') AS no_schema_create
               FROM pg_roles r WHERE r.rolname = current_user""",
            (self.reader_role, SCHEMA_NAME),
        ).fetchone()
        if row is None or not all(_row_value(row, key, index) for index, key in enumerate(
                ("role_ok", "flags_ok", "no_memberships", "readonly_ok", "no_schema_create"))):
            raise ToolFailure("sql_role_invalid")
        for table in self.catalog.tables.values():
            privileges = conn.execute(
                """SELECT has_table_privilege(current_user, %s, 'SELECT') AS can_select,
                          has_table_privilege(current_user, %s,
                              'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') AS can_write""",
                (table.qualified_name, table.qualified_name),
            ).fetchone()
            if privileges is None or not _row_value(privileges, "can_select", 0) or _row_value(
                    privileges, "can_write", 1):
                raise ToolFailure("sql_role_invalid")

    def execute(self, validated: ValidatedSQL) -> SQLExecutionResult:
        wrapped = f"SELECT * FROM ({validated.sql}) AS _bounded_query LIMIT {self.max_rows + 1}"
        try:
            with self._connect(self.dsn, connect_timeout=3, row_factory=dict_row) as conn:
                conn.execute("SET TRANSACTION READ ONLY")
                conn.execute(f"SET LOCAL statement_timeout = {int(self.timeout_ms)}")
                conn.execute("SET LOCAL lock_timeout = 800")
                self._check_role(conn)
                cursor = conn.cursor()
                cursor.execute(wrapped)
                raw_rows = cursor.fetchmany(self.max_rows + 1)
                columns = tuple(item[0] for item in (cursor.description or ()))
                truncated = len(raw_rows) > self.max_rows
                rows = [_json_safe(row) for row in raw_rows[:self.max_rows]]
                return SQLExecutionResult(columns=columns, rows=rows, row_count=len(rows), truncated=truncated)
        except ToolFailure:
            raise
        except psycopg.errors.QueryCanceled as error:
            raise ToolFailure("sql_timeout") from error
        except psycopg.OperationalError as error:
            raise ToolFailure("sql_unavailable") from error
        except psycopg.Error as error:
            raise ToolFailure("sql_execution_failed") from error
