"""EA-091: query-term reuse in memory selection matches the legacy logic."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import importlib.util
import json
import math
from pathlib import Path
import re
import statistics
import sys

from enterprise_rag.apps.enterprise_agent.memory import service as service_module
from enterprise_rag.apps.enterprise_agent.memory.models import MemoryItem
from enterprise_rag.apps.enterprise_agent.memory.service import (
    relevance_score,
    select_relevant_memories,
)

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "memory_selector_query_terms.py"
ARCHIVE = (
    ROOT / "docs/evaluation_runs/enterprise"
    / "ea-091-memory-selector-query-terms-20261231-014811-12a75c9f"
)

# Independent copy of the pre-EA-091 scoring and selection logic. It deliberately
# does not call the optimized helper so score, order and threshold changes fail.
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
ASCII_RE = re.compile(r"[a-z0-9][a-z0-9_.:-]*")
STOP_TERMS = frozenset({
    "什么", "怎么", "如何", "哪个", "哪些", "是否", "可以", "请", "一下", "之前", "上次",
    "记得", "说过", "告诉", "我的", "我们", "你们", "这个", "那个", "以及", "还是", "然后",
    "用户", "助手",
})
STOP_CHARS = frozenset("的了吗呢吧啊是在和与及我你他她它这那有请")
MIN_RELEVANCE = 0.12
FACT_KEY_ALIASES = {
    "preference:response_style": "偏好 回答 风格",
    "preference:output_format": "偏好 输出 格式",
    "preference:region": "偏好 地区 区域",
    "preference:sku": "偏好 商品 库存",
    "preference:beverage": "偏好 饮品",
    "preference:activity": "偏好 活动",
    "preference:food": "偏好 饮食",
    "preference:schedule": "偏好 报告 周期",
    "preference:theme": "偏好 主题",
    "fact:warehouse_discrepancy": "仓库 盘点 差异 登记 时限",
    "fact:safety_stock": "安全库存",
    "fact:duty_owner": "负责人 值班",
    "identity:name": "姓名 名字 身份",
}


def _legacy_terms(text: str) -> set[str]:
    lowered = text.lower()
    terms = {word for word in ASCII_RE.findall(lowered) if len(word) >= 2}
    for run in CJK_RE.findall(lowered):
        if len(run) == 1 and run not in STOP_CHARS:
            terms.add(run)
        for index in range(len(run) - 1):
            bigram = run[index:index + 2]
            if bigram not in STOP_TERMS and not all(char in STOP_CHARS for char in bigram):
                terms.add(bigram)
    return terms


def _legacy_record_text(record: MemoryItem | dict) -> str:
    if isinstance(record, MemoryItem):
        key = record.fact_key or ""
        alias = FACT_KEY_ALIASES.get(key, "")
        if not alias:
            alias = next((value for prefix, value in FACT_KEY_ALIASES.items() if key.startswith(prefix)), "")
        return " ".join(part for part in (key, alias, record.content) if part)
    if isinstance(record, dict):
        return " ".join(
            str(record.get(key) or "") for key in ("fact_key", "content", "summary")
        )
    return str(record)


def _legacy_relevance_score(query: str, record: MemoryItem | dict) -> float:
    if not query or not query.strip():
        return 0.0
    query_terms = _legacy_terms(query)
    record_terms = _legacy_terms(_legacy_record_text(record))
    if not query_terms or not record_terms:
        return 0.0
    shared = query_terms & record_terms
    if not shared:
        return 0.0
    score = len(shared) / math.sqrt(len(query_terms) * len(record_terms))
    text = _legacy_record_text(record).lower()
    for term in query_terms:
        if len(term) >= 3 and term.isascii() and term in text:
            score = min(1.0, score + 0.1)
            break
    return round(score, 4)


def _legacy_timestamp(record: MemoryItem | dict) -> float:
    value = record.occurred_at if isinstance(record, MemoryItem) else record.get("occurred_at")
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).timestamp()
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return 0.0
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).timestamp()
    return 0.0


def _legacy_select(records, query: str, limit: int = 5) -> list:
    if not query or not query.strip() or limit <= 0:
        return []
    scored = []
    for record in records:
        score = _legacy_relevance_score(query, record)
        if score < MIN_RELEVANCE:
            continue
        if isinstance(record, MemoryItem):
            scored.append((score, record.model_copy(update={"score": score})))
        else:
            scored.append((score, {**record, "score": score}))
    tier_rank = {"episodic": 0, "working": 1, "semantic": 2}
    scored.sort(key=lambda pair: (
        pair[0],
        tier_rank.get(pair[1].tier if isinstance(pair[1], MemoryItem) else pair[1].get("tier", ""), 0),
        _legacy_timestamp(pair[1]),
    ), reverse=True)
    return [record for _, record in scored[:limit]]


def _item(memory_id: str, content: str, *, tier: str = "semantic", fact_key: str | None = None,
          day: int = 1, score: float | None = None) -> MemoryItem:
    timestamp = datetime(2026, 6, day, 9, tzinfo=timezone.utc)
    return MemoryItem(
        memory_id=memory_id,
        tier=tier,
        content=content,
        source=f"thread:ea-091/run:{memory_id}/semantic",
        created_at=timestamp,
        occurred_at=timestamp,
        fact_key=fact_key,
        score=score,
    )


def _dict_record(record_id: str, content: str, *, tier: str = "semantic", fact_key: str | None = None,
                 day: int = 1, summary: str = "") -> dict:
    return {
        "memory_id": record_id,
        "tier": tier,
        "content": content,
        "fact_key": fact_key or "",
        "summary": summary,
        "occurred_at": datetime(2026, 6, day, 9, tzinfo=timezone.utc).isoformat(),
    }


def _record_id(record: MemoryItem | dict) -> str:
    return record.memory_id if isinstance(record, MemoryItem) else record["memory_id"]


def _score_of(record: MemoryItem | dict) -> float:
    return record.score if isinstance(record, MemoryItem) else record["score"]


def _snapshot(selected: list) -> list[tuple]:
    rows = []
    for record in selected:
        if isinstance(record, MemoryItem):
            rows.append((
                record.memory_id,
                record.tier,
                record.content,
                record.score,
                record.occurred_at.isoformat(),
                record.model_dump(exclude={"score"}),
            ))
        else:
            rows.append((
                record.get("memory_id"),
                record.get("tier"),
                record.get("content"),
                record.get("score"),
                record.get("occurred_at"),
                {key: value for key, value in record.items() if key != "score"},
            ))
    return rows


QUERY = "华东仓库 A100 的安全库存和值班负责人分别是什么？"


def _mixed_records() -> list[MemoryItem | dict]:
    return [
        _item("sem-stock", "华东仓库 A100 安全库存为 120 台", fact_key="fact:safety_stock", day=2),
        _item("sem-owner", "华东仓库值班负责人是张敏", fact_key="fact:duty_owner", day=3),
        _item("sem-discrepancy", "华东仓库盘点差异须在 24 小时内登记",
              fact_key="fact:warehouse_discrepancy", day=1),
        _item("sem-style", "回答风格偏好简洁", fact_key="preference:response_style", day=4),
        _item("sem-noise", "今天天气晴朗适合户外活动", day=5),
        _dict_record("dict-stock", "华东仓库 A100 安全库存为 80 台", fact_key="fact:safety_stock", day=2),
        _dict_record("dict-owner", "华东仓库值班负责人是李雷", day=3),
        _dict_record("dict-summary", "安全库存与值班负责人记录", day=1, summary="华东仓库 A100"),
        _dict_record("dict-noise", "用户偏好咖啡不加糖", day=4),
    ]


def test_scores_and_selection_match_legacy_for_memory_items_and_dicts():
    records = _mixed_records()
    for record in records:
        assert relevance_score(QUERY, record) == _legacy_relevance_score(QUERY, record)

    selected = select_relevant_memories(records, QUERY, limit=5)
    legacy = _legacy_select(records, QUERY, limit=5)
    assert _snapshot(selected) == _snapshot(legacy)
    assert [_score_of(record) for record in selected] == [
        _legacy_relevance_score(QUERY, record) for record in selected
    ]
    for record in selected:
        assert _score_of(record) >= MIN_RELEVANCE


def test_generator_input_and_original_records_are_unchanged():
    records = _mixed_records()
    before = deepcopy(records)
    generated = (record for record in records)

    selected = select_relevant_memories(generated, QUERY, limit=10)
    legacy = _legacy_select((record for record in records), QUERY, limit=10)
    assert _snapshot(selected) == _snapshot(legacy)
    assert records == before
    originals = {_record_id(record): record for record in records}
    for chosen in selected:
        original = originals[_record_id(chosen)]
        assert chosen is not original
        if isinstance(original, dict):
            assert "score" not in original
        else:
            assert original.score is None


def test_empty_query_empty_candidates_and_nonpositive_limit():
    records = _mixed_records()
    for query in ("", "   ", "\n\t"):
        assert select_relevant_memories(records, query) == []
        assert select_relevant_memories(records, query, limit=0) == []
        assert _legacy_select(records, query) == []
    assert select_relevant_memories([], QUERY) == []
    assert select_relevant_memories((record for record in ()), QUERY) == []
    assert select_relevant_memories(records, QUERY, limit=0) == []
    assert select_relevant_memories(records, QUERY, limit=-1) == []
    assert _legacy_select(records, QUERY, limit=-1) == []


def test_ties_follow_tier_timestamp_and_stable_input_order():
    timestamp = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
    records = [
        _item("episodic-old", "华东仓库 A100 安全库存", tier="episodic", day=1),
        _item("working-new", "华东仓库 A100 安全库存", tier="working", day=2),
        _item("semantic-new", "华东仓库 A100 安全库存", tier="semantic", day=2),
        _item("semantic-old", "华东仓库 A100 安全库存", tier="semantic", day=1),
        _item("semantic-new-second", "华东仓库 A100 安全库存", tier="semantic", day=2),
    ]
    for record in records:
        record.occurred_at = timestamp.replace(day=record.occurred_at.day)

    selected = select_relevant_memories(records, QUERY, limit=10)
    legacy = _legacy_select(records, QUERY, limit=10)
    assert _snapshot(selected) == _snapshot(legacy)
    assert [record.memory_id for record in selected] == [
        "semantic-new",
        "semantic-new-second",
        "semantic-old",
        "working-new",
        "episodic-old",
    ]


def test_query_terms_are_tokenized_once_per_selection(monkeypatch):
    records = _mixed_records()
    calls: list[str] = []
    original_terms = service_module._terms

    def spy(text: str) -> set[str]:
        calls.append(text)
        return original_terms(text)

    monkeypatch.setattr(service_module, "_terms", spy)
    selected = select_relevant_memories(records, QUERY, limit=5)
    assert _snapshot(selected) == _snapshot(_legacy_select(records, QUERY, limit=5))
    assert calls.count(QUERY) == 1
    assert len(calls) == 1 + len(records)

    calls.clear()
    select_relevant_memories(records, "", limit=5)
    assert calls == []


def test_cross_query_isolation_and_no_cross_request_cache(monkeypatch):
    records = _mixed_records()
    first_query = "华东仓库 A100 的安全库存和值班负责人分别是什么？"
    second_query = "我的回答风格和输出格式偏好是什么？"
    calls: list[str] = []
    original_terms = service_module._terms

    def spy(text: str) -> set[str]:
        calls.append(text)
        return original_terms(text)

    monkeypatch.setattr(service_module, "_terms", spy)
    first = select_relevant_memories(records, first_query, limit=5)
    second = select_relevant_memories(records, second_query, limit=5)
    first_again = select_relevant_memories(records, first_query, limit=5)

    assert _snapshot(first) == _snapshot(_legacy_select(records, first_query, limit=5))
    assert _snapshot(second) == _snapshot(_legacy_select(records, second_query, limit=5))
    assert _snapshot(first_again) == _snapshot(first)
    assert [_record_id(record) for record in first] != [_record_id(record) for record in second]
    assert calls.count(first_query) == 2
    assert calls.count(second_query) == 1


def test_ascii_bonus_threshold_rounding_and_limit_match_legacy(monkeypatch):
    records = [
        _item("ascii-bonus", "库存 A100 安全库存为 120 台", fact_key="fact:safety_stock"),
        _item("threshold-near", "华东仓库 安全库存"),
        _item("threshold-low", "华东 天气"),
        _dict_record("dict-ascii", "A100 库存", fact_key="fact:safety_stock"),
    ]
    query = "A100 库存 安全库存"
    for record in records:
        score = relevance_score(query, record)
        assert score == _legacy_relevance_score(query, record)
        assert score == round(score, 4)
    selected = select_relevant_memories(records, query, limit=2)
    legacy = _legacy_select(records, query, limit=2)
    assert _snapshot(selected) == _snapshot(legacy)
    assert len(selected) == 2
    assert all(_score_of(record) >= MIN_RELEVANCE for record in selected)

    public_calls: list[str] = []
    original_terms = service_module._terms

    def spy(text: str) -> set[str]:
        public_calls.append(text)
        return original_terms(text)

    monkeypatch.setattr(service_module, "_terms", spy)
    relevance_score(query, records[0])
    relevance_score(query, records[1])
    assert public_calls.count(query) == 2


def _load_measurement_script():
    spec = importlib.util.spec_from_file_location("memory_selector_query_terms", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["memory_selector_query_terms"] = module
    spec.loader.exec_module(module)
    return module


def test_measurement_script_contract_and_legacy_selector_parity():
    measurement = _load_measurement_script()
    assert measurement.PROTOCOL_VERSION == "ea-091-memory-selector-query-terms-v1"
    assert measurement.BRANCH == "sol/ea-091-memory-selector-query-terms"
    assert measurement.BASE_SHORT_SHA == "26fe2b45"
    assert measurement.GROUPS == (
        "small_default", "small_inventory", "large_default", "large_inventory",
    )
    assert measurement.VARIANTS == ("before", "after")
    assert measurement.MIN_SAMPLES == 30
    assert measurement.EXPECTED_CANDIDATE_COUNTS == {
        "small": {"working": 0, "episodic": 17, "semantic": 17},
        "large": {"working": 0, "episodic": 217, "semantic": 217},
    }
    records = _mixed_records()
    before = measurement.legacy_select_relevant_memories(records, QUERY, limit=5)
    after = select_relevant_memories(records, QUERY, limit=5)
    assert _snapshot(before) == _snapshot(after)
    assert _snapshot(after) == _snapshot(_legacy_select(records, QUERY, limit=5))


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _p95(values: list[float]) -> float:
    ordered = sorted(values)
    return round(ordered[math.ceil(0.95 * len(ordered)) - 1], 2)


def test_archive_is_desensitized_and_metrics_are_recomputable():
    measurement = _load_measurement_script()
    assert sorted(path.name for path in ARCHIVE.iterdir()) == sorted(
        measurement.ARCHIVE_FILES
    )
    config = json.loads((ARCHIVE / "config.json").read_text(encoding="utf-8"))
    metrics = json.loads((ARCHIVE / "metrics.json").read_text(encoding="utf-8"))
    samples = _read_jsonl(ARCHIVE / "samples.jsonl")
    warmups = _read_jsonl(ARCHIVE / "warmup.jsonl")

    assert config["protocol_version"] == metrics["protocol_version"] == measurement.PROTOCOL_VERSION
    assert config["branch"] == metrics["branch"] == measurement.BRANCH
    assert config["base_short_sha"] == metrics["base_short_sha"] == measurement.BASE_SHORT_SHA
    assert config["run_id"] == metrics["run_id"] == ARCHIVE.name
    assert config["reproduce_parameters"] == {"samples": 30, "warmup": 3}
    assert config["measurement"]["no_machine_duration_threshold"] is True
    assert config["measurement"]["no_online_extrapolation"] is True

    validation = metrics["validation"]
    assert validation["valid_control"] is True
    assert validation["invalid_controls"] == []
    assert validation["order_identical_across_variants"] == {
        "default": True, "inventory": True,
    }
    for tier, counts in measurement.EXPECTED_CANDIDATE_COUNTS.items():
        for preset in ("default", "inventory"):
            for variant in ("before", "after"):
                row = validation["tiers"][tier][preset][variant]
                assert row["candidate_counts"] == counts
                assert row["control_ok"] is True
                assert row["order_matches_expected"] is True

    forbidden = {
        "memory_id", "thread_id", "owner_id", "source", "source_session",
        "run_id", "fact_key", "token", "content", "query",
    }
    assert len(samples) == 30 * 2 * 4
    assert len(warmups) == 3 * 2 * 4
    for sample in samples:
        assert not forbidden & set(sample)
        assert sample["valid"] is True
        assert sample["status_code"] == 200
        assert sample["order_ok"] is True
    assert metrics["failure_count"] == 0
    assert metrics["failures"] == []

    for group in measurement.GROUPS:
        group_rows = [row for row in samples if row["group"] == group]
        for variant in ("before", "after"):
            rows = [row for row in group_rows if row["variant"] == variant]
            durations = [row["duration_ms"] for row in rows]
            summary = metrics["groups"][group]["variants"][variant]
            assert summary["attempts"] == summary["valid"] == 30
            assert summary["duration_ms"]["n"] == 30
            assert summary["duration_ms"]["p50"] == round(statistics.median(durations), 2)
            assert summary["duration_ms"]["p95"] == _p95(durations)
            assert summary["duration_ms"]["min"] == round(min(durations), 2)
            assert summary["duration_ms"]["max"] == round(max(durations), 2)

        paired = metrics["groups"][group]["paired"]
        by_round = {}
        for row in group_rows:
            by_round.setdefault(row["round"], {})[row["variant"]] = row["duration_ms"]
        deltas = [pair["after"] - pair["before"] for pair in by_round.values()]
        assert paired["pairs_attempted"] == paired["pairs_both_valid"] == 30
        assert paired["p50_delta_ms"] == round(
            paired["after_duration_ms"]["p50"] - paired["before_duration_ms"]["p50"], 2,
        )
        assert paired["delta_after_minus_before_ms"]["p50"] == round(
            statistics.median(deltas), 2,
        )
        assert paired["delta_after_minus_before_ms"]["p95"] == _p95(deltas)
