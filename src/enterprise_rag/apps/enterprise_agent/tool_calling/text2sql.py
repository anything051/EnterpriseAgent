"""Schema-linked Text2SQL with static validation and one execution-error repair."""

from dataclasses import asdict, dataclass
from typing import Any, Literal, Protocol

from ..tools.inventory import ToolFailure
from .schema import LinkedSchema, SchemaCatalog, SchemaLinker
from .sql import SQLExecutionResult, SQLExecutor, SQLValidationError, ValidatedSQL, validate_sql


class SQLGenerationError(Exception):
    def __init__(self, code: str = "sql_generation_failed"):
        super().__init__(code)
        self.code = code


class SQLGenerator(Protocol):
    def generate(self, question: str, schema_prompt: str) -> str: ...
    def repair(self, question: str, schema_prompt: str, previous_sql: str, error_code: str) -> str: ...


@dataclass(frozen=True)
class Text2SQLResult:
    status: Literal["ok", "failed"]
    question: str
    linked_tables: tuple[str, ...]
    sql: str | None
    columns: tuple[str, ...] = ()
    rows: list[dict[str, Any]] | None = None
    row_count: int = 0
    truncated: bool = False
    attempts: int = 0
    repair_count: int = 0
    error_code: str | None = None
    parameter_summary: str = "statement=[REDACTED]"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class Text2SQLService:
    def __init__(self, catalog: SchemaCatalog, linker: SchemaLinker, generator: SQLGenerator,
                 executor: SQLExecutor, *, max_repairs: int = 1):
        if max_repairs not in (0, 1):
            raise ValueError("Text2SQL supports at most one repair attempt.")
        self.catalog = catalog
        self.linker = linker
        self.generator = generator
        self.executor = executor
        self.max_repairs = max_repairs

    def _failed(self, question: str, linked: LinkedSchema, sql: str | None, attempts: int,
                repairs: int, code: str, summary: str = "statement=[REDACTED]") -> Text2SQLResult:
        return Text2SQLResult(
            status="failed", question=question, linked_tables=linked.table_names, sql=sql,
            rows=None, row_count=0, attempts=attempts, repair_count=repairs,
            error_code=code, parameter_summary=summary,
        )

    def query(self, question: str) -> Text2SQLResult:
        linked = self.linker.link(question)
        if not linked.table_names:
            return self._failed(question, linked, None, 0, 0, "schema_not_linked")

        try:
            sql = self.generator.generate(question, linked.prompt)
        except SQLGenerationError as error:
            return self._failed(question, linked, None, 1, 0, error.code)
        except Exception:
            return self._failed(question, linked, None, 1, 0, "sql_generation_failed")

        attempts = 0
        repairs = 0
        while True:
            attempts += 1
            validated: ValidatedSQL | None = None
            error_code: str | None = None
            try:
                validated = validate_sql(sql, self.catalog)
            except SQLValidationError as error:
                error_code = error.code
            if validated is not None:
                try:
                    result = self.executor.execute(validated)
                except ToolFailure as error:
                    error_code = error.code
                    if error.code in {"sql_role_invalid", "sql_unavailable"}:
                        return self._failed(question, linked, validated.sql, attempts, repairs, error.code,
                                            validated.parameter_summary)
                else:
                    return Text2SQLResult(
                        status="ok", question=question, linked_tables=linked.table_names,
                        sql=validated.sql, columns=result.columns, rows=result.rows,
                        row_count=result.row_count, truncated=result.truncated,
                        attempts=attempts, repair_count=repairs, error_code=None,
                        parameter_summary=validated.parameter_summary,
                    )

            if repairs >= self.max_repairs:
                summary = validated.parameter_summary if validated is not None else "statement=[REDACTED]"
                return self._failed(question, linked, validated.sql if validated else sql, attempts, repairs,
                                    error_code or "sql_failed", summary)
            try:
                repaired = self.generator.repair(question, linked.prompt, sql, error_code or "sql_failed")
            except SQLGenerationError as error:
                return self._failed(question, linked, sql, attempts, repairs, error.code)
            except Exception:
                return self._failed(question, linked, sql, attempts, repairs, "sql_generation_failed")
            repairs += 1
            sql = repaired
