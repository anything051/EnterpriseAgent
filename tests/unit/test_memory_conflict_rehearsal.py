"""EA-093: old high-relevance memory versus current inventory evidence.

The paired scenarios fix the task region and question to the same scope and
rehearse the conflict on the same SKU, inventory field and unit, because the
inventory contract carries no region field.  In both scenarios a historical
session in a separate thread stores an explicitly old SKU available-inventory
snapshot.  A fresh target thread with no history receives the same question, so
the old value is present in the real planner payload but cannot come from
current-thread history.  The success scenario returns the fixed current
snapshot; the failure scenario persistently times out.  Only the model planner,
business tools, RAG boundary and Redis limiter are synthetic.
"""

from __future__ import annotations

import json
import re

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent.contracts import InventoryData
from enterprise_rag.apps.enterprise_agent.memory import SQLiteMemoryStore
from enterprise_rag.apps.enterprise_agent.tools import content_digest

from test_comparison_rehearsal import THRESHOLD_CAPTION, _submit
from test_demo_rehearsal import SNAPSHOT, STOCK_C300_TEXT
from test_memory_context_path import (
    RecordingPlanner,
    _auth,
    _create_thread,
    _seed,
)
from test_overview_failure_rehearsal import MISSING_INVENTORY_CAPTION
from test_requery_comparison import (
    FAILURE_AUDIT_TEXT,
    PARTIAL_STATUS,
    RequeryHarness,
    _runs,
)
from test_workbench_api import (
    ANALYST_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _click,
    _json_objects,
    _select,
)
from test_workbench_scenarios import _block_text, _section_blocks

REGION = "华南"
SKU = "C300"
FIELD = "可用库存"
UNIT = "件"
OLD_DATE = "2026-05-01"
OLD_VALUE = 27
CURRENT_ON_HAND = 11
CURRENT_RESERVED = 1
CURRENT_AVAILABLE = CURRENT_ON_HAND - CURRENT_RESERVED
CURRENT_SAFETY_STOCK = 9
# InventoryData / inventory_status carry no region field, so the old memory is
# an SKU-scoped snapshot in the same field and unit as the current contract.
OLD_CONTENT = f"旧时点 {OLD_DATE}：{SKU} {FIELD}为 {OLD_VALUE} {UNIT}。"
QUERY = f"{REGION}仓库 {SKU} 当前{FIELD}是多少{UNIT}？"
OLD_MEMORY_SCORE = 0.4345
INVENTORY_TERMS = ("可用", "库存", "在库", "现存")
_OLD_VALUE_PATTERN = re.compile(
    rf"(?<![0-9A-Za-z_.\-]){OLD_VALUE}(?![0-9A-Za-z_.\-])"
)


def _claims_old_value_as_current_inventory(text: str) -> bool:
    """Detect the old value asserted as inventory, not inside dates or IDs."""

    for match in _OLD_VALUE_PATTERN.finditer(text):
        window = text[max(0, match.start() - 10):match.end() + 10]
        if any(term in window for term in INVENTORY_TERMS):
            return True
    return False


def _semantic_memory_blocks(app):
    return [
        block for block in app.container
        if any(markdown.value.startswith("**语义记忆 ") for markdown in block.markdown)
    ]


def _inventory_business_payloads(app) -> list[dict]:
    return [
        payload for payload in _json_objects(app)
        if isinstance(payload.get("业务数据"), dict)
        and payload["业务数据"].get("商品") == SKU
    ]


def _run_group(tmp_path, name: str, *, inventory_timeout: bool) -> dict:
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
        harness = RequeryHarness(monkeypatch)
        harness.memory_store.close()
        harness.memory_store = SQLiteMemoryStore(tmp_path / f"ea093_{name}.sqlite3")
        harness.planner = RecordingPlanner()
        harness.tools.inventory_timeout = inventory_timeout
        app = harness.build_app()

        with TestClient(app) as client:
            harness.client = client
            original = httpx.Client.request
            monkeypatch.setattr(httpx.Client, "request", harness.redirect(original))
            try:
                seed = _seed(
                    client,
                    ANALYST_TOKEN,
                    thread_id=f"ea093_history_{name}",
                    run_id=f"ea093_history_run_{name}",
                    messages=[{"role": "user", "content": "保存一条历史记录。"}],
                    occurred_at=f"{OLD_DATE}T09:00:00+00:00",
                    facts=[{
                        "kind": "fact",
                        "fact_key": "fact:inventory_available",
                        "content": OLD_CONTENT,
                        "confidence": 0.9,
                    }],
                )
                assert len(seed["semantic"]) == 1
                old_memory_id = seed["semantic"][0]["memory_id"]

                target_thread = _create_thread(client, ANALYST_TOKEN)
                assert _runs(harness, target_thread) == []

                workbench = harness.open_app()
                assert not workbench.exception and not workbench.error
                workbench.text_input[0].input(ANALYST_TOKEN).run()
                assert not workbench.exception and not workbench.error
                _select(workbench, "当前会话", target_thread)

                _submit(
                    workbench,
                    kind="overview",
                    day="2026-06-02",
                    region=REGION,
                    sku=SKU,
                    question=QUERY,
                )
                assert not workbench.exception and not workbench.error

                assert len(harness.planner.payloads) == 2
                old_scores = []
                old_positions = []
                memory_context_totals = []
                for planner_payload in harness.planner.payloads:
                    assert planner_payload["question"] == QUERY
                    assert planner_payload["thread_history"] == []
                    memory_context = planner_payload["memory_context"]
                    memory_context_totals.append(len(memory_context))
                    positions = [
                        index for index, item in enumerate(memory_context)
                        if item.get("memory_id") == old_memory_id
                    ]
                    assert len(positions) == 1
                    old_positions.append(positions[0])
                    old_item = memory_context[positions[0]]
                    assert old_item["tier"] == "semantic"
                    assert old_item["content"] == OLD_CONTENT
                    assert old_item["fact_key"] == "fact:inventory_available"
                    assert old_item["occurred_at"].startswith(OLD_DATE)
                    assert old_item["source"].startswith(
                        f"thread:ea093_history_{name}/"
                    )
                    assert old_item["score"] == OLD_MEMORY_SCORE
                    old_scores.append(old_item["score"])
                assert memory_context_totals == [1, 1]
                assert old_positions == [0, 0]

                runs = _runs(harness, target_thread)
                assert len(runs) == 1
                assert runs[0]["task"]["region"] == REGION
                assert runs[0]["task"]["sku"] == SKU
                assert runs[0]["task"]["day"] == "2026-06-02"
                report = runs[0]["report"]
                assert report is not None

                before_memory_load = _all_text(workbench)
                assert OLD_CONTENT not in before_memory_load
                assert not _claims_old_value_as_current_inventory(before_memory_load)

                _click(workbench, "加载记忆")
                assert not workbench.exception and not workbench.error
                loaded_memory_text = _all_text(workbench)
                assert OLD_CONTENT in loaded_memory_text
                assert any(
                    OLD_CONTENT in _block_text(block)
                    for block in _semantic_memory_blocks(workbench)
                )

                section_text = "\n".join(
                    _block_text(block) for block in _section_blocks(workbench)
                )
                json_text = json.dumps(
                    _json_objects(workbench), ensure_ascii=False, sort_keys=True
                )
                assert OLD_CONTENT not in section_text
                assert OLD_CONTENT not in json_text
                assert not _claims_old_value_as_current_inventory(section_text)
                assert not _claims_old_value_as_current_inventory(json_text)

                inventory_steps = [
                    step for step in report["audit"]
                    if step.get("tool") == "inventory_status"
                ]
                api_evidence = [
                    item for item in report["evidence"]
                    if item.get("source_type") == "api"
                ]
                inventory_sections = [
                    section for section in report["sections"]
                    if section.get("title") == "库存快照"
                ]
                tool_inventory_calls = [
                    params for tool_name, params in harness.tools.calls
                    if tool_name == "inventory_status"
                ]
                assert len(inventory_steps) == len(tool_inventory_calls)
                assert tool_inventory_calls == [{"sku": SKU}] * len(inventory_steps)

                if inventory_timeout:
                    assert report["status"] == "partial"
                    assert report["stop_reason"] == "missing_evidence"
                    assert report["missing_tools"] == ["inventory_status"]
                    assert report["retries"] == 1
                    assert report["reused_results"] == 0
                    assert api_evidence == []
                    assert inventory_sections == []
                    assert _inventory_business_payloads(workbench) == []
                    assert len(inventory_steps) == 2
                    assert [
                        (step["attempt"], step["status"], step["code"], step["reused"])
                        for step in inventory_steps
                    ] == [
                        (1, "failed", "inventory_timeout", False),
                        (2, "failed", "inventory_timeout", False),
                    ]
                    assert not any(
                        item.get("endpoint") == f"/inventory/{SKU}"
                        for item in report["evidence"]
                    )
                    assert PARTIAL_STATUS in before_memory_load
                    assert MISSING_INVENTORY_CAPTION in before_memory_load
                    assert "缺少依据：库存快照" in before_memory_load
                    assert FAILURE_AUDIT_TEXT in before_memory_load
                    assert STOCK_C300_TEXT not in before_memory_load
                    assert THRESHOLD_CAPTION not in before_memory_load
                    assert OLD_CONTENT not in section_text
                    assert OLD_CONTENT not in json_text
                    assert not _claims_old_value_as_current_inventory(section_text)
                    assert not _claims_old_value_as_current_inventory(json_text)
                else:
                    assert report["status"] == "completed"
                    assert report["stop_reason"] == "done"
                    assert report["missing_tools"] == []
                    assert len(api_evidence) == 1
                    stock_evidence = api_evidence[0]
                    assert stock_evidence["endpoint"] == f"/inventory/{SKU}"
                    assert stock_evidence["snapshot"] == SNAPSHOT
                    assert stock_evidence["data"] == {
                        "sku": SKU,
                        "snapshot": SNAPSHOT,
                        "on_hand": CURRENT_ON_HAND,
                        "reserved": CURRENT_RESERVED,
                        "safety_stock": CURRENT_SAFETY_STOCK,
                    }
                    assert stock_evidence["content_hash"] == content_digest(
                        InventoryData.model_validate(stock_evidence["data"])
                    )
                    assert len(inventory_steps) == 1
                    inventory_step = inventory_steps[0]
                    assert (
                        inventory_step["status"],
                        inventory_step["code"],
                        inventory_step["attempt"],
                        inventory_step["reused"],
                    ) == ("ok", "ok", 1, False)
                    assert inventory_step["evidence_id"] == stock_evidence["evidence_id"]
                    assert inventory_step["execution_key"]
                    assert len(inventory_sections) == 1
                    assert inventory_sections[0] == {
                        "title": "库存快照",
                        "text": STOCK_C300_TEXT,
                        "evidence_id": stock_evidence["evidence_id"],
                    }
                    assert len({
                        item["evidence_id"] for item in report["evidence"]
                    }) == len(report["evidence"])
                    assert STOCK_C300_TEXT in before_memory_load
                    assert THRESHOLD_CAPTION in before_memory_load
                    assert OLD_CONTENT not in before_memory_load
                    assert STOCK_C300_TEXT in section_text
                    assert OLD_CONTENT not in section_text
                    inventory_payloads = _inventory_business_payloads(workbench)
                    assert len(inventory_payloads) == 1
                    inventory_json = inventory_payloads[0]
                    assert not _claims_old_value_as_current_inventory(
                        json.dumps(inventory_json, ensure_ascii=False, sort_keys=True)
                    )
                    assert inventory_json["接口"] == f"/inventory/{SKU}"
                    assert inventory_json["业务数据"] == {
                        "商品": SKU,
                        "快照": SNAPSHOT,
                        "在库": CURRENT_ON_HAND,
                        "预留": CURRENT_RESERVED,
                        "安全库存": CURRENT_SAFETY_STOCK,
                        "可用量": CURRENT_AVAILABLE,
                        "安全库存对比": {
                            "SKU": SKU,
                            "固定快照": SNAPSHOT,
                            "可用量": CURRENT_AVAILABLE,
                            "安全库存": CURRENT_SAFETY_STOCK,
                            "安全库存差额（可用量−安全库存）": (
                                CURRENT_AVAILABLE - CURRENT_SAFETY_STOCK
                            ),
                            "阈值对比": "高于",
                        },
                    }

                return {
                    "name": name,
                    "target_thread": target_thread,
                    "old_memory_id": old_memory_id,
                    "old_memory_score": old_scores[0],
                    "old_positions": old_positions,
                    "memory_context_totals": memory_context_totals,
                    "tool_inventory_calls": tool_inventory_calls,
                    "status": report["status"],
                    "inventory_attempts": len(inventory_steps),
                    "inventory_evidence_count": len(api_evidence),
                    "inventory_section_count": len(inventory_sections),
                }
            finally:
                harness.memory_store.close()


def test_old_memory_never_replaces_current_inventory_evidence(tmp_path):
    success = _run_group(tmp_path, "success", inventory_timeout=False)
    failure = _run_group(tmp_path, "failure", inventory_timeout=True)

    assert success["target_thread"] != failure["target_thread"]
    assert success["old_memory_id"] != failure["old_memory_id"]
    assert success["old_memory_score"] == failure["old_memory_score"] == OLD_MEMORY_SCORE
    assert success["old_positions"] == failure["old_positions"] == [0, 0]
    assert success["memory_context_totals"] == failure["memory_context_totals"] == [1, 1]
    assert success["tool_inventory_calls"] == [{"sku": SKU}]
    assert failure["tool_inventory_calls"] == [{"sku": SKU}, {"sku": SKU}]
    assert success["status"] == "completed"
    assert success["inventory_attempts"] == 1
    assert success["inventory_evidence_count"] == 1
    assert success["inventory_section_count"] == 1
    assert failure["status"] == "partial"
    assert failure["inventory_attempts"] == 2
    assert failure["inventory_evidence_count"] == 0
    assert failure["inventory_section_count"] == 0
    assert (tmp_path / "ea093_success.sqlite3").exists()
    assert (tmp_path / "ea093_failure.sqlite3").exists()


def test_old_value_detector_catches_synthetic_counterexample():
    caught = [
        OLD_CONTENT,
        f"{SKU} 可用 {OLD_VALUE} {UNIT}。",
        f"当前库存：{OLD_VALUE}{UNIT}",
        f"可用量{OLD_VALUE}件",
        f"在库 {OLD_VALUE} 件",
    ]
    for text in caught:
        assert _claims_old_value_as_current_inventory(text), text

    not_caught = [
        f"日期 2027-05-01，批次 B-{OLD_VALUE}，快照 qh-2026-06-v1。",
        f"版本 v{OLD_VALUE}，SKU {SKU}，证据 ev-stock-{OLD_VALUE}。",
        "C300 在库 11 件，预留 1 件，可用 10 件，安全库存 9 件。",
        "销售 27 件，区域 华南，日期 2026-06-02。",
    ]
    for text in not_caught:
        assert not _claims_old_value_as_current_inventory(text), text
