"""Offline replay of the EA-007 SQL evidence rule over the archived 032 runs.

The script only reads the committed 032 development set, the two archived
model runs, and their same-model traces.  It never executes SQL, calls a
model, or writes files; all output goes to stdout.
"""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Any, Mapping

from enterprise_rag.apps.enterprise_agent.orchestration.agents import ReviewAgent
from enterprise_rag.apps.enterprise_agent.tool_calling.registry import ToolOutcome

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "data/enterprise_agent/evaluation/032/cases.json"
DEFAULT_RUNS = ROOT / "docs/evaluation_runs/enterprise/032-multi-agent"
DEFAULT_MODELS = ("strong-model", "local-qwen3.5-9b")
ARMS = ("baseline", "multi_agent")
REPLAY_ARM = "multi_agent"

VALID_OUTCOME_STATUSES = frozenset({"ok", "failed", "rejected"})
VALID_REVIEW_STATUSES = frozenset({"supported", "unsupported", "failed", "rejected"})
TRANSITIONS = (
    "supported_to_unsupported",
    "unsupported_to_supported",
    "unchanged",
    "unreplayable",
    "other_change",
)
GROUPS = ("answerable", "refusal_probe")

# Mirrors router.py:26-31; orchestrator.py:98/114 dispatches on this mapping and
# skips execution when the mapped tool tuple is empty (out_of_scope).
INTENT_TOOLS: dict[str, tuple[str, ...]] = {
    "sql": ("business_sql",),
    "knowledge": ("knowledge_search",),
    "mixed": ("business_sql", "knowledge_search"),
    "out_of_scope": (),
}


class ReplayError(ValueError):
    """Raised when the archive cannot be aligned or attributed safely."""


def _load_json(path: Path) -> Any:
    if not path.is_file():
        raise ReplayError(f"missing file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ReplayError(f"invalid JSON in {path}: {exc}") from exc


def _sha256_file(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def _dataset_cases(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("cases"), list):
        raise ReplayError("dataset must be an object with a 'cases' list")
    cases = payload["cases"]
    if not cases:
        raise ReplayError("dataset has no cases")
    seen: set[str] = set()
    duplicates: list[str] = []
    for case in cases:
        if not isinstance(case, dict):
            raise ReplayError("dataset case must be an object")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id:
            raise ReplayError("dataset case is missing a string id")
        if case_id in seen:
            duplicates.append(case_id)
        seen.add(case_id)
        if not isinstance(case.get("answerable"), bool):
            raise ReplayError(f"dataset case {case_id} must declare boolean answerable")
        if not isinstance(case.get("question"), str) or not case["question"]:
            raise ReplayError(f"dataset case {case_id} must declare a non-empty question")
    if duplicates:
        raise ReplayError(f"dataset contains duplicate case ids: {sorted(duplicates)}")
    return cases


def _archived_cases(
    model: str,
    dataset_cases: list[dict[str, Any]],
    archived_cases: Any,
) -> dict[str, dict[str, Any]]:
    if not isinstance(archived_cases, list):
        raise ReplayError(f"{model}: archived cases must be a list")
    if any(not isinstance(record, dict) for record in archived_cases):
        raise ReplayError(f"{model}: archived case record must be an object")

    ids = [record.get("id") for record in archived_cases]
    if any(not isinstance(case_id, str) or not case_id for case_id in ids):
        raise ReplayError(f"{model}: archived case is missing a string id")
    counts = Counter(ids)
    duplicates = sorted(str(case_id) for case_id, count in counts.items() if count > 1)
    if duplicates:
        raise ReplayError(f"{model}: duplicate archived case ids: {duplicates}")

    dataset_ids = {case["id"] for case in dataset_cases}
    archived_ids = set(ids)
    unknown = sorted(archived_ids - dataset_ids)
    missing = sorted(dataset_ids - archived_ids)
    if unknown:
        raise ReplayError(f"{model}: unknown archived case ids: {unknown}")
    if missing:
        raise ReplayError(f"{model}: missing archived case ids: {missing}")

    dataset_by_id = {case["id"]: case for case in dataset_cases}
    archived_by_id: dict[str, dict[str, Any]] = {}
    seen_trace_ids: dict[str, str] = {}
    for record in archived_cases:
        case_id = record["id"]
        expected = dataset_by_id[case_id]
        if record.get("answerable") is not expected["answerable"]:
            raise ReplayError(
                f"{model}: answerable group mismatch for {case_id}: "
                f"dataset={expected['answerable']} archive={record.get('answerable')}"
            )
        if record.get("question") != expected["question"]:
            raise ReplayError(f"{model}: question mismatch for {case_id}")
        for arm in ARMS:
            if not isinstance(record.get(arm), dict):
                raise ReplayError(f"{model}: {case_id} is missing arm '{arm}'")
        trace_id = record[REPLAY_ARM].get("trace_id")
        if not isinstance(trace_id, str) or not trace_id:
            raise ReplayError(f"{model}: {case_id}/multi_agent is missing a string trace_id")
        if trace_id in seen_trace_ids:
            raise ReplayError(
                f"{model}: duplicate trace_id {trace_id} for {seen_trace_ids[trace_id]} and {case_id}"
            )
        seen_trace_ids[trace_id] = case_id
        archived_by_id[case_id] = record
    return archived_by_id


def _load_trace(model: str, runs_dir: Path, trace_id: str) -> dict[str, Any]:
    path = runs_dir / model / "traces" / f"{trace_id}.jsonl"
    if not path.is_file():
        raise ReplayError(f"{model}: missing trace file for {trace_id}: {path}")
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ReplayError(f"{model}: invalid trace JSON in {path}:{line_number}: {exc}") from exc
        if not isinstance(record, dict):
            raise ReplayError(f"{model}: trace record in {path}:{line_number} must be an object")
        if record.get("trace_id") != trace_id:
            raise ReplayError(
                f"{model}: trace attribution mismatch in {path}:{line_number}: "
                f"expected {trace_id} got {record.get('trace_id')}"
            )
        records.append(record)
    if not records:
        raise ReplayError(f"{model}: trace file is empty: {path}")

    nodes: dict[str, dict[str, Any]] = {}
    node_counts = Counter(record.get("node") for record in records)
    duplicated = sorted(str(node) for node, count in node_counts.items() if count > 1)
    if duplicated:
        raise ReplayError(f"{model}: duplicate trace nodes for {trace_id}: {duplicated}")
    sequences = [record.get("sequence") for record in records if "sequence" in record]
    if len(sequences) != len(set(sequences)):
        raise ReplayError(f"{model}: duplicate trace sequences for {trace_id}")
    for record in records:
        node = record.get("node")
        if not isinstance(node, str) or not node:
            raise ReplayError(f"{model}: trace node missing for {trace_id}")
        nodes[node] = record
    return {
        "trace_id": trace_id,
        "path": path,
        "sha256": _sha256_file(path),
        "nodes": nodes,
    }


def _group(answerable: bool) -> str:
    return "answerable" if answerable else "refusal_probe"


def _actual_rows_state(arm_record: Mapping[str, Any]) -> tuple[str, list[Any] | None]:
    if "actual_rows" not in arm_record:
        return "missing", None
    value = arm_record["actual_rows"]
    if value is None:
        return "null", None
    if isinstance(value, list):
        return ("list_empty" if not value else "list_nonempty"), value
    return "other", None


def _base_case_record(
    model: str,
    arm: str,
    case_id: str,
    answerable: bool,
    arm_record: Mapping[str, Any],
) -> dict[str, Any]:
    actual_rows_state, actual_rows = _actual_rows_state(arm_record)
    return {
        "model": model,
        "arm": arm,
        "case_id": case_id,
        "answerable": answerable,
        "group": _group(answerable),
        "trace_id": arm_record.get("trace_id") if isinstance(arm_record.get("trace_id"), str) else None,
        "actual_rows_state": actual_rows_state,
        "actual_rows": actual_rows,
        "review_chain": arm == REPLAY_ARM,
        "issues": {"missing": [], "conflict": [], "null_not_recorded": []},
        "real_empty_rows": False,
        "replayable": False,
        "field_state": "not_applicable",
        "not_applicable_reason": None,
        "outcome_status": None,
        "outcome_error_code": None,
        "rows_count": None,
        "old_review_status": None,
        "old_review_detail": None,
    }


def _audit_baseline(
    model: str,
    case_id: str,
    answerable: bool,
    arm_record: Mapping[str, Any],
) -> dict[str, Any]:
    record = _base_case_record(model, "baseline", case_id, answerable, arm_record)
    record["field_state"] = "not_applicable_no_review_chain"
    record["not_applicable_reason"] = "baseline_has_no_review_chain"
    record["real_empty_rows"] = record["actual_rows_state"] == "list_empty"
    return record


def _is_nonnegative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _tools_match_intent(actual: list[str], expected: tuple[str, ...]) -> bool:
    return sorted(actual) == sorted(expected)


def _execute_audit(trace: Mapping[str, Any]) -> dict[str, Any]:
    execute_record = trace["nodes"].get("execute")
    if execute_record is None:
        return {
            "present": False,
            "state": "no_execute",
            "metadata": None,
            "outcomes": None,
            "business_outcome": None,
        }
    metadata = execute_record.get("metadata")
    if not isinstance(metadata, Mapping):
        return {
            "present": True,
            "state": "invalid_execute_metadata",
            "metadata": None,
            "outcomes": None,
            "business_outcome": None,
        }
    if "outcomes" not in metadata:
        return {
            "present": True,
            "state": "missing_outcomes",
            "metadata": metadata,
            "outcomes": None,
            "business_outcome": None,
        }
    outcomes = metadata["outcomes"]
    if outcomes is None:
        return {
            "present": True,
            "state": "null_outcomes",
            "metadata": metadata,
            "outcomes": None,
            "business_outcome": None,
        }
    if not isinstance(outcomes, list):
        return {
            "present": True,
            "state": "invalid_outcomes",
            "metadata": metadata,
            "outcomes": None,
            "business_outcome": None,
        }
    entries = [
        entry for entry in outcomes
        if isinstance(entry, Mapping) and entry.get("tool") == "business_sql"
    ]
    if not entries:
        state = "no_business_sql"
        business_outcome = None
    elif len(entries) > 1:
        state = "duplicate_business_sql"
        business_outcome = None
    else:
        state = "ok"
        business_outcome = entries[0]
    return {
        "present": True,
        "state": state,
        "metadata": metadata,
        "outcomes": outcomes,
        "business_outcome": business_outcome,
    }


def _review_audit(trace: Mapping[str, Any]) -> dict[str, Any]:
    review_record = trace["nodes"].get("review")
    if review_record is None:
        return {
            "present": False,
            "state": "missing_review",
            "metadata": None,
            "support": None,
            "business_support": None,
        }
    metadata = review_record.get("metadata")
    if not isinstance(metadata, Mapping):
        return {
            "present": True,
            "state": "invalid_review_metadata",
            "metadata": None,
            "support": None,
            "business_support": None,
        }
    if "support" not in metadata:
        return {
            "present": True,
            "state": "missing_support",
            "metadata": metadata,
            "support": None,
            "business_support": None,
        }
    support = metadata["support"]
    if support is None:
        return {
            "present": True,
            "state": "null_support",
            "metadata": metadata,
            "support": None,
            "business_support": None,
        }
    if not isinstance(support, list) or any(not isinstance(entry, Mapping) for entry in support):
        return {
            "present": True,
            "state": "invalid_support",
            "metadata": metadata,
            "support": None,
            "business_support": None,
        }
    entries = [
        entry for entry in support
        if entry.get("tool") == "business_sql"
    ]
    if not entries:
        state = "missing_business_sql_support"
        business_support = None
    elif len(entries) > 1:
        state = "duplicate_business_sql_support"
        business_support = None
    else:
        state = "ok"
        business_support = entries[0]
    return {
        "present": True,
        "state": state,
        "metadata": metadata,
        "support": support,
        "business_support": business_support,
    }


def _archive_string(
    arm_record: Mapping[str, Any],
    key: str,
    issues: Mapping[str, list[str]],
    *,
    allow_none: bool = False,
) -> tuple[str | None, bool]:
    field = f"multi_agent.{key}"
    if key not in arm_record:
        issues["missing"].append(field)
        return None, False
    value = arm_record[key]
    if value is None:
        if allow_none:
            return None, True
        issues["null_not_recorded"].append(field)
        return None, False
    if not isinstance(value, str) or not value:
        issues["conflict"].append(f"{field}_invalid")
        return None, False
    return value, True


def _archive_nonnegative_int(
    arm_record: Mapping[str, Any],
    key: str,
    issues: Mapping[str, list[str]],
) -> tuple[int | None, bool]:
    field = f"multi_agent.{key}"
    if key not in arm_record:
        issues["missing"].append(field)
        return None, False
    value = arm_record[key]
    if value is None:
        issues["null_not_recorded"].append(field)
        return None, False
    if not _is_nonnegative_int(value):
        issues["conflict"].append(f"{field}_invalid")
        return None, False
    return value, True


def _audit_multi_agent(
    model: str,
    case_id: str,
    answerable: bool,
    arm_record: Mapping[str, Any],
    trace: Mapping[str, Any],
) -> dict[str, Any]:
    record = _base_case_record(model, REPLAY_ARM, case_id, answerable, arm_record)
    issues = record["issues"]
    execution = _execute_audit(trace)
    outcome_state = execution["state"]
    outcome = execution["business_outcome"]
    outcomes = execution["outcomes"]
    execute_metadata = execution["metadata"]

    if outcome_state == "missing_outcomes":
        issues["missing"].append("execute.metadata.outcomes")
    elif outcome_state == "null_outcomes":
        issues["null_not_recorded"].append("execute.metadata.outcomes")
    elif outcome_state in {"invalid_execute_metadata", "invalid_outcomes"}:
        issues["conflict"].append(outcome_state)
    elif outcome_state == "duplicate_business_sql":
        issues["conflict"].append("duplicate_business_sql_outcomes")

    outcome_status: str | None = None
    rows_count: int | None = None
    if isinstance(outcome, Mapping):
        if "status" not in outcome:
            issues["missing"].append("outcome.status")
        elif outcome["status"] is None:
            issues["null_not_recorded"].append("outcome.status")
        elif outcome["status"] not in VALID_OUTCOME_STATUSES:
            issues["conflict"].append("invalid_outcome_status")
        else:
            outcome_status = outcome["status"]
        record["outcome_status"] = outcome_status
        record["outcome_error_code"] = outcome.get("error_code")

        if "rows" not in outcome:
            issues["missing"].append("outcome.rows")
        elif outcome["rows"] is None:
            issues["null_not_recorded"].append("outcome.rows")
        elif isinstance(outcome["rows"], bool) or not isinstance(outcome["rows"], int):
            issues["conflict"].append("rows_not_int")
        elif outcome["rows"] < 0:
            issues["conflict"].append("rows_negative")
        else:
            rows_count = outcome["rows"]
        record["rows_count"] = rows_count

    route_record = trace["nodes"].get("route")
    route_intent: str | None = None
    route_tools: list[str] | None = None
    if route_record is None:
        issues["missing"].append("route_node")
    else:
        route_metadata = route_record.get("metadata")
        if not isinstance(route_metadata, Mapping):
            issues["conflict"].append("invalid_route_metadata")
        else:
            if "intent" not in route_metadata:
                issues["missing"].append("route.intent")
            elif route_metadata["intent"] is None:
                issues["null_not_recorded"].append("route.intent")
            elif not isinstance(route_metadata["intent"], str) or not route_metadata["intent"]:
                issues["conflict"].append("invalid_route_intent")
            else:
                route_intent = route_metadata["intent"]
            if "tools" not in route_metadata:
                issues["missing"].append("route.tools")
            elif route_metadata["tools"] is None:
                issues["null_not_recorded"].append("route.tools")
            elif not isinstance(route_metadata["tools"], list) or any(
                not isinstance(tool, str) or not tool for tool in route_metadata["tools"]
            ):
                issues["conflict"].append("route_tools_invalid")
            else:
                route_tools = list(route_metadata["tools"])

    archive_intent, archive_intent_valid = _archive_string(arm_record, "intent", issues)
    if archive_intent_valid and route_intent is not None and archive_intent != route_intent:
        issues["conflict"].append("route_intent_mismatch")
    archive_sql, archive_sql_valid = _archive_string(
        arm_record, "sql", issues, allow_none=True
    )
    archive_sql_attempts, sql_attempts_valid = _archive_nonnegative_int(
        arm_record, "sql_attempts", issues
    )
    archive_tool_calls, tool_calls_valid = _archive_nonnegative_int(
        arm_record, "tool_calls", issues
    )
    archive_answer_status, answer_status_valid = _archive_string(
        arm_record, "answer_status", issues
    )
    archive_refusal_reason, refusal_reason_valid = _archive_string(
        arm_record, "refusal_reason", issues, allow_none=True
    )

    outcome_tools: list[str] | None = None
    if isinstance(outcomes, list):
        valid_outcome_tools = True
        parsed_outcome_tools: list[str] = []
        for entry in outcomes:
            if not isinstance(entry, Mapping):
                valid_outcome_tools = False
                break
            tool = entry.get("tool")
            if not isinstance(tool, str) or not tool:
                valid_outcome_tools = False
                break
            parsed_outcome_tools.append(tool)
        if valid_outcome_tools:
            outcome_tools = parsed_outcome_tools
        else:
            issues["conflict"].append("invalid_outcome_entry")

    if execution["present"]:
        if isinstance(execute_metadata, Mapping):
            if "sql_attempts" not in execute_metadata:
                issues["missing"].append("execute.metadata.sql_attempts")
            elif execute_metadata["sql_attempts"] is None:
                issues["null_not_recorded"].append("execute.metadata.sql_attempts")
            elif not _is_nonnegative_int(execute_metadata["sql_attempts"]):
                issues["conflict"].append("execute.metadata.sql_attempts_invalid")
            elif sql_attempts_valid and archive_sql_attempts != execute_metadata["sql_attempts"]:
                issues["conflict"].append("sql_attempts_mismatch")
            if outcome_tools is not None:
                if "tool_calls" not in execute_metadata:
                    issues["missing"].append("execute.metadata.tool_calls")
                elif execute_metadata["tool_calls"] is None:
                    issues["null_not_recorded"].append("execute.metadata.tool_calls")
                elif not _is_nonnegative_int(execute_metadata["tool_calls"]):
                    issues["conflict"].append("execute.metadata.tool_calls_invalid")
                elif execute_metadata["tool_calls"] != len(outcome_tools):
                    issues["conflict"].append("execute_tool_calls_mismatch")
    else:
        if sql_attempts_valid and archive_sql_attempts != 0:
            issues["conflict"].append("sql_attempts_without_execute")
        if tool_calls_valid and archive_tool_calls != 0:
            issues["conflict"].append("tool_calls_without_execute")
        if route_tools:
            issues["conflict"].append("route_tools_without_execute")

    if outcome_tools is not None:
        if tool_calls_valid and archive_tool_calls != len(outcome_tools):
            issues["conflict"].append("archive_tool_calls_mismatch_outcomes")
        if route_tools is not None and route_tools != outcome_tools:
            issues["conflict"].append("route_tools_mismatch_outcomes")

    review = _review_audit(trace)
    review_state = review["state"]
    if review_state == "missing_review":
        issues["missing"].append("review_node")
    elif review_state == "missing_support":
        issues["missing"].append("review.metadata.support")
    elif review_state == "null_support":
        issues["null_not_recorded"].append("review.metadata.support")
    elif review_state in {"invalid_review_metadata", "invalid_support"}:
        issues["conflict"].append(review_state)
    elif review_state == "duplicate_business_sql_support":
        issues["conflict"].append("duplicate_old_review_business_sql")

    support_tools: list[str] | None = None
    if review["support"] is not None:
        parsed_support_tools: list[str] = []
        valid_support_tools = True
        for entry in review["support"]:
            tool = entry.get("tool")
            if not isinstance(tool, str) or not tool:
                valid_support_tools = False
                break
            parsed_support_tools.append(tool)
        if valid_support_tools:
            support_tools = parsed_support_tools
        else:
            issues["conflict"].append("invalid_review_support_tool")
    if outcome_tools is not None and support_tools is not None and support_tools != outcome_tools:
        issues["conflict"].append("review_support_tools_mismatch_outcomes")
    if not execution["present"] and support_tools:
        issues["conflict"].append("support_tools_without_execute")

    if route_intent is not None and route_intent not in INTENT_TOOLS:
        issues["conflict"].append("unknown_route_intent")
    if archive_intent is not None and archive_intent not in INTENT_TOOLS:
        issues["conflict"].append("unknown_archive_intent")
    intent: str | None = None
    if route_intent in INTENT_TOOLS:
        intent = route_intent
    elif archive_intent in INTENT_TOOLS:
        intent = archive_intent
    if intent is not None:
        expected_tools = INTENT_TOOLS[intent]
        if route_tools is not None and not _tools_match_intent(route_tools, expected_tools):
            issues["conflict"].append("route_tools_mismatch_intent")
        if outcome_tools is not None and not _tools_match_intent(outcome_tools, expected_tools):
            issues["conflict"].append("outcomes_mismatch_intent")
        if support_tools is not None and not _tools_match_intent(support_tools, expected_tools):
            issues["conflict"].append("review_support_tools_mismatch_intent")
        if intent == "out_of_scope" and (route_tools or outcome_tools or support_tools):
            issues["conflict"].append("out_of_scope_has_tools")
        if intent == "out_of_scope" and execution["present"]:
            issues["conflict"].append("out_of_scope_has_execute")

    review_metadata = review["metadata"]
    if isinstance(review_metadata, Mapping):
        review_answer_status: str | None = None
        if "answer_status" not in review_metadata:
            issues["missing"].append("review.answer_status")
        elif review_metadata["answer_status"] is None:
            issues["null_not_recorded"].append("review.answer_status")
        elif not isinstance(review_metadata["answer_status"], str) or not review_metadata[
            "answer_status"
        ]:
            issues["conflict"].append("invalid_review_answer_status")
        else:
            review_answer_status = review_metadata["answer_status"]
        if (
            answer_status_valid
            and review_answer_status is not None
            and archive_answer_status != review_answer_status
        ):
            issues["conflict"].append("answer_status_mismatch")

        if "refusal_reason" not in review_metadata:
            issues["missing"].append("review.refusal_reason")
        elif review_metadata["refusal_reason"] is not None and not isinstance(
            review_metadata["refusal_reason"], str
        ):
            issues["conflict"].append("invalid_review_refusal_reason")
        elif refusal_reason_valid and archive_refusal_reason != review_metadata["refusal_reason"]:
            issues["conflict"].append("refusal_reason_mismatch")

    old_support = review["business_support"]
    old_status: str | None = None
    if isinstance(old_support, Mapping):
        if "status" not in old_support:
            issues["missing"].append("old_review.status")
        elif old_support["status"] is None:
            issues["null_not_recorded"].append("old_review.status")
        elif old_support["status"] not in VALID_REVIEW_STATUSES:
            issues["conflict"].append("invalid_old_review_status")
        else:
            old_status = old_support["status"]
        record["old_review_status"] = old_status
        record["old_review_detail"] = old_support.get("detail")

    if outcome_status is not None and old_status is not None:
        expected_old = "supported" if outcome_status == "ok" else outcome_status
        if old_status != expected_old:
            issues["conflict"].append("old_status_inconsistent_with_outcome_status")

    actual_rows_state = record["actual_rows_state"]
    actual_rows = record["actual_rows"]
    has_business_outcome_entry = bool(outcome_tools and "business_sql" in outcome_tools)
    if outcome_status == "ok":
        if actual_rows_state == "missing":
            issues["missing"].append("multi_agent.actual_rows")
        elif actual_rows_state == "null":
            issues["null_not_recorded"].append("multi_agent.actual_rows")
        elif actual_rows_state == "other":
            issues["conflict"].append("actual_rows_not_list")
        elif rows_count is not None and len(actual_rows) != rows_count:
            issues["conflict"].append("row_count_mismatch")
        if actual_rows_state == "list_empty":
            record["real_empty_rows"] = True
    elif outcome_status in {"failed", "rejected"}:
        if rows_count is not None and rows_count != 0:
            issues["conflict"].append("non_ok_status_nonzero_rows")
        if isinstance(actual_rows, list) and actual_rows:
            issues["conflict"].append("non_ok_status_has_rows")
    elif not has_business_outcome_entry:
        if actual_rows_state == "missing":
            issues["missing"].append("multi_agent.actual_rows")
        elif actual_rows_state == "other":
            issues["conflict"].append("actual_rows_not_list")
        elif actual_rows_state in {"list_nonempty", "list_empty"}:
            issues["conflict"].append("sql_rows_without_business_sql_outcome")

    sql_evidence = bool(
        isinstance(outcome, Mapping)
        or old_support is not None
        or actual_rows_state in {"list_nonempty", "list_empty"}
        or (archive_sql_valid and archive_sql is not None)
        or (sql_attempts_valid and archive_sql_attempts and archive_sql_attempts > 0)
        or (route_tools and "business_sql" in route_tools)
        or (outcome_tools and "business_sql" in outcome_tools)
        or (support_tools and "business_sql" in support_tools)
    )

    if outcome_state in {"no_execute", "no_business_sql"}:
        if sql_evidence:
            if outcome_state == "no_execute":
                issues["missing"].append("execute_node")
            else:
                issues["missing"].append("execute.metadata.outcomes.business_sql")
            issues["conflict"].append("sql_evidence_without_business_sql_outcome")
        if review_state == "missing_business_sql_support" and sql_evidence:
            issues["missing"].append("old_review.business_sql")
        if intent == "sql" and not sql_evidence:
            issues["conflict"].append("sql_intent_without_business_sql_outcome")
        if intent in {"sql", "mixed"} and not sql_evidence:
            issues["missing"].append("execute.metadata.outcomes.business_sql")
        if (
            intent in {"knowledge", "out_of_scope"}
            and not sql_evidence
            and not any(issues.values())
        ):
            record["field_state"] = "not_applicable_no_business_sql"
            record["not_applicable_reason"] = (
                "knowledge_only" if intent == "knowledge" else "out_of_scope_no_execute"
            )
            return record
    else:
        if review_state == "missing_business_sql_support":
            issues["missing"].append("old_review.business_sql")
        if outcome_state == "ok":
            if archive_sql_valid and archive_sql is None:
                issues["conflict"].append("business_sql_outcome_without_archived_sql")
            if sql_attempts_valid and archive_sql_attempts == 0:
                issues["conflict"].append("business_sql_outcome_with_zero_sql_attempts")

    if issues["conflict"]:
        record["field_state"] = "conflict"
    elif issues["missing"]:
        record["field_state"] = "missing"
    elif issues["null_not_recorded"]:
        record["field_state"] = "null_not_recorded"
    elif record["real_empty_rows"]:
        record["field_state"] = "real_empty_rows"
    else:
        record["field_state"] = "complete"
    record["replayable"] = record["field_state"] in {"complete", "real_empty_rows"}
    return record


def _replay_case(record: dict[str, Any], question: str) -> dict[str, Any]:
    details = {
        "model": record["model"],
        "arm": record["arm"],
        "case_id": record["case_id"],
        "answerable": record["answerable"],
        "group": record["group"],
        "trace_id": record["trace_id"],
        "outcome_status": record["outcome_status"],
        "outcome_error_code": record["outcome_error_code"],
        "rows_count": record["rows_count"],
        "actual_rows_state": record["actual_rows_state"],
        "actual_rows_len": len(record["actual_rows"]) if isinstance(record["actual_rows"], list) else None,
        "actual_rows_empty": record["actual_rows_state"] == "list_empty",
        "old_review_status": record["old_review_status"],
        "old_review_detail": record["old_review_detail"],
        "replayable": record["replayable"],
        "issues": record["issues"],
        "unreplayable_reasons": (
            [f"missing:{item}" for item in record["issues"]["missing"]]
            + [f"conflict:{item}" for item in record["issues"]["conflict"]]
            + [f"null_not_recorded:{item}" for item in record["issues"]["null_not_recorded"]]
        ),
        "new_review_status": None,
        "new_review_detail": None,
        "transition": "unreplayable",
    }
    if not record["replayable"]:
        return details

    outcome_status = record["outcome_status"]
    outcome = ToolOutcome(
        call_id=f"replay-{record['model']}-{record['case_id']}",
        tool_name="business_sql",
        status=outcome_status,
        error_code=record["outcome_error_code"],
        duration_ms=0.0,
        row_count=record["rows_count"] or 0,
        arguments_summary="question=[REDACTED]",
        data={"rows": record["actual_rows"]} if outcome_status == "ok" else None,
    )
    decision = ReviewAgent().review(question, "sql", ("business_sql",), [outcome])
    support = decision.support[0]
    old_status = record["old_review_status"]
    new_status = support.status
    if old_status == "supported" and new_status == "unsupported":
        transition = "supported_to_unsupported"
    elif old_status == "unsupported" and new_status == "supported":
        transition = "unsupported_to_supported"
    elif old_status == new_status:
        transition = "unchanged"
    else:
        transition = "other_change"
    details["new_review_status"] = new_status
    details["new_review_detail"] = support.detail
    details["transition"] = transition
    return details


def _group_conservation(records: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for group in (*GROUPS, "totals"):
        selected = records if group == "totals" else [
            record for record in records if record["group"] == group
        ]
        excluded = sum(
            1 for record in selected
            if record["field_state"] == "not_applicable_no_business_sql"
        )
        business_sql_records = len(selected) - excluded
        replayable = sum(
            1 for record in selected
            if record["field_state"] != "not_applicable_no_business_sql" and record["replayable"]
        )
        result[group] = {
            "total": len(selected),
            "excluded": excluded,
            "business_sql_records": business_sql_records,
            "replayable": replayable,
            "unreplayable": business_sql_records - replayable,
        }
    return result


def _summarize_arm(
    records: list[dict[str, Any]],
    arm: str,
) -> dict[str, Any]:
    actual_states = Counter(record["actual_rows_state"] for record in records)
    states = Counter(record["field_state"] for record in records)
    summary: dict[str, Any] = {
        "records": len(records),
        "answerable_records": sum(1 for record in records if record["answerable"]),
        "refusal_probe_records": sum(1 for record in records if not record["answerable"]),
        "review_chain": arm == REPLAY_ARM,
        "actual_rows_states": {
            key: actual_states[key]
            for key in ("list_nonempty", "list_empty", "null", "missing", "other")
        },
        "field_states": {key: states[key] for key in sorted(states)},
    }
    if arm != REPLAY_ARM:
        summary["business_sql"] = None
        summary["not_applicable_no_review_chain"] = len(records)
        return summary

    business_sql_records = [
        record for record in records if record["field_state"] != "not_applicable_no_business_sql"
    ]
    missing_records = [
        record["case_id"] for record in business_sql_records if record["issues"]["missing"]
    ]
    conflict_records = [
        record["case_id"] for record in business_sql_records if record["issues"]["conflict"]
    ]
    null_records = [
        record["case_id"] for record in business_sql_records if record["issues"]["null_not_recorded"]
    ]
    real_empty_records = [
        record["case_id"] for record in business_sql_records if record["real_empty_rows"]
    ]
    reasons = Counter(
        reason for record in business_sql_records for reason in record["issues"]["missing"]
        + record["issues"]["conflict"] + record["issues"]["null_not_recorded"]
    )
    business_states = Counter(record["field_state"] for record in business_sql_records)
    excluded_records = [
        {
            "case_id": record["case_id"],
            "reason": record["not_applicable_reason"],
        }
        for record in records
        if record["field_state"] == "not_applicable_no_business_sql"
    ]
    summary["business_sql"] = {
        "records": len(business_sql_records),
        "answerable_records": sum(1 for record in business_sql_records if record["answerable"]),
        "refusal_probe_records": sum(1 for record in business_sql_records if not record["answerable"]),
        "replayable": sum(1 for record in business_sql_records if record["replayable"]),
        "unreplayable": sum(1 for record in business_sql_records if not record["replayable"]),
        "states": {
            key: business_states[key]
            for key in ("complete", "real_empty_rows", "missing", "conflict", "null_not_recorded")
        },
        "missing_records": missing_records,
        "conflict_records": conflict_records,
        "null_not_recorded_records": null_records,
        "real_empty_rows_records": real_empty_records,
        "issue_reasons": {key: reasons[key] for key in sorted(reasons)},
    }
    summary["not_applicable_no_business_sql"] = len(excluded_records)
    summary["not_applicable_no_business_sql_records"] = excluded_records
    summary["group_conservation"] = _group_conservation(records)
    return summary


def _empty_matrix() -> dict[str, int]:
    return {name: 0 for name in TRANSITIONS}


def _matrix_for(cases: list[dict[str, Any]]) -> dict[str, Any]:
    matrix = _empty_matrix()
    by_group = {group: _empty_matrix() for group in GROUPS}
    by_pair: Counter[str] = Counter()
    for case in cases:
        transition = case["transition"]
        matrix[transition] += 1
        by_group[case["group"]][transition] += 1
        if transition != "unreplayable":
            by_pair[f"{case['old_review_status']}->{case['new_review_status']}"] += 1
    return {
        "records": len(cases),
        "replayable": sum(1 for case in cases if case["replayable"]),
        "unreplayable": sum(1 for case in cases if not case["replayable"]),
        "matrix": matrix,
        "by_group": by_group,
        "by_pair": {key: by_pair[key] for key in sorted(by_pair)},
    }


def _validated_models(models: tuple[str, ...]) -> tuple[str, ...]:
    if not models:
        raise ReplayError("at least one model is required")
    seen: set[str] = set()
    duplicates: set[str] = set()
    for model in models:
        if not isinstance(model, str) or not model:
            raise ReplayError("model names must be non-empty strings")
        if model in seen:
            duplicates.add(model)
        seen.add(model)
    if duplicates:
        raise ReplayError(f"duplicate model selection: {sorted(duplicates)}")
    return tuple(models)


def analyze(
    dataset_path: Path = DEFAULT_DATASET,
    runs_dir: Path = DEFAULT_RUNS,
    models: tuple[str, ...] = DEFAULT_MODELS,
) -> dict[str, Any]:
    models = _validated_models(models)
    dataset_payload = _load_json(dataset_path)
    dataset_cases = _dataset_cases(dataset_payload)
    dataset_by_id = {case["id"]: case for case in dataset_cases}
    answerable_count = sum(1 for case in dataset_cases if case["answerable"])

    hashes: dict[str, Any] = {
        "dataset": {"cases.json": _sha256_file(dataset_path)},
    }
    alignment_models: dict[str, Any] = {}
    field_audit_models: dict[str, Any] = {}
    replay_cases: list[dict[str, Any]] = []

    for model in models:
        run_dir = runs_dir / model
        cases_path = run_dir / "cases.json"
        summary_path = run_dir / "summary.json"
        archived_payload = _load_json(cases_path)
        summary = _load_json(summary_path)
        archived_by_id = _archived_cases(model, dataset_cases, archived_payload)

        expected_summary = {
            "case_count": len(dataset_cases),
            "answerable_case_count": answerable_count,
            "refusal_probe_count": len(dataset_cases) - answerable_count,
        }
        for key, expected_value in expected_summary.items():
            if summary.get(key) != expected_value:
                raise ReplayError(
                    f"{model}: summary {key} mismatch: expected {expected_value} got {summary.get(key)}"
                )
        if summary.get("dataset_version") != dataset_payload.get("version"):
            raise ReplayError(f"{model}: summary dataset_version mismatch")
        if summary.get("dataset_split") != dataset_payload.get("split"):
            raise ReplayError(f"{model}: summary dataset_split mismatch")

        hashes[model] = {
            "cases.json": _sha256_file(cases_path),
            "summary.json": _sha256_file(summary_path),
        }
        traces: dict[str, dict[str, Any]] = {}
        for case in dataset_cases:
            trace_id = archived_by_id[case["id"]][REPLAY_ARM]["trace_id"]
            traces[case["id"]] = _load_trace(model, runs_dir, trace_id)
        hashes[model]["traces"] = {
            traces[case["id"]]["trace_id"]: traces[case["id"]]["sha256"]
            for case in dataset_cases
        }

        baseline_records: list[dict[str, Any]] = []
        multi_agent_records: list[dict[str, Any]] = []
        for case in dataset_cases:
            case_id = case["id"]
            archived = archived_by_id[case_id]
            baseline_records.append(
                _audit_baseline(model, case_id, case["answerable"], archived["baseline"])
            )
            multi_agent_records.append(
                _audit_multi_agent(
                    model, case_id, case["answerable"], archived[REPLAY_ARM], traces[case_id]
                )
            )

        for record in multi_agent_records:
            if record["field_state"] == "not_applicable_no_business_sql":
                continue
            replay_cases.append(_replay_case(record, dataset_by_id[record["case_id"]]["question"]))

        alignment_models[model] = {
            "run_id": summary.get("run_id"),
            "model": summary.get("model"),
            "dataset_version": summary.get("dataset_version"),
            "dataset_split": summary.get("dataset_split"),
            "case_count": len(dataset_cases),
            "answerable_case_count": answerable_count,
            "refusal_probe_case_count": len(dataset_cases) - answerable_count,
            "arms": {
                "baseline": {"records": len(baseline_records), "trace_linked": 0},
                "multi_agent": {
                    "records": len(multi_agent_records),
                    "trace_linked": sum(1 for record in multi_agent_records if record["trace_id"]),
                },
            },
        }
        field_audit_models[model] = {
            "baseline": _summarize_arm(baseline_records, "baseline"),
            "multi_agent": _summarize_arm(multi_agent_records, "multi_agent"),
        }

    replay_cases.sort(key=lambda item: (item["model"], item["case_id"]))
    # Aggregate field audit across the replay arm only; baseline is reported per arm above.
    multi_agent_summary = {
        model: field_audit_models[model]["multi_agent"]["business_sql"] for model in models
    }
    multi_agent_arm_summaries = [
        field_audit_models[model]["multi_agent"] for model in models
    ]
    aggregated_group_conservation = {
        group: {
            key: sum(
                summary["group_conservation"][group][key]
                for summary in multi_agent_arm_summaries
            )
            for key in ("total", "excluded", "business_sql_records", "replayable", "unreplayable")
        }
        for group in (*GROUPS, "totals")
    }
    aggregated_excluded_records = sorted(
        (
            {"model": model, **record}
            for model in models
            for record in field_audit_models[model]["multi_agent"][
                "not_applicable_no_business_sql_records"
            ]
        ),
        key=lambda item: (item["model"], item["case_id"]),
    )
    aggregated_states = {
        key: sum(summary["states"][key] for summary in multi_agent_summary.values())
        for key in ("complete", "real_empty_rows", "missing", "conflict", "null_not_recorded")
    }
    aggregated_business_sql_records = sum(
        summary["records"] for summary in multi_agent_summary.values()
    )
    aggregated_replayable = sum(summary["replayable"] for summary in multi_agent_summary.values())
    aggregated_unreplayable = sum(
        summary["unreplayable"] for summary in multi_agent_summary.values()
    )
    field_audit = {
        "records_total": len(models) * len(ARMS) * len(dataset_cases),
        "answerable_records": len(models) * len(ARMS) * answerable_count,
        "refusal_probe_records": len(models) * len(ARMS) * (len(dataset_cases) - answerable_count),
        "multi_agent_business_sql_records": aggregated_business_sql_records,
        "multi_agent_business_sql_replayable": aggregated_replayable,
        "multi_agent_business_sql_unreplayable": aggregated_unreplayable,
        "multi_agent_group_conservation": aggregated_group_conservation,
        "multi_agent_excluded_records": aggregated_excluded_records,
        "multi_agent_business_sql_states": aggregated_states,
        "multi_agent_business_sql_issue_counts": {
            "missing": sum(len(summary["missing_records"]) for summary in multi_agent_summary.values()),
            "conflict": sum(len(summary["conflict_records"]) for summary in multi_agent_summary.values()),
            "null_not_recorded": sum(
                len(summary["null_not_recorded_records"]) for summary in multi_agent_summary.values()
            ),
            "real_empty_rows": sum(
                len(summary["real_empty_rows_records"]) for summary in multi_agent_summary.values()
            ),
        },
        "by_model_arm": field_audit_models,
    }

    per_model_matrix = {
        model: _matrix_for([case for case in replay_cases if case["model"] == model])
        for model in models
    }
    totals_matrix = _matrix_for(replay_cases)
    migration = {
        "scope": "multi_agent arms of the selected models; baseline has no review chain",
        "models": per_model_matrix,
        "totals": totals_matrix,
        "baseline": {
            "included_in_migration": False,
            "reason": "baseline_has_no_review_chain",
            "models": {
                model: {
                    "records": len(dataset_cases),
                    "replayed": 0,
                    "not_applicable_reason": "baseline_has_no_review_chain",
                }
                for model in models
            },
        },
    }

    report = {
        "schema_version": 1,
        "replay": {
            "kind": "offline_archived_review_replay",
            "review_rule": "EA-007",
            "executes_sql": False,
            "calls_model": False,
            "scope": "SQL evidence-shape judgment only; not end-to-end answer scoring",
        },
        "references": {
            "ea_004_deviation": {
                "path": "docs/enterprise/032-sql-deviation.md",
                "note": (
                    "EA-004 classifies SQL semantic deviations across all four arms; "
                    "this replay only re-judges SQL evidence shape on multi_agent arms. "
                    "The two count sets use different denominators and must not be mixed."
                ),
            },
        },
        "dataset": {
            "path": _display_path(dataset_path),
            "version": dataset_payload.get("version"),
            "split": dataset_payload.get("split"),
            "case_count": len(dataset_cases),
            "answerable_case_count": answerable_count,
            "refusal_probe_case_count": len(dataset_cases) - answerable_count,
        },
        "hashes": hashes,
        "alignment": {
            "dataset_case_ids": [case["id"] for case in dataset_cases],
            "models": alignment_models,
        },
        "field_audit": field_audit,
        "migration": migration,
        "cases": replay_cases,
    }
    return report


def render_report(report: dict[str, Any], *, compact: bool = False) -> str:
    if compact:
        return json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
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
        help="Model archive to replay; repeat to select both (default: both).",
    )
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args(argv)

    try:
        report = analyze(
            args.dataset,
            args.runs,
            tuple(args.models) if args.models else DEFAULT_MODELS,
        )
    except ReplayError as exc:
        print(f"replay error: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(render_report(report, compact=args.compact))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
