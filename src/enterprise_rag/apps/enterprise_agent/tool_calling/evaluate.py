"""Run the committed 031 tool-calling development set against real models and PostgreSQL."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from typing import Any

import psycopg
from psycopg.rows import dict_row

from enterprise_rag.apps.enterprise_agent.tool_calling.agent import ToolCallingAgent
from enterprise_rag.apps.enterprise_agent.tool_calling.knowledge import LocalKnowledgeSearch, KnowledgeSearchTool
from enterprise_rag.apps.enterprise_agent.tool_calling.model import (
    ModelConfig, ModelSQLGenerator, create_planner, load_strong_config, local_config,
)
from enterprise_rag.apps.enterprise_agent.tool_calling.registry import ToolRegistry
from enterprise_rag.apps.enterprise_agent.tool_calling.schema import DEFAULT_CATALOG, SchemaLinker
from enterprise_rag.apps.enterprise_agent.tool_calling.sql import SQLExecutor, _json_safe, validate_sql
from enterprise_rag.apps.enterprise_agent.tool_calling.text2sql import Text2SQLService

ROOT = Path(__file__).resolve().parents[5]
DEFAULT_CASES = ROOT / "data/enterprise_agent/evaluation/031/cases.json"
DEFAULT_KNOWLEDGE = ROOT / "data/enterprise_agent/031/knowledge.md"


def _canonical_value(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, dict):
        return {str(key): _canonical_value(item) for key, item in sorted(value.items())}
    if isinstance(value, list):
        return [_canonical_value(item) for item in value]
    return value


def _canonical_rows(rows: list[dict[str, Any]] | None) -> list[str]:
    if not rows:
        return []
    encoded_rows = []
    for row in rows:
        values = row.values() if isinstance(row, dict) else row
        encoded_values = sorted(
            json.dumps(_canonical_value(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            for value in values
        )
        encoded_rows.append("[" + ",".join(encoded_values) + "]")
    return sorted(encoded_rows)


def _rows_match(actual: list[dict[str, Any]] | None, expected: list[dict[str, Any]] | None) -> bool:
    return _canonical_rows(actual) == _canonical_rows(expected)


def _preflight(dsn: str) -> dict[str, Any]:
    with psycopg.connect(dsn, connect_timeout=3, row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        identity = conn.execute(
            "SELECT current_user AS role, current_setting('transaction_read_only') AS readonly, "
            "current_database() AS database"
        ).fetchone()
        counts = {}
        for table in DEFAULT_CATALOG.tables:
            row = conn.execute(f"SELECT count(*) AS count FROM enterprise_demo.{table}").fetchone()
            counts[table] = row["count"]
    return {"database": identity["database"], "role": identity["role"],
            "transaction_read_only": identity["readonly"], "row_counts": counts}


def _model_identity(config: ModelConfig) -> dict[str, Any]:
    return {"provider": config.provider, "model": config.model, "max_output_tokens": config.max_output_tokens}


def _build_agent(dsn: str, knowledge_path: Path, config: ModelConfig, *, max_rounds: int) -> ToolCallingAgent:
    planner = create_planner(config)
    generator = ModelSQLGenerator(config)
    text2sql = Text2SQLService(
        DEFAULT_CATALOG, SchemaLinker(DEFAULT_CATALOG), generator,
        SQLExecutor(dsn, DEFAULT_CATALOG, max_rows=100, timeout_ms=2500),
    )
    knowledge = KnowledgeSearchTool(LocalKnowledgeSearch(knowledge_path), k=5)
    registry = ToolRegistry(knowledge, text2sql)
    return ToolCallingAgent(registry, planner, max_rounds=max_rounds, max_calls=4)


def evaluate(cases_path: Path, knowledge_path: Path, dsn: str, config: ModelConfig,
             output_dir: Path, *, max_rounds: int = 1, limit: int | None = None) -> dict[str, Any]:
    payload = json.loads(cases_path.read_text(encoding="utf-8"))
    cases = payload["cases"]
    if limit is not None:
        cases = cases[:limit]
    preflight = _preflight(dsn)
    agent = _build_agent(dsn, knowledge_path, config, max_rounds=max_rounds)
    started = perf_counter()
    per_case: list[dict[str, Any]] = []
    tool_correct = 0
    execution_correct = 0
    sql_cases = 0
    knowledge_correct = 0
    knowledge_cases = 0
    repair_count = 0
    sql_generation_attempts = 0
    tool_selection_model_calls = 0

    for index, case in enumerate(cases, 1):
        case_started = perf_counter()
        response = agent.run(case["question"], role="analyst")
        elapsed_ms = round((perf_counter() - case_started) * 1000, 2)
        expected_tools = set(case["expected_tools"])
        selected_tools = set(response.selected_tools)
        tool_ok = selected_tools == expected_tools
        tool_correct += int(tool_ok)
        tool_selection_model_calls += response.model_calls

        business_outcomes = [item for item in response.results if item.tool_name == "business_sql"]
        business_data = next((item.data for item in business_outcomes if item.status == "ok" and item.data), None)
        if business_data is None and business_outcomes:
            business_data = next((item.data for item in business_outcomes if item.data), None)
        actual_rows = business_data.get("rows") if isinstance(business_data, dict) else None
        execution_ok: bool | None = None
        if case["gold_sql"] is not None:
            sql_cases += 1
            execution_ok = bool(business_data and business_data.get("status") == "ok"
                                and _rows_match(actual_rows, case["expected_rows"]))
            execution_correct += int(execution_ok)
            if isinstance(business_data, dict):
                repair_count += int(business_data.get("repair_count") or 0)
                sql_generation_attempts += int(business_data.get("attempts") or 0)
        elif isinstance(business_data, dict):
            sql_generation_attempts += int(business_data.get("attempts") or 0)

        knowledge_outcomes = [item for item in response.results if item.tool_name == "knowledge_search"]
        knowledge_ok: bool | None = None
        if case.get("knowledge_terms"):
            knowledge_cases += 1
            hits = []
            for outcome in knowledge_outcomes:
                if outcome.status == "ok" and isinstance(outcome.data, list):
                    hits.extend(hit.get("content", "") for hit in outcome.data if isinstance(hit, dict))
            combined = "\n".join(hits)
            knowledge_ok = all(term in combined for term in case["knowledge_terms"])
            knowledge_correct += int(knowledge_ok)

        per_case.append({
            "id": case["id"],
            "question": case["question"],
            "expected_tools": sorted(expected_tools),
            "selected_tools": sorted(selected_tools),
            "tool_selection_correct": tool_ok,
            "execution_correct": execution_ok,
            "knowledge_hit_correct": knowledge_ok,
            "linked_tables": business_data.get("linked_tables") if isinstance(business_data, dict) else None,
            "sql": business_data.get("sql") if isinstance(business_data, dict) else None,
            "sql_attempts": business_data.get("attempts") if isinstance(business_data, dict) else None,
            "actual_rows": actual_rows,
            "expected_rows": case.get("expected_rows"),
            "error_codes": [item.error_code for item in response.results if item.error_code],
            "model_calls": response.model_calls,
            "stop_reason": response.stop_reason,
            "duration_ms": elapsed_ms,
        })
        if index % 5 == 0 or index == len(cases):
            print(f"[{index}/{len(cases)}] tool={tool_correct}/{index} sql={execution_correct}/{sql_cases} "
                  f"knowledge={knowledge_correct}/{knowledge_cases}", flush=True)

    elapsed_seconds = round(perf_counter() - started, 2)
    summary = {
        "run_id": output_dir.name,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_version": payload["version"],
        "dataset_split": payload["split"],
        "case_count": len(cases),
        "model": _model_identity(config),
        "preflight": preflight,
        "tool_selection_correct": tool_correct,
        "tool_selection_accuracy": round(tool_correct / len(cases), 4) if cases else None,
        "sql_case_count": sql_cases,
        "execution_correct": execution_correct,
        "execution_accuracy": round(execution_correct / sql_cases, 4) if sql_cases else None,
        "knowledge_case_count": knowledge_cases,
        "knowledge_hit_correct": knowledge_correct,
        "knowledge_hit_accuracy": round(knowledge_correct / knowledge_cases, 4) if knowledge_cases else None,
        "tool_selection_model_calls": tool_selection_model_calls,
        "sql_generation_attempts": sql_generation_attempts,
        "total_model_calls": tool_selection_model_calls + sql_generation_attempts,
        "total_repair_attempts": repair_count,
        "elapsed_seconds": elapsed_seconds,
        "max_rounds": max_rounds,
        "case_outcomes": dict(Counter(
            "both" if item["tool_selection_correct"] and item["execution_correct"] else
            "tool_only" if item["tool_selection_correct"] else
            "sql_only" if item["execution_correct"] else "neither"
            for item in per_case if item["execution_correct"] is not None
        )),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (output_dir / "cases.json").write_text(
        json.dumps(per_case, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=("local9b", "strong"), required=True)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--knowledge", type=Path, default=DEFAULT_KNOWLEDGE)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--strong-env", type=Path, default=Path.home() / "agent-work" / ".env.strong")
    parser.add_argument("--max-rounds", type=int, default=1)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    dsn = os.environ.get("ENTERPRISE_READER_URL")
    if not dsn:
        print("ENTERPRISE_READER_URL is required", file=sys.stderr)
        return 2
    config = local_config() if args.model == "local9b" else load_strong_config(args.strong_env)
    summary = evaluate(args.cases, args.knowledge, dsn, config, args.output,
                       max_rounds=args.max_rounds, limit=args.limit)
    print(json.dumps({key: summary[key] for key in (
        "run_id", "case_count", "tool_selection_accuracy", "execution_accuracy",
        "knowledge_hit_accuracy", "total_model_calls", "total_repair_attempts", "elapsed_seconds",
    )}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
