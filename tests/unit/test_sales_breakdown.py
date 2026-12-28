"""EA-064: exact arithmetic breakdown of sales revenue change."""

from __future__ import annotations

from fractions import Fraction

import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

from test_sales_comparison import (
    _assert_no_business_writes,
    _comparison_box,
    _open_analyst,
    _sales_run,
    _seed_runs,
    _select_comparison,
    _select_current_run,
    _select_thread,
)
from test_workbench_evidence import FakeWorkbenchAPI, _rendered_text


def _pair(
    earlier_orders: int,
    earlier_revenue: int,
    later_orders: int,
    later_revenue: int,
    *,
    earlier_units: int | None = None,
    later_units: int | None = None,
) -> tuple[dict, dict]:
    earlier_units = earlier_orders if earlier_units is None else earlier_units
    later_units = later_orders if later_units is None else later_units
    earlier = _sales_run(
        "run-earlier",
        day="2026-06-01",
        region="华东",
        order_count=earlier_orders,
        units=earlier_units,
        revenue_cents=earlier_revenue,
    )
    later = _sales_run(
        "run-later",
        day="2026-06-02",
        region="华东",
        order_count=later_orders,
        units=later_units,
        revenue_cents=later_revenue,
    )
    return earlier, later


def _raw(run: dict) -> tuple[int, int]:
    data = run["report"]["evidence"][0]["data"]
    return data["order_count"], data["revenue_cents"]


def _app_with_pair(monkeypatch, earlier: dict, later: dict, *, reverse: bool = False):
    ordered = [later, earlier] if reverse else [earlier, later]
    fake = FakeWorkbenchAPI(threads_enabled=True, runs={"thread-demo": ordered})
    app = _open_analyst(monkeypatch, fake)
    target = earlier["run_id"] if reverse else later["run_id"]
    _select_comparison(app, target)
    assert not app.exception
    assert not app.error
    return app, fake


def test_seed_east_breakdown_matches_raw_sales_evidence():
    runs = _seed_runs()
    earlier, later = runs["run-east-0601"], runs["run-east-0602"]
    result = workbench_ui._sales_comparison(earlier, later)

    assert result["status"] == "ready"
    breakdown = result["breakdown"]
    assert breakdown["status"] == "ready"

    earlier_orders, earlier_revenue = _raw(earlier)
    later_orders, later_revenue = _raw(later)
    assert (earlier_orders, earlier_revenue) == (2, 145000)
    assert (later_orders, later_revenue) == (1, 60000)
    expected_count = Fraction((later_orders - earlier_orders) * earlier_revenue, earlier_orders)
    assert breakdown["earlier_average_cents"] == Fraction(earlier_revenue, earlier_orders)
    assert breakdown["later_average_cents"] == Fraction(later_revenue, later_orders)
    assert breakdown["count_effect_raw_cents"] == expected_count
    assert breakdown["count_effect_cents"] == -72500
    assert breakdown["average_effect_cents"] == -12500
    assert breakdown["tail_to_average_cents"] == 0
    assert (
        breakdown["count_effect_cents"] + breakdown["average_effect_cents"]
        == result["difference"]["revenue_cents"]
        == -85000
    )
    assert result["earlier"]["section_number"] == 1
    assert result["later"]["call_number"] == 1
    assert result["earlier"]["units"] == 12
    assert result["later"]["units"] == 4


@pytest.mark.parametrize("reverse", [False, True])
def test_apptest_seed_east_breakdown_and_reverse_selection(monkeypatch, reverse):
    runs = _seed_runs()
    ordered = (
        [runs["run-east-0602"], runs["run-east-0601"]]
        if reverse else [runs["run-east-0601"], runs["run-east-0602"]]
    )
    fake = FakeWorkbenchAPI(threads_enabled=True, runs={"thread-demo": ordered})
    app = _open_analyst(monkeypatch, fake)
    target = "run-east-0601" if reverse else "run-east-0602"
    _select_comparison(app, target)

    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "拆分来源沿用上方两日销售证据" in rendered
    assert "第 1 节「销售汇总」 / 第 1 条调用（sales_summary）" in rendered
    assert (
        "平均每单金额（按订单，不按客户或 SKU）：前日 2026-06-01 = ¥1,450.00 ÷ 2 笔 = ¥725.00；"
        "后日 2026-06-02 = ¥600.00 ÷ 1 笔 = ¥600.00。"
    ) in rendered
    assert "分项按精确分数计算，未先舍入平均每单金额" in rendered
    assert (
        "笔数项 = (后日笔数 1 − 前日笔数 2) × 前日平均每单金额 = -¥725.00" in rendered
    )
    assert (
        "每单金额项 = 后日笔数 1 × (后日平均每单金额 − 前日平均每单金额) = -¥125.00" in rendered
    )
    assert "分项核对：-¥725.00 + (-¥125.00) = -¥850.00（精确等于原金额差额）" in rendered
    assert "笔数项按半分远离零四舍五入到分，无尾差" in rendered
    assert "拆分按订单（不按客户或 SKU）" in rendered
    assert "固定先变笔数、再变每单金额的顺序会影响分摊结果" in rendered
    assert "仅为算术拆分，不推断因果关系、趋势或库存变化" in rendered
    _assert_no_business_writes(fake.requests)


def test_seed_south_breakdown_has_zero_count_effect():
    runs = _seed_runs()
    result = workbench_ui._sales_comparison(runs["run-south-0601"], runs["run-south-0602"])

    breakdown = result["breakdown"]
    assert breakdown["status"] == "ready"
    assert breakdown["earlier_average_cents"] == Fraction(30000)
    assert breakdown["later_average_cents"] == Fraction(48000)
    assert breakdown["count_effect_cents"] == 0
    assert breakdown["average_effect_cents"] == 18000
    assert (
        breakdown["count_effect_cents"] + breakdown["average_effect_cents"]
        == result["difference"]["revenue_cents"]
        == 18000
    )


def test_increase_and_decrease_offset_breakdown(monkeypatch):
    earlier, later = _pair(2, 100000, 3, 120000)
    result = workbench_ui._sales_comparison(earlier, later)

    breakdown = result["breakdown"]
    assert breakdown["status"] == "ready"
    assert breakdown["earlier_average_cents"] == Fraction(50000)
    assert breakdown["later_average_cents"] == Fraction(40000)
    assert breakdown["count_effect_cents"] == 50000
    assert breakdown["average_effect_cents"] == -30000
    assert (
        breakdown["count_effect_cents"] + breakdown["average_effect_cents"]
        == result["difference"]["revenue_cents"]
        == 20000
    )

    app, fake = _app_with_pair(monkeypatch, earlier, later, reverse=True)
    rendered = _rendered_text(app)
    assert "笔数项 = (后日笔数 3 − 前日笔数 2) × 前日平均每单金额 = ¥500.00" in rendered
    assert "每单金额项 = 后日笔数 3 × (后日平均每单金额 − 前日平均每单金额) = -¥300.00" in rendered
    assert "分项核对：¥500.00 + (-¥300.00) = ¥200.00（精确等于原金额差额）" in rendered
    _assert_no_business_writes(fake.requests)


@pytest.mark.parametrize(
    ("earlier_orders", "earlier_units", "earlier_revenue", "later_orders", "later_units", "later_revenue", "expected_delta"),
    [
        (2, 2, 100000, 0, 0, 0, -100000),
        (0, 0, 0, 2, 2, 100000, 100000),
    ],
)
def test_zero_orders_keep_comparison_without_split(
    monkeypatch,
    earlier_orders,
    earlier_units,
    earlier_revenue,
    later_orders,
    later_units,
    later_revenue,
    expected_delta,
):
    earlier, later = _pair(
        earlier_orders,
        earlier_revenue,
        later_orders,
        later_revenue,
        earlier_units=earlier_units,
        later_units=later_units,
    )
    result = workbench_ui._sales_comparison(earlier, later)

    assert result["status"] == "ready"
    assert result["difference"]["revenue_cents"] == expected_delta
    assert result["breakdown"]["status"] == "unavailable"
    assert "订单笔数为零" in result["breakdown"]["reason"]
    assert "不补零" in result["breakdown"]["reason"]
    assert "count_effect_cents" not in result["breakdown"]

    app, fake = _app_with_pair(monkeypatch, earlier, later)
    rendered = _rendered_text(app)
    assert "差额（后日−前日）" in rendered
    assert "销售额变化拆分：不拆分" in rendered
    assert "不补零" in rendered
    assert "平均每单金额（按订单" not in rendered
    assert "笔数项 = " not in rendered
    _assert_no_business_writes(fake.requests)


@pytest.mark.parametrize(
    "case",
    ["earlier_zero_with_revenue", "later_zero_with_units", "revenue_without_units"],
)
def test_contradictory_sales_data_does_not_split(case):
    if case == "earlier_zero_with_revenue":
        earlier, later = _pair(0, 500, 2, 1000, earlier_units=0, later_units=2)
        expected = "前日零笔但件数或销售额非零"
    elif case == "later_zero_with_units":
        earlier, later = _pair(2, 1000, 0, 0, later_units=3)
        expected = "后日零笔但件数或销售额非零"
    else:
        earlier, later = _pair(2, 1000, 2, 2000, earlier_units=0, later_units=0)
        expected = "前日零件但销售额非零"

    result = workbench_ui._sales_comparison(earlier, later)

    assert result["status"] == "ready"
    assert result["breakdown"]["status"] == "unavailable"
    assert "销售数据存在矛盾" in result["breakdown"]["reason"]
    assert expected in result["breakdown"]["reason"]
    assert "count_effect_cents" not in result["breakdown"]


@pytest.mark.parametrize(
    ("later_orders", "later_revenue", "expected_count", "expected_average", "expected_tail"),
    [
        (4, 150, 33, 17, Fraction(1, 3)),
        (2, 100, -33, 33, Fraction(-1, 3)),
    ],
)
def test_recurring_decimal_uses_exact_fraction_and_tail_goes_to_average(
    monkeypatch, later_orders, later_revenue, expected_count, expected_average, expected_tail,
):
    earlier, later = _pair(3, 100, later_orders, later_revenue)
    result = workbench_ui._sales_comparison(earlier, later)

    breakdown = result["breakdown"]
    assert breakdown["status"] == "ready"
    assert breakdown["earlier_average_cents"] == Fraction(100, 3)
    assert breakdown["count_effect_cents"] == expected_count
    assert breakdown["average_effect_cents"] == expected_average
    assert breakdown["tail_to_average_cents"] == expected_tail
    assert (
        breakdown["count_effect_cents"] + breakdown["average_effect_cents"]
        == result["difference"]["revenue_cents"]
    )

    app, fake = _app_with_pair(monkeypatch, earlier, later)
    rendered = _rendered_text(app)
    assert "精确 100/3 分" in rendered
    assert f"尾差 {expected_tail.numerator}/{expected_tail.denominator} 分 归入每单金额项" in rendered
    assert "分项按精确分数计算，未先舍入平均每单金额" in rendered
    _assert_no_business_writes(fake.requests)


@pytest.mark.parametrize(
    ("later_orders", "expected_count", "expected_average", "expected_tail"),
    [
        (3, 1, -1, Fraction(-1, 2)),
        (1, -1, 1, Fraction(1, 2)),
    ],
)
def test_half_cent_rounds_away_from_zero(
    later_orders, expected_count, expected_average, expected_tail,
):
    earlier, later = _pair(2, 1, later_orders, 1)
    result = workbench_ui._sales_comparison(earlier, later)

    breakdown = result["breakdown"]
    assert breakdown["status"] == "ready"
    assert breakdown["count_effect_raw_cents"] == (
        Fraction(1, 2) if later_orders == 3 else Fraction(-1, 2)
    )
    assert breakdown["count_effect_cents"] == expected_count
    assert breakdown["average_effect_cents"] == expected_average
    assert breakdown["tail_to_average_cents"] == expected_tail
    assert (
        breakdown["count_effect_cents"] + breakdown["average_effect_cents"]
        == result["difference"]["revenue_cents"]
        == 0
    )


@pytest.mark.parametrize(
    ("other_kwargs", "expected"),
    [
        ({"day": "2026-06-01", "region": "华东"}, "销售日期相同"),
        ({"day": "2026-06-02", "region": "华南"}, "地区不同"),
    ],
)
def test_same_day_or_different_region_rejected_without_breakdown(monkeypatch, other_kwargs, expected):
    current = _sales_run(
        "run-a", day="2026-06-01", region="华东", order_count=2, units=12, revenue_cents=145000,
    )
    other = _sales_run(
        "run-b", order_count=1, units=4, revenue_cents=60000, **other_kwargs,
    )
    result = workbench_ui._sales_comparison(current, other)

    assert result["status"] == "unavailable"
    assert expected in result["reason"]
    assert "difference" not in result
    assert "breakdown" not in result

    fake = FakeWorkbenchAPI(threads_enabled=True, runs={"thread-demo": [current, other]})
    app = _open_analyst(monkeypatch, fake)
    _select_comparison(app, "run-b")
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "销售报告比较：不出差额" in rendered
    assert expected in rendered
    assert "销售额变化拆分" not in rendered
    assert "笔数项" not in rendered
    _assert_no_business_writes(fake.requests)


def test_breakdown_history_switch_and_evidence_conflict_degrade(monkeypatch):
    runs = _seed_runs()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={
            "thread-a": [runs["run-east-0601"], runs["run-east-0602"]],
            "thread-b": [runs["run-south-0601"], runs["run-south-0602"]],
        },
    )
    app = _open_analyst(monkeypatch, fake)
    _select_comparison(app, "run-east-0602")
    assert "笔数项 = (后日笔数 1 − 前日笔数 2)" in _rendered_text(app)

    _select_thread(app, "thread-b")
    assert not app.exception
    assert not app.error
    assert "销售额变化算术拆分" not in _rendered_text(app)
    assert _comparison_box(app).value is None

    _select_comparison(app, "run-south-0602")
    south_text = _rendered_text(app)
    assert "笔数项 = (后日笔数 1 − 前日笔数 1)" in south_text
    assert "每单金额项 = 后日笔数 1 × (后日平均每单金额 − 前日平均每单金额) = ¥180.00" in south_text

    _select_thread(app, "thread-a")
    assert not app.exception
    assert not app.error
    assert "销售额变化算术拆分" not in _rendered_text(app)
    assert _comparison_box(app).value is None

    _select_comparison(app, "run-east-0602")
    assert "销售额变化算术拆分" in _rendered_text(app)
    _select_current_run(app, "run-east-0602")
    assert not app.exception
    assert not app.error
    assert "销售额变化算术拆分" not in _rendered_text(app)
    assert _comparison_box(app).value is None

    _select_comparison(app, "run-east-0601")
    assert "销售额变化算术拆分" in _rendered_text(app)
    for row in fake.runs["thread-a"]:
        if row["run_id"] == "run-east-0601":
            row["report"]["evidence"][0]["data"]["revenue_cents"] = 145100
    app.run()
    assert not app.exception
    assert not app.error
    assert "销售额变化算术拆分" not in _rendered_text(app)
    assert _comparison_box(app).value is None

    _select_comparison(app, "run-east-0601")
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "销售报告比较：不出差额" in rendered
    assert "证据摘要与数据不一致" in rendered
    assert "销售额变化拆分" not in rendered
    assert "笔数项" not in rendered
    _assert_no_business_writes(fake.requests)


@pytest.mark.parametrize(
    (
        "earlier_orders",
        "earlier_units",
        "earlier_revenue",
        "later_orders",
        "later_units",
        "later_revenue",
        "expected",
    ),
    [
        (2, 1, 10000, 2, 2, 20000, "前日件数少于订单笔数"),
        (2, 2, 20000, 2, 1, 10000, "后日件数少于订单笔数"),
        (1, 4, 145001, 1, 4, 60000, "前日单笔销售额分不能被件数整除"),
        (1, 4, 60000, 1, 4, 145001, "后日单笔销售额分不能被件数整除"),
    ],
)
def test_daily_sales_v1_contradictions_keep_comparison_without_breakdown(
    monkeypatch,
    earlier_orders,
    earlier_units,
    earlier_revenue,
    later_orders,
    later_units,
    later_revenue,
    expected,
):
    earlier, later = _pair(
        earlier_orders,
        earlier_revenue,
        later_orders,
        later_revenue,
        earlier_units=earlier_units,
        later_units=later_units,
    )
    result = workbench_ui._sales_comparison(earlier, later)

    assert result["status"] == "ready"
    assert result["difference"]["revenue_cents"] == later_revenue - earlier_revenue
    breakdown = result["breakdown"]
    assert breakdown["status"] == "unavailable"
    assert "销售数据存在矛盾" in breakdown["reason"]
    assert expected in breakdown["reason"]
    assert "count_effect_cents" not in breakdown
    assert "average_effect_cents" not in breakdown

    app, fake = _app_with_pair(monkeypatch, earlier, later)
    rendered = _rendered_text(app)
    assert "比较口径：同地区 华东 · 2026-06-01 → 2026-06-02" in rendered
    assert "对应第 1 节「销售汇总」 / 第 1 条调用（sales_summary）" in rendered
    assert "差额（后日−前日）" in rendered
    assert "销售额变化拆分：不拆分" in rendered
    assert expected in rendered
    assert "平均每单金额（按订单" not in rendered
    assert "笔数项 = " not in rendered
    assert "每单金额项 = " not in rendered
    _assert_no_business_writes(fake.requests)


@pytest.mark.parametrize(
    (
        "earlier_orders",
        "earlier_units",
        "earlier_revenue",
        "later_orders",
        "later_units",
        "later_revenue",
        "expected_status",
        "expected_reason",
    ),
    [
        (1, 4, 60000, 1, 6, 96000, "ready", None),
        (1, 4, 60000, 1, 6, 96001, "unavailable", "后日单笔销售额分不能被件数整除"),
        (1, 4, 145001, 1, 6, 96000, "unavailable", "前日单笔销售额分不能被件数整除"),
    ],
)
def test_single_order_multi_unit_legal_and_illegal(
    monkeypatch,
    earlier_orders,
    earlier_units,
    earlier_revenue,
    later_orders,
    later_units,
    later_revenue,
    expected_status,
    expected_reason,
):
    earlier, later = _pair(
        earlier_orders,
        earlier_revenue,
        later_orders,
        later_revenue,
        earlier_units=earlier_units,
        later_units=later_units,
    )
    result = workbench_ui._sales_comparison(earlier, later)

    assert result["status"] == "ready"
    assert result["breakdown"]["status"] == expected_status
    app, fake = _app_with_pair(monkeypatch, earlier, later)
    rendered = _rendered_text(app)
    if expected_status == "ready":
        assert "销售额变化算术拆分" in rendered
        assert "平均每单金额（按订单，不按客户或 SKU）" in rendered
        assert "销售额变化拆分：不拆分" not in rendered
        assert result["breakdown"]["count_effect_cents"] + result["breakdown"]["average_effect_cents"] == (
            result["difference"]["revenue_cents"]
        )
    else:
        assert expected_reason in rendered
        assert "销售额变化拆分：不拆分" in rendered
        assert "差额（后日−前日）" in rendered
        assert "平均每单金额（按订单" not in rendered
        assert "笔数项 = " not in rendered
    _assert_no_business_writes(fake.requests)


@pytest.mark.parametrize(
    (
        "earlier_orders",
        "earlier_units",
        "earlier_revenue",
        "later_orders",
        "later_units",
        "later_revenue",
    ),
    [
        (1, 4, 0, 1, 4, 0),
        (2, 5, 0, 3, 8, 0),
        (1, 4, 0, 2, 6, 12000),
    ],
)
def test_legal_zero_price_still_splits(
    monkeypatch,
    earlier_orders,
    earlier_units,
    earlier_revenue,
    later_orders,
    later_units,
    later_revenue,
):
    earlier, later = _pair(
        earlier_orders,
        earlier_revenue,
        later_orders,
        later_revenue,
        earlier_units=earlier_units,
        later_units=later_units,
    )
    result = workbench_ui._sales_comparison(earlier, later)

    assert result["status"] == "ready"
    breakdown = result["breakdown"]
    assert breakdown["status"] == "ready"
    assert (
        breakdown["count_effect_cents"] + breakdown["average_effect_cents"]
        == result["difference"]["revenue_cents"]
        == later_revenue - earlier_revenue
    )

    app, fake = _app_with_pair(monkeypatch, earlier, later)
    rendered = _rendered_text(app)
    assert "销售额变化算术拆分" in rendered
    assert "平均每单金额（按订单，不按客户或 SKU）" in rendered
    assert "销售数据存在矛盾" not in rendered
    _assert_no_business_writes(fake.requests)


@pytest.mark.parametrize(
    (
        "earlier_orders",
        "earlier_units",
        "earlier_revenue",
        "later_orders",
        "later_units",
        "later_revenue",
    ),
    [
        (2, 3, 302, 2, 5, 501),
        (2, 3, 302, 3, 5, 502),
    ],
)
def test_multi_order_non_divisible_still_splits(
    monkeypatch,
    earlier_orders,
    earlier_units,
    earlier_revenue,
    later_orders,
    later_units,
    later_revenue,
):
    assert earlier_revenue % earlier_units != 0
    assert later_revenue % later_units != 0
    earlier, later = _pair(
        earlier_orders,
        earlier_revenue,
        later_orders,
        later_revenue,
        earlier_units=earlier_units,
        later_units=later_units,
    )
    result = workbench_ui._sales_comparison(earlier, later)

    assert result["status"] == "ready"
    breakdown = result["breakdown"]
    assert breakdown["status"] == "ready"
    assert (
        breakdown["count_effect_cents"] + breakdown["average_effect_cents"]
        == result["difference"]["revenue_cents"]
        == later_revenue - earlier_revenue
    )

    app, fake = _app_with_pair(monkeypatch, earlier, later)
    rendered = _rendered_text(app)
    assert "销售额变化算术拆分" in rendered
    assert "平均每单金额（按订单，不按客户或 SKU）" in rendered
    assert "销售数据存在矛盾" not in rendered
    later_average = breakdown["later_average_cents"]
    assert (
        f"精确 {later_average.numerator}/{later_average.denominator} 分" in rendered
    )
    _assert_no_business_writes(fake.requests)


def test_apptest_contradiction_selection_switch_restores_breakdown(monkeypatch):
    legal_earlier, legal_later = _pair(
        1, 60000, 1, 96000, earlier_units=4, later_units=6,
    )
    bad = _sales_run(
        "run-bad",
        day="2026-06-02",
        region="华东",
        order_count=1,
        units=4,
        revenue_cents=145001,
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={"thread-demo": [legal_earlier, legal_later, bad]},
    )
    app = _open_analyst(monkeypatch, fake)

    _select_comparison(app, "run-bad")
    rendered = _rendered_text(app)
    assert not app.exception
    assert not app.error
    assert "销售额变化拆分：不拆分" in rendered
    assert "后日单笔销售额分不能被件数整除" in rendered
    assert "差额（后日−前日）" in rendered
    assert "平均每单金额（按订单" not in rendered
    assert "笔数项 = " not in rendered

    _select_comparison(app, "run-later")
    rendered = _rendered_text(app)
    assert not app.exception
    assert not app.error
    assert "销售额变化算术拆分" in rendered
    assert "平均每单金额（按订单，不按客户或 SKU）" in rendered
    assert "销售额变化拆分：不拆分" not in rendered

    _select_comparison(app, "run-bad")
    rendered = _rendered_text(app)
    assert not app.exception
    assert not app.error
    assert "销售额变化拆分：不拆分" in rendered
    assert "后日单笔销售额分不能被件数整除" in rendered
    assert "差额（后日−前日）" in rendered
    assert "平均每单金额（按订单" not in rendered
    _assert_no_business_writes(fake.requests)
