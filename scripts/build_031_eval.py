"""Build the committed 031 tool-calling development set from the local seed database.

Usage:
    ENTERPRISE_READER_URL='postgresql://enterprise_reader:<LOCAL_PASSWORD>@127.0.0.1:5432/enterprise_rag' \
        UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/build_031_eval.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from enterprise_rag.apps.enterprise_agent.tool_calling.schema import DEFAULT_CATALOG  # noqa: E402
from enterprise_rag.apps.enterprise_agent.tool_calling.sql import _json_safe, validate_sql  # noqa: E402

OUTPUT = ROOT / "data/enterprise_agent/evaluation/031/cases.json"

SQL_CASES = [
    ("sql-01-completed-count", "2026年6月已完成的订单共有多少笔？",
     "SELECT count(*) AS completed_orders FROM enterprise_demo.sales_orders WHERE status = 'completed'"),
    ("sql-02-completed-revenue", "2026年6月已完成订单的总销售额是多少分？",
     "SELECT sum(quantity * unit_price_cents) AS revenue_cents FROM enterprise_demo.sales_orders WHERE status = 'completed'"),
    ("sql-03-completed-units", "2026年6月已完成订单一共卖出了多少件？",
     "SELECT sum(quantity) AS units FROM enterprise_demo.sales_orders WHERE status = 'completed'"),
    ("sql-04-revenue-by-region", "按区域统计2026年6月已完成订单的销售额，按区域排序。",
     "SELECT region, sum(quantity * unit_price_cents) AS revenue_cents FROM enterprise_demo.sales_orders "
     "WHERE status = 'completed' GROUP BY region ORDER BY region"),
    ("sql-05-revenue-by-category", "按产品类别统计2026年6月已完成订单的销售额，按类别排序。",
     "SELECT p.category, sum(o.quantity * o.unit_price_cents) AS revenue_cents "
     "FROM enterprise_demo.sales_orders o JOIN enterprise_demo.products p ON p.product_id = o.product_id "
     "WHERE o.status = 'completed' GROUP BY p.category ORDER BY p.category"),
    ("sql-06-top-products", "列出2026年6月已完成订单销售额最高的3个产品的产品编号、产品名称及其销售额，按销售额降序。",
     "SELECT p.product_id, p.product_name, sum(o.quantity * o.unit_price_cents) AS revenue_cents "
     "FROM enterprise_demo.sales_orders o JOIN enterprise_demo.products p ON p.product_id = o.product_id "
     "WHERE o.status = 'completed' GROUP BY p.product_id, p.product_name "
     "ORDER BY revenue_cents DESC, p.product_id LIMIT 3"),
    ("sql-07-customers-by-tier", "每个客户等级各有多少客户？按等级排序。",
     "SELECT tier, count(*) AS customer_count FROM enterprise_demo.customers GROUP BY tier ORDER BY tier"),
    ("sql-08-active-products", "目前在售的活跃产品有多少个？",
     "SELECT count(*) AS active_products FROM enterprise_demo.products WHERE active = true"),
    ("sql-09-avg-price-by-category", "所有产品（包括未在售产品）按产品类别计算平均目录单价（分），按类别排序。",
     "SELECT category, avg(unit_price_cents) AS avg_price_cents FROM enterprise_demo.products "
     "GROUP BY category ORDER BY category"),
    ("sql-10-orders-by-status", "按订单状态统计2026年6月各有多少笔订单，按状态排序。",
     "SELECT status, count(*) AS order_count FROM enterprise_demo.sales_orders GROUP BY status ORDER BY status"),
    ("sql-11-shanghai-a100-available", "2026-06-30上海仓A100产品的可用库存是多少？",
     "SELECT on_hand - reserved AS available FROM enterprise_demo.inventory_snapshots "
     "WHERE snapshot_date = '2026-06-30' AND warehouse = '上海仓' AND product_id = 'P001'"),
    ("sql-12-below-safety-stock", "2026-06-30哪些仓库和产品编号的可用库存低于安全库存？只返回仓库和产品编号，按仓库、产品编号排序。",
     "SELECT warehouse, product_id FROM enterprise_demo.inventory_snapshots "
     "WHERE snapshot_date = '2026-06-30' AND on_hand - reserved < safety_stock "
     "ORDER BY warehouse, product_id"),
    ("sql-13-on-hand-by-warehouse", "2026-06-30各仓库的在库总量是多少？按仓库排序。",
     "SELECT warehouse, sum(on_hand) AS total_on_hand FROM enterprise_demo.inventory_snapshots "
     "WHERE snapshot_date = '2026-06-30' GROUP BY warehouse ORDER BY warehouse"),
    ("sql-14-tickets-by-category", "按工单分类统计工单数量，按分类排序。",
     "SELECT category, count(*) AS ticket_count FROM enterprise_demo.support_tickets GROUP BY category ORDER BY category"),
    ("sql-15-response-by-priority", "全部工单按优先级计算平均首次响应时长（小时），按优先级排序。",
     "SELECT priority, avg(first_response_hours) AS avg_first_response_hours "
     "FROM enterprise_demo.support_tickets GROUP BY priority ORDER BY priority"),
    ("sql-16-unresolved-tickets", "当前状态不是 resolved 的工单有多少张？",
     "SELECT count(*) AS unresolved_tickets FROM enterprise_demo.support_tickets WHERE status <> 'resolved'"),
    ("sql-17-top-customers", "列出2026年6月已完成订单销售额最高的3个客户的客户编号、客户名称及其销售额，按销售额降序。",
     "SELECT c.customer_id, c.customer_name, sum(o.quantity * o.unit_price_cents) AS revenue_cents "
     "FROM enterprise_demo.sales_orders o JOIN enterprise_demo.customers c ON c.customer_id = o.customer_id "
     "WHERE o.status = 'completed' GROUP BY c.customer_id, c.customer_name "
     "ORDER BY revenue_cents DESC, c.customer_id LIMIT 3"),
    ("sql-18-top-region", "2026年6月哪个区域的已完成销售额最高？只返回区域和销售额。",
     "SELECT region, sum(quantity * unit_price_cents) AS revenue_cents FROM enterprise_demo.sales_orders "
     "WHERE status = 'completed' GROUP BY region ORDER BY revenue_cents DESC, region LIMIT 1"),
    ("sql-19-cancelled-count", "2026年6月有多少笔已取消订单？",
     "SELECT count(*) AS cancelled_orders FROM enterprise_demo.sales_orders WHERE status = 'cancelled'"),
    ("sql-20-high-resolution-hours", "已解决的工单中，高优先级工单的平均解决时长是多少小时？",
     "SELECT avg(resolution_hours) AS avg_resolution_hours FROM enterprise_demo.support_tickets "
     "WHERE priority = 'high' AND status = 'resolved'"),
    ("sql-21-distinct-buying-customers", "2026年6月有已完成订单的不同客户有多少个？",
     "SELECT count(DISTINCT customer_id) AS buying_customers FROM enterprise_demo.sales_orders WHERE status = 'completed'"),
    ("sql-22-july-reserved", "2026-07-01所有仓库的预留数量总和是多少？",
     "SELECT sum(reserved) AS total_reserved FROM enterprise_demo.inventory_snapshots WHERE snapshot_date = '2026-07-01'"),
]

KNOWLEDGE_CASES = [
    ("kb-01-discrepancy-window", "发现盘点差异后须在多久内登记？", ["24 小时"]),
    ("kb-02-discrepancy-reviewer", "盘点差异登记后由谁复核？", ["库管员"]),
    ("kb-03-discrepancy-lock", "盘点差异复核结束前，仓库能否直接修改库存数据？", ["不得"]),
    ("kb-04-refund-window", "已完成订单申请退款须在多少个工作日内提交？", ["7 个工作日"]),
    ("kb-05-high-priority-response", "高优先级工单须在多久内首次响应？", ["2 小时"]),
    ("kb-06-quote-approval", "单笔报价超过50万元时由谁审批？", ["销售总监"]),
    ("kb-07-replenishment-window", "可用库存低于安全库存时，仓库须在多久内发起补货申请？", ["1 个工作日"]),
    ("kb-08-strategic-visit", "战略客户多久回访一次？", ["每季度"]),
]

MIXED_CASES = [
    ("mixed-01-revenue-discrepancy", "2026年6月已完成订单销售额是多少分？另外盘点差异须在多久内登记？",
     "SELECT sum(quantity * unit_price_cents) AS revenue_cents FROM enterprise_demo.sales_orders WHERE status = 'completed'",
     ["24 小时"]),
    ("mixed-02-customers-refund", "华东有多少客户？销售退款申请须在多少个工作日内提交？",
     "SELECT count(*) AS customer_count FROM enterprise_demo.customers WHERE region = '华东'",
     ["7 个工作日"]),
    ("mixed-03-inventory-replenishment", "2026-06-30上海仓A100的可用库存是多少？可用库存低于安全库存时须在多久内补货？",
     "SELECT on_hand - reserved AS available FROM enterprise_demo.inventory_snapshots "
     "WHERE snapshot_date = '2026-06-30' AND warehouse = '上海仓' AND product_id = 'P001'",
     ["1 个工作日"]),
    ("mixed-04-tickets-response", "高优先级工单有多少张？高优先级工单须在多久内首次响应？",
     "SELECT count(*) AS high_priority_tickets FROM enterprise_demo.support_tickets WHERE priority = 'high'",
     ["2 小时"]),
    ("mixed-05-cancelled-finance", "2026年6月已取消订单有多少笔？单笔报价超过100万元需要谁复核？",
     "SELECT count(*) AS cancelled_orders FROM enterprise_demo.sales_orders WHERE status = 'cancelled'",
     ["财务复核"]),
    ("mixed-06-region-visit", "2026年6月已完成销售额最高的区域是哪里？战略客户多久回访一次？",
     "SELECT region FROM enterprise_demo.sales_orders WHERE status = 'completed' "
     "GROUP BY region ORDER BY sum(quantity * unit_price_cents) DESC, region LIMIT 1",
     ["每季度"]),
]


def expected_rows(dsn: str, sql: str) -> list[dict]:
    validate_sql(sql, DEFAULT_CATALOG)
    with psycopg.connect(dsn, connect_timeout=3, row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        rows = conn.execute(sql).fetchall()
    return [_json_safe(row) for row in rows]


def main() -> int:
    dsn = os.environ.get("ENTERPRISE_READER_URL")
    if not dsn:
        print("ENTERPRISE_READER_URL is required", file=sys.stderr)
        return 2
    cases = []
    for case_id, question, sql in SQL_CASES:
        cases.append({"id": case_id, "question": question, "expected_tools": ["business_sql"],
                      "gold_sql": sql, "expected_rows": expected_rows(dsn, sql), "knowledge_terms": []})
    for case_id, question, terms in KNOWLEDGE_CASES:
        cases.append({"id": case_id, "question": question, "expected_tools": ["knowledge_search"],
                      "gold_sql": None, "expected_rows": None, "knowledge_terms": terms})
    for case_id, question, sql, terms in MIXED_CASES:
        cases.append({"id": case_id, "question": question,
                      "expected_tools": ["business_sql", "knowledge_search"],
                      "gold_sql": sql, "expected_rows": expected_rows(dsn, sql), "knowledge_terms": terms})
    payload = {
        "version": "enterprise-tool-calling-v031",
        "split": "development",
        "seed_sql": "migrations/enterprise_agent/007_tool_calling_seed.sql",
        "knowledge_file": "data/enterprise_agent/031/knowledge.md",
        "case_count": len(cases),
        "cases": cases,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {len(cases)} cases to {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
