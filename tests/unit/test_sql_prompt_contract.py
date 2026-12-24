"""Offline contract tests for the shared Text2SQL generation/repair prompt."""

import re

import pytest

from enterprise_rag.apps.enterprise_agent.tool_calling.model import (
    SQL_CONTRACT,
    SQL_CONTRACT_RULES,
    SQL_SYSTEM,
    ModelConfig,
    ModelSQLGenerator,
)

CONTRACT_CHECKS = (
    ("限定投影", ("只 SELECT", "所需的列", "不要多带列")),
    ("区分口径", ("在库", "可用", "不得混用")),
    ("不擅加过滤", ("全部", "所有", "不得擅自添加", "过滤")),
    ("按型号关联", ("型号", "单表", "直接查询", "强制 JOIN", "仅当", "跨表", "product_id", "不得凭名称")),
)

UNCONDITIONAL_JOIN_PHRASES = (
    "涉及型号时必须",
    "型号问题必须",
    "必须 JOIN",
    "必须JOIN",
    "一律 JOIN",
    "所有型号问题都 JOIN",
)

PRODUCTS_SCHEMA = (
    "TABLE enterprise_demo.products\n"
    "-- 合成产品表\n"
    "  product_id text -- 产品编号\n"
    "  product_name text -- 产品名称（含型号）\n"
    "  unit_price_cents integer -- 目录单价（分）"
)
INVENTORY_SCHEMA = (
    "TABLE enterprise_demo.inventory_snapshots\n"
    "-- 合成库存快照表\n"
    "  product_id text -- 产品编号，关联 products.product_id\n"
    "  on_hand integer -- 在库数量\n"
    "  reserved integer -- 预留数量"
)
SALES_SCHEMA = (
    "TABLE enterprise_demo.sales_orders\n"
    "-- 合成销售订单表\n"
    "  product_id text -- 产品编号，关联 products.product_id\n"
    "  quantity integer -- 销售数量（件）\n"
    "  unit_price_cents integer -- 成交单价（分）\n"
    "  status text -- 订单状态"
)


class RecordingEndpoint:
    def __init__(self):
        self.payloads = []

    def request(self, method, route, payload=None):
        self.payloads.append(payload)
        return {"message": {"content": '{"sql": "SELECT 1"}'}}


def _recording_generator():
    config = ModelConfig(provider="ollama", model="offline-contract", base_url="http://127.0.0.1:1")
    generator = ModelSQLGenerator(config)
    endpoint = RecordingEndpoint()
    generator._endpoint = endpoint
    return generator, endpoint


def _messages(payload):
    return {message["role"]: message["content"] for message in payload["messages"]}


def _model_rule():
    return next((rule for rule in SQL_CONTRACT_RULES if "按型号关联" in rule), None)


def _system_and_user(question, schema_prompt):
    generator, endpoint = _recording_generator()
    generator.generate(question, schema_prompt)
    messages = _messages(endpoint.payloads[0])
    return messages["system"], messages["user"]


def test_sql_contract_rules_cover_all_four_clauses():
    assert len(SQL_CONTRACT_RULES) == 4
    assert SQL_CONTRACT == "\n".join(SQL_CONTRACT_RULES)
    assert SQL_SYSTEM.count(SQL_CONTRACT) == 1
    for label, keywords in CONTRACT_CHECKS:
        rule = next((rule for rule in SQL_CONTRACT_RULES if label in rule), None)
        assert rule is not None, label
        for keyword in keywords:
            assert keyword in rule, (label, keyword)


def test_generate_and_repair_share_the_same_contract_source():
    generator, endpoint = _recording_generator()
    schema_prompt = "TABLE enterprise_demo.customers\n  customer_id text -- 客户编号"
    generator.generate("列出全部客户编号", schema_prompt)
    generator.repair("列出全部客户编号", schema_prompt, "SELECT 1", "sql_failed")

    assert len(endpoint.payloads) == 2
    generate_messages = _messages(endpoint.payloads[0])
    repair_messages = _messages(endpoint.payloads[1])

    assert generate_messages["system"] == SQL_SYSTEM
    assert repair_messages["system"] == SQL_SYSTEM
    assert generate_messages["system"] == repair_messages["system"]
    assert SQL_CONTRACT in generate_messages["system"]
    for label, _ in CONTRACT_CHECKS:
        assert label in generate_messages["system"]
        assert label in repair_messages["system"]

    assert "上一次 SQL" not in generate_messages["user"]
    assert "上一次 SQL" in repair_messages["user"]
    assert "sql_failed" in repair_messages["user"]
    assert SQL_CONTRACT not in generate_messages["user"]
    assert SQL_CONTRACT not in repair_messages["user"]


def test_contract_wording_stays_generic():
    assert re.search(r"\b(?:sql|mixed)-\d+\b", SQL_CONTRACT) is None
    for archived_value in ("1480000", "1.166666", "1.375", "47", "66"):
        assert archived_value not in SQL_CONTRACT


def test_model_rule_is_conditional_without_unconditional_join():
    rule = _model_rule()
    assert rule is not None
    assert "单表" in rule
    assert "跨表" in rule
    assert "仅当" in rule
    assert "不得" in rule and "强制 JOIN" in rule
    for phrase in UNCONDITIONAL_JOIN_PHRASES:
        assert phrase not in rule
        assert phrase not in SQL_CONTRACT
        assert phrase not in SQL_SYSTEM


def test_single_table_model_question_allows_direct_single_table_query():
    system, user = _system_and_user("查询型号 T900 的目录单价", PRODUCTS_SCHEMA)
    rule = _model_rule()

    assert "单表" in rule
    assert "直接查询该单表" in rule
    assert "不得为了匹配型号而强制 JOIN" in rule
    assert "TABLE enterprise_demo.products" in user
    assert "inventory_snapshots" not in user
    assert "sales_orders" not in user
    for phrase in UNCONDITIONAL_JOIN_PHRASES:
        assert phrase not in system


@pytest.mark.parametrize(
    ("question", "schema_prompt"),
    (
        ("查询型号 T900 的当前库存量", PRODUCTS_SCHEMA + "\n\n" + INVENTORY_SCHEMA),
        ("查询型号 T900 的销售额", PRODUCTS_SCHEMA + "\n\n" + SALES_SCHEMA),
    ),
)
def test_cross_table_model_question_joins_by_product_id(question, schema_prompt):
    system, user = _system_and_user(question, schema_prompt)
    rule = _model_rule()

    assert "仅当" in rule
    assert "库存" in rule and "销售" in rule
    assert "跨表" in rule
    assert "product_id" in rule
    assert "JOIN" in rule or "关联" in rule
    assert "不得凭名称或前缀猜测关联" in rule
    assert "TABLE enterprise_demo.products" in user
    for phrase in UNCONDITIONAL_JOIN_PHRASES:
        assert phrase not in system
