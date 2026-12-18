"""Run the committed cross-session tiered-memory recall benchmark."""

import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from typing import Any

from .models import MemoryMessage
from .service import MemoryService
from .store import SQLiteMemoryStore

DEFAULT_CASES = Path("data/enterprise_agent/evaluation/v0.7.0/memory_cases.jsonl")


def _parse_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _load_cases(path: Path) -> list[dict[str, Any]]:
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            cases.append(json.loads(line))
    return cases


def run_evaluation(cases_path: str | Path = DEFAULT_CASES) -> dict[str, Any]:
    path = Path(cases_path)
    cases = _load_cases(path)
    recall_correct = 0
    conflict_total = 0
    conflict_correct = 0
    expiry_total = 0
    expiry_correct = 0
    active_total = 0
    active_correct = 0
    tier_stats: dict[str, dict[str, int]] = {}
    failures: list[dict[str, str]] = []

    for case in cases:
        owner = f"eval-{case['id']}"
        store = SQLiteMemoryStore(":memory:")
        service = MemoryService(store)
        try:
            for session in case["sessions"]:
                service.record_session(
                    owner,
                    session["thread_id"],
                    session["run_id"],
                    [MemoryMessage.model_validate(message) for message in session["messages"]],
                    occurred_at=_parse_time(session.get("occurred_at")),
                )
            query = case["query"]
            tier = query["tier"]
            stats = tier_stats.setdefault(tier, {"total": 0, "correct": 0})
            stats["total"] += 1
            context = service.context(owner, query["text"], limit=20)
            selected = [item for item in context.items if item.tier == tier]
            combined = "\n".join(item.content for item in selected)
            missing = [expected for expected in query["expected"] if expected not in combined]
            recall_ok = not missing
            if recall_ok:
                recall_correct += 1
                stats["correct"] += 1
            else:
                failures.append({
                    "id": case["id"], "type": "recall",
                    "detail": f"missing={missing}; selected={[item.content for item in selected]}",
                })

            semantic = store.list_semantic(owner, include_inactive=True)
            active = [item for item in semantic if item.active]
            inactive = [item for item in semantic if not item.active]
            if conflict := case.get("conflict"):
                conflict_total += 1
                active_hits = [item for item in active if conflict["active"] in item.content]
                old_hits = [
                    item for item in inactive
                    if conflict["superseded"] in item.content
                    and item.invalidation_reason == "superseded"
                    and item.superseded_by in {match.memory_id for match in active_hits}
                ]
                conflict_ok = bool(active_hits) and bool(old_hits)
                if conflict_ok:
                    conflict_correct += 1
                else:
                    failures.append({
                        "id": case["id"], "type": "conflict",
                        "detail": f"active={[item.content for item in active]}; "
                                  f"inactive={[(item.content, item.invalidation_reason, item.superseded_by) for item in inactive]}",
                    })
            if expiry := case.get("expiry"):
                expiry_total += 1
                active_hits = [item for item in active if expiry["active"] in item.content]
                expired_hits = [
                    item for item in inactive
                    if expiry["expired"] in item.content and item.invalidation_reason == "expired"
                ]
                expiry_ok = bool(active_hits) and bool(expired_hits)
                if expiry_ok:
                    expiry_correct += 1
                else:
                    failures.append({
                        "id": case["id"], "type": "expiry",
                        "detail": f"active={[item.content for item in active]}; "
                                  f"inactive={[(item.content, item.invalidation_reason) for item in inactive]}",
                    })
            if expected_active := case.get("expected_active"):
                active_total += 1
                active_text = "\n".join(item.content for item in active)
                missing_active = [expected for expected in expected_active if expected not in active_text]
                active_ok = not missing_active and not inactive
                if active_ok:
                    active_correct += 1
                else:
                    failures.append({
                        "id": case["id"], "type": "active_state",
                        "detail": f"missing_active={missing_active}; inactive={[item.content for item in inactive]}",
                    })
        finally:
            store.close()

    total = len(cases)
    return {
        "cases_file": str(path),
        "cases_sha256": sha256(path.read_bytes()).hexdigest(),
        "case_count": total,
        "question_count": total,
        "recall_correct": recall_correct,
        "recall_accuracy": round(recall_correct / total, 4) if total else 0.0,
        "conflict_cases": conflict_total,
        "conflict_correct": conflict_correct,
        "conflict_accuracy": round(conflict_correct / conflict_total, 4) if conflict_total else 0.0,
        "expiry_cases": expiry_total,
        "expiry_correct": expiry_correct,
        "expiry_accuracy": round(expiry_correct / expiry_total, 4) if expiry_total else 0.0,
        "active_state_cases": active_total,
        "active_state_correct": active_correct,
        "active_state_accuracy": round(active_correct / active_total, 4) if active_total else 0.0,
        "by_tier": tier_stats,
        "failures": failures,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = run_evaluation(args.cases)
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
