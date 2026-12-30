"""EA-087: paired offline check of memory context under lexical interference.

The two valid facts and all distractor categories are fixed below before
running the service.  The paired scenarios use the same query and a fresh
temporary SQLite store, so thread history cannot leak from one scenario into
the other.  The core test calls the real ``MemoryService.context(..., limit=8)``
selection path.  When the optional LangGraph dependency is present, the
second test also runs the real SessionService/FastAPI path and checks the exact
``memory_context`` received by the planner.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import importlib
from uuid import uuid4

import pytest

from enterprise_rag.apps.enterprise_agent.memory import SQLiteMemoryStore
from enterprise_rag.apps.enterprise_agent.memory.models import MemoryItem
from enterprise_rag.apps.enterprise_agent.memory.service import (
    MIN_RELEVANCE, MemoryService, relevance_score,
)

QUERY = "请核对华东仓库 A100 的安全库存和补货周期是什么？"
TASK = {"day": "2026-06-01", "region": "华东", "sku": "A100"}
OWNER = "ea087-analyst"
BASE_TIME = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)


@dataclass(frozen=True)
class SeedRecord:
    record_id: str
    category: str
    content: str
    fact_key: str
    day: int
    relevant: bool = False


VALID_FACTS = (
    SeedRecord(
        "fact-stock", "valid_fact", "华东仓库 A100 安全库存为 120 台",
        "fact:safety_stock", 1, relevant=True,
    ),
    SeedRecord(
        "fact-cycle", "valid_fact", "华东仓库 A100 补货周期为 7 天",
        "fact:replenishment_cycle", 2, relevant=True,
    ),
)

INTERFERENCE_DISTRACTORS = (
    SeedRecord(
        "sync-board", "sync_status", "华东仓库 A100 安全库存和补货周期已同步至看板",
        "fact:sync_status_board", 3,
    ),
    SeedRecord(
        "sync-normal", "sync_status", "华东仓库 A100 安全库存与补货周期同步状态正常",
        "fact:sync_status_normal", 4,
    ),
    SeedRecord(
        "region-stock", "cross_region", "华南仓库 A100 安全库存为 80 台",
        "fact:cross_region_stock", 5,
    ),
    SeedRecord(
        "region-cycle", "cross_region", "华南仓库 A100 补货周期为 12 天",
        "fact:cross_region_cycle", 6,
    ),
    SeedRecord(
        "region-stock-2", "cross_region", "华北仓库 A100 安全库存为 60 台",
        "fact:cross_region_stock_2", 7,
    ),
    SeedRecord(
        "region-cycle-2", "cross_region", "华北仓库 A100 补货周期为 15 天",
        "fact:cross_region_cycle_2", 8,
    ),
    SeedRecord(
        "sku-stock-b", "cross_sku", "华东仓库 B200 安全库存为 40 台",
        "fact:cross_sku_stock_b", 9,
    ),
    SeedRecord(
        "sku-cycle-b", "cross_sku", "华东仓库 B200 补货周期为 10 天",
        "fact:cross_sku_cycle_b", 10,
    ),
    SeedRecord(
        "sku-stock-c", "cross_sku", "华东仓库 C300 安全库存为 50 台",
        "fact:cross_sku_stock_c", 11,
    ),
    SeedRecord(
        "sku-cycle-c", "cross_sku", "华东仓库 C300 补货周期为 9 天",
        "fact:cross_sku_cycle_c", 12,
    ),
)

BELOW_THRESHOLD_DISTRACTORS = (
    SeedRecord(
        "unrelated-hike", "unrelated", "周末计划去徒步旅行并拍摄风景。",
        "fact:unrelated_hike", 13,
    ),
    SeedRecord(
        "unrelated-coffee", "unrelated", "用户偏好咖啡，不加糖。",
        "fact:unrelated_coffee", 14,
    ),
)


def _field(item: MemoryItem | dict, name: str):
    return getattr(item, name) if isinstance(item, MemoryItem) else item.get(name)


def _record_session(service: MemoryService, record: SeedRecord):
    return service.record_session(
        OWNER,
        f"ea087_seed_{record.record_id}",
        f"run_{record.record_id}",
        [{"role": "user", "content": "保存设置。"}],
        occurred_at=BASE_TIME + timedelta(days=record.day - 1),
        explicit_facts=[{
            "kind": "fact",
            "fact_key": record.fact_key,
            "content": record.content,
            "confidence": 0.9,
        }],
    )


def _seed_scenario(service: MemoryService, records: tuple[SeedRecord, ...]):
    semantic_by_record: dict[str, str] = {}
    record_by_id: dict[str, SeedRecord] = {}
    incidental_ids: set[str] = set()
    for record in records:
        response = _record_session(service, record)
        assert len(response.semantic) == 1
        semantic = response.semantic[0]
        semantic_by_record[record.record_id] = semantic.memory_id
        record_by_id[semantic.memory_id] = record
        incidental_ids.add(response.episodic.memory_id)
    return semantic_by_record, record_by_id, incidental_ids


def _spy_select(monkeypatch):
    service_module = importlib.import_module(
        "enterprise_rag.apps.enterprise_agent.memory.service"
    )
    original = service_module.select_relevant_memories
    captured: list[dict] = []

    def spy(records, query, limit=5):
        candidates = list(records)
        selected = original(candidates, query, limit=limit)
        candidate_rows = []
        for item in candidates:
            score = relevance_score(query, item)
            candidate_rows.append({
                "memory_id": _field(item, "memory_id"),
                "tier": _field(item, "tier"),
                "source": _field(item, "source"),
                "content": _field(item, "content"),
                "score": score,
                "eligible": score >= MIN_RELEVANCE,
            })
        captured.append({
            "query": query,
            "limit": limit,
            "candidates": candidate_rows,
            "selected_ids": [item.memory_id for item in selected],
        })
        return selected

    monkeypatch.setattr(service_module, "select_relevant_memories", spy)
    return captured


def _summarize(
    scenario: str,
    selection: dict,
    selected_items: list[MemoryItem],
    record_by_id: dict[str, SeedRecord],
    semantic_by_record: dict[str, str],
    incidental_ids: set[str],
) -> dict:
    selected_ids = [item.memory_id for item in selected_items]
    selected_set = set(selected_ids)
    by_id = {candidate["memory_id"]: candidate for candidate in selection["candidates"]}
    prelabeled_ids = set(record_by_id)
    assert prelabeled_ids <= set(by_id)
    assert set(selected_ids) == set(selection["selected_ids"])
    assert set(selected_ids) <= prelabeled_ids

    selected_records = [record_by_id[memory_id] for memory_id in selected_ids]
    covered = [record for record in selected_records if record.relevant]
    selected_distractors = [record for record in selected_records if not record.relevant]

    omissions = []
    for record in VALID_FACTS:
        if record in covered:
            continue
        candidate = by_id[semantic_by_record[record.record_id]]
        omissions.append({
            "record_id": record.record_id,
            "reason": "below_threshold" if not candidate["eligible"] else "truncated",
            "score": candidate["score"],
        })

    eligible_prelabeled = [
        by_id[memory_id] for memory_id in prelabeled_ids if by_id[memory_id]["eligible"]
    ]
    below_threshold_prelabeled = [
        by_id[memory_id] for memory_id in prelabeled_ids if not by_id[memory_id]["eligible"]
    ]
    truncated_prelabeled = [
        candidate for candidate in eligible_prelabeled
        if candidate["memory_id"] not in selected_set
    ]
    incidental_below = [
        by_id[memory_id] for memory_id in incidental_ids if not by_id[memory_id]["eligible"]
    ]
    candidate_tier_counts: dict[str, int] = {}
    for candidate in selection["candidates"]:
        tier = candidate["tier"]
        candidate_tier_counts[tier] = candidate_tier_counts.get(tier, 0) + 1

    return {
        "scenario": scenario,
        "query": selection["query"],
        "limit": selection["limit"],
        "candidate_count": len(selection["candidates"]),
        "candidate_tier_counts": candidate_tier_counts,
        "selected_ids": selected_ids,
        "selected_labels": [record.record_id for record in selected_records],
        "selected_sources": [
            {
                "record_id": record_by_id[item.memory_id].record_id,
                "memory_id": item.memory_id,
                "tier": item.tier,
                "source": item.source,
                "score": item.score,
            }
            for item in selected_items
        ],
        "eligible_prelabeled_count": len(eligible_prelabeled),
        "below_threshold_prelabeled_ids": sorted(
            candidate["memory_id"] for candidate in below_threshold_prelabeled
        ),
        "below_threshold_prelabeled_labels": sorted(
            record_by_id[candidate["memory_id"]].record_id
            for candidate in below_threshold_prelabeled
        ),
        "truncated_prelabeled_ids": sorted(
            candidate["memory_id"] for candidate in truncated_prelabeled
        ),
        "truncated_prelabeled_labels": sorted(
            record_by_id[candidate["memory_id"]].record_id
            for candidate in truncated_prelabeled
        ),
        "incidental_below_threshold_count": len(incidental_below),
        "coverage": {
            "covered": len(covered),
            "total": len(VALID_FACTS),
            "ratio": round(len(covered) / len(VALID_FACTS), 4),
        },
        "selected_distractor_count": len(selected_distractors),
        "omissions": omissions,
    }


def _run_scenario(tmp_path, name: str, records: tuple[SeedRecord, ...]):
    store = SQLiteMemoryStore(tmp_path / f"ea087_{name}.sqlite3")
    try:
        service = MemoryService(store)
        semantic_by_record, record_by_id, incidental_ids = _seed_scenario(service, records)
        with pytest.MonkeyPatch.context() as monkeypatch:
            captured = _spy_select(monkeypatch)
            context = service.context(
                OWNER, QUERY, thread_id=f"ea087_target_{name}", limit=8, working=[],
            )
        assert len(captured) == 1
        assert captured[0]["limit"] == 8
        assert captured[0]["query"] == QUERY
        selected_ids = [item.memory_id for item in context.items]
        assert selected_ids == captured[0]["selected_ids"]
        assert all(item.tier == "semantic" for item in context.items)
        assert all("/semantic:" in item.source for item in context.items)
        scores = [item.score for item in context.items]
        assert scores == sorted(scores, reverse=True)
        return _summarize(
            name, captured[0], context.items, record_by_id,
            semantic_by_record, incidental_ids,
        )
    finally:
        store.close()


def test_paired_context_selection_at_limit_eight_distinguishes_threshold_and_truncation(tmp_path):
    baseline = _run_scenario(tmp_path, "baseline", VALID_FACTS)
    interference = _run_scenario(
        tmp_path,
        "interference",
        (*VALID_FACTS, *INTERFERENCE_DISTRACTORS, *BELOW_THRESHOLD_DISTRACTORS),
    )

    assert baseline["candidate_count"] == 4
    assert baseline["candidate_tier_counts"] == {"semantic": 2, "episodic": 2}
    assert baseline["selected_labels"] == ["fact-cycle", "fact-stock"]
    assert baseline["coverage"] == {"covered": 2, "total": 2, "ratio": 1.0}
    assert baseline["selected_distractor_count"] == 0
    assert baseline["omissions"] == []
    assert baseline["eligible_prelabeled_count"] == 2
    assert baseline["truncated_prelabeled_ids"] == []
    assert baseline["truncated_prelabeled_labels"] == []
    assert baseline["below_threshold_prelabeled_ids"] == []
    assert baseline["below_threshold_prelabeled_labels"] == []
    assert baseline["incidental_below_threshold_count"] == 2

    assert interference["candidate_count"] == 28
    assert interference["candidate_tier_counts"] == {"semantic": 14, "episodic": 14}
    assert interference["eligible_prelabeled_count"] == 12
    assert interference["eligible_prelabeled_count"] > 8
    assert interference["selected_labels"] == [
        "sync-board", "sync-normal", "fact-cycle", "fact-stock",
        "region-cycle-2", "region-stock-2", "region-cycle", "region-stock",
    ]
    assert interference["coverage"] == {"covered": 2, "total": 2, "ratio": 1.0}
    assert interference["selected_distractor_count"] == 6
    assert interference["omissions"] == []
    assert len(interference["truncated_prelabeled_ids"]) == 4
    assert len(interference["truncated_prelabeled_labels"]) == 4
    assert len(interference["below_threshold_prelabeled_ids"]) == 2
    assert interference["below_threshold_prelabeled_labels"] == [
        "unrelated-coffee", "unrelated-hike",
    ]
    assert interference["incidental_below_threshold_count"] == 14

    selected_scores = {
        item["record_id"]: item["score"] for item in interference["selected_sources"]
    }
    assert selected_scores["sync-board"] > selected_scores["fact-cycle"]
    assert selected_scores["sync-normal"] > selected_scores["fact-cycle"]
    assert selected_scores["fact-cycle"] > selected_scores["region-cycle-2"]
    assert selected_scores["region-stock"] > 0.12
    assert all(
        item["source"].startswith("thread:ea087_seed_")
        for item in interference["selected_sources"]
    )

    # The high-overlap sync records outrank both facts, but the fixed paired
    # case keeps both facts within limit=8; the four cross-SKU records are the
    # eligible records removed by truncation, not by the relevance threshold.
    assert set(interference["truncated_prelabeled_labels"]) == {
        "sku-stock-b", "sku-cycle-b", "sku-stock-c", "sku-cycle-c",
    }


def test_planner_receives_service_context_without_thread_history(tmp_path):
    pytest.importorskip("langgraph.graph")
    from fastapi.testclient import TestClient
    import httpx

    import enterprise_rag.api.main as main_module
    from test_memory_context_path import (
        RecordingPlanner, _auth, _create_thread, _seed, _spy_memory_selection, _submit,
    )
    from test_workbench_api import ANALYST_TOKEN, WorkbenchHarness, _FakeRedisFactory

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
        harness = WorkbenchHarness(monkeypatch)
        harness.memory_store.close()
        harness.memory_store = SQLiteMemoryStore(tmp_path / "ea087_planner.sqlite3")
        harness.planner = RecordingPlanner()
        app = harness.build_app()
        with TestClient(app) as client:
            harness.client = client
            original = httpx.Client.request
            monkeypatch.setattr(httpx.Client, "request", harness.redirect(original))
            try:
                records = (
                    *VALID_FACTS,
                    *INTERFERENCE_DISTRACTORS,
                    *BELOW_THRESHOLD_DISTRACTORS,
                )
                semantic_by_record = {}
                for record in records:
                    response = _seed(
                        client,
                        ANALYST_TOKEN,
                        thread_id=f"ea087_planner_seed_{record.record_id}",
                        run_id=f"run_{record.record_id}",
                        messages=[{"role": "user", "content": "保存设置。"}],
                        occurred_at=(BASE_TIME + timedelta(days=record.day - 1)).isoformat(),
                        facts=[{
                            "kind": "fact",
                            "fact_key": record.fact_key,
                            "content": record.content,
                            "confidence": 0.9,
                        }],
                    )
                    assert len(response["semantic"]) == 1
                    semantic_by_record[record.record_id] = response["semantic"][0]["memory_id"]

                captured_contexts, captured_selected = _spy_memory_selection(monkeypatch)
                harness.planner.reset()
                thread_id = _create_thread(client, ANALYST_TOKEN)
                report = _submit(
                    client, ANALYST_TOKEN, thread_id, str(uuid4()), "inventory", QUERY,
                )
                assert report["report"]["status"] == "completed"
                assert len(captured_contexts) == 1
                assert captured_contexts[0]["query"] == QUERY
                assert captured_contexts[0]["kwargs"]["limit"] == 8
                assert captured_contexts[0]["kwargs"]["working"] == []
                selected = captured_selected[0]["items"]
                assert len(selected) == 8
                assert [item["memory_id"] for item in selected] == [
                    semantic_by_record["sync-board"],
                    semantic_by_record["sync-normal"],
                    semantic_by_record["fact-cycle"],
                    semantic_by_record["fact-stock"],
                    semantic_by_record["region-cycle-2"],
                    semantic_by_record["region-stock-2"],
                    semantic_by_record["region-cycle"],
                    semantic_by_record["region-stock"],
                ]
                assert len(harness.planner.payloads) == 1
                payload = harness.planner.payloads[0]
                assert payload["question"] == QUERY
                assert payload["memory_context"] == selected
                assert payload["memory_context"] == captured_contexts[0]["items"]
                assert payload["thread_history"] == []
            finally:
                harness.memory_store.close()
