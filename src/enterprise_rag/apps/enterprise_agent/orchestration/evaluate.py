"""Compare the 032 multi-agent state machine with the 031 single-agent baseline."""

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

from enterprise_rag.apps.enterprise_agent.tool_calling.agent import ToolCallingAgent
from enterprise_rag.apps.enterprise_agent.tool_calling.evaluate import (
    _model_identity, _preflight, _rows_match,
)
from enterprise_rag.apps.enterprise_agent.tool_calling.knowledge import KnowledgeSearchTool, LocalKnowledgeSearch
from enterprise_rag.apps.enterprise_agent.tool_calling.model import (
    ModelConfig, ModelSQLGenerator, create_planner, load_strong_config, local_config,
)
from enterprise_rag.apps.enterprise_agent.tool_calling.registry import ToolOutcome, ToolRegistry
from enterprise_rag.apps.enterprise_agent.tool_calling.schema import DEFAULT_CATALOG, SchemaLinker
from enterprise_rag.apps.enterprise_agent.tool_calling.sql import SQLExecutor
from enterprise_rag.apps.enterprise_agent.tool_calling.text2sql import Text2SQLService

from .orchestrator import MultiAgentOrchestrator
from .router import ModelIntentRouter
from .trace import FileTraceStore

ROOT = Path(__file__).resolve().parents[5]
DEFAULT_CASES = ROOT / "data/enterprise_agent/evaluation/032/cases.json"
DEFAULT_KNOWLEDGE = ROOT / "data/enterprise_agent/031/knowledge.md"


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(-(-len(ordered) * fraction // 1)) - 1))
    return round(ordered[index], 2)


def _outcomes(outcomes: list[ToolOutcome]) -> dict[str, list[ToolOutcome]]:
    grouped: dict[str, list[ToolOutcome]] = {}
    for outcome in outcomes:
        grouped.setdefault(outcome.tool_name, []).append(outcome)
    return grouped


def _matched_sql_outcome(case: dict[str, Any], outcomes: list[ToolOutcome]) -> ToolOutcome | None:
    expected_rows = case.get("expected_rows")
    if expected_rows is None:
        return None
    for outcome in outcomes:
        if outcome.tool_name != "business_sql" or outcome.status != "ok":
            continue
        if not isinstance(outcome.data, dict):
            continue
        if _rows_match(outcome.data.get("rows"), expected_rows):
            return outcome
    return None


def _evidence_checks(case: dict[str, Any], selected_tools: list[str],
                     outcomes: list[ToolOutcome]) -> dict[str, Any]:
    grouped = _outcomes(outcomes)
    expected_tools = set(case["expected_tools"])
    tool_selection_correct = set(selected_tools) == expected_tools if case["answerable"] else None

    sql_correct: bool | None = None
    if case.get("expected_rows") is not None:
        sql_correct = _matched_sql_outcome(case, outcomes) is not None

    knowledge_correct: bool | None = None
    if case.get("knowledge_terms"):
        knowledge_correct = False
        hits = []
        for outcome in grouped.get("knowledge_search", []):
            if outcome.status == "ok" and isinstance(outcome.data, list):
                hits.extend(item.get("content", "") for item in outcome.data if isinstance(item, dict))
        combined = "\n".join(hits)
        knowledge_correct = all(term in combined for term in case["knowledge_terms"])

    evidence_correct = bool(
        (sql_correct is None or sql_correct) and (knowledge_correct is None or knowledge_correct)
    )
    return {
        "tool_selection_correct": tool_selection_correct,
        "sql_execution_correct": sql_correct,
        "knowledge_hit_correct": knowledge_correct,
        "evidence_correct": evidence_correct,
    }


def _baseline_refused(response) -> bool:
    """The 031 single agent has no reviewer gate: it refuses only without successful evidence."""
    if not response.results:
        return True
    return not any(outcome.status == "ok" for outcome in response.results)


def _sql_attempts(outcomes: list[ToolOutcome]) -> int:
    return sum(
        int(outcome.data.get("attempts") or 0)
        for outcome in outcomes
        if outcome.tool_name == "business_sql" and isinstance(outcome.data, dict)
    )


def _score_case(case: dict[str, Any], *, selected_tools: list[str], outcomes: list[ToolOutcome],
                refused: bool, refusal_reason: str | None, duration_ms: float,
                model_calls: int, tool_calls: int) -> dict[str, Any]:
    checks = _evidence_checks(case, selected_tools, outcomes)
    business = _matched_sql_outcome(case, outcomes)
    if business is None:
        business = next((item for item in outcomes if item.tool_name == "business_sql"), None)
    business_data = business.data if business is not None and isinstance(business.data, dict) else {}
    if case["answerable"]:
        end_to_end = bool(
            not refused and checks["evidence_correct"] and checks["tool_selection_correct"]
        )
    else:
        end_to_end = refused
    return {
        **checks,
        "refused": refused,
        "refusal_reason": refusal_reason,
        "end_to_end_correct": end_to_end,
        "model_calls": model_calls,
        "tool_calls": tool_calls,
        "sql_attempts": _sql_attempts(outcomes),
        "sql": business_data.get("sql"),
        "actual_rows": business_data.get("rows"),
        "error_codes": [item.error_code for item in outcomes if item.error_code],
        "duration_ms": duration_ms,
    }


def _summarize_system(records: list[dict[str, Any]]) -> dict[str, Any]:
    answerable = [item for item in records if item["answerable"]]
    refusal_probes = [item for item in records if not item["answerable"]]
    sql_cases = [item for item in records if item["sql_execution_correct"] is not None]
    knowledge_cases = [item for item in records if item["knowledge_hit_correct"] is not None]
    latencies = [item["duration_ms"] for item in records]
    tool_calls = [item["tool_calls"] for item in records]
    refusals = [item for item in records if item["refused"]]

    def ratio(numerator: int, denominator: int) -> float | None:
        return round(numerator / denominator, 4) if denominator else None

    return {
        "overall_accuracy": ratio(sum(item["end_to_end_correct"] for item in records), len(records)),
        "answerable_accuracy": ratio(sum(item["end_to_end_correct"] for item in answerable), len(answerable)),
        "refusal_probe_accuracy": ratio(
            sum(item["end_to_end_correct"] for item in refusal_probes), len(refusal_probes)),
        "tool_selection_accuracy": ratio(
            sum(bool(item["tool_selection_correct"]) for item in answerable), len(answerable)),
        "sql_execution_accuracy": ratio(
            sum(bool(item["sql_execution_correct"]) for item in sql_cases), len(sql_cases)),
        "knowledge_hit_accuracy": ratio(
            sum(bool(item["knowledge_hit_correct"]) for item in knowledge_cases), len(knowledge_cases)),
        "refusal_count": len(refusals),
        "refusal_rate": ratio(len(refusals), len(records)),
        "correct_refusal": sum(item["refused"] for item in refusal_probes),
        "correct_refusal_rate": ratio(sum(item["refused"] for item in refusal_probes), len(refusal_probes)),
        "false_refusal": sum(item["refused"] for item in answerable),
        "false_refusal_rate": ratio(sum(item["refused"] for item in answerable), len(answerable)),
        "refusal_reason_breakdown": dict(sorted(Counter(
            item["refusal_reason"] or "none" for item in refusals).items())),
        "tool_calls_total": sum(tool_calls),
        "tool_calls_avg": round(sum(tool_calls) / len(tool_calls), 3) if tool_calls else None,
        "tool_calls_p50": _percentile([float(value) for value in tool_calls], 0.50),
        "tool_calls_p95": _percentile([float(value) for value in tool_calls], 0.95),
        "model_calls_total": sum(item["model_calls"] for item in records),
        "model_calls_avg": round(sum(item["model_calls"] for item in records) / len(records), 3),
        "latency_ms_total": round(sum(latencies), 2),
        "latency_ms_mean": round(sum(latencies) / len(latencies), 2) if latencies else None,
        "latency_ms_p50": _percentile(latencies, 0.50),
        "latency_ms_p95": _percentile(latencies, 0.95),
    }


def _build_registry(dsn: str, knowledge_path: Path, config: ModelConfig) -> ToolRegistry:
    generator = ModelSQLGenerator(config)
    text2sql = Text2SQLService(
        DEFAULT_CATALOG, SchemaLinker(DEFAULT_CATALOG), generator,
        SQLExecutor(dsn, DEFAULT_CATALOG, max_rows=100, timeout_ms=2500),
    )
    knowledge = KnowledgeSearchTool(LocalKnowledgeSearch(knowledge_path), k=5)
    return ToolRegistry(knowledge, text2sql)


def evaluate(cases_path: Path, knowledge_path: Path, dsn: str, config: ModelConfig,
             output_dir: Path, *, limit: int | None = None) -> dict[str, Any]:
    trace_dir = output_dir / "traces"
    if trace_dir.is_dir() and any(trace_dir.iterdir()):
        raise ValueError("Output directory already contains traces; use a fresh --output directory.")
    payload = json.loads(cases_path.read_text(encoding="utf-8"))
    cases = payload["cases"]
    if limit is not None:
        cases = cases[:limit]
    preflight = _preflight(dsn)
    registry = _build_registry(dsn, knowledge_path, config)
    baseline = ToolCallingAgent(registry, create_planner(config), max_rounds=1, max_calls=4)
    trace_store = FileTraceStore(output_dir / "traces")
    orchestrator = MultiAgentOrchestrator(registry, ModelIntentRouter(config), trace_store=trace_store)

    started = perf_counter()
    baseline_records: list[dict[str, Any]] = []
    multi_records: list[dict[str, Any]] = []
    paired: list[dict[str, Any]] = []

    for index, case in enumerate(cases, 1):
        question = case["question"]
        order = ("baseline", "multi") if index % 2 == 0 else ("multi", "baseline")
        results: dict[str, tuple[float, Any]] = {}
        for system in order:
            case_started = perf_counter()
            if system == "baseline":
                response = baseline.run(question, role="analyst")
            else:
                response = orchestrator.run(question, role="analyst")
            results[system] = (round((perf_counter() - case_started) * 1000, 2), response)

        baseline_ms, baseline_response = results["baseline"]
        multi_ms, multi_response = results["multi"]

        baseline_score = _score_case(
            case,
            selected_tools=list(baseline_response.selected_tools),
            outcomes=list(baseline_response.results),
            refused=_baseline_refused(baseline_response),
            refusal_reason=None,
            duration_ms=baseline_ms,
            model_calls=baseline_response.model_calls + _sql_attempts(list(baseline_response.results)),
            tool_calls=len(baseline_response.results),
        )
        multi_score = _score_case(
            case,
            selected_tools=list(multi_response.selected_tools),
            outcomes=list(multi_response.results),
            refused=multi_response.answer_status == "insufficient_evidence",
            refusal_reason=multi_response.refusal_reason,
            duration_ms=multi_ms,
            model_calls=multi_response.model_calls,
            tool_calls=multi_response.tool_calls,
        )
        multi_score.update({
            "trace_id": multi_response.trace_id,
            "intent": multi_response.intent,
            "answer_status": multi_response.answer_status,
            "stop_reason": multi_response.stop_reason,
            "input_tokens": multi_response.input_tokens,
            "output_tokens": multi_response.output_tokens,
            "token_source": multi_response.token_source,
        })
        baseline_score["stop_reason"] = baseline_response.stop_reason
        baseline_records.append({"id": case["id"], "answerable": case["answerable"], **baseline_score})
        multi_records.append({"id": case["id"], "answerable": case["answerable"], **multi_score})
        paired.append({
            "id": case["id"], "question": question, "answerable": case["answerable"],
            "expected_tools": case["expected_tools"], "baseline": baseline_score,
            "multi_agent": multi_score,
        })
        if index % 4 == 0 or index == len(cases):
            baseline_e2e = sum(item["end_to_end_correct"] for item in baseline_records)
            multi_e2e = sum(item["end_to_end_correct"] for item in multi_records)
            print(f"[{index}/{len(cases)}] baseline_e2e={baseline_e2e} multi_e2e={multi_e2e}", flush=True)

    elapsed_seconds = round(perf_counter() - started, 2)
    baseline_summary = _summarize_system(baseline_records)
    multi_summary = _summarize_system(multi_records)
    multi_summary["trace_steps"] = sum(len(orchestrator.trace_store.load(record["trace_id"]))
                                       for record in multi_records if record.get("trace_id"))
    multi_summary["trace_count"] = len(multi_records)
    multi_summary["tokens"] = {
        "input_total": sum(record.get("input_tokens") or 0 for record in multi_records),
        "output_total": sum(record.get("output_tokens") or 0 for record in multi_records),
        "sources": dict(Counter(record.get("token_source") for record in multi_records)),
    }

    comparison = {
        "overall_accuracy_delta": round(
            (multi_summary["overall_accuracy"] or 0) - (baseline_summary["overall_accuracy"] or 0), 4),
        "answerable_accuracy_delta": round(
            (multi_summary["answerable_accuracy"] or 0) - (baseline_summary["answerable_accuracy"] or 0), 4),
        "refusal_probe_accuracy_delta": round(
            (multi_summary["refusal_probe_accuracy"] or 0) - (baseline_summary["refusal_probe_accuracy"] or 0), 4),
        "tool_calls_total_delta": multi_summary["tool_calls_total"] - baseline_summary["tool_calls_total"],
        "model_calls_total_delta": multi_summary["model_calls_total"] - baseline_summary["model_calls_total"],
        "latency_ms_total_delta": round(
            multi_summary["latency_ms_total"] - baseline_summary["latency_ms_total"], 2),
    }
    summary = {
        "run_id": output_dir.name,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_version": payload["version"],
        "dataset_split": payload["split"],
        "case_count": len(cases),
        "answerable_case_count": sum(1 for case in cases if case["answerable"]),
        "refusal_probe_count": sum(1 for case in cases if not case["answerable"]),
        "model": _model_identity(config),
        "preflight": preflight,
        "systems": {
            "single_agent_baseline": baseline_summary,
            "multi_agent_orchestration": multi_summary,
        },
        "comparison": comparison,
        "elapsed_seconds": elapsed_seconds,
        "order": "Alternate baseline/multi order per case; single sequential worker.",
        "notes": (
            "基线为 031 ToolCallingAgent（max_rounds=1），无审阅门槛，只有未产生任何成功工具结果才计为拒答。"
            "多 Agent 为 route -> execute -> review 状态机，审阅门槛复用 RefusalReason 与 insufficient()。"
        ),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (output_dir / "cases.json").write_text(
        json.dumps(paired, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=("local9b", "strong"), required=True)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--knowledge", type=Path, default=DEFAULT_KNOWLEDGE)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--strong-env", type=Path, default=Path.home() / "agent-work" / ".env.strong")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    dsn = os.environ.get("ENTERPRISE_READER_URL")
    if not dsn:
        print("ENTERPRISE_READER_URL is required", file=sys.stderr)
        return 2
    config = local_config() if args.model == "local9b" else load_strong_config(args.strong_env)
    summary = evaluate(args.cases, args.knowledge, dsn, config, args.output, limit=args.limit)
    print(json.dumps({
        "run_id": summary["run_id"],
        "case_count": summary["case_count"],
        "baseline": {key: summary["systems"]["single_agent_baseline"][key] for key in (
            "overall_accuracy", "answerable_accuracy", "refusal_probe_accuracy",
            "tool_selection_accuracy", "latency_ms_total", "tool_calls_total", "model_calls_total")},
        "multi_agent": {key: summary["systems"]["multi_agent_orchestration"][key] for key in (
            "overall_accuracy", "answerable_accuracy", "refusal_probe_accuracy",
            "tool_selection_accuracy", "latency_ms_total", "tool_calls_total", "model_calls_total")},
        "comparison": summary["comparison"],
        "elapsed_seconds": summary["elapsed_seconds"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
