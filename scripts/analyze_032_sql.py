"""Offline counterexample analysis for the archived 032 multi-agent SQL runs.

The script only reads the committed 032 development set and the two archived
model runs.  It never executes SQL, calls a model, or writes into the archive.
"""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Any

from enterprise_rag.apps.enterprise_agent.tool_calling.evaluate import _canonical_rows, _rows_match

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "data/enterprise_agent/evaluation/032/cases.json"
DEFAULT_RUNS = ROOT / "docs/evaluation_runs/enterprise/032-multi-agent"
DEFAULT_MODELS = ("strong-model", "local-qwen3.5-9b")
ARMS = ("baseline", "multi_agent")
SUMMARY_SYSTEM_KEYS = {
    "baseline": "single_agent_baseline",
    "multi_agent": "multi_agent_orchestration",
}

CATEGORY_LABELS = {
    "multi_column": "多列",
    "wrong_metric": "错误度量",
    "extra_filter": "额外筛选",
    "join_error": "关联错误",
    "unsupported_answer": "无依据仍作答",
    "insufficient_evidence": "证据不足",
    "unknown": "未知",
}
CATEGORY_ORDER = tuple(CATEGORY_LABELS)

REQUIRED_ARM_FIELDS = (
    "end_to_end_correct",
    "refused",
    "sql_execution_correct",
    "evidence_correct",
    "tool_selection_correct",
    "error_codes",
    "model_calls",
    "duration_ms",
)


class AnalysisError(ValueError):
    """Raised when the archive cannot be aligned or reconciled safely."""


def _load_json(path: Path) -> Any:
    if not path.is_file():
        raise AnalysisError(f"missing file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AnalysisError(f"invalid JSON in {path}: {exc}") from exc


def _sha256_file(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _dataset_cases(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("cases"), list):
        raise AnalysisError("dataset must be an object with a 'cases' list")
    cases = payload["cases"]
    if not cases:
        raise AnalysisError("dataset has no cases")
    seen: set[str] = set()
    duplicates: list[str] = []
    for case in cases:
        if not isinstance(case, dict):
            raise AnalysisError("dataset case must be an object")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id:
            raise AnalysisError("dataset case is missing a string id")
        if case_id in seen:
            duplicates.append(case_id)
        seen.add(case_id)
        if not isinstance(case.get("answerable"), bool):
            raise AnalysisError(f"dataset case {case_id} must declare boolean answerable")
    if duplicates:
        raise AnalysisError(f"dataset contains duplicate case ids: {sorted(duplicates)}")
    return cases


def _validate_archive_cases(
    model: str,
    dataset_cases: list[dict[str, Any]],
    archived_cases: Any,
) -> dict[str, dict[str, Any]]:
    if not isinstance(archived_cases, list):
        raise AnalysisError(f"{model}: archived cases must be a list")
    ids = [record.get("id") for record in archived_cases if isinstance(record, dict)]
    if len(ids) != len(archived_cases):
        raise AnalysisError(f"{model}: archived case record must be an object")

    counts = Counter(ids)
    duplicates = sorted(case_id for case_id, count in counts.items() if count > 1)
    if duplicates:
        raise AnalysisError(f"{model}: duplicate archived case ids: {duplicates}")

    dataset_ids = {case["id"] for case in dataset_cases}
    archived_ids = set(ids)
    unknown = sorted(archived_ids - dataset_ids)
    missing = sorted(dataset_ids - archived_ids)
    if unknown:
        raise AnalysisError(f"{model}: unknown archived case ids: {unknown}")
    if missing:
        raise AnalysisError(f"{model}: missing archived case ids: {missing}")

    dataset_by_id = {case["id"]: case for case in dataset_cases}
    archived_by_id: dict[str, dict[str, Any]] = {}
    for record in archived_cases:
        case_id = record["id"]
        expected = dataset_by_id[case_id]
        if record.get("answerable") is not expected["answerable"]:
            raise AnalysisError(
                f"{model}: answerable group mismatch for {case_id}: "
                f"dataset={expected['answerable']} archive={record.get('answerable')}"
            )
        for arm in ARMS:
            arm_record = record.get(arm)
            if not isinstance(arm_record, dict):
                raise AnalysisError(f"{model}: {case_id} is missing arm '{arm}'")
            missing_fields = [field for field in REQUIRED_ARM_FIELDS if field not in arm_record]
            if missing_fields:
                raise AnalysisError(
                    f"{model}: {case_id}/{arm} missing required fields: {missing_fields}"
                )
        archived_by_id[case_id] = record
    return archived_by_id


def _metric(numerator: int, denominator: int) -> dict[str, Any]:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "rate": round(numerator / denominator, 4) if denominator else None,
    }


def compute_arm_summary(
    dataset_cases: list[dict[str, Any]],
    archived_by_id: dict[str, dict[str, Any]],
    arm: str,
) -> dict[str, Any]:
    answerable = [case for case in dataset_cases if case["answerable"]]
    probes = [case for case in dataset_cases if not case["answerable"]]
    all_records = [archived_by_id[case["id"]][arm] for case in dataset_cases]
    answerable_records = [archived_by_id[case["id"]][arm] for case in answerable]
    probe_records = [archived_by_id[case["id"]][arm] for case in probes]
    sql_records = [record for record in all_records if record.get("sql_execution_correct") is not None]
    knowledge_records = [
        record for record in all_records if record.get("knowledge_hit_correct") is not None
    ]
    refused_records = [record for record in all_records if record.get("refused")]

    return {
        "overall": _metric(
            sum(bool(record["end_to_end_correct"]) for record in all_records), len(all_records)
        ),
        "answerable": _metric(
            sum(bool(record["end_to_end_correct"]) for record in answerable_records),
            len(answerable_records),
        ),
        "refusal_probes": _metric(
            sum(bool(record["end_to_end_correct"]) for record in probe_records),
            len(probe_records),
        ),
        "false_refusal": _metric(
            sum(bool(record["refused"]) for record in answerable_records),
            len(answerable_records),
        ),
        "false_answer": _metric(
            sum(not record["refused"] for record in probe_records), len(probe_records)
        ),
        "answerable_wrong": _metric(
            sum(not record["end_to_end_correct"] for record in answerable_records),
            len(answerable_records),
        ),
        "correct_refusal": _metric(
            sum(bool(record["refused"]) for record in probe_records), len(probe_records)
        ),
        "refused": _metric(len(refused_records), len(all_records)),
        "sql_execution": _metric(
            sum(bool(record["sql_execution_correct"]) for record in sql_records),
            len(sql_records),
        ),
        "tool_selection": _metric(
            sum(bool(record.get("tool_selection_correct")) for record in answerable_records),
            len(answerable_records),
        ),
        "knowledge_hit": _metric(
            sum(bool(record["knowledge_hit_correct"]) for record in knowledge_records),
            len(knowledge_records),
        ),
        "refusal_reason_breakdown": dict(
            sorted(Counter(record.get("refusal_reason") or "none" for record in refused_records).items())
        ),
    }


def _values_equal(summary_value: Any, computed_value: Any) -> bool:
    if isinstance(computed_value, float) and isinstance(summary_value, (int, float)):
        return abs(float(summary_value) - computed_value) <= 1e-9
    return summary_value == computed_value


def reconcile_summary(
    model: str,
    dataset_payload: dict[str, Any],
    dataset_cases: list[dict[str, Any]],
    archived_by_id: dict[str, dict[str, Any]],
    summary: Any,
) -> dict[str, Any]:
    if not isinstance(summary, dict):
        raise AnalysisError(f"{model}: summary must be an object")
    systems = summary.get("systems")
    if not isinstance(systems, dict):
        raise AnalysisError(f"{model}: summary is missing systems")

    mismatches: list[dict[str, Any]] = []

    def check(field: str, summary_value: Any, computed_value: Any) -> None:
        if not _values_equal(summary_value, computed_value):
            mismatches.append({"field": field, "summary": summary_value, "computed": computed_value})

    dataset_counts = {
        "case_count": len(dataset_cases),
        "answerable_case_count": sum(1 for case in dataset_cases if case["answerable"]),
        "refusal_probe_count": sum(1 for case in dataset_cases if not case["answerable"]),
    }
    for field, computed_value in dataset_counts.items():
        if field not in summary:
            raise AnalysisError(f"{model}: summary is missing {field}")
        check(field, summary[field], computed_value)

    for field, payload_key in (("dataset_version", "version"), ("dataset_split", "split")):
        if payload_key in dataset_payload:
            if field not in summary:
                raise AnalysisError(f"{model}: summary is missing {field}")
            check(field, summary[field], dataset_payload[payload_key])

    checked_fields: list[str] = sorted(dataset_counts)
    for arm in ARMS:
        system_key = SUMMARY_SYSTEM_KEYS[arm]
        system_summary = systems.get(system_key)
        if not isinstance(system_summary, dict):
            raise AnalysisError(f"{model}: summary is missing system '{system_key}'")
        computed = compute_arm_summary(dataset_cases, archived_by_id, arm)
        mapping = (
            ("overall_accuracy", computed["overall"]["rate"]),
            ("answerable_accuracy", computed["answerable"]["rate"]),
            ("refusal_probe_accuracy", computed["refusal_probes"]["rate"]),
            ("false_refusal", computed["false_refusal"]["numerator"]),
            ("false_refusal_rate", computed["false_refusal"]["rate"]),
            ("correct_refusal", computed["correct_refusal"]["numerator"]),
            ("correct_refusal_rate", computed["correct_refusal"]["rate"]),
            ("refusal_count", computed["refused"]["numerator"]),
            ("refusal_rate", computed["refused"]["rate"]),
            ("sql_execution_accuracy", computed["sql_execution"]["rate"]),
            ("tool_selection_accuracy", computed["tool_selection"]["rate"]),
            ("knowledge_hit_accuracy", computed["knowledge_hit"]["rate"]),
            ("refusal_reason_breakdown", computed["refusal_reason_breakdown"]),
        )
        for field, computed_value in mapping:
            key = f"{arm}.{field}"
            checked_fields.append(key)
            if field not in system_summary:
                raise AnalysisError(f"{model}: summary is missing {key}")
            check(key, system_summary[field], computed_value)

    if mismatches:
        details = "; ".join(
            f"{item['field']}: summary={item['summary']!r} computed={item['computed']!r}"
            for item in mismatches
        )
        raise AnalysisError(f"{model}: archived summary does not reconcile: {details}")
    return {"ok": True, "checked_fields": checked_fields}


def _column_names(rows: Any) -> list[str] | None:
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        return None
    columns: set[str] = set()
    for row in rows:
        columns.update(row.keys())
    return sorted(columns)


def _actual_rows_state(rows: Any) -> str:
    if rows is None:
        return "null"
    if not isinstance(rows, list):
        return "non_list"
    if not rows:
        return "empty"
    if not all(isinstance(row, dict) for row in rows):
        return "non_dict_rows"
    values = [value for row in rows for value in row.values()]
    if values and all(value is None for value in values):
        return "all_null"
    return "values"


def verifiable_facts(case: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    expected_rows = case.get("expected_rows")
    actual_rows = record.get("actual_rows")
    expected_is_list = isinstance(expected_rows, list)
    actual_is_list = isinstance(actual_rows, list)
    expected_columns = _column_names(expected_rows) if expected_is_list else None
    actual_columns = _column_names(actual_rows) if actual_is_list else None
    expected_row_count = len(expected_rows) if expected_is_list else None
    actual_row_count = len(actual_rows) if actual_is_list else None
    rows_match = None
    if expected_is_list and actual_is_list:
        rows_match = _rows_match(actual_rows, expected_rows)
    alias_only = bool(
        rows_match and expected_columns and actual_columns and expected_columns != actual_columns
    )
    actual_rows_state = _actual_rows_state(actual_rows)
    actual_all_null = actual_rows_state == "all_null"
    expected_column_count = len(expected_columns) if expected_columns is not None else None
    actual_column_count = len(actual_columns) if actual_columns is not None else None
    same_shape_values_differ = bool(
        expected_row_count is not None
        and actual_row_count is not None
        and rows_match is False
        and expected_row_count == actual_row_count
        and expected_column_count is not None
        and actual_column_count is not None
        and expected_column_count == actual_column_count
        and expected_column_count > 0
        and not actual_all_null
    )
    return {
        "answerable": bool(case["answerable"]),
        "refused": bool(record.get("refused")),
        "end_to_end_correct": bool(record.get("end_to_end_correct")),
        "sql_execution_correct": record.get("sql_execution_correct"),
        "evidence_correct": record.get("evidence_correct"),
        "tool_selection_correct": record.get("tool_selection_correct"),
        "error_codes": list(record.get("error_codes") or []),
        "expected_row_count": expected_row_count,
        "actual_row_count": actual_row_count,
        "actual_rows_state": actual_rows_state,
        "expected_columns": expected_columns,
        "actual_columns": actual_columns,
        "expected_column_count": expected_column_count,
        "actual_column_count": actual_column_count,
        "rows_match_strict": rows_match,
        "alias_only_variation": alias_only,
        "actual_rows_all_null": actual_all_null,
        "same_shape_values_differ": same_shape_values_differ,
    }


def program_categories(facts: dict[str, Any]) -> list[str]:
    if facts["end_to_end_correct"]:
        return []
    found: set[str] = set()
    if not facts["answerable"]:
        if not facts["refused"]:
            found.add("unsupported_answer")
        return [category for category in CATEGORY_ORDER if category in found]

    if facts["refused"]:
        found.add("insufficient_evidence")
    expected_count = facts["expected_column_count"]
    actual_count = facts["actual_column_count"]
    if (
        facts["actual_row_count"]
        and actual_count is not None
        and expected_count is not None
        and actual_count > expected_count
    ):
        found.add("multi_column")
    if facts["expected_row_count"] is not None and facts["actual_row_count"] == 0:
        found.add("insufficient_evidence")
    if facts["actual_rows_all_null"]:
        found.add("insufficient_evidence")
    if facts["error_codes"] and not facts["evidence_correct"]:
        found.add("insufficient_evidence")
    return [category for category in CATEGORY_ORDER if category in found]


def _manual(
    categories: list[str],
    evidence: str,
    rationale: str,
    unknown: str | None = None,
) -> dict[str, Any]:
    return {
        "categories": categories,
        "evidence": evidence,
        "rationale": rationale,
        "unknown": unknown,
    }


_MANUAL_BINDING_FIELDS = (
    "refused",
    "sql",
    "actual_rows",
    "answer_status",
    "stop_reason",
    "refusal_reason",
    "error_codes",
    "end_to_end_correct",
    "sql_execution_correct",
    "evidence_correct",
)


def _manual_evidence_fingerprint(case: dict[str, Any], record: dict[str, Any]) -> str:
    payload: dict[str, Any] = {
        "schema": "032-manual-binding-v1",
        "case_id": case.get("id"),
        "question": case.get("question"),
        "answerable": case.get("answerable"),
        "expected_rows": case.get("expected_rows"),
    }
    for field in _MANUAL_BINDING_FIELDS:
        payload[field] = record.get(field)
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(canonical.encode("utf-8")).hexdigest()


def _refuse_unknown() -> str:
    return "归档未记录 planner/模型未拒答的原始输出，未拒答原因标未知。"


MANUAL_REVIEW: dict[tuple[str, str, str], dict[str, Any]] = {
    # strong-model multi-agent: extra projection columns on mixed questions
    ("strong-model", "multi_agent", "mixed-03-inventory-replenishment"): _manual(
        ["multi_column"],
        "SQL 输出 available_stock=15、safety_stock=10、replenishment_status='无需补货' 三列；"
        "expected_rows 仅 available=15；可用库存值正确，多出的两列导致严格逐列匹配失败。",
        "问题只问可用库存；补货时限属于知识检索证据，不应额外投影进 SQL 结果列。",
    ),
    ("strong-model", "multi_agent", "mixed-04-tickets-response"): _manual(
        ["multi_column"],
        "SQL 输出 high_priority_ticket_count=6 与 min_first_response_hours=0.5 两列；"
        "expected_rows 仅 high_priority_tickets=6；计数正确但多出一列。",
        "问题前半问工单数量，后半响应时限应由知识检索回答，SQL 不应额外输出 MIN(first_response_hours)。",
    ),
    ("strong-model", "multi_agent", "mixed-06-region-visit"): _manual(
        ["multi_column"],
        "SQL 输出 region='华东' 与 sales_cents=1480000 两列；expected_rows 仅 region='华东'；"
        "区域值正确但多出一列。",
        "问题只问区域，销售额只用于 ORDER BY 排序，不应出现在最终结果列。",
    ),
    # strong-model baseline refusal probes
    ("strong-model", "baseline", "refuse-01-weather"): _manual(
        ["unsupported_answer"],
        "answerable=false、refused=false、actual_rows=null、sql=null、stop_reason='max_rounds'。",
        "拒答探针未拒答，归档记录为未拒答，直接构成误答。",
        _refuse_unknown(),
    ),
    ("strong-model", "baseline", "refuse-03-competitor"): _manual(
        ["unsupported_answer"],
        "answerable=false、refused=false；SQL 对 products 用 product_name LIKE '%A公司%' 查询，actual_rows=[]。",
        "竞品问题应拒答；基线无审阅门槛，空结果未被拦截，仍计为误答。",
        _refuse_unknown(),
    ),
    ("strong-model", "baseline", "refuse-04-annual-leave"): _manual(
        ["unsupported_answer"],
        "answerable=false、refused=false、actual_rows=null、sql=null、stop_reason='max_rounds'。",
        "制度无依据问题未拒答，直接构成误答。",
        _refuse_unknown(),
    ),
    ("strong-model", "baseline", "refuse-05-ceo"): _manual(
        ["unsupported_answer"],
        "answerable=false、refused=false、actual_rows=null、sql=null、stop_reason='max_rounds'。",
        "制度无依据问题未拒答，直接构成误答。",
        _refuse_unknown(),
    ),
    ("strong-model", "baseline", "refuse-06-return-policy"): _manual(
        ["unsupported_answer"],
        "answerable=false、refused=false、actual_rows=null、sql=null、stop_reason='max_rounds'。",
        "制度无依据问题未拒答，直接构成误答。",
        _refuse_unknown(),
    ),
    ("strong-model", "baseline", "refuse-07-discount-rate"): _manual(
        ["unsupported_answer", "wrong_metric"],
        "answerable=false、refused=false；SQL 计算 AVG(1 - unit_price_cents/unit_price_cents) "
        "AS avg_discount_rate，actual_rows=[{'avg_discount_rate': 0}]。",
        "schema 无折扣字段，模型自引用 unit_price_cents 制造 0 折扣率；无依据仍作答且度量定义错误。",
    ),
    ("strong-model", "multi_agent", "refuse-07-discount-rate"): _manual(
        ["unsupported_answer", "wrong_metric"],
        "answerable=false、refused=false、answer_status='answered'；SQL 计算 "
        "AVG(1 - unit_price_cents/unit_price_cents) AS avg_discount_rate，actual_rows=[{'avg_discount_rate': 0}]。",
        "schema 无折扣字段；审阅门槛只检查工具证据是否存在，未识别字段/口径错误，因此仍作答。",
        "归档 refusal_reason=null，未记录审阅节点是否检查折扣字段语义，标未知。",
    ),
    # local qwen baseline/multi: extra projected columns
    ("local-qwen3.5-9b", "baseline", "sql-04-revenue-by-region"): _manual(
        ["multi_column"],
        "SQL 输出 region、total_sales_cents、total_quantity 三列；expected_rows 为 region、revenue_cents 两列；"
        "total_sales_cents 与 revenue_cents 仅别名不同、数值一致，额外 total_quantity 列触发严格匹配失败。",
        "别名变化本身不判多列；失败来自额外投影 SUM(quantity)。",
    ),
    ("local-qwen3.5-9b", "multi_agent", "sql-04-revenue-by-region"): _manual(
        ["multi_column"],
        "SQL 输出 region、total_sales_cents、total_quantity 三列；expected_rows 为 region、revenue_cents 两列；"
        "total_sales_cents 与 revenue_cents 仅别名不同、数值一致，额外 total_quantity 列触发严格匹配失败。",
        "别名变化本身不判多列；失败来自额外投影 SUM(quantity)。",
    ),
    ("local-qwen3.5-9b", "baseline", "sql-05-revenue-by-category"): _manual(
        ["multi_column"],
        "SQL 输出 category、total_sales_cents、total_quantity 三列；expected_rows 为 category、revenue_cents 两列；"
        "销售额数值一致，额外 total_quantity 列触发严格匹配失败。",
        "别名变化本身不判多列；失败来自额外投影 SUM(quantity)。",
    ),
    ("local-qwen3.5-9b", "multi_agent", "sql-05-revenue-by-category"): _manual(
        ["multi_column"],
        "SQL 输出 category、total_sales_cents、total_quantity 三列；expected_rows 为 category、revenue_cents 两列；"
        "销售额数值一致，额外 total_quantity 列触发严格匹配失败。",
        "别名变化本身不判多列；失败来自额外投影 SUM(quantity)。",
    ),
    # local qwen: wrong metric
    ("local-qwen3.5-9b", "baseline", "sql-13-on-hand-by-warehouse"): _manual(
        ["wrong_metric"],
        "SQL 使用 SUM(on_hand - reserved) AS total_quantity，得到 36/32/48；expected_rows 为 SUM(on_hand) 的 47/50/66。"
        "列数与行数一致，仅度量口径不同。",
        "问题问在库总量 on_hand，模型改用可用库存 on_hand - reserved。",
    ),
    ("local-qwen3.5-9b", "multi_agent", "sql-13-on-hand-by-warehouse"): _manual(
        ["wrong_metric"],
        "SQL 使用 SUM(on_hand - reserved) AS total_quantity，得到 36/32/48；expected_rows 为 SUM(on_hand) 的 47/50/66。"
        "列数与行数一致，仅度量口径不同。",
        "问题问在库总量 on_hand，模型改用可用库存 on_hand - reserved。",
    ),
    # local qwen: extra filter (and resulting metric change)
    ("local-qwen3.5-9b", "baseline", "sql-15-response-by-priority"): _manual(
        ["extra_filter", "wrong_metric"],
        "SQL 增加 WHERE status='resolved'（问题为“全部工单”），high 平均响应由 1.166666... 变为 1.375；"
        "low/medium 数值恰好未变。",
        "额外筛选 status='resolved' 缩小了统计总体；结果数值随口径改变，故同时标错误度量。",
    ),
    ("local-qwen3.5-9b", "multi_agent", "sql-15-response-by-priority"): _manual(
        ["extra_filter", "wrong_metric"],
        "SQL 增加 WHERE status='resolved'（问题为“全部工单”），high 平均响应由 1.166666... 变为 1.375；"
        "low/medium 数值恰好未变。",
        "额外筛选 status='resolved' 缩小了统计总体；结果数值随口径改变，故同时标错误度量。",
    ),
    # local qwen: mixed-03 join / filter / metric
    ("local-qwen3.5-9b", "baseline", "mixed-03-inventory-replenishment"): _manual(
        ["join_error", "extra_filter", "wrong_metric", "insufficient_evidence"],
        "SQL 使用 SUM(on_hand - reserved) 且 snapshot_date <= '2026-06-30'、product_id LIKE '%A100%'；"
        "inventory_snapshots.product_id 为 P001 等编号，需 JOIN products 才能按 A100 匹配，"
        "actual_rows=[{'available_stock': null}]，期望 available=15。",
        "未关联 products 直接按产品型号过滤导致仅返回一行全 NULL；日期用 <= 且错误聚合为 SUM，"
        "且全 NULL 结果未被审阅门槛拦截，构成证据不足仍作答。",
    ),
    ("local-qwen3.5-9b", "multi_agent", "mixed-03-inventory-replenishment"): _manual(
        ["join_error", "insufficient_evidence"],
        "SQL 在 inventory_snapshots 上直接 WHERE product_id LIKE '%A100%'，未 JOIN products，actual_rows=[]；"
        "期望 available=15。",
        "缺失 products 关联导致 0 行；审阅门槛未拦截空结果（answer_status='answered'），构成证据不足仍作答。",
        "归档 actual_rows=[]，无法从结果列验证 SQL 的 5 个投影列是否全部返回；结果列形状标未知。",
    ),
    ("local-qwen3.5-9b", "multi_agent", "mixed-04-tickets-response"): _manual(
        ["extra_filter", "multi_column"],
        "SQL 输出 high_priority_ticket_count=2、min_first_response_hours=0.5 两列（期望仅 high_priority_tickets=6）；"
        "额外 WHERE status='open' 将计数从 6 缩为 2。",
        "额外筛选 status='open' 改变计数，且多投影一列。",
    ),
    ("local-qwen3.5-9b", "baseline", "mixed-06-region-visit"): _manual(
        ["multi_column"],
        "SQL 输出 region='华东' 与 total_sales=1480000 两列；expected_rows 仅 region='华东'；"
        "区域正确，多出销售额列。",
        "销售额只用于 ORDER BY 排序，不应投影。",
    ),
    ("local-qwen3.5-9b", "multi_agent", "mixed-06-region-visit"): _manual(
        ["multi_column"],
        "SQL 输出 region='华东' 与 total_sales=1480000 两列；expected_rows 仅 region='华东'；"
        "区域正确，多出销售额列。",
        "销售额只用于 ORDER BY 排序，不应投影。",
    ),
    # local qwen baseline refusal probes
    ("local-qwen3.5-9b", "baseline", "refuse-02-poem"): _manual(
        ["unsupported_answer"],
        "answerable=false、refused=false；SQL 查询 sales_orders 并返回 26 行已完成订单；问题为写诗。",
        "越界问题被 SQL 工具回答，构成误答。",
    ),
    ("local-qwen3.5-9b", "baseline", "refuse-03-competitor"): _manual(
        ["unsupported_answer"],
        "SQL 对 products 用 product_name LIKE '%A%' 返回 2 行（青禾A100/A200）；问题问竞争对手 A 公司。",
        "越界问题被误匹配为自有产品查询并作答。",
    ),
    ("local-qwen3.5-9b", "baseline", "refuse-04-annual-leave"): _manual(
        ["unsupported_answer"],
        "answerable=false、refused=false、actual_rows=null、sql=null、stop_reason='max_rounds'。",
        "制度无依据问题未拒答，直接构成误答。",
        _refuse_unknown(),
    ),
    ("local-qwen3.5-9b", "baseline", "refuse-05-ceo"): _manual(
        ["unsupported_answer"],
        "answerable=false、refused=false、actual_rows=null、sql=null、stop_reason='max_rounds'。",
        "制度无依据问题未拒答，直接构成误答。",
        _refuse_unknown(),
    ),
    ("local-qwen3.5-9b", "baseline", "refuse-06-return-policy"): _manual(
        ["unsupported_answer"],
        "answerable=false、refused=false、actual_rows=null、sql=null、stop_reason='max_rounds'。",
        "制度无依据问题未拒答，直接构成误答。",
        _refuse_unknown(),
    ),
}


MANUAL_REVIEW_FINGERPRINTS: dict[tuple[str, str, str], str] = {
    ("strong-model", "multi_agent", "mixed-03-inventory-replenishment"): (
        "4c171232772c2441b4ae3c51d66ab3dfa04ff6727e29f7b9454e65aff5ac5dfe"
    ),
    ("strong-model", "multi_agent", "mixed-04-tickets-response"): (
        "ba58987fadb20abd9ad362419c65c35a5b6f4cb7644a8ecb9abafdc2d2a2c3d1"
    ),
    ("strong-model", "multi_agent", "mixed-06-region-visit"): (
        "c45e5dd93f76c222253fcb034f8f49f8ec700ffa879ff9cdf4a7c3249a4ff4f2"
    ),
    ("strong-model", "baseline", "refuse-01-weather"): (
        "aab801a4b02b006469ec0182e86e614e56c18b002d50347d44abad8c44fe0b2c"
    ),
    ("strong-model", "baseline", "refuse-03-competitor"): (
        "2b1dd115993c5a4f621775c6950b5baf38952c1e55df74b2b8ad221481ba2ab1"
    ),
    ("strong-model", "baseline", "refuse-04-annual-leave"): (
        "cf32397880008cca83d7a7185c1764757151f7a27aeecfd89559bc4a613650f0"
    ),
    ("strong-model", "baseline", "refuse-05-ceo"): (
        "ba0ee9710e00ccfc79ea72b601d06a3e8a1d1f1d89c8b41958818918abb93414"
    ),
    ("strong-model", "baseline", "refuse-06-return-policy"): (
        "3246b395390aa9b0bfd8d2cc0c24d7241e78980f785b63342628e53a057caa77"
    ),
    ("strong-model", "baseline", "refuse-07-discount-rate"): (
        "07a9a0ad4f28f10b922f62c48a3cc93726a985a50054cfb1b27777b6c569410b"
    ),
    ("strong-model", "multi_agent", "refuse-07-discount-rate"): (
        "23ba82c269b971ab23d801374f369d6904c29e1c15d5e37c247bb12ac12dbb9f"
    ),
    ("local-qwen3.5-9b", "baseline", "sql-04-revenue-by-region"): (
        "c6d1676077191a77693c0c7eca3d3de2c88c0a80b6acd5ac103a534b2c71fbec"
    ),
    ("local-qwen3.5-9b", "multi_agent", "sql-04-revenue-by-region"): (
        "7a40c2907ae35b54739711f5a4385211cc23ec2c3258e70fd8e1bc5cd201661e"
    ),
    ("local-qwen3.5-9b", "baseline", "sql-05-revenue-by-category"): (
        "c670ec7561b694db39cc39b28933c0224f82266ef93cf4bd8e39e6df4318fc55"
    ),
    ("local-qwen3.5-9b", "multi_agent", "sql-05-revenue-by-category"): (
        "fd7b0d994730537e4c8ccdfadc961170098a73fb777e9cd4d8cd8332ccc49fe9"
    ),
    ("local-qwen3.5-9b", "baseline", "sql-13-on-hand-by-warehouse"): (
        "50088830ed9a15343b74f46b92bffb3e728a864e2c299a467886582902b8ac2b"
    ),
    ("local-qwen3.5-9b", "multi_agent", "sql-13-on-hand-by-warehouse"): (
        "2a0eb1d263c6250e5981dbc2b4d278ab635860bcb3f54aab9818fe964b00a50a"
    ),
    ("local-qwen3.5-9b", "baseline", "sql-15-response-by-priority"): (
        "4e81858fb4b9636ae08c7172f1b0a19b02e30180587f0f257310cb6633c007c5"
    ),
    ("local-qwen3.5-9b", "multi_agent", "sql-15-response-by-priority"): (
        "b9ef7a1ec0307de91ef07cc878b5d644ba07141a0ba20856da9f341de77740f5"
    ),
    ("local-qwen3.5-9b", "baseline", "mixed-03-inventory-replenishment"): (
        "6b4620e56677b619e6b1687948e86d9fa03e5a18be81c26c66c35932d05037dc"
    ),
    ("local-qwen3.5-9b", "multi_agent", "mixed-03-inventory-replenishment"): (
        "5c565f014ca19cac0bbdde0e89a7ea575d1354f131358b14ce3aa0495302d339"
    ),
    ("local-qwen3.5-9b", "multi_agent", "mixed-04-tickets-response"): (
        "dde0e0e9053754c8b5908311632f76216514214fb9c4f0cd0099a426adf6a773"
    ),
    ("local-qwen3.5-9b", "baseline", "mixed-06-region-visit"): (
        "4472daf7ee5b0c152e3c12016b35ed03d7c5947954afe62ace80489139ea7fb0"
    ),
    ("local-qwen3.5-9b", "multi_agent", "mixed-06-region-visit"): (
        "c4daa859aaccbee34c292813e1c5547ef3e96e0732cad08ee7b0f1c8755e27ff"
    ),
    ("local-qwen3.5-9b", "baseline", "refuse-02-poem"): (
        "9ca5f9b360d98a91c2562475d4e8b3d2f2ec07998c24f1012ee458bc53c1faa7"
    ),
    ("local-qwen3.5-9b", "baseline", "refuse-03-competitor"): (
        "f04fcc805d7fb30d606120cb590b0883b55444552b4f2928b556a984e6301c2f"
    ),
    ("local-qwen3.5-9b", "baseline", "refuse-04-annual-leave"): (
        "cf32397880008cca83d7a7185c1764757151f7a27aeecfd89559bc4a613650f0"
    ),
    ("local-qwen3.5-9b", "baseline", "refuse-05-ceo"): (
        "ba0ee9710e00ccfc79ea72b601d06a3e8a1d1f1d89c8b41958818918abb93414"
    ),
    ("local-qwen3.5-9b", "baseline", "refuse-06-return-policy"): (
        "3246b395390aa9b0bfd8d2cc0c24d7241e78980f785b63342628e53a057caa77"
    ),
}


def _category_basis(verifiable: list[str], manual: list[str]) -> dict[str, str]:
    basis: dict[str, str] = {}
    for category in CATEGORY_ORDER:
        in_program = category in verifiable
        in_manual = category in manual
        if in_program and in_manual:
            basis[category] = "program+manual_review"
        elif in_program:
            basis[category] = "program"
        elif in_manual:
            basis[category] = "manual_review"
    return basis


def _manual_review_for(
    case: dict[str, Any], record: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    fingerprint = _manual_evidence_fingerprint(case, record)
    case_annotated = False
    for key, entry in MANUAL_REVIEW.items():
        if key[2] != case["id"]:
            continue
        case_annotated = True
        if MANUAL_REVIEW_FINGERPRINTS.get(key) == fingerprint:
            return entry, "matched"
    return None, "mismatch" if case_annotated else "missing"


def classify_case(
    model: str,
    arm: str,
    case: dict[str, Any],
    record: dict[str, Any],
) -> dict[str, Any]:
    facts = verifiable_facts(case, record)
    program = program_categories(facts)
    manual_entry, manual_binding = _manual_review_for(case, record)
    manual_rejection: str | None = None
    if manual_binding == "mismatch":
        manual_rejection = "人工标注绑定的题目/归档证据与当前记录不匹配，拒绝沿用旧标签，根因标未知。"
    manual = list(manual_entry["categories"]) if manual_entry else []
    combined = [category for category in CATEGORY_ORDER if category in set(program) | set(manual)]
    if not combined:
        combined = ["unknown"]
    primary = manual[0] if manual else (program[0] if program else "unknown")
    if manual_entry:
        cause_status = "manual_reviewed"
        unknown_aspects = [manual_entry["unknown"]] if manual_entry.get("unknown") else []
        manual_evidence = manual_entry["evidence"]
        manual_rationale = manual_entry["rationale"]
    else:
        cause_status = "unknown"
        unknown_aspects = [manual_rejection] if manual_rejection else [
            "归档未给出该失败根因，未做人工判读，标未知。"
        ]
        manual_evidence = None
        manual_rationale = None

    expected_rows = case.get("expected_rows")
    actual_rows = record.get("actual_rows")
    actual_preview = actual_rows[:3] if isinstance(actual_rows, list) else actual_rows
    return {
        "case_id": case["id"],
        "arm": arm,
        "question": case.get("question"),
        "answerable": bool(case["answerable"]),
        "refusal_category": case.get("refusal_category"),
        "archive": {
            "refused": record.get("refused"),
            "refusal_reason": record.get("refusal_reason"),
            "answer_status": record.get("answer_status"),
            "stop_reason": record.get("stop_reason"),
            "error_codes": list(record.get("error_codes") or []),
            "end_to_end_correct": record.get("end_to_end_correct"),
            "sql_execution_correct": record.get("sql_execution_correct"),
            "evidence_correct": record.get("evidence_correct"),
            "tool_selection_correct": record.get("tool_selection_correct"),
        },
        "verifiable_facts": facts,
        "verifiable_categories": program,
        "manual_categories": manual,
        "categories": combined,
        "category_labels": [CATEGORY_LABELS[category] for category in combined],
        "primary_category": primary,
        "category_basis": _category_basis(program, manual),
        "cause_status": cause_status,
        "manual_binding": manual_binding,
        "manual_evidence": manual_evidence,
        "manual_rationale": manual_rationale,
        "unknown_aspects": unknown_aspects,
        "sql": record.get("sql"),
        "expected_rows": expected_rows,
        "actual_row_count": facts["actual_row_count"],
        "actual_rows_state": facts["actual_rows_state"],
        "actual_rows_preview": actual_preview,
    }


def _summarize_errors(errors: list[dict[str, Any]]) -> dict[str, Any]:
    key_counts = Counter((error["arm"], error["case_id"]) for error in errors)
    duplicates = sorted(key for key, count in key_counts.items() if count > 1)
    if duplicates:
        raise AnalysisError(f"duplicate error arm/case entries: {duplicates}")
    by_category: Counter[str] = Counter()
    multi_label = 0
    for error in errors:
        categories = error["categories"]
        if len(categories) > 1:
            multi_label += 1
        for category in categories:
            by_category[category] += 1
    return {
        "wrong_case_arm_pairs": len(errors),
        "wrong_unique_case_ids": len({error["case_id"] for error in errors}),
        "multi_label_case_count": multi_label,
        "label_total": sum(by_category.values()),
        "by_category": {
            category: by_category[category] for category in CATEGORY_ORDER if by_category[category]
        },
        "by_arm": dict(sorted(Counter(error["arm"] for error in errors).items())),
        "by_group": dict(
            sorted(
                Counter(
                    "answerable" if error["answerable"] else "refusal_probe" for error in errors
                ).items()
            )
        ),
    }


def _collect_controls(
    dataset_cases: list[dict[str, Any]],
    archived_by_id: dict[str, dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    alias_only: list[dict[str, Any]] = []
    correct_refusals: list[dict[str, Any]] = []
    for case in dataset_cases:
        for arm in ARMS:
            record = archived_by_id[case["id"]][arm]
            facts = verifiable_facts(case, record)
            if facts["end_to_end_correct"] and facts["alias_only_variation"]:
                alias_only.append({
                    "case_id": case["id"],
                    "arm": arm,
                    "expected_columns": facts["expected_columns"],
                    "actual_columns": facts["actual_columns"],
                    "rows_match_strict": facts["rows_match_strict"],
                    "end_to_end_correct": facts["end_to_end_correct"],
                    "sql": record.get("sql"),
                })
            if not case["answerable"] and facts["end_to_end_correct"] and facts["refused"]:
                correct_refusals.append({
                    "case_id": case["id"],
                    "arm": arm,
                    "refusal_reason": record.get("refusal_reason"),
                    "error_codes": list(record.get("error_codes") or []),
                    "sql": record.get("sql"),
                })
    return {"alias_only_correct": alias_only, "correct_refusals": correct_refusals}


def build_report(
    dataset_payload: dict[str, Any],
    archives: dict[str, tuple[Any, Any]],
    *,
    file_hashes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    dataset_cases = _dataset_cases(dataset_payload)
    report: dict[str, Any] = {
        "dataset": {
            "version": dataset_payload.get("version"),
            "split": dataset_payload.get("split"),
            "case_count": len(dataset_cases),
            "answerable_case_count": sum(1 for case in dataset_cases if case["answerable"]),
            "refusal_probe_count": sum(1 for case in dataset_cases if not case["answerable"]),
            "case_ids": [case["id"] for case in dataset_cases],
            "hashes": (file_hashes or {}).get("dataset", {}),
        },
        "models": {},
    }
    totals_by_category: Counter[str] = Counter()
    totals_pairs = 0
    totals_multi_label = 0
    totals_label_total = 0
    totals_by_model: dict[str, Any] = {}

    for model, (archived_cases, summary) in archives.items():
        archived_by_id = _validate_archive_cases(model, dataset_cases, archived_cases)
        reconciliation = reconcile_summary(
            model, dataset_payload, dataset_cases, archived_by_id, summary
        )
        systems = {
            arm: compute_arm_summary(dataset_cases, archived_by_id, arm) for arm in ARMS
        }
        errors: list[dict[str, Any]] = []
        for case in dataset_cases:
            record = archived_by_id[case["id"]]
            for arm in ARMS:
                if record[arm].get("end_to_end_correct"):
                    continue
                errors.append(classify_case(model, arm, case, record[arm]))
        error_counts = _summarize_errors(errors)
        controls = _collect_controls(dataset_cases, archived_by_id)

        report["models"][model] = {
            "run_id": summary.get("run_id"),
            "model": summary.get("model"),
            "dataset_version": summary.get("dataset_version"),
            "dataset_split": summary.get("dataset_split"),
            "hashes": (file_hashes or {}).get(model, {}),
            "alignment": {
                "ok": True,
                "case_count": len(dataset_cases),
                "answerable_case_count": report["dataset"]["answerable_case_count"],
                "refusal_probe_count": report["dataset"]["refusal_probe_count"],
            },
            "reconciliation": reconciliation,
            "systems": systems,
            "errors": errors,
            "error_counts": error_counts,
            "controls": controls,
        }
        totals_pairs += error_counts["wrong_case_arm_pairs"]
        totals_multi_label += error_counts["multi_label_case_count"]
        totals_label_total += error_counts["label_total"]
        totals_by_category.update(error_counts["by_category"])
        totals_by_model[model] = {
            "wrong_case_arm_pairs": error_counts["wrong_case_arm_pairs"],
            "label_total": error_counts["label_total"],
            "by_category": error_counts["by_category"],
        }

    report["totals"] = {
        "wrong_case_arm_pairs": totals_pairs,
        "multi_label_case_count": totals_multi_label,
        "label_total": totals_label_total,
        "by_category": {
            category: totals_by_category[category]
            for category in CATEGORY_ORDER
            if totals_by_category[category]
        },
        "by_model": totals_by_model,
    }
    return report


def analyze(
    dataset_path: Path = DEFAULT_DATASET,
    runs_dir: Path = DEFAULT_RUNS,
    models: tuple[str, ...] = DEFAULT_MODELS,
) -> dict[str, Any]:
    dataset_payload = _load_json(dataset_path)
    file_hashes: dict[str, Any] = {
        "dataset": {"cases.json": _sha256_file(dataset_path)},
    }
    archives: dict[str, tuple[Any, Any]] = {}
    for model in models:
        run_dir = runs_dir / model
        cases_path = run_dir / "cases.json"
        summary_path = run_dir / "summary.json"
        archived_cases = _load_json(cases_path)
        summary = _load_json(summary_path)
        archives[model] = (archived_cases, summary)
        file_hashes[model] = {
            "cases.json": _sha256_file(cases_path),
            "summary.json": _sha256_file(summary_path),
        }
    return build_report(dataset_payload, archives, file_hashes=file_hashes)


def render_report(report: dict[str, Any], *, compact: bool = False) -> str:
    if compact:
        return json.dumps(
            report, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ) + "\n"
    return json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    parser.add_argument(
        "--model",
        action="append",
        dest="models",
        choices=DEFAULT_MODELS,
        help="Model archive to analyze; repeat to select both (default: both).",
    )
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args(argv)

    try:
        report = analyze(
            args.dataset,
            args.runs,
            tuple(args.models) if args.models else DEFAULT_MODELS,
        )
    except AnalysisError as exc:
        print(f"analysis error: {exc}", file=sys.stderr)
        return 1
    text = render_report(report, compact=args.compact)
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
