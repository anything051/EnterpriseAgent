"""Offline static audit of self-referential metric divisions in archived 032 SQL.

The script only reads the committed 032 development set and the two archived
model runs.  It never executes SQL, calls a model, or connects to a database.
Detection is expression-based and does not special-case case ids; the known
refuse-07 sample is used only to cross-check the generic result.

Evidence level: archived static analysis.  A static candidate is not proof that
the metric degenerated at runtime (zero denominators / NULL values still depend
on real data distributions).
"""

import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "data/enterprise_agent/evaluation/032/cases.json"
DEFAULT_RUNS = ROOT / "docs/evaluation_runs/enterprise/032-multi-agent"
DEFAULT_MODELS = ("strong-model", "local-qwen3.5-9b")
ARMS = ("baseline", "multi_agent")
# Used only for the known-positive cross-check, never inside classification.
KNOWN_POSITIVE_SAMPLE_IDS = ("refuse-07-discount-rate",)

# Minimal read-only numeric subset of the declared tool-calling schema.
# Unknown columns/tables remain untyped instead of being guessed.
# The declarations below belong to the synthetic ``enterprise_demo`` schema.
# An unqualified table name (e.g. ``sales_orders``) is assumed to resolve to
# that schema; a different schema, an undeclared catalog, or a quoted single
# identifier containing a dot does not inherit these declarations.
DEFAULT_SCHEMA = "enterprise_demo"

DECLARED_COLUMN_TYPES: dict[tuple[str, str], str] = {
    ("products", "unit_price_cents"): "integer",
    ("sales_orders", "quantity"): "integer",
    ("sales_orders", "unit_price_cents"): "integer",
    ("inventory_snapshots", "on_hand"): "integer",
    ("inventory_snapshots", "reserved"): "integer",
    ("inventory_snapshots", "safety_stock"): "integer",
    ("support_tickets", "first_response_hours"): "numeric",
    ("support_tickets", "resolution_hours"): "numeric",
}

REASON_RATIONALES: dict[str, str] = {
    "same_source_self_division": (
        "分子与分母归一化后指向同一来源同一表达式，比值退化为常量（x/x=1）；"
        "静态判定不等于运行时必退化，仍受零分母与 NULL 影响。"
    ),
    "same_aggregate_self_division": (
        "分子与分母是同一聚合表达式（如 SUM(x)/SUM(x)），聚合层级比值退化为常量；"
        "零值聚合结果与 NULL 仍取决于真实数据。"
    ),
    "same_window_self_division": (
        "分子与分母是同一窗口表达式（相同分区/排序/窗口定义），比值退化为常量；"
        "空分区或 NULL 仍取决于真实数据。"
    ),
    "self_cancelling_numerator": (
        "分子为同源同表达式相减（如 (a-a)/a），恒为 0，属于同源自引用退化候选；"
        "静态判定不替代运行时核对。"
    ),
    "self_cancelling_denominator": (
        "分母为同源同表达式相减（如 a/(a-a)），恒为 0，属于同源自引用退化候选；"
        "静态判定不替代运行时核对。"
    ),
    "constant_expression": "除法两侧均为常量表达式，不涉及指标字段自引用。",
    "constant_vs_metric": "除法一侧为常量、一侧为指标表达式，不构成同源自除。",
    "cross_level_not_same_source": (
        "分子与分母处于不同层级（行级/聚合/窗口），按口径不直接比对同源；"
        "例如行级除以聚合/窗口属于合法分组占比。"
    ),
    "relative_change_independent_base": (
        "(a-b)/a 且 b 为独立字段时属于合法相对变化，不因分子含 a 判为自除。"
    ),
    "different_tables_same_column": (
        "两侧引用不同物理表的同名列（表限定不同），不视为同源。"
    ),
    "different_fields": "两侧引用不同字段或不同表达式，不构成同源自除。",
    "different_fields_same_source": (
        "两侧来自同一表别名但字段不同，结构上不构成同源同字段自除；"
        "该判定仅为结构非自除，不等于 SQL 合法或真实零值对照。"
    ),
    "different_aggregate_functions": (
        "两侧使用不同聚合函数（如 SUM/COUNT），不是同一表达式，不判自除。"
    ),
    "different_window_spec": (
        "两侧窗口表达式不同（窗口内聚合函数或分区/排序/窗口范围不一致），"
        "不是同一表达式，不判自除。"
    ),
    "self_join_same_table_aliases": (
        "自连接使用不同别名，物理表与字段相同但无法静态证明来自同一记录，"
        "按口径单列未知，不直接认定同源。"
    ),
    "ambiguous_unqualified_column": (
        "多表查询中未限定表名的同名列无法静态确定来源，单列未知。"
    ),
    "unresolved_alias": "列引用的表别名无法在当前作用域解析，来源无法静态确定，单列未知。",
    "no_source": "列引用没有可解析的来源（FROM 为空或作用域缺失），单列未知。",
    "subquery_column_unresolved": (
        "子查询/CTE 使用了 SELECT * 或无法静态展开该输出列，来源无法确定，单列未知。"
    ),
    "unknown_subquery_column": (
        "子查询/CTE 的输出列不在可静态解析的投影列表中，来源无法确定，单列未知。"
    ),
    "unresolved_source": "表达式来源无法静态确定，单列未知。",
    "cast_equivalence_unproven": (
        "一侧含有无法证明无损的类型转换（如 CAST(x AS INTEGER)，或源类型未知时的 "
        "CAST(x AS NUMERIC)）；转换可能截断/舍入，无法静态证明与未转换表达式恒等，单列未知。"
    ),
    "coalesce_changes_aggregate": (
        "聚合/窗口内一侧使用 COALESCE(x, 0)、另一侧未使用；COALESCE 会把 NULL 变为 0，"
        "改变 AVG/COUNT 等聚合的参与值，不是防除零保护，不判恒等自除。"
    ),
    "nullif_changes_aggregate": (
        "聚合/窗口内一侧使用 NULLIF(x, 0)、另一侧未使用；NULLIF 会把 0 变为 NULL，"
        "改变 AVG 等聚合的参与值，属于过滤聚合输入，不判恒等自除。"
    ),
    "parse_error": "SQL 无法按 PostgreSQL 方言解析，未进入表达式判定。",
}


class AnalysisError(ValueError):
    """Raised when the archive cannot be aligned or audited safely."""


@dataclass(frozen=True)
class ColumnRef:
    alias_id: str
    table_name: str
    column: str


@dataclass
class Canon:
    key: str
    complete: bool
    columns: tuple[ColumnRef, ...]
    reasons: tuple[str, ...]
    has_metric: bool
    levels: frozenset[str]
    unproven_cast: bool = False
    wrappers: frozenset[str] = frozenset()


@dataclass
class SourceEntry:
    alias_id: str
    ref_name: str
    table_name: str
    kind: str
    select: exp.Select | None
    projections: dict[str, exp.Expression]
    projections_complete: bool
    schema_name: str = ""
    catalog_name: str = ""
    base_name: str = ""
    table_quoted: bool = False


@dataclass
class Scope:
    select: exp.Select
    entries: list[SourceEntry]
    by_ref: dict[str, SourceEntry]


def _load_json(path: Path) -> Any:
    if not path.is_file():
        raise AnalysisError(f"missing file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AnalysisError(f"invalid JSON in {path}: {exc}") from exc


def _sha256_file(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _is_zero_literal(node: exp.Expression | None) -> bool:
    if not isinstance(node, exp.Literal) or node.is_string:
        return False
    try:
        return float(node.this) == 0.0
    except (TypeError, ValueError):
        return False


def _is_one_literal(node: exp.Expression | None) -> bool:
    if not isinstance(node, exp.Literal) or node.is_string:
        return False
    try:
        return float(node.this) == 1.0
    except (TypeError, ValueError):
        return False


def _contains(ancestor: exp.Expression, node: exp.Expression) -> bool:
    current: exp.Expression | None = node
    while current is not None:
        if current is ancestor:
            return True
        current = current.parent
    return False


def _strip_paren_cast(expr: exp.Expression) -> exp.Expression:
    node = expr
    while True:
        if isinstance(node, exp.Paren):
            node = node.this
        elif isinstance(node, (exp.Cast, exp.TryCast)):
            node = node.this
        else:
            return node


def _has_wrapper(expr: exp.Expression, kinds: tuple[type[exp.Expression], ...]) -> bool:
    return any(isinstance(node, kinds) for node in expr.walk())


def _norm_identifier(identifier: exp.Expression | None) -> str:
    """Normalize a SQL identifier like PostgreSQL: quoted is case-sensitive."""
    if identifier is None:
        return ""
    name = identifier.name
    if getattr(identifier, "quoted", False):
        return name
    return name.lower()


def _is_unparameterized_decimal(cast: exp.Expression) -> bool:
    dtype = cast.args.get("to")
    if not isinstance(dtype, exp.DataType):
        return False
    return dtype.this is exp.DataType.Type.DECIMAL and not dtype.expressions


def _numeric_type_common(types: list[str | None]) -> str | None:
    if not types or any(item not in {"integer", "numeric"} for item in types):
        return None
    return "numeric" if "numeric" in types else "integer"


def _column_source_type(
    column: exp.Column,
    ctx: "AnalysisContext",
) -> str | None:
    name = _norm_identifier(column.this)
    qualifier = _norm_identifier(column.args.get("table"))
    entry: SourceEntry | None = None
    if qualifier:
        for scope in ctx.scopes:
            entry = scope.by_ref.get(qualifier)
            if entry is not None:
                break
    else:
        for scope in ctx.scopes:
            if len(scope.entries) == 1:
                entry = scope.entries[0]
                break
            if len(scope.entries) > 1:
                return None

    if entry is None:
        return None
    if entry.kind == "table":
        return _declared_column_type(entry, name)
    if entry.select is not None and name in entry.projections:
        inner_scopes = ctx.builder.chain_for(entry.select)
        if entry.kind == "cte":
            inner_scopes = [ctx.builder.scope_for(entry.select)]
        inner_ctx = ctx.with_scopes(inner_scopes)
        return _source_sql_type(entry.projections[name], inner_ctx)
    return None


def _declared_column_type(entry: SourceEntry, column: str) -> str | None:
    """Look up a declared column type only for a fully matching table name.

    Declarations live in the synthetic ``enterprise_demo`` schema.  We refuse
    to match on the trailing table name alone: a different schema, any
    catalog, or a quoted single identifier that merely contains a dot is not
    the declared relation.
    """
    if entry.kind != "table":
        return None
    if entry.catalog_name:
        return None
    if entry.table_quoted and "." in entry.base_name:
        return None
    if entry.schema_name and entry.schema_name != DEFAULT_SCHEMA:
        return None
    # Unqualified table names are assumed to live in DEFAULT_SCHEMA.
    return DECLARED_COLUMN_TYPES.get((entry.base_name, column))


def _source_sql_type(expr: exp.Expression, ctx: "AnalysisContext") -> str | None:
    """Infer only a conservative numeric type from declared evidence.

    This is intentionally not a complete SQL type system: unknown columns,
    tables, functions, or expressions return ``None`` so CAST cannot be called
    lossless without evidence.
    """
    if ctx.depth > 32:
        return None
    node = expr
    while isinstance(node, (exp.Paren, exp.Alias)):
        node = node.this

    if isinstance(node, exp.Column):
        return _column_source_type(node, ctx)

    if isinstance(node, exp.Literal) and node.is_number:
        literal = str(node.this).strip().lstrip("+-")
        if literal.isdigit():
            return "integer"
        if "." in literal or "e" in literal.lower():
            return "numeric"
        return None

    if isinstance(node, (exp.Cast, exp.TryCast)):
        dtype = node.args.get("to")
        if not isinstance(dtype, exp.DataType):
            return None
        if dtype.this is exp.DataType.Type.DECIMAL and not dtype.expressions:
            return "numeric"
        if dtype.this in {
            exp.DataType.Type.INT,
            exp.DataType.Type.BIGINT,
            exp.DataType.Type.SMALLINT,
        }:
            return "integer"
        return None

    if isinstance(node, (exp.Add, exp.Sub, exp.Mul, exp.Div)):
        left = _source_sql_type(node.this, ctx)
        right = _source_sql_type(node.expression, ctx)
        return _numeric_type_common([left, right])

    if isinstance(node, exp.Neg):
        return _source_sql_type(node.this, ctx)

    if isinstance(node, exp.Coalesce):
        arguments = [node.this, *node.expressions]
        return _numeric_type_common(
            [_source_sql_type(item, ctx) for item in arguments if item is not None]
        )

    if isinstance(node, exp.Nullif):
        return _numeric_type_common(
            [
                _source_sql_type(node.this, ctx),
                _source_sql_type(node.expression, ctx),
            ]
        )

    if isinstance(node, exp.Avg):
        source_type = _source_sql_type(node.this, ctx)
        return "numeric" if source_type in {"integer", "numeric"} else None

    if isinstance(node, exp.Sum):
        return _source_sql_type(node.this, ctx)

    if isinstance(node, (exp.Min, exp.Max)):
        return _source_sql_type(node.this, ctx)

    if isinstance(node, exp.Count):
        return "integer"

    return None


def _is_lossless_cast(cast: exp.Expression, ctx: "AnalysisContext") -> bool:
    """Strip only casts proven value-preserving from declared source evidence.

    An unparameterized DECIMAL/NUMERIC target preserves exact integer/numeric
    values, but a floating/unknown source may round.  Therefore the source
    type must be established from literals, declared schema columns, or simple
    numeric arithmetic; otherwise the cast stays in the canonical key.
    """
    if not _is_unparameterized_decimal(cast):
        return False
    return _source_sql_type(cast.this, ctx) in {"integer", "numeric"}


def _is_nullif_denominator_guard(
    node: exp.Nullif, div: exp.Div | None = None
) -> bool:
    """True only when NULLIF(x, 0) is the direct denominator of a division.

    The comparison value must be a numeric zero (``NULLIF(x, 1)`` does not
    protect a zero denominator).  Parentheses around the guard are allowed.
    When ``div`` is given, the guard must belong to that exact division so a
    nested ``x / (y / NULLIF(z, 0))`` does not mark the outer division as
    protected.
    """
    if not _is_zero_literal(node.expression):
        return False
    current: exp.Expression = node
    parent = node.parent
    while isinstance(parent, exp.Paren):
        current = parent
        parent = parent.parent
    if not isinstance(parent, exp.Div) or parent.expression is not current:
        return False
    if div is not None and parent is not div:
        return False
    return True


def _strip_casts_deep(expr: exp.Expression) -> exp.Expression:
    """Return a copy with every CAST/TryCast node replaced by its operand."""
    stripped = expr.copy()
    while any(isinstance(node, (exp.Cast, exp.TryCast)) for node in stripped.walk()):
        stripped = stripped.transform(
            lambda node: node.this if isinstance(node, (exp.Cast, exp.TryCast)) else node
        )
    return stripped


def _select_projections(
    select: exp.Select,
) -> tuple[dict[str, exp.Expression], bool]:
    projections: dict[str, exp.Expression] = {}
    complete = True
    for item in select.expressions:
        if isinstance(item, exp.Star):
            complete = False
            continue
        if isinstance(item, exp.Column) and isinstance(item.this, exp.Star):
            complete = False
            continue
        if isinstance(item, exp.Alias):
            name = _norm_identifier(item.args.get("alias"))
        elif isinstance(item, exp.Column):
            name = _norm_identifier(item.this)
        else:
            name = item.alias_or_name
        if not name:
            continue
        expression = item.this if isinstance(item, exp.Alias) else item
        projections[name] = expression
    return projections, complete


class ScopeBuilder:
    """Builds FROM/JOIN scopes lazily and caches them per Select node."""

    def __init__(self, cte_map: dict[str, exp.Select]) -> None:
        self.cte_map = cte_map
        self._cache: dict[int, Scope] = {}

    def scope_for(self, select: exp.Select) -> Scope:
        cached = self._cache.get(id(select))
        if cached is not None:
            return cached

        raw_sources: list[exp.Expression] = []
        from_clause = select.args.get("from_") or select.args.get("from")
        if isinstance(from_clause, exp.From) and from_clause.this is not None:
            raw_sources.append(from_clause.this)
        for join in select.args.get("joins") or []:
            if isinstance(join, exp.Join) and join.this is not None:
                raw_sources.append(join.this)

        entries: list[SourceEntry] = []
        seen_refs: dict[str, int] = {}
        for index, source in enumerate(raw_sources):
            if isinstance(source, exp.Table):
                name = _norm_identifier(source.this)
                db = _norm_identifier(source.args.get("db"))
                catalog = _norm_identifier(source.args.get("catalog"))
                alias_node = source.args.get("alias")
                if isinstance(alias_node, exp.TableAlias) and alias_node.this is not None:
                    ref = _norm_identifier(alias_node.this)
                else:
                    ref = name or f"src{index}"
                cte_select = self.cte_map.get(name) if not db else None
                if cte_select is not None:
                    projections, complete = _select_projections(cte_select)
                    entry = SourceEntry(
                        alias_id="",
                        ref_name=ref,
                        table_name=f"cte:{name}",
                        kind="cte",
                        select=cte_select,
                        projections=projections,
                        projections_complete=complete,
                    )
                else:
                    parts = [part for part in (catalog, db, name) if part]
                    table_name = ".".join(parts)
                    entry = SourceEntry(
                        alias_id="",
                        ref_name=ref,
                        table_name=table_name,
                        kind="table",
                        select=None,
                        projections={},
                        projections_complete=True,
                        schema_name=db,
                        catalog_name=catalog,
                        base_name=name,
                        table_quoted=bool(getattr(source.this, "quoted", False)),
                    )
            elif isinstance(source, exp.Subquery):
                alias_node = source.args.get("alias")
                if isinstance(alias_node, exp.TableAlias) and alias_node.this is not None:
                    ref = _norm_identifier(alias_node.this)
                else:
                    ref = f"src{index}"
                inner = source.this if isinstance(source.this, exp.Select) else None
                projections, complete = (
                    _select_projections(inner) if inner is not None else ({}, False)
                )
                entry = SourceEntry(
                    alias_id="",
                    ref_name=ref,
                    table_name=f"subquery:{ref}",
                    kind="subquery",
                    select=inner,
                    projections=projections,
                    projections_complete=complete,
                )
            else:
                continue

            count = seen_refs.get(entry.ref_name, 0)
            seen_refs[entry.ref_name] = count + 1
            entry.alias_id = entry.ref_name if count == 0 else f"{entry.ref_name}#{count + 1}"
            entries.append(entry)

        by_ref: dict[str, SourceEntry] = {}
        for entry in entries:
            by_ref.setdefault(entry.ref_name, entry)
        scope = Scope(select=select, entries=entries, by_ref=by_ref)
        self._cache[id(select)] = scope
        return scope

    def chain_for(self, select: exp.Select) -> list[Scope]:
        chain: list[Scope] = []
        current: exp.Expression | None = select
        while current is not None:
            if isinstance(current, exp.Select):
                chain.append(self.scope_for(current))
            current = current.parent
        return chain


@dataclass
class AnalysisContext:
    cte_map: dict[str, exp.Select]
    builder: ScopeBuilder
    scopes: list[Scope]
    depth: int = 0

    def with_scopes(self, scopes: list[Scope]):
        return AnalysisContext(
            cte_map=self.cte_map,
            builder=self.builder,
            scopes=scopes,
            depth=self.depth + 1,
        )


def _merge(
    canons: list[Canon], *, extra_metric: bool = False
) -> tuple[
    bool,
    tuple[ColumnRef, ...],
    tuple[str, ...],
    bool,
    frozenset[str],
    bool,
    frozenset[str],
]:
    complete = all(canon.complete for canon in canons)
    columns: list[ColumnRef] = []
    reasons: list[str] = []
    levels: set[str] = set()
    unproven_cast = False
    wrappers: set[str] = set()
    for canon in canons:
        columns.extend(canon.columns)
        reasons.extend(canon.reasons)
        levels.update(canon.levels)
        unproven_cast = unproven_cast or canon.unproven_cast
        wrappers.update(canon.wrappers)
    has_metric = extra_metric or any(canon.has_metric for canon in canons)
    deduped_reasons = tuple(dict.fromkeys(reasons))
    return (
        complete,
        tuple(columns),
        deduped_reasons,
        has_metric,
        frozenset(levels),
        unproven_cast,
        frozenset(wrappers),
    )


def _rebase_columns(columns: tuple[ColumnRef, ...], prefix: str) -> tuple[ColumnRef, ...]:
    return tuple(
        ColumnRef(f"{prefix}/{column.alias_id}", column.table_name, column.column)
        for column in columns
    )


def _resolve_entry_column(
    entry: SourceEntry,
    name: str,
    ctx: AnalysisContext,
    *,
    in_window: bool = False,
    in_aggregate: bool = False,
) -> Canon:
    if entry.kind == "table":
        ref = ColumnRef(entry.alias_id, entry.table_name, name)
        return Canon(
            key=f"COL[{entry.alias_id}].{name}",
            complete=True,
            columns=(ref,),
            reasons=(),
            has_metric=True,
            levels=frozenset({"row"}),
        )

    if entry.select is not None and name in entry.projections:
        inner_scopes = ctx.builder.chain_for(entry.select)
        if entry.kind == "cte":
            inner_scopes = [ctx.builder.scope_for(entry.select)]
        inner_ctx = ctx.with_scopes(inner_scopes)
        inner = _canon(
            entry.projections[name],
            inner_ctx,
            in_window=in_window,
            in_aggregate=in_aggregate,
        )
        rebased = _rebase_columns(inner.columns, entry.alias_id)
        return Canon(
            key=f"PROJ[{entry.alias_id}]->{inner.key}",
            complete=inner.complete,
            columns=rebased,
            reasons=inner.reasons,
            has_metric=inner.has_metric,
            levels=inner.levels,
            unproven_cast=inner.unproven_cast,
            wrappers=inner.wrappers,
        )

    reason = (
        "subquery_column_unresolved"
        if not entry.projections_complete
        else "unknown_subquery_column"
    )
    return Canon(
        key=f"SUBCOL[{entry.alias_id}].{name}",
        complete=False,
        columns=(),
        reasons=(reason,),
        has_metric=True,
        levels=frozenset({"row"}),
    )


def _resolve_column(
    column: exp.Column,
    ctx: AnalysisContext,
    *,
    in_window: bool = False,
    in_aggregate: bool = False,
) -> Canon:
    name = _norm_identifier(column.this)
    qualifier = _norm_identifier(column.args.get("table"))

    if qualifier:
        for scope in ctx.scopes:
            entry = scope.by_ref.get(qualifier)
            if entry is not None:
                return _resolve_entry_column(
                    entry,
                    name,
                    ctx,
                    in_window=in_window,
                    in_aggregate=in_aggregate,
                )
        return Canon(
            key=f"UNRESOLVED_ALIAS[{qualifier}].{name}",
            complete=False,
            columns=(),
            reasons=("unresolved_alias",),
            has_metric=True,
            levels=frozenset({"row"}),
        )

    for scope in ctx.scopes:
        if len(scope.entries) == 1:
            return _resolve_entry_column(
                scope.entries[0],
                name,
                ctx,
                in_window=in_window,
                in_aggregate=in_aggregate,
            )
        if len(scope.entries) > 1:
            return Canon(
                key=f"AMBIGUOUS_COLUMN.{name}",
                complete=False,
                columns=(),
                reasons=("ambiguous_unqualified_column",),
                has_metric=True,
                levels=frozenset({"row"}),
            )
    return Canon(
        key=f"NO_SOURCE_COLUMN.{name}",
        complete=False,
        columns=(),
        reasons=("no_source",),
        has_metric=True,
        levels=frozenset({"row"}),
    )


def _generic_canon(
    node: exp.Expression,
    ctx: AnalysisContext,
    *,
    in_window: bool = False,
    in_aggregate: bool = False,
) -> Canon:
    child_in_aggregate = in_aggregate or isinstance(node, (exp.AggFunc, exp.Window))
    child_in_window = in_window or isinstance(node, exp.Window)
    canons: list[Canon] = []
    parts: list[str] = []
    for key, value in node.args.items():
        if value is None:
            continue
        if isinstance(value, list):
            rendered: list[str] = []
            for item in value:
                if isinstance(item, exp.Expression):
                    child = _canon(
                        item,
                        ctx,
                        in_window=child_in_window,
                        in_aggregate=child_in_aggregate,
                    )
                    canons.append(child)
                    rendered.append(child.key)
                else:
                    rendered.append(repr(item))
            parts.append(f"{key}=[{','.join(rendered)}]")
        elif isinstance(value, exp.Expression):
            child = _canon(
                value,
                ctx,
                in_window=child_in_window,
                in_aggregate=child_in_aggregate,
            )
            canons.append(child)
            parts.append(f"{key}={child.key}")
        else:
            parts.append(f"{key}={value!r}")
    complete, columns, reasons, has_metric, levels, unproven_cast, wrappers = _merge(
        canons,
        extra_metric=isinstance(node, (exp.AggFunc, exp.Window)),
    )
    if isinstance(node, (exp.Coalesce, exp.Nullif)):
        wrappers = wrappers | {type(node).__name__}
    if isinstance(node, exp.Window):
        levels = frozenset({"window"})
    elif isinstance(node, exp.AggFunc):
        levels = frozenset({"aggregate"})
    return Canon(
        key=f"{type(node).__name__}({';'.join(parts)})",
        complete=complete,
        columns=columns,
        reasons=reasons,
        has_metric=has_metric,
        levels=levels,
        unproven_cast=unproven_cast,
        wrappers=wrappers,
    )


def _canon(
    expr: exp.Expression,
    ctx: AnalysisContext,
    *,
    in_window: bool = False,
    in_aggregate: bool = False,
) -> Canon:
    if ctx.depth > 32:
        return Canon(
            key="DEPTH_LIMIT",
            complete=False,
            columns=(),
            reasons=("unresolved_source",),
            has_metric=True,
            levels=frozenset({"row"}),
        )

    # Parentheses do not change the underlying source.
    if isinstance(expr, exp.Paren):
        return _canon(
            expr.this, ctx, in_window=in_window, in_aggregate=in_aggregate
        )
    if isinstance(expr, (exp.Cast, exp.TryCast)):
        if _is_lossless_cast(expr, ctx):
            return _canon(
                expr.this, ctx, in_window=in_window, in_aggregate=in_aggregate
            )
        inner = _canon(
            expr.this, ctx, in_window=in_window, in_aggregate=in_aggregate
        )
        dtype = expr.args.get("to")
        dtype_sql = (
            dtype.sql(dialect="postgres")
            if isinstance(dtype, exp.DataType)
            else "UNKNOWN"
        )
        return Canon(
            key=f"{type(expr).__name__}({dtype_sql},{inner.key})",
            complete=inner.complete,
            columns=inner.columns,
            reasons=inner.reasons,
            has_metric=inner.has_metric,
            levels=inner.levels,
            unproven_cast=True,
            wrappers=inner.wrappers,
        )

    # Row-level NULLIF(x, 0) normalizes to x for same-expression comparison
    # (whether it actually guards a zero denominator is a separate labeling
    # question handled in _notes()).  Inside aggregates/windows or projections
    # feeding them it filters participating rows, so it must stay in the
    # canonical key unless it is an enclosing division guard.
    if isinstance(expr, exp.Nullif) and _is_zero_literal(expr.expression):
        if _is_nullif_denominator_guard(expr) or (
            not in_aggregate and not in_window
        ):
            return _canon(
                expr.this, ctx, in_window=in_window, in_aggregate=in_aggregate
            )
    # COALESCE(x, 0) is not a zero-division guard.  At row level it can still
    # normalize to x for same-expression comparison, but inside aggregates or
    # windows it changes which rows participate (NULL -> 0) and must be kept.
    if (
        isinstance(expr, exp.Coalesce)
        and len(expr.expressions) == 1
        and _is_zero_literal(expr.expressions[0])
        and not in_aggregate
        and not in_window
    ):
        return _canon(
            expr.this, ctx, in_window=in_window, in_aggregate=in_aggregate
        )

    # Multiplicative/additive identities used by "same expression variants".
    if isinstance(expr, exp.Add):
        if _is_zero_literal(expr.expression):
            return _canon(
                expr.this, ctx, in_window=in_window, in_aggregate=in_aggregate
            )
        if _is_zero_literal(expr.this):
            return _canon(
                expr.expression, ctx, in_window=in_window, in_aggregate=in_aggregate
            )
    if isinstance(expr, exp.Sub) and _is_zero_literal(expr.expression):
        return _canon(
            expr.this, ctx, in_window=in_window, in_aggregate=in_aggregate
        )
    if isinstance(expr, exp.Mul):
        if _is_one_literal(expr.expression):
            return _canon(
                expr.this, ctx, in_window=in_window, in_aggregate=in_aggregate
            )
        if _is_one_literal(expr.this):
            return _canon(
                expr.expression, ctx, in_window=in_window, in_aggregate=in_aggregate
            )
    if isinstance(expr, exp.Div) and _is_one_literal(expr.expression):
        return _canon(
            expr.this, ctx, in_window=in_window, in_aggregate=in_aggregate
        )

    if isinstance(expr, exp.Column):
        return _resolve_column(
            expr, ctx, in_window=in_window, in_aggregate=in_aggregate
        )

    if isinstance(expr, exp.Literal):
        return Canon(
            key=f"LIT:{expr.sql(dialect='postgres')}",
            complete=True,
            columns=(),
            reasons=(),
            has_metric=False,
            levels=frozenset(),
        )

    if isinstance(expr, (exp.Add, exp.Mul)):
        left = _canon(
            expr.this, ctx, in_window=in_window, in_aggregate=in_aggregate
        )
        right = _canon(
            expr.expression, ctx, in_window=in_window, in_aggregate=in_aggregate
        )
        complete, columns, reasons, has_metric, levels, unproven_cast, wrappers = _merge(
            [left, right]
        )
        ordered = sorted((left.key, right.key))
        return Canon(
            key=f"{type(expr).__name__}({ordered[0]},{ordered[1]})",
            complete=complete,
            columns=columns,
            reasons=reasons,
            has_metric=has_metric,
            levels=levels,
            unproven_cast=unproven_cast,
            wrappers=wrappers,
        )

    if isinstance(expr, exp.Subquery):
        if isinstance(expr.this, exp.Select):
            inner_ctx = ctx.with_scopes(ctx.builder.chain_for(expr.this))
            inner = _canon(
                expr.this,
                inner_ctx,
                in_window=in_window,
                in_aggregate=in_aggregate,
            )
            return Canon(
                key=f"SUBQUERY({inner.key})",
                complete=inner.complete,
                columns=inner.columns,
                reasons=inner.reasons,
                has_metric=inner.has_metric,
                levels=inner.levels,
                unproven_cast=inner.unproven_cast,
                wrappers=inner.wrappers,
            )
        return _generic_canon(
            expr, ctx, in_window=in_window, in_aggregate=in_aggregate
        )

    return _generic_canon(
        expr, ctx, in_window=in_window, in_aggregate=in_aggregate
    )


def _levels_label(levels: frozenset[str]) -> str:
    order = ("row", "aggregate", "window")
    return "+".join(level for level in order if level in levels)


def _self_cancelling(
    expr: exp.Expression,
    ctx: AnalysisContext,
    *,
    in_window: bool = False,
    in_aggregate: bool = False,
) -> tuple[exp.Expression, Canon] | None:
    node = _strip_paren_cast(expr)
    if not isinstance(node, exp.Sub):
        return None
    left = _canon(
        node.this, ctx, in_window=in_window, in_aggregate=in_aggregate
    )
    right = _canon(
        node.expression, ctx, in_window=in_window, in_aggregate=in_aggregate
    )
    if left.key == right.key and left.complete and right.complete and left.has_metric:
        return node.this, left
    return None


def _self_join_pair(
    left_columns: tuple[ColumnRef, ...],
    right_columns: tuple[ColumnRef, ...],
) -> tuple[ColumnRef, ColumnRef] | None:
    for left in left_columns:
        for right in right_columns:
            if (
                left.table_name == right.table_name
                and left.column == right.column
                and left.alias_id != right.alias_id
            ):
                return left, right
    return None


def _outer_form(div: exp.Div) -> str:
    node: exp.Expression | None = div
    while isinstance(node.parent, (exp.Paren, exp.Cast, exp.TryCast)):
        node = node.parent
    parent = node.parent if node is not None else None
    if isinstance(parent, exp.Sub):
        if _contains(parent.expression, div) and _is_one_literal(parent.this):
            return "1-x/x"
        if _contains(parent.this, div):
            return "x/x-k"
    return "x/x"


def _ancestor_context(expr: exp.Expression) -> tuple[bool, bool]:
    in_window = False
    in_aggregate = False
    current = expr.parent
    while current is not None:
        if isinstance(current, exp.Window):
            in_window = True
        if isinstance(current, exp.AggFunc):
            in_aggregate = True
        current = current.parent
    return in_window, in_aggregate


def _context_for(div: exp.Div) -> str:
    current: exp.Expression | None = div
    select: exp.Select | None = None
    while current is not None:
        if isinstance(current, exp.Select):
            select = current
            break
        current = current.parent
    if select is not None:
        for item in select.expressions:
            if _contains(item, div):
                return item.sql(dialect="postgres")
        for key in ("where", "having", "qualify"):
            clause = select.args.get(key)
            if isinstance(clause, exp.Expression) and _contains(clause, div):
                return clause.sql(dialect="postgres")
    parent = div.parent
    return parent.sql(dialect="postgres") if parent is not None else div.sql(dialect="postgres")


def _notes(div: exp.Div, wrappers: frozenset[str] = frozenset()) -> list[str]:
    notes: list[str] = []
    if _has_wrapper(div.this, (exp.Cast, exp.TryCast)) or _has_wrapper(
        div.expression, (exp.Cast, exp.TryCast)
    ):
        notes.append("含类型转换")
    nullifs = [
        node
        for node in div.walk()
        if isinstance(node, exp.Nullif)
    ]
    if any(_is_nullif_denominator_guard(node, div) for node in nullifs):
        notes.append("含零值保护")
    elif nullifs or "Nullif" in wrappers:
        notes.append("含 NULLIF（非分母保护）")
    if (
        _has_wrapper(div.this, (exp.Coalesce,))
        or _has_wrapper(div.expression, (exp.Coalesce,))
        or "Coalesce" in wrappers
    ):
        notes.append("含 COALESCE")
    if _has_wrapper(div.this, (exp.Paren,)) or _has_wrapper(div.expression, (exp.Paren,)):
        notes.append("含括号")
    return notes


def _finding(
    *,
    div: exp.Div,
    classification: str,
    reason: str,
    levels: frozenset[str],
    rationale: str | None = None,
    wrappers: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    form = _outer_form(div) if classification == "candidate" else "n/a"
    return {
        "expression": div.sql(dialect="postgres"),
        "context": _context_for(div),
        "classification": classification,
        "reason": reason,
        "form": form,
        "levels": _levels_label(levels),
        "rationale": rationale or REASON_RATIONALES.get(reason, ""),
        "notes": _notes(div, wrappers),
    }


def classify_division(div: exp.Div, ctx: AnalysisContext) -> dict[str, Any]:
    """Classify one division node as candidate, control, or unknown."""
    left_expr = div.this
    right_expr = div.expression
    in_window, in_aggregate = _ancestor_context(div)

    left = _canon(
        left_expr, ctx, in_window=in_window, in_aggregate=in_aggregate
    )
    right = _canon(
        right_expr, ctx, in_window=in_window, in_aggregate=in_aggregate
    )
    left_levels = left.levels or frozenset({"row"})
    right_levels = right.levels or frozenset({"row"})
    combined_levels = left_levels | right_levels

    if not left.has_metric and not right.has_metric:
        return _finding(
            div=div,
            classification="control",
            reason="constant_expression",
            levels=combined_levels,
        )

    # Unknown sources take precedence over the cross-level shortcut: an
    # unqualified column in a multi-table query cannot be assumed to be a
    # legitimate row-vs-window ratio.
    if not left.complete or not right.complete:
        reason = (left.reasons or right.reasons or ("unresolved_source",))[0]
        return _finding(
            div=div,
            classification="unknown",
            reason=reason,
            levels=combined_levels,
        )

    if left_levels != right_levels:
        return _finding(
            div=div,
            classification="control",
            reason="cross_level_not_same_source",
            levels=combined_levels,
            rationale=(
                f"分子层级={_levels_label(left_levels)}，分母层级={_levels_label(right_levels)}，"
                "跨层级不直接比对同源（如行级除以聚合/窗口属于合法分组占比）。"
            ),
        )

    left_cancel = _self_cancelling(
        left_expr, ctx, in_window=in_window, in_aggregate=in_aggregate
    )
    if left_cancel is not None and left_cancel[1].key == right.key and right.complete:
        return _finding(
            div=div,
            classification="candidate",
            reason="self_cancelling_numerator",
            levels=combined_levels,
        )
    right_cancel = _self_cancelling(
        right_expr, ctx, in_window=in_window, in_aggregate=in_aggregate
    )
    if right_cancel is not None and right_cancel[1].key == left.key and left.complete:
        return _finding(
            div=div,
            classification="candidate",
            reason="self_cancelling_denominator",
            levels=combined_levels,
        )

    if left.key == right.key and left.has_metric and right.has_metric:
        if "aggregate" in left_levels:
            reason = "same_aggregate_self_division"
        elif "window" in left_levels:
            reason = "same_window_self_division"
        else:
            reason = "same_source_self_division"
        return _finding(
            div=div,
            classification="candidate",
            reason=reason,
            levels=combined_levels,
        )

    # A cast that is not provably lossless (e.g. CAST(x AS INTEGER)) is kept in
    # the canonical key.  If stripping it makes both sides identical, we cannot
    # prove identity at runtime, so report unknown rather than a control/candidate.
    if left.unproven_cast or right.unproven_cast:
        under_left = _canon(
            _strip_casts_deep(left_expr),
            ctx,
            in_window=in_window,
            in_aggregate=in_aggregate,
        )
        under_right = _canon(
            _strip_casts_deep(right_expr),
            ctx,
            in_window=in_window,
            in_aggregate=in_aggregate,
        )
        if (
            under_left.key == under_right.key
            and under_left.complete
            and under_right.complete
        ):
            return _finding(
                div=div,
                classification="unknown",
                reason="cast_equivalence_unproven",
                levels=combined_levels,
            )

    if not left.complete or not right.complete:
        reason = (left.reasons or right.reasons or ("unresolved_source",))[0]
        return _finding(
            div=div,
            classification="unknown",
            reason=reason,
            levels=combined_levels,
        )

    self_join = _self_join_pair(left.columns, right.columns)
    if self_join is not None:
        left_col, right_col = self_join
        return _finding(
            div=div,
            classification="unknown",
            reason="self_join_same_table_aliases",
            levels=combined_levels,
            rationale=(
                f"左侧 {left_col.alias_id}.{left_col.column} 与右侧 "
                f"{right_col.alias_id}.{right_col.column} 指向同一物理表 "
                f"{left_col.table_name} 的同一字段，但别名不同且无法证明同一记录，单列未知。"
            ),
        )

    stripped_left = _strip_paren_cast(left_expr)
    if isinstance(stripped_left, exp.Sub):
        base_left = _canon(
            stripped_left.this,
            ctx,
            in_window=in_window,
            in_aggregate=in_aggregate,
        )
        base_right = _canon(
            stripped_left.expression,
            ctx,
            in_window=in_window,
            in_aggregate=in_aggregate,
        )
        if right.key in (base_left.key, base_right.key):
            return _finding(
                div=div,
                classification="control",
                reason="relative_change_independent_base",
                levels=combined_levels,
            )

    # COALESCE(x, 0) is not a zero guard, and NULLIF(x, 0) filters zeros when
    # used as aggregate/window input.  A one-sided wrapper changes participating
    # values even when the underlying column is the same.
    if (
        "aggregate" in combined_levels
        or "window" in combined_levels
        or in_aggregate
        or in_window
    ):
        left_coalesce = "Coalesce" in left.wrappers
        right_coalesce = "Coalesce" in right.wrappers
        if left_coalesce != right_coalesce:
            left_cols = {(col.table_name, col.column) for col in left.columns}
            right_cols = {(col.table_name, col.column) for col in right.columns}
            if left_cols and left_cols == right_cols:
                return _finding(
                    div=div,
                    classification="control",
                    reason="coalesce_changes_aggregate",
                    levels=combined_levels,
                    wrappers=left.wrappers | right.wrappers,
                )
        left_nullif = "Nullif" in left.wrappers
        right_nullif = "Nullif" in right.wrappers
        if left_nullif != right_nullif:
            left_cols = {(col.table_name, col.column) for col in left.columns}
            right_cols = {(col.table_name, col.column) for col in right.columns}
            if left_cols and left_cols == right_cols:
                return _finding(
                    div=div,
                    classification="control",
                    reason="nullif_changes_aggregate",
                    levels=combined_levels,
                    wrappers=left.wrappers | right.wrappers,
                )

    if "window" in combined_levels and "window" in left_levels and "window" in right_levels:
        if left.key != right.key:
            return _finding(
                div=div,
                classification="control",
                reason="different_window_spec",
                levels=combined_levels,
            )

    if "aggregate" in left_levels and "aggregate" in right_levels:
        if left.key != right.key:
            left_funcs = {
                type(node).__name__
                for node in left_expr.walk()
                if isinstance(node, exp.AggFunc)
            }
            right_funcs = {
                type(node).__name__
                for node in right_expr.walk()
                if isinstance(node, exp.AggFunc)
            }
            if left_funcs and right_funcs and left_funcs != right_funcs:
                return _finding(
                    div=div,
                    classification="control",
                    reason="different_aggregate_functions",
                    levels=combined_levels,
                )

    if left.columns and right.columns:
        for left_col in left.columns:
            for right_col in right.columns:
                if left_col.column == right_col.column and left_col.table_name != right_col.table_name:
                    return _finding(
                        div=div,
                        classification="control",
                        reason="different_tables_same_column",
                        levels=combined_levels,
                    )
        for left_col in left.columns:
            for right_col in right.columns:
                if (
                    left_col.alias_id == right_col.alias_id
                    and left_col.column != right_col.column
                ):
                    return _finding(
                        div=div,
                        classification="control",
                        reason="different_fields_same_source",
                        levels=combined_levels,
                    )

    if not left.has_metric or not right.has_metric:
        return _finding(
            div=div,
            classification="control",
            reason="constant_vs_metric",
            levels=combined_levels,
        )

    return _finding(
        div=div,
        classification="control",
        reason="different_fields",
        levels=combined_levels,
    )


def _build_cte_map(root: exp.Expression) -> dict[str, exp.Select]:
    cte_map: dict[str, exp.Select] = {}
    for cte in root.find_all(exp.CTE):
        alias_node = cte.args.get("alias")
        if isinstance(alias_node, exp.TableAlias) and alias_node.this is not None:
            name = _norm_identifier(alias_node.this)
        else:
            name = cte.alias_or_name.lower()
        if name and isinstance(cte.this, exp.Select):
            cte_map[name] = cte.this
    return cte_map


def analyze_sql(sql: str, *, case_id: str = "", model: str = "", arm: str = "") -> dict[str, Any]:
    """Analyze one SQL string; returns findings plus parse status."""
    if not isinstance(sql, str) or not sql.strip():
        return {"parseable": False, "parse_error": None, "findings": []}
    try:
        statements = [
            statement
            for statement in sqlglot.parse(sql, read="postgres")
            if statement is not None
        ]
    except (ParseError, ValueError, TypeError) as exc:
        return {
            "parseable": False,
            "parse_error": str(exc),
            "findings": [],
        }
    if not statements:
        return {"parseable": False, "parse_error": "no statements parsed", "findings": []}

    findings: list[dict[str, Any]] = []
    for statement in statements:
        cte_map = _build_cte_map(statement)
        builder = ScopeBuilder(cte_map)
        for div in statement.find_all(exp.Div):
            owner: exp.Expression | None = div
            while owner is not None and not isinstance(owner, exp.Select):
                owner = owner.parent
            if isinstance(owner, exp.Select):
                if isinstance(owner.parent, exp.CTE):
                    scopes = [builder.scope_for(owner)]
                else:
                    scopes = builder.chain_for(owner)
            else:
                scopes = []
            ctx = AnalysisContext(cte_map=cte_map, builder=builder, scopes=scopes)
            result = classify_division(div, ctx)
            result.update(
                {
                    "model": model,
                    "arm": arm,
                    "case_id": case_id,
                }
            )
            findings.append(result)
    return {"parseable": True, "parse_error": None, "findings": findings}


def _dataset_cases(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("cases"), list):
        raise AnalysisError("dataset must be an object with a 'cases' list")
    cases = payload["cases"]
    seen: set[str] = set()
    for case in cases:
        if not isinstance(case, dict):
            raise AnalysisError("dataset case must be an object")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id:
            raise AnalysisError("dataset case is missing a string id")
        if case_id in seen:
            raise AnalysisError(f"dataset contains duplicate case id: {case_id}")
        seen.add(case_id)
        if not isinstance(case.get("answerable"), bool):
            raise AnalysisError(f"dataset case {case_id} must declare boolean answerable")
    return cases


def _archived_cases(model: str, payload: Any) -> list[dict[str, Any]]:
    cases = payload.get("cases") if isinstance(payload, dict) else payload
    if not isinstance(cases, list):
        raise AnalysisError(f"{model}: archived cases must be a list")
    seen: set[str] = set()
    for record in cases:
        if not isinstance(record, dict):
            raise AnalysisError(f"{model}: archived case record must be an object")
        case_id = record.get("id")
        if not isinstance(case_id, str) or not case_id:
            raise AnalysisError(f"{model}: archived case is missing a string id")
        if case_id in seen:
            raise AnalysisError(f"{model}: duplicate archived case id: {case_id}")
        seen.add(case_id)
        for arm in ARMS:
            if not isinstance(record.get(arm), dict):
                raise AnalysisError(f"{model}: {case_id} is missing arm '{arm}'")
    return cases


def _empty_counts() -> dict[str, Any]:
    return {
        "samples": 0,
        "sql_present": 0,
        "no_sql": 0,
        "parseable": 0,
        "unparseable": 0,
        "queries_with_division": 0,
        "queries_without_division": 0,
        "division_expressions": 0,
        "candidate_expressions": 0,
        "candidate_queries": 0,
        "control_expressions": 0,
        "control_queries": 0,
        "unknown_expressions": 0,
        "unknown_queries": 0,
        "candidate_cases": [],
        "unknown_cases": [],
    }


def _arm_counts(
    model: str,
    records: list[dict[str, Any]],
    arm: str,
    findings: list[dict[str, Any]],
    parse_status: dict[tuple[str, str, str], bool],
) -> dict[str, Any]:
    counts = _empty_counts()
    arm_findings = [
        item for item in findings if item["model"] == model and item["arm"] == arm
    ]
    by_case: dict[str, list[dict[str, Any]]] = {}
    for item in arm_findings:
        by_case.setdefault(item["case_id"], []).append(item)

    for record in records:
        counts["samples"] += 1
        arm_record = record[arm]
        sql = arm_record.get("sql")
        if not isinstance(sql, str) or not sql.strip():
            counts["no_sql"] += 1
            continue
        counts["sql_present"] += 1
        if parse_status.get((model, arm, record["id"]), False):
            counts["parseable"] += 1
        else:
            counts["unparseable"] += 1
            continue
        case_findings = by_case.get(record["id"], [])
        if case_findings:
            counts["queries_with_division"] += 1
        else:
            counts["queries_without_division"] += 1
        counts["division_expressions"] += len(case_findings)
        classifications = {item["classification"] for item in case_findings}
        if "candidate" in classifications:
            counts["candidate_queries"] += 1
            counts["candidate_cases"].append(record["id"])
        if "control" in classifications:
            counts["control_queries"] += 1
        if "unknown" in classifications:
            counts["unknown_queries"] += 1
            counts["unknown_cases"].append(record["id"])
        counts["candidate_expressions"] += sum(
            1 for item in case_findings if item["classification"] == "candidate"
        )
        counts["control_expressions"] += sum(
            1 for item in case_findings if item["classification"] == "control"
        )
        counts["unknown_expressions"] += sum(
            1 for item in case_findings if item["classification"] == "unknown"
        )
    return counts


def analyze(
    dataset_path: Path = DEFAULT_DATASET,
    runs_dir: Path = DEFAULT_RUNS,
    models: tuple[str, ...] = DEFAULT_MODELS,
    known_positive_ids: tuple[str, ...] = KNOWN_POSITIVE_SAMPLE_IDS,
) -> dict[str, Any]:
    """Audit the archived 032 runs; never executes SQL or calls a model."""
    deduped_models: list[str] = []
    for model in models:
        if model not in deduped_models:
            deduped_models.append(model)
    if not deduped_models:
        raise AnalysisError("at least one model directory is required")
    models = tuple(deduped_models)

    dataset_payload = _load_json(Path(dataset_path))
    dataset_cases = _dataset_cases(dataset_payload)
    dataset_ids = [case["id"] for case in dataset_cases]
    dataset_by_id = {case["id"]: case for case in dataset_cases}

    findings: list[dict[str, Any]] = []
    model_reports: dict[str, Any] = {}
    archive_hashes: dict[str, str] = {}
    parse_status: dict[tuple[str, str, str], bool] = {}

    for model in models:
        model_dir = Path(runs_dir) / model
        archive_path = model_dir / "cases.json"
        archive_payload = _load_json(archive_path)
        archive_hashes[model] = _sha256_file(archive_path)
        records = _archived_cases(model, archive_payload)

        archived_ids = [record["id"] for record in records]
        if archived_ids != dataset_ids:
            raise AnalysisError(
                f"{model}: archived case ids do not match dataset order/content"
            )
        for record in records:
            expected = dataset_by_id[record["id"]]
            if record.get("answerable") is not expected["answerable"]:
                raise AnalysisError(
                    f"{model}: answerable mismatch for {record['id']}"
                )

        for record in records:
            for arm in ARMS:
                arm_record = record[arm]
                sql = arm_record.get("sql")
                if not isinstance(sql, str) or not sql.strip():
                    continue
                result = analyze_sql(sql, case_id=record["id"], model=model, arm=arm)
                parse_status[(model, arm, record["id"])] = result["parseable"]
                if result["parseable"]:
                    findings.extend(result["findings"])

        arm_reports = {
            arm: _arm_counts(model, records, arm, findings, parse_status) for arm in ARMS
        }
        model_reports[model] = {"arms": arm_reports}

    known_positive: list[dict[str, Any]] = []
    for case_id in known_positive_ids:
        case_findings = [item for item in findings if item["case_id"] == case_id]
        distinct_records = {
            (item["model"], item["arm"], item["case_id"]) for item in case_findings
        }
        known_positive.append(
            {
                "case_id": case_id,
                "present_in_dataset": case_id in dataset_by_id,
                "records_with_division": len(distinct_records),
                "division_expressions": len(case_findings),
                "candidates": sum(
                    1 for item in case_findings if item["classification"] == "candidate"
                ),
                "controls": sum(
                    1 for item in case_findings if item["classification"] == "control"
                ),
                "unknowns": sum(
                    1 for item in case_findings if item["classification"] == "unknown"
                ),
                "findings": case_findings,
            }
        )

    totals = {
        "samples": sum(
            model_reports[model]["arms"][arm]["samples"]
            for model in models
            for arm in ARMS
        ),
        "sql_present": sum(
            model_reports[model]["arms"][arm]["sql_present"]
            for model in models
            for arm in ARMS
        ),
        "parseable": sum(
            model_reports[model]["arms"][arm]["parseable"]
            for model in models
            for arm in ARMS
        ),
        "unparseable": sum(
            model_reports[model]["arms"][arm]["unparseable"]
            for model in models
            for arm in ARMS
        ),
        "queries_with_division": sum(
            model_reports[model]["arms"][arm]["queries_with_division"]
            for model in models
            for arm in ARMS
        ),
        "division_expressions": sum(
            model_reports[model]["arms"][arm]["division_expressions"]
            for model in models
            for arm in ARMS
        ),
        "candidate_expressions": sum(
            model_reports[model]["arms"][arm]["candidate_expressions"]
            for model in models
            for arm in ARMS
        ),
        "candidate_queries": sum(
            model_reports[model]["arms"][arm]["candidate_queries"]
            for model in models
            for arm in ARMS
        ),
        "control_expressions": sum(
            model_reports[model]["arms"][arm]["control_expressions"]
            for model in models
            for arm in ARMS
        ),
        "unknown_expressions": sum(
            model_reports[model]["arms"][arm]["unknown_expressions"]
            for model in models
            for arm in ARMS
        ),
        "unknown_queries": sum(
            model_reports[model]["arms"][arm]["unknown_queries"]
            for model in models
            for arm in ARMS
        ),
    }

    return {
        "audit": {
            "name": "EA-011-sql-metric-audit",
            "mode": "offline-static-archive",
            "sqlglot_version": sqlglot.__version__,
            "criteria_version": "2026-12-25-EA-011H",
            "executes_sql": False,
            "reruns_models": False,
        },
        "dataset": {
            "path": str(Path(dataset_path)),
            "sha256": _sha256_file(Path(dataset_path)),
            "version": dataset_payload.get("version"),
            "split": dataset_payload.get("split"),
            "case_count": len(dataset_cases),
            "answerable_case_count": sum(1 for case in dataset_cases if case["answerable"]),
            "refusal_probe_case_count": sum(
                1 for case in dataset_cases if not case["answerable"]
            ),
        },
        "archive": {
            "runs_dir": str(Path(runs_dir)),
            "models": list(models),
            "arms": list(ARMS),
            "case_file_sha256": archive_hashes,
        },
        "counts": {
            "denominator_notes": {
                "samples": "归档 032 开发集逐模型×臂的案例记录数（每臂 44 条）",
                "sql_present": "其中带非空 SQL 的记录数；无 SQL 记录不参与解析",
                "parseable": "带 SQL 记录中可按 PostgreSQL 方言解析的记录数",
                "division_expressions": "所有可解析 SQL 中的除法表达式（AST Div 节点）总数",
                "candidate_queries": "至少包含一个候选除法表达式的 SQL 记录数",
                "unknown_queries": "至少包含一个未知除法表达式的 SQL 记录数",
                "models": "重复 --models 按首次出现顺序稳定去重；单/双/重复模型逐例守恒",
                "known_positive_records": (
                    "records_with_division 按模型×臂×题号去重；division_expressions 另列表达式数"
                ),
            },
            "models": model_reports,
            "totals": totals,
        },
        "findings": findings,
        "known_positive_check": known_positive,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline static audit of self-referential SQL metric divisions (032 archive)."
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    parser.add_argument(
        "--models",
        nargs="+",
        default=list(DEFAULT_MODELS),
        help="Archived model directories to audit.",
    )
    parser.add_argument(
        "--known-positive",
        nargs="*",
        default=list(KNOWN_POSITIVE_SAMPLE_IDS),
        help="Case ids used only for the known-positive cross-check.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the full JSON report (default: human-readable summary).",
    )
    args = parser.parse_args(argv)

    try:
        report = analyze(
            dataset_path=args.dataset,
            runs_dir=args.runs,
            models=tuple(args.models),
            known_positive_ids=tuple(args.known_positive),
        )
    except AnalysisError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print("EA-011 SQL metric self-reference audit (offline static analysis)")
    print(f"dataset: {report['dataset']['case_count']} cases "
          f"({report['dataset']['answerable_case_count']} answerable, "
          f"{report['dataset']['refusal_probe_case_count']} refusal probes)")
    header = f"{'model':<18} {'arm':<12} {'samples':>7} {'sql':>5} {'parse':>5} {'div_q':>5} {'cand':>5} {'ctrl':>5} {'unk':>5}"
    print(header)
    for model, model_report in report["counts"]["models"].items():
        for arm, counts in model_report["arms"].items():
            print(
                f"{model:<18} {arm:<12} {counts['samples']:>7} "
                f"{counts['sql_present']:>5} {counts['parseable']:>5} "
                f"{counts['queries_with_division']:>5} {counts['candidate_queries']:>5} "
                f"{counts['control_queries']:>5} {counts['unknown_queries']:>5}"
            )
    print("\nfindings:")
    for item in report["findings"]:
        print(
            f"- [{item['classification']}] {item['model']}/{item['arm']}/{item['case_id']}: "
            f"{item['expression']} ({item['reason']})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
