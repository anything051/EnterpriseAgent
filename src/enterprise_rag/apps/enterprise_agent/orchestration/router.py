"""Model-backed intent router for the 032 multi-agent state machine."""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from ..tool_calling.model import ModelConfig, create_structured_completer

Intent = Literal["sql", "knowledge", "mixed", "out_of_scope"]

ROUTER_SYSTEM = (
    "你是企业只读查询系统的路由代理。只做意图分类和工具分发，不回答问题。"
    "把用户问题归为四类之一："
    "sql 表示只需查询结构化业务数据（客户、产品、销售订单、库存快照、支持工单）；"
    "knowledge 表示只需查询企业制度、规则、流程、时限、职责等文档；"
    "mixed 表示同时需要业务数据统计和制度依据；"
    "out_of_scope 表示与青禾公司业务数据和企业制度无关，"
    "或问题所需信息不在业务表与制度文档范围内。"
    "不要因为问题难就归为 out_of_scope；只要主题属于业务数据或企业制度，就选择对应类别。"
    '只返回 JSON 对象：'
    '{"intent":"sql|knowledge|mixed|out_of_scope","reason":"不超过60字的依据"}。'
)

INTENT_TOOLS: dict[Intent, tuple[str, ...]] = {
    "sql": ("business_sql",),
    "knowledge": ("knowledge_search",),
    "mixed": ("business_sql", "knowledge_search"),
    "out_of_scope": (),
}


class RouteDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Intent
    reason: str = Field(default="", max_length=160)


class Router(Protocol):
    def route(self, question: str) -> tuple[RouteDecision, dict[str, int | None] | None]: ...


class ModelIntentRouter:
    """Classifies the question into an intent and a canonical tool dispatch."""

    def __init__(self, config: ModelConfig):
        self._complete = create_structured_completer(config)

    def route(self, question: str) -> tuple[RouteDecision, dict[str, int | None] | None]:
        payload, usage = self._complete(ROUTER_SYSTEM, f"用户问题：{question}", RouteDecision)
        return RouteDecision.model_validate(payload), usage
