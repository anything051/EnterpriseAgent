"""EA-086F offline synthetic memory ranking contrast: pure stable re-ranking.

Isolated experiment only. It does not modify product code, the EA-085 fixed case
set, or any public/holdout data.

Design (rework of EA-086 after technical review):
- Each case calls the real ``select_relevant_memories(records, query, limit=5)``
  exactly once. Both routes use that same candidate list.
- The baseline route keeps the baseline order unchanged.
- The contrast route only performs a *stable* re-rank of the same candidates by
  record-side coverage (shared terms / record terms). It never filters, adds,
  backfills, or re-selects after truncation.
- Record-side coverage is a lexical heuristic; it cannot decide whether a record
  actually contains the answer. Counterexamples probe that limit explicitly.
- Scoring reads only query text and record text (fact_key/content/summary). It
  never reads relevance labels, memory IDs, sample index, or hardcoded answers.

The six counterexamples in ``COUNTEREXAMPLE_CASES`` were frozen before evaluating
the contrast route. ``cx1``-``cx3`` are carried over from EA-086 unchanged;
``cx4``-``cx6`` add a new-entity rewrite, numbers-without-an-answer, and a case
where the sync status itself is the answer. Degradations are retained and
reported; no case is tuned to improve the score.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import importlib.util
from pathlib import Path

from enterprise_rag.apps.enterprise_agent.memory import select_relevant_memories
from enterprise_rag.apps.enterprise_agent.memory.models import MemoryItem
from enterprise_rag.apps.enterprise_agent.memory.service import _record_text, _terms

K_VALUES = (1, 2, 5)
CANDIDATE_LIMIT = 5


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
        source=f"thread:ea-086f/run:{memory_id}/semantic",
        created_at=timestamp,
        occurred_at=timestamp,
        fact_key=fact_key,
    )


# Frozen before running the contrast route. cx1-cx3 are carried over unchanged
# from EA-086; cx4-cx6 are the three additional pre-fixed counterexample types.
COUNTEREXAMPLE_CASES = (
    # Existing: short meta mention (record repeats query words but has no answer).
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
    # Existing: zero relevant with a short generic record.
    ContrastCase(
        case_id="cx2-zero-generic",
        query="用户偏好什么饮品？",
        relevant_ids=frozenset(),
        records=(
            _memory("cx2-d1", "用户偏好", day=1),
            _memory("cx2-d2", "华东仓库 A100 安全库存为 120 台", day=2),
        ),
    ),
    # Existing: meta mention of a field is not the answer.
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
    # New type 1: new-entity rewrite. Query terms are rewritten onto a newly
    # created substitute entity; high lexical coverage, wrong entity, no answer.
    ContrastCase(
        case_id="cx4-new-entity-rewrite",
        query="华东仓库 A100 安全库存是多少？",
        relevant_ids=frozenset({"cx4-r1"}),
        records=(
            _memory("cx4-r1", "华东仓库 A100 安全库存为 120 台", day=1),
            _memory("cx4-d1", "新建华东仓库 A100 替代仓的安全库存口径已改写", day=2),
            _memory("cx4-d2", "华南仓库 A100 安全库存为 80 台", day=3),
            _memory("cx4-d3", "华东仓库 B200 安全库存为 40 台", day=4),
        ),
    ),
    # New type 2: contains numbers but no answer. The numbers are an update
    # count and a record number, not the stock level or replenishment cycle.
    ContrastCase(
        case_id="cx5-number-no-answer",
        query="华东仓库 A100 安全库存和补货周期是多少？",
        relevant_ids=frozenset({"cx5-r1", "cx5-r2"}),
        records=(
            _memory("cx5-r1", "华东仓库 A100 安全库存为 120 台", day=1),
            _memory("cx5-r2", "华东仓库 A100 补货周期为 7 天", day=2),
            _memory("cx5-d1", "华东仓库 A100 安全库存和补货周期记录已更新 3 次，编号 120", day=3),
            _memory("cx5-d2", "华南仓库 A100 安全库存为 80 台", day=4),
        ),
    ),
    # New type 3: the sync status itself is the answer. The record that states
    # the sync status is relevant; meta records that only name the status field
    # or give the raw values are distractors.
    ContrastCase(
        case_id="cx6-sync-status-answer",
        query="华东仓库 B200 当前可用库存和补货周期同步状态是什么？",
        relevant_ids=frozenset({"cx6-r1"}),
        records=(
            _memory("cx6-r1", "华东仓库 B200 当前可用库存和补货周期已同步至看板", day=1),
            _memory("cx6-d1", "华东仓库 B200 当前可用库存和补货周期同步状态字段已新增", day=2),
            _memory("cx6-d2", "华东仓库 B200 当前可用库存为 35 台", day=3),
            _memory("cx6-d3", "华东仓库 B200 补货周期为 7 天", day=4),
            _memory("cx6-d4", "华南仓库 B200 当前可用库存和补货周期已同步至看板", day=5),
        ),
    ),
)

PREFERENCE_CASE_IDS = frozenset({"q2", "zero-beverage"})


def contrast_score(query: str, record: MemoryItem | dict) -> float:
    """Record-side coverage: fraction of record terms covered by the query.

    Reads only query text and record text; no memory_id, labels, sample index,
    or hardcoded answers. This is a lexical coverage heuristic and cannot judge
    whether the record actually contains the answer.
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


def contrast_rerank(candidates, query: str) -> list:
    """Stably re-rank an existing candidate list by contrast_score descending.

    Never filters, adds, backfills, or truncates. Equal scores keep the baseline
    order (Python's sorted is stable).
    """
    return sorted(candidates, key=lambda record: contrast_score(query, record), reverse=True)


def baseline_candidates(case: ContrastCase, limit: int = CANDIDATE_LIMIT) -> list:
    """Single real product selection call per case (limit=5)."""
    return select_relevant_memories(case.records, case.query, limit=limit)


def _k_metrics(case: ContrastCase, order: list[str], k: int) -> dict:
    selected = order[:k]
    hits = [memory_id for memory_id in selected if memory_id in case.relevant_ids]
    false_positive_ids = [memory_id for memory_id in selected if memory_id not in case.relevant_ids]
    if not case.relevant_ids:
        hit = None
        recall = None
    else:
        hit = 1 if hits else 0
        recall = round(len(hits) / len(case.relevant_ids), 4)
    return {
        "selected_ids": selected,
        "hits": len(hits),
        "hit": hit,
        "recall": recall,
        "false_positive_ids": false_positive_ids,
    }


def _case_report(case: ContrastCase, baseline: list, contrast: list) -> dict:
    baseline_order = [record.memory_id for record in baseline]
    contrast_order = [record.memory_id for record in contrast]
    returned_count = len(baseline_order)
    returned_relevant = [memory_id for memory_id in baseline_order if memory_id in case.relevant_ids]
    returned_relevant_ratio = (
        round(len(returned_relevant) / returned_count, 4) if returned_count else None
    )
    return {
        "case_id": case.case_id,
        "query": case.query,
        "relevant_count": len(case.relevant_ids),
        "baseline_order": baseline_order,
        "contrast_order": contrast_order,
        "returned_count": returned_count,
        "returned_relevant_count": len(returned_relevant),
        "returned_relevant_denominator": returned_count,
        "returned_relevant_ratio": returned_relevant_ratio,
        "by_k": {
            k: {
                "baseline": _k_metrics(case, baseline_order, k),
                "contrast": _k_metrics(case, contrast_order, k),
            }
            for k in K_VALUES
        },
    }


def _macro(case_reports: list[dict], route: str, k: int) -> dict:
    positive = [report for report in case_reports if report["relevant_count"] > 0]
    if not positive:
        return {"cases": 0, "macro_hit": None, "macro_recall": None, "total_hits": 0}
    hit_values = [report["by_k"][k][route]["hit"] for report in positive]
    recall_values = [report["by_k"][k][route]["recall"] for report in positive]
    return {
        "cases": len(positive),
        "macro_hit": round(sum(hit_values) / len(positive), 4),
        "macro_recall": round(sum(recall_values) / len(positive), 4),
        "total_hits": sum(report["by_k"][k][route]["hits"] for report in positive),
    }


def _evaluate(cases: tuple[ContrastCase, ...]) -> dict:
    case_reports = []
    for case in cases:
        baseline = baseline_candidates(case)
        contrast = contrast_rerank(baseline, case.query)
        case_reports.append(_case_report(case, baseline, contrast))
    return {
        "cases": case_reports,
        "macro": {
            k: {
                "baseline": _macro(case_reports, "baseline", k),
                "contrast": _macro(case_reports, "contrast", k),
            }
            for k in K_VALUES
        },
    }


def build_contrast_report() -> dict:
    """Same-metric comparison of baseline order and pure re-rank on both sets."""
    original_cases = (*TWO_RELEVANT_CASES, *ZERO_RELEVANT_CASES)
    original = _evaluate(original_cases)
    counterexamples = _evaluate(COUNTEREXAMPLE_CASES)
    return {
        "original": original,
        "counterexamples": counterexamples,
        "preference_false_recalls": [
            {
                "case_id": report["case_id"],
                "baseline_k5": report["by_k"][5]["baseline"]["false_positive_ids"],
                "contrast_k5": report["by_k"][5]["contrast"]["false_positive_ids"],
            }
            for report in original["cases"]
            if report["case_id"] in PREFERENCE_CASE_IDS
        ],
        "zero_relevant_false_recalls": [
            {
                "case_id": report["case_id"],
                "baseline_k5": report["by_k"][5]["baseline"]["false_positive_ids"],
                "contrast_k5": report["by_k"][5]["contrast"]["false_positive_ids"],
            }
            for report in original["cases"]
            if report["relevant_count"] == 0
        ],
    }


def _case_by_id(report: dict, case_id: str) -> dict:
    return next(report for report in report["cases"] if report["case_id"] == case_id)


def test_original_085_set_is_reused_unchanged():
    assert [case.case_id for case in TWO_RELEVANT_CASES] == ["q1", "q2", "q3", "q4"]
    assert [case.case_id for case in ZERO_RELEVANT_CASES] == ["zero-weather", "zero-beverage"]
    assert all(len(case.relevant_ids) == 2 for case in TWO_RELEVANT_CASES)
    assert all(len(case.records) == 6 for case in TWO_RELEVANT_CASES)


def test_counterexamples_keep_existing_and_add_three_prefrozen_types():
    assert [case.case_id for case in COUNTEREXAMPLE_CASES] == [
        "cx1-short-mention",
        "cx2-zero-generic",
        "cx3-meta-mention",
        "cx4-new-entity-rewrite",
        "cx5-number-no-answer",
        "cx6-sync-status-answer",
    ]
    assert [len(case.relevant_ids) for case in COUNTEREXAMPLE_CASES] == [2, 0, 1, 1, 2, 1]


def test_contrast_score_ignores_memory_id_tier_and_order():
    case = TWO_RELEVANT_CASES[0]
    renamed = [
        record.model_copy(update={"memory_id": f"renamed-{index}", "tier": "episodic"})
        for index, record in enumerate(case.records)
    ]
    for original, alias in zip(case.records, renamed):
        assert contrast_score(case.query, original) == contrast_score(case.query, alias)
    forward = [contrast_score(case.query, record) for record in case.records]
    backward = [contrast_score(case.query, record) for record in reversed(case.records)]
    assert forward == list(reversed(backward))


def test_contrast_score_reads_only_query_and_record_text():
    first = _memory("id-a", "华东仓库 A100 安全库存为 120 台", day=1)
    second = _memory("id-b", "华东仓库 A100 安全库存为 120 台", day=9)
    assert contrast_score("华东仓库 A100 安全库存", first) == contrast_score(
        "华东仓库 A100 安全库存", second
    )
    assert contrast_score("华东仓库 A100 安全库存", first) > 0.0
    assert contrast_score("", first) == 0.0
    assert contrast_score("华东仓库 A100 安全库存", _memory("id-c", "今天天气如何", day=1)) == 0.0


def test_contrast_rerank_keeps_same_multiset_and_leaves_input_unchanged():
    all_cases = (*TWO_RELEVANT_CASES, *ZERO_RELEVANT_CASES, *COUNTEREXAMPLE_CASES)
    for case in all_cases:
        input_snapshot = [
            (record.memory_id, record.content, record.fact_key, record.tier, record.occurred_at)
            for record in case.records
        ]
        baseline = baseline_candidates(case)
        contrast = contrast_rerank(baseline, case.query)
        after_snapshot = [
            (record.memory_id, record.content, record.fact_key, record.tier, record.occurred_at)
            for record in case.records
        ]
        assert after_snapshot == input_snapshot
        assert sorted(record.memory_id for record in contrast) == sorted(
            record.memory_id for record in baseline
        )
        assert {id(record) for record in contrast} == {id(record) for record in baseline}
        assert len(baseline) <= CANDIDATE_LIMIT
        assert len(contrast) == len(baseline)

    # A mutable list input keeps its original content and order too.
    case = TWO_RELEVANT_CASES[0]
    mutable = list(case.records)
    snapshot = [(record.memory_id, record.content) for record in mutable]
    baseline = select_relevant_memories(mutable, case.query, limit=5)
    contrast_rerank(baseline, case.query)
    assert [(record.memory_id, record.content) for record in mutable] == snapshot


def test_contrast_rerank_tie_preserves_baseline_order_with_reversed_timestamps():
    # Two records with equal contrast score (0.5) but different baseline scores:
    # rec_a is shorter (higher record-side coverage per shared term? no: both
    # 0.5) and has a later timestamp, so baseline orders rec_b before rec_a by
    # baseline score while timestamp-descending order would be the reverse.
    query = "aa bb cc dd ee ff"
    rec_a = _memory("tie-a", "aa x1", day=9)
    rec_b = _memory("tie-b", "aa bb y1 y2", day=1)
    records = (rec_a, rec_b)
    baseline = select_relevant_memories(records, query, limit=5)
    baseline_ids = [record.memory_id for record in baseline]
    assert baseline_ids == ["tie-b", "tie-a"]
    assert contrast_score(query, rec_a) == contrast_score(query, rec_b) == 0.5
    # Reversed timestamps: timestamp-descending would put tie-a first, but the
    # stable re-rank must keep the baseline order (tie-b then tie-a).
    assert rec_a.occurred_at > rec_b.occurred_at
    contrast = contrast_rerank(baseline, query)
    assert [record.memory_id for record in contrast] == baseline_ids


def test_empty_and_fewer_than_five_candidates_are_handled():
    empty_case = ContrastCase(
        case_id="empty",
        query="华东仓库 A100 安全库存是多少？",
        relevant_ids=frozenset({"none"}),
        records=(),
    )
    assert baseline_candidates(empty_case) == []
    assert contrast_rerank([], empty_case.query) == []

    short_case = ContrastCase(
        case_id="short",
        query="华东仓库 A100 安全库存和补货周期是什么？",
        relevant_ids=frozenset({"short-r1", "short-r2"}),
        records=(
            _memory("short-r1", "华东仓库 A100 安全库存为 120 台", day=1),
            _memory("short-r2", "华东仓库 A100 补货周期为 7 天", day=2),
        ),
    )
    baseline = baseline_candidates(short_case)
    contrast = contrast_rerank(baseline, short_case.query)
    assert len(baseline) == 2
    assert len(contrast) == 2
    assert sorted(record.memory_id for record in contrast) == ["short-r1", "short-r2"]
    report = _case_report(short_case, baseline, contrast)
    assert report["returned_count"] == 2
    assert report["returned_relevant_denominator"] == 2
    assert report["returned_relevant_ratio"] == 1.0


def test_contrast_never_filters_adds_or_refills_candidates():
    # Query has many two-character terms (so the product's ASCII length bonus
    # does not apply) and a short record with high coverage still falls below
    # the baseline threshold; pure re-ranking must not bring it back.
    tokens = [f"{chr(97 + index // 26)}{chr(97 + index % 26)}" for index in range(60)]
    query = " ".join([*tokens, "zz"])
    excluded = _memory("excluded", "zz yy", day=1)
    included = _memory("included", "zz " + " ".join(tokens[:10]), day=2)
    baseline = select_relevant_memories((excluded, included), query, limit=5)
    assert [record.memory_id for record in baseline] == ["included"]
    assert contrast_score(query, excluded) == 0.5
    contrast = contrast_rerank(baseline, query)
    assert [record.memory_id for record in contrast] == ["included"]

    # Six eligible records: the 6th baseline candidate must not be pulled in
    # by a higher contrast score.
    records = tuple(
        _memory(
            f"c{index}",
            "zz " + " ".join(tokens[:10]),
            day=index + 1,
        )
        for index in range(6)
    )
    baseline_six = select_relevant_memories(records, query, limit=5)
    assert len(baseline_six) == 5
    contrast_six = contrast_rerank(baseline_six, query)
    assert sorted(record.memory_id for record in contrast_six) == sorted(
        record.memory_id for record in baseline_six
    )


def test_one_real_selection_call_per_case(monkeypatch):
    calls = []
    real_select = select_relevant_memories

    def counting_select(records, query, limit=5):
        calls.append(limit)
        return real_select(records, query, limit=limit)

    import sys

    monkeypatch.setattr(sys.modules[__name__], "select_relevant_memories", counting_select)
    report = build_contrast_report()
    total_cases = len(TWO_RELEVANT_CASES) + len(ZERO_RELEVANT_CASES) + len(COUNTEREXAMPLE_CASES)
    assert len(calls) == total_cases
    assert set(calls) == {CANDIDATE_LIMIT}
    assert len(report["original"]["cases"]) == len(TWO_RELEVANT_CASES) + len(ZERO_RELEVANT_CASES)
    assert len(report["counterexamples"]["cases"]) == len(COUNTEREXAMPLE_CASES)


def test_pure_rerank_cannot_change_candidate_relevant_ratio():
    report = build_contrast_report()
    for section in ("original", "counterexamples"):
        for case_report in report[section]["cases"]:
            assert case_report["returned_relevant_denominator"] == case_report["returned_count"]
            if case_report["returned_count"]:
                baseline_ratio = case_report["returned_relevant_ratio"]
                contrast_relevant = [
                    memory_id
                    for memory_id in case_report["contrast_order"]
                    if memory_id in _relevant_ids_for(case_report["case_id"])
                ]
                contrast_ratio = round(len(contrast_relevant) / case_report["returned_count"], 4)
                assert contrast_ratio == baseline_ratio
                assert sorted(case_report["contrast_order"]) == sorted(case_report["baseline_order"])


def _relevant_ids_for(case_id: str) -> frozenset[str]:
    for case in (*TWO_RELEVANT_CASES, *ZERO_RELEVANT_CASES, *COUNTEREXAMPLE_CASES):
        if case.case_id == case_id:
            return case.relevant_ids
    raise KeyError(case_id)


ORIGINAL_EXPECTED = {
    "q1": {
        "baseline_order": ["q1-d3", "q1-r1", "q1-r2", "q1-d1", "q1-d4"],
        "contrast_order": ["q1-d3", "q1-r1", "q1-r2", "q1-d4", "q1-d1"],
        "returned_relevant_count": 2,
        "returned_relevant_denominator": 5,
        "returned_relevant_ratio": 0.4,
        "k1": {"baseline": (0, 0.0), "contrast": (0, 0.0)},
        "k2": {"baseline": (1, 0.5), "contrast": (1, 0.5)},
        "k5": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
    },
    "q2": {
        "baseline_order": ["q2-r2", "q2-r1", "q2-d1"],
        "contrast_order": ["q2-r2", "q2-r1", "q2-d1"],
        "returned_relevant_count": 2,
        "returned_relevant_denominator": 3,
        "returned_relevant_ratio": 0.6667,
        "k1": {"baseline": (1, 0.5), "contrast": (1, 0.5)},
        "k2": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
        "k5": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
    },
    "q3": {
        "baseline_order": ["q3-d3", "q3-r2", "q3-r1", "q3-d1", "q3-d4"],
        "contrast_order": ["q3-r2", "q3-d3", "q3-r1", "q3-d4", "q3-d1"],
        "returned_relevant_count": 2,
        "returned_relevant_denominator": 5,
        "returned_relevant_ratio": 0.4,
        "k1": {"baseline": (0, 0.0), "contrast": (1, 0.5)},
        "k2": {"baseline": (1, 0.5), "contrast": (1, 0.5)},
        "k5": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
    },
    "q4": {
        "baseline_order": ["q4-d3", "q4-r1", "q4-r2", "q4-d1", "q4-d2"],
        "contrast_order": ["q4-r2", "q4-r1", "q4-d3", "q4-d2", "q4-d1"],
        "returned_relevant_count": 2,
        "returned_relevant_denominator": 5,
        "returned_relevant_ratio": 0.4,
        "k1": {"baseline": (0, 0.0), "contrast": (1, 0.5)},
        "k2": {"baseline": (1, 0.5), "contrast": (1, 1.0)},
        "k5": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
    },
    "zero-weather": {
        "baseline_order": [],
        "contrast_order": [],
        "returned_relevant_count": 0,
        "returned_relevant_denominator": 0,
        "returned_relevant_ratio": None,
        "k1": {"baseline": (None, None), "contrast": (None, None)},
        "k2": {"baseline": (None, None), "contrast": (None, None)},
        "k5": {"baseline": (None, None), "contrast": (None, None)},
    },
    "zero-beverage": {
        "baseline_order": ["zero-beverage-d2"],
        "contrast_order": ["zero-beverage-d2"],
        "returned_relevant_count": 0,
        "returned_relevant_denominator": 1,
        "returned_relevant_ratio": 0.0,
        "k1": {"baseline": (None, None), "contrast": (None, None)},
        "k2": {"baseline": (None, None), "contrast": (None, None)},
        "k5": {"baseline": (None, None), "contrast": (None, None)},
    },
}

COUNTEREXAMPLE_EXPECTED = {
    "cx1-short-mention": {
        "baseline_order": ["cx1-d1", "cx1-r2", "cx1-r1", "cx1-d2"],
        "contrast_order": ["cx1-r2", "cx1-d1", "cx1-r1", "cx1-d2"],
        "returned_relevant_count": 2,
        "returned_relevant_denominator": 4,
        "returned_relevant_ratio": 0.5,
        "k1": {"baseline": (0, 0.0), "contrast": (1, 0.5)},
        "k2": {"baseline": (1, 0.5), "contrast": (1, 0.5)},
        "k5": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
    },
    "cx2-zero-generic": {
        "baseline_order": ["cx2-d1"],
        "contrast_order": ["cx2-d1"],
        "returned_relevant_count": 0,
        "returned_relevant_denominator": 1,
        "returned_relevant_ratio": 0.0,
        "k1": {"baseline": (None, None), "contrast": (None, None)},
        "k2": {"baseline": (None, None), "contrast": (None, None)},
        "k5": {"baseline": (None, None), "contrast": (None, None)},
    },
    "cx3-meta-mention": {
        "baseline_order": ["cx3-d1", "cx3-r1", "cx3-d2"],
        "contrast_order": ["cx3-d1", "cx3-r1", "cx3-d2"],
        "returned_relevant_count": 1,
        "returned_relevant_denominator": 3,
        "returned_relevant_ratio": 0.3333,
        "k1": {"baseline": (0, 0.0), "contrast": (0, 0.0)},
        "k2": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
        "k5": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
    },
    "cx4-new-entity-rewrite": {
        "baseline_order": ["cx4-r1", "cx4-d1", "cx4-d3", "cx4-d2"],
        "contrast_order": ["cx4-r1", "cx4-d3", "cx4-d2", "cx4-d1"],
        "returned_relevant_count": 1,
        "returned_relevant_denominator": 4,
        "returned_relevant_ratio": 0.25,
        "k1": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
        "k2": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
        "k5": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
    },
    "cx5-number-no-answer": {
        "baseline_order": ["cx5-d1", "cx5-r2", "cx5-r1", "cx5-d2"],
        "contrast_order": ["cx5-r2", "cx5-r1", "cx5-d1", "cx5-d2"],
        "returned_relevant_count": 2,
        "returned_relevant_denominator": 4,
        "returned_relevant_ratio": 0.5,
        "k1": {"baseline": (0, 0.0), "contrast": (1, 0.5)},
        "k2": {"baseline": (1, 0.5), "contrast": (1, 1.0)},
        "k5": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
    },
    "cx6-sync-status-answer": {
        "baseline_order": ["cx6-d1", "cx6-r1", "cx6-d4", "cx6-d2", "cx6-d3"],
        "contrast_order": ["cx6-d1", "cx6-d3", "cx6-r1", "cx6-d2", "cx6-d4"],
        "returned_relevant_count": 1,
        "returned_relevant_denominator": 5,
        "returned_relevant_ratio": 0.2,
        "k1": {"baseline": (0, 0.0), "contrast": (0, 0.0)},
        "k2": {"baseline": (1, 1.0), "contrast": (0, 0.0)},
        "k5": {"baseline": (1, 1.0), "contrast": (1, 1.0)},
    },
}


def _assert_section(expected: dict, case_reports: list[dict]):
    reports = {report["case_id"]: report for report in case_reports}
    assert set(reports) == set(expected)
    for case_id, exp in expected.items():
        report = reports[case_id]
        assert report["baseline_order"] == exp["baseline_order"]
        assert report["contrast_order"] == exp["contrast_order"]
        assert report["returned_relevant_count"] == exp["returned_relevant_count"]
        assert report["returned_relevant_denominator"] == exp["returned_relevant_denominator"]
        assert report["returned_relevant_ratio"] == exp["returned_relevant_ratio"]
        for k in K_VALUES:
            for route in ("baseline", "contrast"):
                hit, recall = exp[f"k{k}"][route]
                metrics = report["by_k"][k][route]
                assert metrics["hit"] == hit, (case_id, k, route)
                assert metrics["recall"] == recall, (case_id, k, route)
                assert len(metrics["selected_ids"]) == min(k, report["returned_count"])


def test_original_set_per_case_orders_and_metrics():
    report = build_contrast_report()
    _assert_section(ORIGINAL_EXPECTED, report["original"]["cases"])


def test_original_set_macro_averages():
    macro = build_contrast_report()["original"]["macro"]
    assert macro[1]["baseline"] == {
        "cases": 4, "macro_hit": 0.25, "macro_recall": 0.125, "total_hits": 1,
    }
    assert macro[1]["contrast"] == {
        "cases": 4, "macro_hit": 0.75, "macro_recall": 0.375, "total_hits": 3,
    }
    assert macro[2]["baseline"] == {
        "cases": 4, "macro_hit": 1.0, "macro_recall": 0.625, "total_hits": 5,
    }
    assert macro[2]["contrast"] == {
        "cases": 4, "macro_hit": 1.0, "macro_recall": 0.75, "total_hits": 6,
    }
    assert macro[5]["baseline"] == {
        "cases": 4, "macro_hit": 1.0, "macro_recall": 1.0, "total_hits": 8,
    }
    assert macro[5]["contrast"] == {
        "cases": 4, "macro_hit": 1.0, "macro_recall": 1.0, "total_hits": 8,
    }


def test_counterexample_per_case_orders_and_metrics():
    report = build_contrast_report()
    _assert_section(COUNTEREXAMPLE_EXPECTED, report["counterexamples"]["cases"])


def test_counterexample_macro_averages_and_retained_degradation():
    macro = build_contrast_report()["counterexamples"]["macro"]
    assert macro[1]["baseline"] == {
        "cases": 5, "macro_hit": 0.2, "macro_recall": 0.2, "total_hits": 1,
    }
    assert macro[1]["contrast"] == {
        "cases": 5, "macro_hit": 0.6, "macro_recall": 0.4, "total_hits": 3,
    }
    assert macro[2]["baseline"] == {
        "cases": 5, "macro_hit": 1.0, "macro_recall": 0.8, "total_hits": 5,
    }
    assert macro[2]["contrast"] == {
        "cases": 5, "macro_hit": 0.8, "macro_recall": 0.7, "total_hits": 5,
    }
    assert macro[5]["baseline"] == {
        "cases": 5, "macro_hit": 1.0, "macro_recall": 1.0, "total_hits": 7,
    }
    assert macro[5]["contrast"] == {
        "cases": 5, "macro_hit": 1.0, "macro_recall": 1.0, "total_hits": 7,
    }
    # Retained degradation: cx6 Recall@2 drops from 1.0 to 0.0 under pure re-rank.
    cx6 = _case_by_id(build_contrast_report()["counterexamples"], "cx6-sync-status-answer")
    assert cx6["by_k"][2]["baseline"]["recall"] == 1.0
    assert cx6["by_k"][2]["contrast"]["recall"] == 0.0


def test_zero_relevant_and_preference_false_recalls_are_listed_separately():
    report = build_contrast_report()
    assert report["preference_false_recalls"] == [
        {"case_id": "q2", "baseline_k5": ["q2-d1"], "contrast_k5": ["q2-d1"]},
        {
            "case_id": "zero-beverage",
            "baseline_k5": ["zero-beverage-d2"],
            "contrast_k5": ["zero-beverage-d2"],
        },
    ]
    assert report["zero_relevant_false_recalls"] == [
        {"case_id": "zero-weather", "baseline_k5": [], "contrast_k5": []},
        {
            "case_id": "zero-beverage",
            "baseline_k5": ["zero-beverage-d2"],
            "contrast_k5": ["zero-beverage-d2"],
        },
    ]
    zero_weather = _case_by_id(report["original"], "zero-weather")
    zero_beverage = _case_by_id(report["original"], "zero-beverage")
    for case_report in (zero_weather, zero_beverage):
        for k in K_VALUES:
            for route in ("baseline", "contrast"):
                assert case_report["by_k"][k][route]["hit"] is None
                assert case_report["by_k"][k][route]["recall"] is None


def test_ranking_ignores_labels_and_memory_ids():
    case = TWO_RELEVANT_CASES[2]
    baseline = baseline_candidates(case)
    renamed = [
        record.model_copy(update={"memory_id": f"alias-{index}"})
        for index, record in enumerate(baseline)
    ]
    renamed_order = [record.content for record in contrast_rerank(renamed, case.query)]
    original_order = [record.content for record in contrast_rerank(baseline, case.query)]
    assert renamed_order == original_order
    # Ranking is independent of the relevance label set (scoring never sees it).
    case_without_labels = ContrastCase(
        case_id="no-labels",
        query=case.query,
        relevant_ids=frozenset(),
        records=case.records,
    )
    assert [record.memory_id for record in contrast_rerank(baseline_candidates(case_without_labels), case_without_labels.query)] == [
        record.memory_id for record in contrast_rerank(baseline, case.query)
    ]
