"""EA-086 offline synthetic ranking contrast: record-side precision vs 085 baseline.

Isolated experiment only. It does not modify product code, the EA-085 fixed case
set, or any public/holdout data. The contrast scorer reads only query text and
record text (fact_key/content/summary); it never reads relevance labels, memory
IDs, sample order, or hardcoded answers. Failures are retained and reported.

Pre-frozen counterexamples (COUNTEREXAMPLE_CASES) were fixed before evaluating the
contrast scorer to probe its known failure modes: short meta/generic records and
zero-relevant leakage. They are not tuned against the results.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import importlib.util
from pathlib import Path

from enterprise_rag.apps.enterprise_agent.memory import select_relevant_memories
from enterprise_rag.apps.enterprise_agent.memory.models import MemoryItem
from enterprise_rag.apps.enterprise_agent.memory.service import (
    MIN_RELEVANCE,
    _record_text,
    _terms,
    _timestamp,
)

K_VALUES = (1, 5)


def _load_085_baseline():
    path = Path(__file__).with_name("test_memory_retrieval_distractors.py")
    spec = importlib.util.spec_from_file_location("ea085_baseline", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


BASELINE_085 = _load_085_baseline()
TWO_RELEVANT_CASES = BASELINE_085.TWO_RELEVANT_CASES
ZERO_RELEVANT_CASES = BASELINE_085.ZERO_RELEVANT_CASES


@dataclass(frozen=True)
class ContrastCase:
    case_id: str
    query: str
    relevant_ids: frozenset[str]
    records: tuple[MemoryItem, ...]


def _memory(memory_id: str, content: str, *, fact_key: str | None = None, day: int) -> MemoryItem:
    timestamp = datetime(2026, 7, day, 9, tzinfo=timezone.utc)
    return MemoryItem(
        memory_id=memory_id,
        tier="semantic",
        content=content,
        source=f"thread:ea-086/run:{memory_id}/semantic",
        created_at=timestamp,
        occurred_at=timestamp,
        fact_key=fact_key,
    )


# Frozen before running the contrast scorer. Each probes a known weakness of
# record-side precision: short meta records, short generic records, and
# zero-relevant leakage through a shared generic term.
COUNTEREXAMPLE_CASES = (
    ContrastCase(
        case_id="cx1-short-mention",
        query="华东仓库 A100 安全库存和补货周期是什么？",
        relevant_ids=frozenset({"cx1-r1", "cx1-r2"}),
        records=(
            _memory("cx1-r1", "华东仓库 A100 安全库存为 120 台", day=1),
            _memory("cx1-r2", "华东仓库 A100 补货周期为 7 天", day=2),
            _memory("cx1-d1", "华东仓库安全库存和补货周期已登记", day=3),
            _memory("cx1-d2", "华南仓库 A100 安全库存为 80 台", day=4),
        ),
    ),
    ContrastCase(
        case_id="cx2-zero-generic",
        query="用户偏好什么饮品？",
        relevant_ids=frozenset(),
        records=(
            _memory("cx2-d1", "用户偏好", day=1),
            _memory("cx2-d2", "华东仓库 A100 安全库存为 120 台", day=2),
        ),
    ),
    ContrastCase(
        case_id="cx3-meta-mention",
        query="华东仓库盘点差异登记时限是什么？",
        relevant_ids=frozenset({"cx3-r1"}),
        records=(
            _memory("cx3-r1", "华东仓库盘点差异须在 24 小时内登记", day=1),
            _memory("cx3-d1", "华东仓库盘点差异登记时限已更新", day=2),
            _memory("cx3-d2", "华南仓库盘点差异须在 48 小时内登记", day=3),
        ),
    ),
)


def contrast_score(query: str, record: MemoryItem | dict) -> float:
    """Record-side precision: fraction of record terms covered by the query.

    Reads only query text and record text; no memory_id, labels, sample index,
    or hardcoded answers. Uses the same tokenizer and threshold as the product
    baseline so the contrast is a single ranking-formula change.
    """
    if not query or not query.strip():
        return 0.0
    query_terms = _terms(query)
    record_terms = _terms(_record_text(record))
    if not query_terms or not record_terms:
        return 0.0
    shared = query_terms & record_terms
    if not shared:
        return 0.0
    return round(len(shared) / len(record_terms), 4)


def contrast_select(records, query: str, limit: int = 5) -> list:
    """Rank records by contrast_score with the baseline threshold and tie-breaks."""
    if not query or not query.strip() or limit <= 0:
        return []
    scored = []
    for record in records:
        score = contrast_score(query, record)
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
        _timestamp(pair[1]),
    ), reverse=True)
    return [record for _, record in scored[:limit]]


def _summarize_selected(
    case_id: str,
    relevant_ids: frozenset[str],
    selected_ids: list[str],
) -> dict:
    hits = [memory_id for memory_id in selected_ids if memory_id in relevant_ids]
    false_positive_ids = [memory_id for memory_id in selected_ids if memory_id not in relevant_ids]
    if not relevant_ids:
        return {
            "case_id": case_id,
            "selected_ids": selected_ids,
            "hits": len(hits),
            "hit": None,
            "recall": None,
            "false_positive_ids": false_positive_ids,
        }
    return {
        "case_id": case_id,
        "selected_ids": selected_ids,
        "hits": len(hits),
        "hit": 1 if hits else 0,
        "recall": len(hits) / len(relevant_ids),
        "false_positive_ids": false_positive_ids,
    }


def _evaluate(ranker, cases, k: int) -> dict:
    positive = [
        _summarize_selected(
            case.case_id,
            case.relevant_ids,
            [item.memory_id for item in ranker(case.records, case.query, limit=k)],
        )
        for case in cases
        if case.relevant_ids
    ]
    zero = [
        _summarize_selected(
            case.case_id,
            case.relevant_ids,
            [item.memory_id for item in ranker(case.records, case.query, limit=k)],
        )
        for case in cases
        if not case.relevant_ids
    ]
    return {
        "two_relevant": positive,
        "zero_relevant": zero,
        "macro_hit": round(sum(item["hit"] for item in positive) / len(positive), 4),
        "macro_recall": round(sum(item["recall"] for item in positive) / len(positive), 4),
        "total_hits": sum(item["hits"] for item in positive),
    }


def build_contrast_report() -> dict:
    """Same-metric comparison of 085 baseline and contrast on original + frozen cases."""
    baseline_ranker = select_relevant_memories
    original_cases = (*TWO_RELEVANT_CASES, *ZERO_RELEVANT_CASES)
    report = {}
    for k in K_VALUES:
        report[k] = {
            "original_baseline": _evaluate(baseline_ranker, original_cases, k),
            "original_contrast": _evaluate(contrast_select, original_cases, k),
            "counterexample_baseline": _evaluate(baseline_ranker, COUNTEREXAMPLE_CASES, k),
            "counterexample_contrast": _evaluate(contrast_select, COUNTEREXAMPLE_CASES, k),
        }
    return report


def test_original_085_set_is_reused_unchanged():
    assert [case.case_id for case in TWO_RELEVANT_CASES] == ["q1", "q2", "q3", "q4"]
    assert [case.case_id for case in ZERO_RELEVANT_CASES] == ["zero-weather", "zero-beverage"]
    assert all(len(case.relevant_ids) == 2 for case in TWO_RELEVANT_CASES)
    assert all(len(case.records) == 6 for case in TWO_RELEVANT_CASES)


def test_contrast_score_ignores_memory_id_tier_and_order():
    case = TWO_RELEVANT_CASES[0]
    renamed = [
        record.model_copy(update={"memory_id": f"renamed-{index}", "tier": "episodic"})
        for index, record in enumerate(case.records)
    ]
    for original, alias in zip(case.records, renamed):
        assert contrast_score(case.query, original) == contrast_score(case.query, alias)
    forward = [item.memory_id for item in contrast_select(case.records, case.query, limit=5)]
    reversed_ids = [item.memory_id for item in contrast_select(tuple(reversed(case.records)), case.query, limit=5)]
    assert forward == reversed_ids


def test_contrast_score_reads_only_query_and_record_text():
    first = _memory("id-a", "华东仓库 A100 安全库存为 120 台", day=1)
    second = _memory("id-b", "华东仓库 A100 安全库存为 120 台", day=9)
    assert contrast_score("华东仓库 A100 安全库存", first) == contrast_score(
        "华东仓库 A100 安全库存", second
    )
    assert contrast_score("华东仓库 A100 安全库存", first) > 0.0
    assert contrast_score("", first) == 0.0
    assert contrast_score("华东仓库 A100 安全库存", _memory("id-c", "今天天气如何", day=1)) == 0.0


def test_original_085_baseline_reproduces_085_numbers():
    report = build_contrast_report()
    assert report[1]["original_baseline"]["macro_hit"] == 0.25
    assert report[1]["original_baseline"]["macro_recall"] == 0.125
    assert report[1]["original_baseline"]["total_hits"] == 1
    assert report[5]["original_baseline"]["macro_hit"] == 1.0
    assert report[5]["original_baseline"]["macro_recall"] == 1.0
    assert report[5]["original_baseline"]["total_hits"] == 8


def test_original_085_contrast_k1_k5_same_metric_reporting():
    report = build_contrast_report()
    assert report[1]["original_contrast"]["macro_hit"] == 0.75
    assert report[1]["original_contrast"]["macro_recall"] == 0.375
    assert report[1]["original_contrast"]["total_hits"] == 3
    assert report[5]["original_contrast"]["macro_hit"] == 1.0
    assert report[5]["original_contrast"]["macro_recall"] == 1.0
    assert report[5]["original_contrast"]["total_hits"] == 8
    k1 = {item["case_id"]: item for item in report[1]["original_contrast"]["two_relevant"]}
    assert k1["q1"]["selected_ids"] == ["q1-d3"]
    assert k1["q1"]["hit"] == 0
    assert k1["q2"]["recall"] == 0.5
    assert k1["q3"]["selected_ids"] == ["q3-r2"]
    assert k1["q4"]["selected_ids"] == ["q4-r2"]


def test_zero_relevant_controls_stay_separate_and_retain_false_positive():
    report = build_contrast_report()
    for k in K_VALUES:
        for ranker in ("original_baseline", "original_contrast"):
            zero = {item["case_id"]: item for item in report[k][ranker]["zero_relevant"]}
            assert zero["zero-weather"]["selected_ids"] == []
            assert zero["zero-weather"]["hit"] is None
            assert zero["zero-weather"]["recall"] is None
            assert zero["zero-beverage"]["selected_ids"] == ["zero-beverage-d2"]
            assert zero["zero-beverage"]["false_positive_ids"] == ["zero-beverage-d2"]
            assert zero["zero-beverage"]["hit"] is None
            assert zero["zero-beverage"]["recall"] is None


def test_prefrozen_counterexamples_retain_contrast_failures():
    report = build_contrast_report()
    k1_contrast = {item["case_id"]: item for item in report[1]["counterexample_contrast"]["two_relevant"]}
    assert k1_contrast["cx1-short-mention"]["selected_ids"] == ["cx1-r2"]
    assert k1_contrast["cx1-short-mention"]["recall"] == 0.5
    assert k1_contrast["cx3-meta-mention"]["selected_ids"] == ["cx3-d1"]
    assert k1_contrast["cx3-meta-mention"]["hit"] == 0
    zero = {item["case_id"]: item for item in report[1]["counterexample_contrast"]["zero_relevant"]}
    assert zero["cx2-zero-generic"]["selected_ids"] == ["cx2-d1"]
    assert zero["cx2-zero-generic"]["false_positive_ids"] == ["cx2-d1"]
    assert report[1]["counterexample_contrast"]["macro_hit"] == 0.5
    assert report[1]["counterexample_contrast"]["macro_recall"] == 0.25
    k5_contrast = report[5]["counterexample_contrast"]
    assert k5_contrast["macro_hit"] == 1.0
    assert k5_contrast["macro_recall"] == 1.0
