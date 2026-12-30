"""Offline synthetic regression for memory retrieval under business distractors."""

from dataclasses import dataclass
from datetime import datetime, timezone

from enterprise_rag.apps.enterprise_agent.memory import select_relevant_memories
from enterprise_rag.apps.enterprise_agent.memory.models import MemoryItem

K_VALUES = (1, 5)


@dataclass(frozen=True)
class RetrievalCase:
    case_id: str
    query: str
    relevant_ids: frozenset[str]
    records: tuple[MemoryItem, ...]


def _memory(memory_id: str, content: str, *, fact_key: str | None = None, day: int) -> MemoryItem:
    timestamp = datetime(2026, 6, day, 9, tzinfo=timezone.utc)
    return MemoryItem(
        memory_id=memory_id,
        tier="semantic",
        content=content,
        source=f"thread:ea-085/run:{memory_id}/semantic",
        created_at=timestamp,
        occurred_at=timestamp,
        fact_key=fact_key,
    )


TWO_RELEVANT_CASES = (
    RetrievalCase(
        case_id="q1",
        query="华东仓库 A100 的安全库存和值班负责人分别是什么？",
        relevant_ids=frozenset({"q1-r1", "q1-r2"}),
        records=(
            _memory("q1-r1", "华东仓库 A100 安全库存为 120 台", fact_key="fact:safety_stock", day=1),
            _memory("q1-r2", "华东仓库值班负责人是张敏", fact_key="fact:duty_owner", day=2),
            _memory("q1-d1", "华南仓库 A100 安全库存为 80 台", fact_key="fact:safety_stock", day=3),
            _memory("q1-d2", "华南仓库值班负责人是李雷", fact_key="fact:duty_owner", day=4),
            _memory("q1-d3", "华东仓库 A100 安全库存和值班负责人数据已录入周报", day=5),
            _memory("q1-d4", "华东仓库 B200 安全库存为 40 台", fact_key="fact:safety_stock", day=6),
        ),
    ),
    RetrievalCase(
        case_id="q2",
        query="我的回答风格和输出格式偏好是什么？",
        relevant_ids=frozenset({"q2-r1", "q2-r2"}),
        records=(
            _memory("q2-r1", "用户偏好简洁回答", fact_key="preference:response_style", day=1),
            _memory("q2-r2", "用户偏好 Markdown 列表输出格式", fact_key="preference:output_format", day=2),
            _memory("q2-d1", "用户偏好回答中引用销售周报", day=3),
            _memory("q2-d2", "用户偏好咖啡，不加糖", fact_key="preference:beverage", day=4),
            _memory("q2-d3", "用户偏好华东地区客户", fact_key="preference:region", day=5),
            _memory("q2-d4", "用户偏好徒步旅行", fact_key="preference:activity", day=6),
        ),
    ),
    RetrievalCase(
        case_id="q3",
        query="华东仓库盘点差异登记时限和值班负责人是什么？",
        relevant_ids=frozenset({"q3-r1", "q3-r2"}),
        records=(
            _memory("q3-r1", "华东仓库盘点差异须在 24 小时内登记", fact_key="fact:warehouse_discrepancy", day=1),
            _memory("q3-r2", "华东仓库值班负责人是张敏", fact_key="fact:duty_owner", day=2),
            _memory("q3-d1", "华南仓库盘点差异须在 48 小时内登记", fact_key="fact:warehouse_discrepancy", day=3),
            _memory("q3-d2", "华东仓库 A100 安全库存为 120 台", fact_key="fact:safety_stock", day=4),
            _memory("q3-d3", "华东仓库盘点差异登记和值班负责人变更记录已归档", day=5),
            _memory("q3-d4", "华东门店值班负责人是李雷", fact_key="fact:duty_owner", day=6),
        ),
    ),
    RetrievalCase(
        case_id="q4",
        query="华东仓库 B200 的当前可用库存和补货周期是什么？",
        relevant_ids=frozenset({"q4-r1", "q4-r2"}),
        records=(
            _memory("q4-r1", "华东仓库 B200 当前可用库存为 35 台", day=1),
            _memory("q4-r2", "华东仓库 B200 补货周期为 7 天", day=2),
            _memory("q4-d1", "华南仓库 B200 当前可用库存为 80 台", day=3),
            _memory("q4-d2", "华东仓库 A100 当前可用库存为 120 台", day=4),
            _memory("q4-d3", "华东仓库 B200 当前可用库存和补货周期已同步至看板", day=5),
            _memory("q4-d4", "华东仓库 C300 补货周期为 10 天", day=6),
        ),
    ),
)

ZERO_RELEVANT_CASES = (
    RetrievalCase(
        case_id="zero-weather",
        query="今天天气如何？",
        relevant_ids=frozenset(),
        records=(
            _memory("zero-weather-d1", "华东仓库 A100 安全库存为 120 台", fact_key="fact:safety_stock", day=1),
            _memory("zero-weather-d2", "用户偏好每周一上午收到销售周报", fact_key="preference:schedule", day=2),
        ),
    ),
    RetrievalCase(
        case_id="zero-beverage",
        query="用户偏好什么饮品？",
        relevant_ids=frozenset(),
        records=(
            _memory("zero-beverage-d1", "华东仓库 A100 安全库存为 120 台", fact_key="fact:safety_stock", day=1),
            _memory("zero-beverage-d2", "用户偏好每周一上午收到销售周报", fact_key="preference:schedule", day=2),
        ),
    ),
)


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


def _case_metrics(case: RetrievalCase, limit: int) -> dict:
    selected = select_relevant_memories(case.records, case.query, limit=limit)
    return _summarize_selected(
        case.case_id,
        case.relevant_ids,
        [item.memory_id for item in selected],
    )


def build_retrieval_report() -> dict:
    report = {}
    for k in K_VALUES:
        positive = [_case_metrics(case, k) for case in TWO_RELEVANT_CASES]
        zero = [_case_metrics(case, k) for case in ZERO_RELEVANT_CASES]
        report[k] = {
            "two_relevant": positive,
            "zero_relevant": zero,
            "macro_hit": round(sum(item["hit"] for item in positive) / len(positive), 4),
            "macro_recall": round(sum(item["recall"] for item in positive) / len(positive), 4),
            "total_hits": sum(item["hits"] for item in positive),
        }
    return report


def test_cases_fix_unique_ids_and_two_relevant_memories():
    for case in (*TWO_RELEVANT_CASES, *ZERO_RELEVANT_CASES):
        record_ids = [record.memory_id for record in case.records]
        assert len(record_ids) == len(set(record_ids))
        assert case.relevant_ids <= set(record_ids)
        assert all(memory_id.startswith(case.case_id) for memory_id in record_ids)
    assert all(len(case.relevant_ids) == 2 for case in TWO_RELEVANT_CASES)
    assert all(len(case.records) == 6 for case in TWO_RELEVANT_CASES)
    assert all(not case.relevant_ids for case in ZERO_RELEVANT_CASES)


def test_manual_counterexample_one_of_two_hits_is_hit_one_recall_half():
    metrics = _summarize_selected(
        "manual-one-of-two",
        frozenset({"manual-r1", "manual-r2"}),
        ["manual-r1", "manual-d1"],
    )
    assert metrics["hits"] == 1
    assert metrics["hit"] == 1
    assert metrics["recall"] == 0.5
    assert metrics["false_positive_ids"] == ["manual-d1"]


def test_k1_k5_per_question_hit_recall_and_macro_average():
    report = build_retrieval_report()
    expected = {
        1: {
            "q1": (0, 0, 0.0),
            "q2": (1, 1, 0.5),
            "q3": (0, 0, 0.0),
            "q4": (0, 0, 0.0),
        },
        5: {
            "q1": (2, 1, 1.0),
            "q2": (2, 1, 1.0),
            "q3": (2, 1, 1.0),
            "q4": (2, 1, 1.0),
        },
    }
    for k, expected_cases in expected.items():
        metrics = {item["case_id"]: item for item in report[k]["two_relevant"]}
        assert set(metrics) == set(expected_cases)
        for case_id, (hits, hit, recall) in expected_cases.items():
            assert metrics[case_id]["hits"] == hits
            assert metrics[case_id]["hit"] == hit
            assert metrics[case_id]["recall"] == recall
    assert report[1]["macro_hit"] == 0.25
    assert report[1]["macro_recall"] == 0.125
    assert report[5]["macro_hit"] == 1.0
    assert report[5]["macro_recall"] == 1.0


def test_zero_relevant_controls_are_reported_separately_and_retain_false_positive():
    report = build_retrieval_report()
    for k in K_VALUES:
        zero = {item["case_id"]: item for item in report[k]["zero_relevant"]}
        assert zero["zero-weather"]["selected_ids"] == []
        assert zero["zero-weather"]["hit"] is None
        assert zero["zero-weather"]["recall"] is None
        assert zero["zero-beverage"]["selected_ids"] == ["zero-beverage-d2"]
        assert zero["zero-beverage"]["hit"] is None
        assert zero["zero-beverage"]["recall"] is None
        assert zero["zero-beverage"]["false_positive_ids"] == ["zero-beverage-d2"]


def test_business_near_distractors_are_retrieved_and_retained_as_ranking_failures():
    report = build_retrieval_report()
    top1 = {item["case_id"]: item["selected_ids"][0] for item in report[1]["two_relevant"]}
    assert top1 == {
        "q1": "q1-d3",
        "q2": "q2-r2",
        "q3": "q3-d3",
        "q4": "q4-d3",
    }
    k5 = {item["case_id"]: item["selected_ids"] for item in report[5]["two_relevant"]}
    assert "q1-d1" in k5["q1"]
    assert "q2-d1" in k5["q2"]
    assert "q3-d1" in k5["q3"]
    assert "q4-d1" in k5["q4"]
