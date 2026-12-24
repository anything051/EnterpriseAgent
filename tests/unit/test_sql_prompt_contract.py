"""Offline contract tests for the shared Text2SQL generation/repair prompt."""

import re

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
    ("按型号关联", ("型号", "schema", "JOIN", "不得凭名称")),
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
