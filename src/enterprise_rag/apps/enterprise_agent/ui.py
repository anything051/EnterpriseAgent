"""Streamlit entry point for the local enterprise demo."""

from datetime import datetime, timezone
from fractions import Fraction
from hashlib import sha256
import json
import math
import os
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from dotenv import load_dotenv
import httpx
import streamlit as st

from enterprise_rag.apps.enterprise_agent.contracts import (
    InventoryData,
    SNAPSHOT,
    SalesData,
    sales_summary,
)
from enterprise_rag.apps.enterprise_agent.tools import content_digest
from enterprise_rag.core.documents import text_hash

load_dotenv()
API = os.environ.get("ENTERPRISE_AGENT_API_URL", "http://127.0.0.1:8002").rstrip("/")
MODES = {"overview": "业务概览", "sales": "销售汇总", "inventory": "库存快照", "policy": "仓库制度"}
BUSINESS_DAYS = ("2026-06-01", "2026-06-02")
BUSINESS_REGIONS = ("华东", "华南")
INVENTORY_SKUS = ("A100", "B200", "C300")
OVERVIEW_FORM_SCOPE_NOTICE = (
    "口径说明：销售日期与区域只筛选销售汇总，不影响库存；"
    "库存仅按商品查询固定快照，非实时数据，且无仓区维度。"
)
INVENTORY_FORM_SCOPE_NOTICE = (
    "口径说明：库存仅按商品查询固定快照，非实时数据，且无仓区维度。"
)
SOURCE_NAME = {"sql": "PostgreSQL 销售汇总", "api": "库存 HTTP API", "document": "仓库制度原文"}
STATUSES = {"completed": "已完成", "partial": "已取得部分结果", "incomplete": "未取得有效结果", "denied": "当前角色无权执行"}
STOP_MESSAGES = {
    "capability_missing": "缺少任务所需的工具。",
    "no_tool_calls": "模型未提交进一步的工具调用。",
    "call_budget": "已达到工具调用预算。",
    "model_budget": "已达到模型调用预算。",
    "time_budget": "已达到任务等待预算。",
    "model_timeout": "模型响应超时。",
    "model_unavailable": "模型服务暂不可用。",
    "model_invalid": "模型返回了无法解析的工具调用。",
    "workers_busy": "执行线程正在处理其他任务。",
    "permission_denied": "该任务超出当前角色的权限。",
    "missing_evidence": "部分工具未能提供可核查的证据。",
}
TOOL_NAMES = {
    "sales_summary": "销售汇总", "inventory_status": "库存快照", "warehouse_policy": "仓库制度",
    "authorize_task": "权限校验", "unknown": "未知工具",
}
AGENT_STEP_ROLES = {
    "supervisor": "主管", "data_agent": "数据", "knowledge_agent": "知识", "report_agent": "报告",
}
TOOL_STATUS_NAMES = {"ok": "成功", "rejected": "已拒绝", "failed": "失败"}
RETRYABLE_FAILURE_CODES = frozenset({
    "inventory_timeout", "inventory_unavailable", "sql_timeout", "interrupted",
})
TOOL_EVIDENCE_SOURCE = {
    "sales_summary": "sql",
    "inventory_status": "api",
    "warehouse_policy": "document",
}
TOOL_CODE_NAMES = {
    "ok": "正常",
    "permission_denied": "权限不足",
    "invalid_arguments": "参数无效",
    "invalid_call_id": "调用标识无效",
    "already_obtained": "依据已取得",
    "already_attempted": "调用已尝试",
    "tool_unavailable": "工具不可用",
    "tool_not_enabled": "工具未启用",
    "outside_task": "超出任务范围",
    "time_budget": "等待预算用尽",
    "workers_busy": "执行线程繁忙",
    "interrupted": "执行中断",
    "inventory_timeout": "库存查询超时",
    "inventory_unavailable": "库存服务不可用",
    "inventory_invalid": "库存结果无效",
    "sql_timeout": "销售查询超时",
    "sql_unavailable": "销售服务不可用",
    "sql_invalid": "销售结果无效",
    "sql_role_invalid": "销售查询角色无效",
    "sql_execution_failed": "销售查询执行失败",
    "policy_unavailable": "制度检索不可用",
    "policy_no_evidence": "未检索到制度依据",
    "knowledge_unavailable": "知识检索不可用",
    "model_timeout": "模型响应超时",
    "model_unavailable": "模型服务不可用",
    "model_invalid": "模型输出无效",
    "capability_missing": "缺少工具能力",
    "no_tool_calls": "无工具调用",
    "call_budget": "工具调用预算用尽",
    "model_budget": "模型调用预算用尽",
    "missing_evidence": "依据不完整",
    "done": "已完成",
}
TOOL_MATCH_REASONS = {
    "not_ok": "该次调用未成功，不参与报告采纳",
    "no_evidence_tool": "该工具不产生报告依据",
    "unknown_tool": "未知工具，无法确认报告依据",
    "missing_id": "调用记录缺少证据标识",
    "dangling": "报告依据中找不到对应记录",
    "duplicate_evidence": "报告依据标识重复，无法唯一匹配",
    "source_mismatch": "依据来源类型与工具不匹配",
    "no_section": "报告章节未引用该依据",
    "ambiguous": "多次成功调用关联同一依据，无法唯一匹配",
    "ambiguous_section": "多个报告章节引用同一依据，无法唯一匹配",
}
SECTION_MATCH_REASONS = {
    "matched": "已唯一关联",
    "missing_id": "未关联依据",
    "dangling": "未找到对应依据",
    "duplicate_evidence": "报告依据标识重复，未自动覆盖",
    "unknown_section": "章节内容未知",
    "unknown_source": "来源类型未知",
    "no_call": "未找到成功关联的工具调用",
    "source_mismatch": "依据来源类型与工具不匹配",
    "ambiguous": "多次成功调用关联同一依据，无法唯一匹配",
    "ambiguous_section": "多个报告章节引用同一依据，无法唯一匹配",
}
EVIDENCE_BUSINESS_FIELDS = {
    "sql": {
        "query_id": "查询",
        "parameters": {
            "label": "查询参数",
            "fields": {"day": "销售日期", "region": "区域"},
        },
        "data": {
            "label": "业务数据",
            "fields": {
                "order_count": "订单数",
                "units": "销售件数",
                "revenue_cents": "销售额（分）",
            },
        },
    },
    "api": {
        "endpoint": "接口",
        "data": {
            "label": "业务数据",
            "fields": {
                "sku": "商品",
                "snapshot": "快照",
                "on_hand": "在库",
                "reserved": "预留",
                "safety_stock": "安全库存",
            },
        },
    },
}
TOOL_REJECTED_SUMMARIES = {
    "permission_denied": "当前角色无权执行，未运行该工具",
    "invalid_arguments": "参数不符合任务范围，未运行该工具",
    "invalid_call_id": "调用标识无效，未运行该工具",
    "already_obtained": "该依据已取得，未重复运行",
    "already_attempted": "该调用已尝试过，未重复运行",
    "tool_unavailable": "工具不可用，未运行该工具",
}
TOOL_FAILED_SUMMARIES = {
    "inventory_timeout": "库存服务超时，未取得有效结果",
    "inventory_unavailable": "库存服务暂不可用，未取得有效结果",
    "sql_timeout": "销售查询超时，未取得有效结果",
    "interrupted": "执行被中断，未取得有效结果",
    "time_budget": "已达到任务等待预算，未取得有效结果",
    "model_timeout": "模型响应超时，未取得有效结果",
}
DEFAULT_QUESTIONS = {
    "overview": "汇总指定日期和区域的销售，查询指定商品库存，并引用盘点差异登记时限。",
    "sales": "当天该地区有多少订单、销售件数和销售额？",
    "inventory": "这个商品当前有多少在库、预留和可用数量？",
    "policy": "发现账面库存与实物不符时，应在多久内登记差异？",
}
MEMORY_TIERS = {"working": "工作记忆", "episodic": "情景记忆", "semantic": "语义记忆"}
MEMORY_KINDS = {"fact": "事实", "preference": "偏好"}
MEMORY_STATUS_VALID = "有效"
MEMORY_STATUS_SUPERSEDED = "已失效（被新事实替代）"
MEMORY_STATUS_SUPERSEDED_BY_NEWER = "已失效（已有更新事实，本行保留）"
MEMORY_STATUS_EXPIRED = "已过期"
MEMORY_RELATION_INCOMPLETE = "替代关系信息不完整，已安全隐藏。"
MEMORY_RELATION_UNVERIFIED = "替代关系无法确认，已安全隐藏。"
MEMORY_RELATION_CONFLICT = "替代关系与当前状态不一致，已安全隐藏。"
MEMORY_RELATION_CYCLE = "替代关系存在循环，已安全隐藏。"
MEMORY_RELATION_EXPIRED = "已过期不等同于被替代，未展示替代关系。"
MEMORY_STATE_KEY = "enterprise_memory"
MEMORY_PENDING_RUN_KEY = "enterprise_memory_pending_run"
MEMORY_LOCATE_UNAVAILABLE_WARNING = (
    "来源当前无法定位；未自动切换到其他记录，不推断记录已删除，"
    "也不会自动重试或补取。"
)
MEMORY_LOCATE_BINDING_UNVERIFIED_CAPTION = "来源运行归属无法核实，未提供定位入口。"
MEMORY_PREVIEW_STATE_KEY = "enterprise_memory_preview"
MEMORY_PREVIEW_GUARD_KEY = "enterprise_memory_preview_guard"
MEMORY_PREVIEW_PRESET_KEY = "enterprise_memory_preview_preset"
MEMORY_PREVIEW_QUERY = "请核对仓库盘点差异登记时限、值班负责人、A100 安全库存与回答风格偏好。"
MEMORY_PREVIEW_INVENTORY_QUERY = "请核对华东仓库 A100 的安全库存和补货周期是什么？"
MEMORY_PREVIEW_PRESETS = {
    "默认示例问题": MEMORY_PREVIEW_QUERY,
    "库存补货问题": MEMORY_PREVIEW_INVENTORY_QUERY,
}
MEMORY_PREVIEW_LIMIT = 8
MEMORY_PREVIEW_BUTTON = "预览示例问题的记忆召回"
MEMORY_PREVIEW_SCORE_NOTE = (
    "词面相关分（0 至 1，四位小数）由服务端返回，仅用于排序；"
    "不能证明记忆包含答案、代表置信度或已被模型采纳。"
)
PENDING_SUBMIT_KEY = "enterprise_pending_submit"
SALES_COMPARISON_PREFIX = "sales-comparison-"
SALES_COMPARISON_SELECTION_KEY = f"{SALES_COMPARISON_PREFIX}other"
SALES_COMPARISON_SCOPE_KEY = f"{SALES_COMPARISON_PREFIX}scope"
SALES_SOURCE_NAV_PREFIX = "sales-source-nav-"
SALES_SOURCE_NAV_KEY = f"{SALES_SOURCE_NAV_PREFIX}pending"
EVIDENCE_NAV_PREFIX = "evidence-nav-"
SOURCE_READ_PREFIX = "source-read-"
SOURCE_READ_INVALIDATED_MESSAGE = (
    "原文定位或页面状态已变化，未读取原文；请重新确认当前项后再点击“读取完整原文单元”。"
)
SOURCE_RESPONSE_UNVERIFIED_MESSAGE = "原文响应与请求定位或摘要不一致，无法核对，未显示原文。"
SOURCE_EXCERPT_UNAVAILABLE_MESSAGE = (
    "已读取完整原文单元，但报告引用片段缺失或与对应字符切片不一致，无法定位引用。"
)
SOURCE_EXCERPT_VERIFIED_NOTE = (
    "定位一致仅表示报告引用片段与本次读取原文单元的对应切片逐字一致且片段摘要一致，"
    "不代表来源真实性或业务结论已获支持。"
)
SALES_SOURCE_NAV_INVALID_WARNING = (
    "销售依据来源无法重新核实或已移出加载窗口；未自动切换到其他记录，"
    "已清除旧依据定位与比较选择，也未重算或提交。"
)
HISTORY_WINDOW_LIMIT = 25
HISTORY_EVICTED_PREFIX = "enterprise-history-evicted-"
REPORT_BINDING_UNVERIFIED_WARNING = (
    "报告归属无法核实：该会话记录与报告的任务标识不一致，"
    "未展示报告正文、工具调用、依据或比较；未自动切换到其他记录，"
    "也未自动补查、重试或写入。"
)
PENDING_UNRESOLVED_PHASES = frozenset({"uncertain", "not_found", "mismatch", "reconcile_failed"})
PENDING_BLOCKING_PHASES = PENDING_UNRESOLVED_PHASES | {"incomplete"}
PENDING_REPORT_PHASES = frozenset({"completed", "partial", "denied", "report_incomplete"})
_MISSING = object()
CONTENT_HASH_DISCLAIMER = (
    "摘要校验仅核对业务数据与原始摘要的一致性；不能证明来源真实，"
    "不覆盖查询参数，也不替代严格契约与唯一绑定。"
)
INVENTORY_REQUERY_NOTICE_TEMPLATE = (
    "库存缺项只读重查提示：该次业务概览仅缺少库存依据；"
    "原任务范围为销售 {day} {region} 筛选（只筛选销售汇总）"
    "与 {sku} 的独立商品快照（库存不随销售日期和区域筛选）。"
    "如需重查，请先核对本会话已有记录，避免重复提交；"
    "确需重新查询时，请手动核对“分析任务”表单中的销售日期、区域和商品，"
    "再点击“生成报告”新建运行，旧报告保留。"
    "本提示只读，不自动填表、提交或恢复；只说明该次运行的原任务范围，"
    "不代表当前库存服务已恢复或发生故障，也不代表表单已回填或已有后续成功运行。"
)
SAME_SCOPE_HISTORY_NOTICE_TEMPLATE = (
    "同范围记录提示：本会话已加载窗口中另有 {count} 条与当前记录范围相同的已完成记录"
    "（同业务概览、同销售日期、同区域、同商品，且开始时间严格晚于当前记录）。"
    "仅表示范围相同，不证明问题相同、存在重试关系、旧报告已补齐或服务已恢复；"
    "仅统计已加载窗口内可核实的记录，不推断窗口外；"
    "请从“会话记录”中逐条核对。本提示只读，不自动跳转、不发起请求，也不修改任何记录。"
)
SAME_SCOPE_HISTORY_POSITION_TEMPLATE = (
    "位置指引：上述合格记录在本轮“会话记录”下拉列表中自上而下依次为第 {positions} 条"
    "（从 1 起，按当前未筛选列表的实际选项顺序，包含当前记录与不合格选项占位，不按时间重排）。"
    "该序号仅对应当前已加载且未筛选的列表，刷新、重排或窗口变动后可能改变，"
    "请打开对应记录核对；序号不代表问题相同或服务已恢复。"
)
INVENTORY_COMPARISON_TITLE = "同快照跨商品库存只读对照"
INVENTORY_COMPARISON_CONFLICT_WARNING = (
    "同快照跨商品库存只读对照：同销售范围记录之间存在销售汇总或同快照同商品库存字段冲突，"
    "需核对，暂不出对照；不任取最新记录，不自动推断、合并或改写。"
)
INVENTORY_COMPARISON_SCOPE_TEMPLATE = (
    "对照口径：同销售范围 {day} {region} 的已加载完整业务概览；"
    "销售汇总一致（{order_count} 笔订单、{units} 件、销售额 {revenue}），"
    "销售汇总仅用于确认同范围，不相加、不归因到商品；日期与地区仅筛选销售。"
)
INVENTORY_COMPARISON_SNAPSHOT_TEMPLATE = (
    "库存均为同一固定快照 {snapshot} 下的独立商品快照（每商品独立查询）；"
    "差额 = 可用量 − 安全库存（带符号）；阈值关系按该固定快照比较。"
)
INVENTORY_COMPARISON_SOURCE_TEMPLATE = (
    "来源序号为本轮“会话记录”未筛选列表中的位置（从 1 起，按当前实际选项顺序，"
    "包含当前记录与不合格选项占位）；重复同值记录已合并并并列来源序号。"
)
INVENTORY_COMPARISON_BOUNDARY_CAPTION = (
    "仅对照当前固定快照，不推断趋势、采购量或盘点差异；"
    "低于安全库存不等于账实不符，也不触发差异登记；本对照只读，不发起请求或修改记录。"
)
INVENTORY_CONFLICT_TRACE_TITLE = (
    "冲突只读溯源：按销售汇总与各白名单商品库存分别列出有分歧的字段，"
    "字段内按同值归组并列出本轮未筛选“会话记录”来源序号（从 1 起，含当前与不合格选项占位）；"
    "组间不指定谁正确，不展示冲突数值、原文、标识或参数，不推荐采购。"
)
INVENTORY_CONFLICT_SALES_LINE_TEMPLATE = (
    "销售汇总字段“{field}”存在分歧（同值归组）：{groups}。"
)
INVENTORY_CONFLICT_SKU_LINE_TEMPLATE = (
    "{sku} 库存字段“{field}”存在分歧（同值归组）：{groups}。"
)
INVENTORY_SCOPE_COVERAGE_TEMPLATE = (
    "核验范围说明：当前已加载窗口内与当前同日同区、任务范围完整且唯一绑定的"
    "已生成业务概览按 SKU 去重共 {total} 种商品，其中有可信报告的 {trusted} 种；"
    "同一商品存在多条记录时按 SKU 只计一种，"
    "有可信记录即计入，不因另有未通过记录判为整种商品缺失。{details}"
)
INVENTORY_SCOPE_INSUFFICIENT_TEMPLATE = (
    "同快照跨商品库存只读对照核验不足：当前已加载窗口内与当前同日同区、"
    "任务范围完整且唯一绑定的已生成业务概览按 SKU 去重共 {total} 种商品，"
    "其中有可信报告的 {trusted} 种，不足两个可信商品，暂不出对照表；"
    "同一商品存在多条记录时按 SKU 只计一种，有可信记录即计入，"
    "不因另有未通过记录判为整种商品缺失。{details}"
)
INVENTORY_SCOPE_MISSING_TEMPLATE = "缺少可信报告的商品：{skus}。"
INVENTORY_SCOPE_FAILED_TEMPLATE = (
    "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）：{records}。"
)
INVENTORY_SCOPE_RECORD_TEMPLATE = "{sku}（第 {position} 条：{reason}）"
INVENTORY_SCOPE_REASON_TIMEOUT = "该次库存连续超时"
INVENTORY_SCOPE_REASON_INCOMPLETE = "结果不完整"
INVENTORY_SCOPE_REASON_UNVERIFIED = "完整报告依据未通过核验"
INVENTORY_SCOPE_REASON_REVIEW = "待核对"
INVENTORY_SCOPE_BOUNDARY_CAPTION = (
    "未纳入不等于零库存，也不代表已覆盖全部查询；本说明只读，不发起请求或修改记录。"
)
INVENTORY_THRESHOLD_BRIEF_TEMPLATE = (
    "低于安全库存归纳（仅当前固定快照已核验商品）："
    "低于项数/已核验商品数 = {low_count}/{verified}；"
    "低于项（按固定顺序）：{low_items}。"
    "等于安全库存（单独辨别，不计入低于）：{equal_items}。"
    "{unverified}"
)
INVENTORY_THRESHOLD_BRIEF_ITEM_TEMPLATE = (
    "{sku}（差额 {difference}，来源第 {positions} 条）"
)
INVENTORY_THRESHOLD_BRIEF_NONE = "无"
INVENTORY_THRESHOLD_BRIEF_UNVERIFIED_TEMPLATE = (
    "未核验商品不参与本归纳（缺少可信报告：{skus}），不推断其达标。"
)
INVENTORY_THRESHOLD_BRIEF_UNVERIFIED_NONE = (
    "未核验商品不参与本归纳，不推断其达标。"
)
INVENTORY_THRESHOLD_BRIEF_BOUNDARY_CAPTION = (
    "归纳边界：仅限已核验商品与当前固定快照，不合计不同商品缺口、"
    "不按区域或销售归因、不提供采购数量，也不暗示实时缺货；"
    "本归纳只读，不发起请求或修改记录。"
)


class UIError(Exception):
    def __init__(self, message: str, *, status: int | None = None, uncertain: bool = False):
        super().__init__(message)
        self.status = status
        self.uncertain = uncertain


def request(token: str, method: str, path: str, **kwargs) -> dict:
    try:
        with httpx.Client(timeout=165, trust_env=False, follow_redirects=False) as client:
            reply = client.request(method, API + path, headers={"Authorization": f"Bearer {token}"}, **kwargs)
    except httpx.HTTPError as error:
        raise UIError("暂时无法连接 EnterpriseAgent API。", uncertain=True) from error
    if not reply.is_success:
        if reply.status_code == 401:
            raise UIError("访问令牌无效。", status=reply.status_code)
        if reply.status_code == 403:
            raise UIError("当前角色无权执行此操作。", status=reply.status_code)
        if reply.status_code == 409:
            raise UIError("会话中已有执行中的任务。刷新页面后可查看或继续。", status=reply.status_code)
        identifier = reply.headers.get("X-Request-ID")
        raise UIError(
            f"请求失败（HTTP {reply.status_code}）。" + (f"请求 ID {identifier}" if identifier else ""),
            status=reply.status_code,
            uncertain=reply.status_code >= 500,
        )
    if not reply.content:
        raise UIError(
            f"服务端返回了空响应（HTTP {reply.status_code}），结果未确认。",
            status=reply.status_code,
            uncertain=True,
        )
    try:
        payload = reply.json()
    except ValueError as error:
        raise UIError(
            f"服务端返回了无法解析的响应（HTTP {reply.status_code}），结果未确认。",
            status=reply.status_code,
            uncertain=True,
        ) from error
    if payload is None:
        raise UIError(
            f"服务端返回了无效响应（HTTP {reply.status_code}），结果未确认。",
            status=reply.status_code,
            uncertain=True,
        )
    return payload


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def _format_elapsed(value) -> str:
    if value is None or isinstance(value, bool):
        return "耗时未知"
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return "耗时未知"
    if not math.isfinite(number) or number < 0:
        return "耗时未知"
    return f"{number:.2f} ms"


def _format_seconds(value) -> str:
    if value is None or isinstance(value, bool):
        return "耗时未知"
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return "耗时未知"
    if not math.isfinite(number) or number < 0:
        return "耗时未知"
    return f"{number / 1000:.2f} 秒"


def _safe_attempt(value) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _nonempty_str(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_task_shape(task) -> bool:
    if not isinstance(task, dict):
        return False
    kind = task.get("kind")
    if not isinstance(kind, str) or kind not in MODES:
        return False
    if "question" in task and not _nonempty_str(task["question"]):
        return False
    if ("day" in task and
            (not isinstance(task["day"], str)
             or task["day"] not in BUSINESS_DAYS)):
        return False
    if ("region" in task and
            (not isinstance(task["region"], str)
             or task["region"] not in BUSINESS_REGIONS)):
        return False
    if ("sku" in task and
            (not isinstance(task["sku"], str)
             or task["sku"] not in INVENTORY_SKUS)):
        return False
    return True


def _valid_report_shape(report) -> bool:
    if not isinstance(report, dict) or not _nonempty_str(report.get("task_id")):
        return False
    status = report.get("status")
    if not isinstance(status, str) or status not in STATUSES:
        return False
    if not _nonempty_str(report.get("stop_reason")):
        return False
    for key in ("sections", "evidence", "missing_tools", "audit"):
        if not isinstance(report.get(key), list):
            return False
    if any(not isinstance(tool, str) for tool in report["missing_tools"]):
        return False
    for key in ("model_calls", "dropped_calls", "retries", "reused_results"):
        value = report.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return False
    elapsed_ms = report.get("elapsed_ms")
    if (isinstance(elapsed_ms, bool) or not isinstance(elapsed_ms, (int, float))
            or elapsed_ms < 0):
        return False
    for key in ("input_tokens", "output_tokens"):
        value = report.get(key)
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value < 0
        ):
            return False
    return True


def _valid_run_rows(runs, *, expected_run_id: str | None = None) -> list[dict] | None:
    if not isinstance(runs, list):
        return None
    seen_run_ids: set[str] = set()
    for row in runs:
        if not isinstance(row, dict) or not {"run_id", "task", "report"} <= row.keys():
            return None
        run_id = row["run_id"]
        if not _nonempty_str(run_id) or run_id in seen_run_ids:
            return None
        seen_run_ids.add(run_id)
        if not _valid_task_shape(row["task"]):
            return None
        report = row["report"]
        if report is not None:
            if not _valid_report_shape(report):
                return None
            if expected_run_id is not None and report.get("task_id") != run_id:
                return None
    return runs


def _format_cents_as_yuan(value) -> str:
    if isinstance(value, bool) or not isinstance(value, int):
        return "未知"
    sign = "-" if value < 0 else ""
    whole, cents = divmod(abs(value), 100)
    return f"{sign}¥{whole:,}.{cents:02d}"


def _available_quantity(on_hand, reserved):
    if (isinstance(on_hand, bool) or not isinstance(on_hand, int)
            or isinstance(reserved, bool) or not isinstance(reserved, int)):
        return "未知"
    return max(on_hand - reserved, 0)


_INVENTORY_DATA_KEYS = frozenset({"sku", "on_hand", "reserved", "safety_stock"})


def _content_hash_error(item: dict, data) -> str | None:
    value = item.get("content_hash", _MISSING)
    if value is _MISSING or value is None:
        return "证据摘要缺失"
    if (not isinstance(value, str) or len(value) != 64
            or any(character not in "0123456789abcdef" for character in value)):
        return "证据摘要格式无效"
    if value != content_digest(data):
        return "证据摘要与数据不一致"
    return None


def _inventory_threshold_result(item: dict, *, verified: bool = False) -> tuple[dict | None, str | None]:
    """Return a fixed-snapshot comparison and a safe failure reason."""
    if not verified:
        return None, "依据未唯一绑定"
    if not isinstance(item, dict) or item.get("source_type") != "api":
        return None, "库存证据结构无效"
    snapshot = item.get("snapshot")
    if snapshot != SNAPSHOT:
        return None, "固定快照不一致或缺失"
    try:
        data = InventoryData.model_validate(item.get("data"))
    except Exception:
        return None, "库存数据不符合严格契约"
    if data.snapshot != SNAPSHOT:
        return None, "固定快照不一致或缺失"
    if item.get("endpoint") != f"/inventory/{data.sku}":
        return None, "库存接口不匹配"
    digest_error = _content_hash_error(item, data)
    if digest_error is not None:
        return None, digest_error
    available = max(data.on_hand - data.reserved, 0)
    difference = available - data.safety_stock
    comparison = "低于" if difference < 0 else "高于" if difference > 0 else "等于"
    return {
        "SKU": data.sku,
        "固定快照": snapshot,
        "可用量": available,
        "安全库存": data.safety_stock,
        "安全库存差额（可用量−安全库存）": difference,
        "阈值对比": comparison,
    }, None


def _inventory_threshold_summary(item: dict, *, verified: bool = False) -> dict | None:
    """Return a fixed-snapshot comparison only for a uniquely verified API item."""
    return _inventory_threshold_result(item, verified=verified)[0]


def _suspected_inventory_api(item: dict) -> bool:
    """Return False only when an API item is clearly another resource."""
    endpoint = item.get("endpoint")
    data = item.get("data")
    if isinstance(endpoint, str) and endpoint.strip():
        try:
            path = urlsplit(endpoint).path
        except ValueError:
            path = endpoint
        if "inventory" in path.lower():
            return True
        return isinstance(data, dict) and bool(_INVENTORY_DATA_KEYS.intersection(data))
    if isinstance(data, dict):
        return bool(_INVENTORY_DATA_KEYS.intersection(data)) or not data
    return True


def _inventory_threshold_caption(summary: dict) -> str:
    difference = summary["安全库存差额（可用量−安全库存）"]
    if difference == 0:
        comparison = "等于安全库存"
    else:
        comparison = f"{summary['阈值对比']}安全库存 {abs(difference)}"
    return (
        f"安全库存对比：{summary['SKU']} · 可用量 {summary['可用量']} · "
        f"安全库存 {summary['安全库存']} · {comparison} · 固定快照 {summary['固定快照']}"
    )


def _source_error_message(error: UIError) -> str:
    message = str(error)
    if "无权" in message:
        return "原文读取失败：当前角色无权读取该原文。"
    if "访问令牌无效" in message:
        return "原文读取失败：访问令牌无效。"
    if "暂时无法连接" in message:
        return "原文读取失败：原文服务超时或暂不可用。"
    return "原文读取失败，未取得原文内容。"


def _parse_datetime(value) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _strict_tz_datetime(value) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _format_datetime(value) -> str:
    parsed = _parse_datetime(value)
    if parsed is None:
        return "未知"
    return parsed.strftime("%Y-%m-%d %H:%M UTC")


def _memory_content(value) -> str:
    if isinstance(value, str) and value.strip():
        return value
    return "内容未知"


def _memory_kind(value) -> str:
    if isinstance(value, str) and value in MEMORY_KINDS:
        return MEMORY_KINDS[value]
    if value is None:
        return "未知"
    return "未知类型"


def _memory_confidence(value) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "未知"
    number = float(value)
    if not 0 <= number <= 1:
        return "未知"
    return f"{number:.2f}"


def _memory_thread_matches(thread_id, current_thread) -> bool:
    return (
        _nonempty_str(thread_id)
        and _nonempty_str(current_thread)
        and thread_id == current_thread
    )


def _memory_validity(value) -> tuple[str, datetime | None, str]:
    if value is _MISSING:
        return "未知", None, "unknown"
    if value is None:
        return "未设置到期时间", None, "unset"
    parsed = _parse_datetime(value)
    if parsed is None:
        return "未知", None, "unknown"
    return f"至 {parsed.strftime('%Y-%m-%d %H:%M UTC')}", parsed, "dated"


def _memory_state(
    active, reason, valid_until: datetime | None, expiry_state: str, now: datetime,
) -> tuple[str, str]:
    expired = (
        expiry_state == "dated"
        and valid_until is not None
        and valid_until <= now
    )
    if expired or reason == "expired":
        return MEMORY_STATUS_EXPIRED, "已过期"
    if not isinstance(active, bool):
        return "状态未知", "原因未知"
    if active:
        if expiry_state == "unknown":
            return "状态未知", "到期时间未知"
        if isinstance(reason, str) and reason:
            return "状态未知", "状态信息冲突"
        return MEMORY_STATUS_VALID, "未失效"
    if reason == "superseded":
        return MEMORY_STATUS_SUPERSEDED, "已被新事实替代"
    if reason == "superseded_by_newer":
        return MEMORY_STATUS_SUPERSEDED_BY_NEWER, "已有更新事实，本行保留"
    return "已失效（原因未知）", "原因未知"


def _memory_status(
    active, reason, valid_until: datetime | None, now: datetime,
    expiry_state: str | None = None,
) -> str:
    state = expiry_state or ("dated" if isinstance(valid_until, datetime) else "unset")
    return _memory_state(active, reason, valid_until, state, now)[0]


def _memory_reason(
    active, reason, valid_until: datetime | None = None,
    now: datetime | None = None,
) -> str:
    moment = now if isinstance(now, datetime) else datetime.now(timezone.utc)
    state = "dated" if isinstance(valid_until, datetime) else "unset"
    return _memory_state(active, reason, valid_until, state, moment)[1]


def _memory_source(tier: str, current_thread: str | None, thread_id) -> str:
    base = {
        "working": "当前会话最近任务",
        "episodic": "会话结束摘要",
        "semantic": "抽取的事实/偏好",
    }[tier]
    if tier == "working":
        return base if _memory_thread_matches(thread_id, current_thread) else "任务记录（归属未确认）"
    if not _nonempty_str(thread_id):
        return f"{base}（来源会话未知）"
    if _memory_thread_matches(thread_id, current_thread):
        return f"{base}（当前会话）"
    if _nonempty_str(current_thread):
        return f"{base}（其他历史会话）"
    return f"{base}（本人历史会话）"


def _memory_scope(tier: str, current_thread: str | None, thread_id) -> str:
    has_thread = _nonempty_str(thread_id)
    is_current = _memory_thread_matches(thread_id, current_thread)
    if tier == "working":
        return "当前会话 · 仅当前身份可见" if is_current else "仅当前身份可见"
    if is_current:
        return "当前会话 · 仅当前身份可见"
    if has_thread:
        return "本人历史会话 · 仅当前身份可见"
    return "仅当前身份可见"


def _memory_raw_items(payload, tier: str, current_thread: str | None):
    raw_items = payload.get(tier) if isinstance(payload, dict) else None
    if not isinstance(raw_items, list):
        return None
    if tier == "working":
        return [
            raw for raw in raw_items
            if isinstance(raw, dict)
            and _memory_thread_matches(raw.get("thread_id"), current_thread)
        ]
    return raw_items


def _memory_run_id(raw, current_thread: str | None, current_run_ids: set[str]) -> str | None:
    if not isinstance(raw, dict) or not current_run_ids:
        return None
    if not _memory_thread_matches(raw.get("thread_id"), current_thread):
        return None
    run_id = raw.get("run_id")
    if _nonempty_str(run_id) and run_id in current_run_ids:
        return run_id
    return None


def _memory_window_runs(runs) -> dict[str, tuple[int, dict]]:
    grouped: dict[str, list[tuple[int, dict]]] = {}
    for position, run in enumerate(_as_list(runs), start=1):
        if not isinstance(run, dict):
            continue
        run_id = run.get("run_id")
        if _nonempty_str(run_id):
            grouped.setdefault(run_id, []).append((position, run))
    return {
        run_id: entries[0]
        for run_id, entries in grouped.items()
        if len(entries) == 1
    }


def _memory_source_label(
    raw, current_thread: str | None, window_runs: dict[str, tuple[int, dict]],
    current_run_id: str | None,
) -> str | None:
    if not isinstance(raw, dict) or not _memory_thread_matches(raw.get("thread_id"), current_thread):
        return None
    run_id = raw.get("run_id")
    if not _nonempty_str(run_id) or run_id not in window_runs:
        return None
    position, run = window_runs[run_id]
    report = run.get("report")
    if report is None:
        label_prefix = "来源运行（尚未生成报告）"
    elif _report_matches_run(run):
        label_prefix = "来源报告"
    else:
        return None
    task = run.get("task") if isinstance(run.get("task"), dict) else {}
    kind = task.get("kind")
    kind_label = MODES.get(kind, "未知任务") if isinstance(kind, str) else "未知任务"
    day = task.get("day")
    day_label = day if isinstance(day, str) and day in BUSINESS_DAYS else "日期未知"
    region = task.get("region")
    region_label = region if isinstance(region, str) and region in BUSINESS_REGIONS else "区域未知"
    selection_label = "当前选中" if current_run_id == run_id else "其他运行"
    return (
        f"{label_prefix}：{kind_label} · {day_label} · {region_label} · "
        f"已加载窗口第 {position} 条 · {selection_label}；仅可回查，不代表本轮采纳"
    )


def _memory_source_sku(
    raw, current_thread: str | None, window_runs: dict[str, tuple[int, dict]],
) -> str | None:
    if not isinstance(raw, dict) or not _memory_thread_matches(raw.get("thread_id"), current_thread):
        return None
    run_id = raw.get("run_id")
    if not _nonempty_str(run_id) or run_id not in window_runs:
        return None
    _, run = window_runs[run_id]
    if run.get("report") is not None and not _report_matches_run(run):
        return None
    task = run.get("task") if isinstance(run.get("task"), dict) else None
    if not isinstance(task, dict) or task.get("kind") not in {"overview", "inventory"}:
        return None
    sku = task.get("sku")
    if not isinstance(sku, str) or sku not in INVENTORY_SKUS:
        return None
    return sku


def _memory_source_sku_caption(sku: str) -> str:
    return f"库存查询商品：{sku} · 仅表示请求范围，不代表销售归属或取数成功"


def _memory_source_report_status(
    raw, current_thread: str | None, window_runs: dict[str, tuple[int, dict]],
) -> str | None:
    if not isinstance(raw, dict) or not _memory_thread_matches(raw.get("thread_id"), current_thread):
        return None
    run_id = raw.get("run_id")
    if not _nonempty_str(run_id) or run_id not in window_runs:
        return None
    _, run = window_runs[run_id]
    if not _report_matches_run(run):
        return None
    state = _sales_report_state_label(run.get("report"))
    return f"来源报告状态：{state} · 仅描述来源报告，不代表库存状态已确认或本轮采纳"


def _memory_row(
    tier: str, raw, current_thread: str | None, now: datetime,
    current_run_ids: set[str] | None = None,
) -> dict:
    item = raw if isinstance(raw, dict) else {}
    thread_id = item.get("thread_id")
    active_raw = item.get("active", _MISSING)
    active_value = active_raw if isinstance(active_raw, bool) else None
    reason = item.get("invalidation_reason")
    valid_raw = item.get("valid_until", _MISSING)
    validity, valid_until, expiry_state = _memory_validity(valid_raw)
    status, reason_label = _memory_state(
        active_value, reason, valid_until, expiry_state, now,
    )
    run_ids = current_run_ids or set()
    return {
        "tier": tier,
        "tier_label": MEMORY_TIERS[tier],
        "content": _memory_content(item.get("content")),
        "source": _memory_source(tier, current_thread, thread_id),
        "scope": _memory_scope(tier, current_thread, thread_id),
        "status": status,
        "validity": validity,
        "reason": reason_label,
        "occurred_at": _format_datetime(item.get("occurred_at")),
        "created_at": _format_datetime(item.get("created_at")),
        "kind": _memory_kind(item.get("kind")),
        "confidence": _memory_confidence(item.get("confidence")),
        "locatable": _memory_run_id(item, current_thread, run_ids) is not None,
        "replaces": None,
        "replaced_by": None,
        "relation_note": None,
    }


def _memory_identifier(value) -> str | None:
    return value if _nonempty_str(value) else None


def _memory_preview_item_valid(item, tier: str, current_thread: str | None,
                               now: datetime) -> bool:
    if not isinstance(item, dict) or item.get("tier") != tier:
        return False
    active = item.get("active", _MISSING)
    if not isinstance(active, bool):
        return False
    reason = item.get("invalidation_reason", None)
    if reason is not None and not isinstance(reason, str):
        return False
    _, valid_until, expiry_state = _memory_validity(item.get("valid_until", _MISSING))
    status, _ = _memory_state(active, reason, valid_until, expiry_state, now)
    if status != MEMORY_STATUS_VALID:
        return False
    if tier == "working" and not _memory_thread_matches(item.get("thread_id"), current_thread):
        return False
    return True


def _memory_preview_validity_fields(item: dict) -> tuple:
    reason = item.get("invalidation_reason")
    normalized_reason = reason if isinstance(reason, str) and reason else None
    return _parse_datetime(item.get("valid_until")), normalized_reason


def _memory_preview_score_text(item) -> str | None:
    if not isinstance(item, dict):
        return None
    score = item.get("score")
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        return None
    try:
        value = float(score)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value) or value < 0 or value > 1:
        return None
    if value == 0:
        value = 0.0
    return f"{value:.4f}"


def _memory_preview_rows(context_payload, loaded_payload, sections,
                         current_thread: str | None,
                         *, now: datetime | None = None,
                         query: str | None = None) -> list[dict] | None:
    if not isinstance(context_payload, dict):
        return None
    expected_query = MEMORY_PREVIEW_QUERY if query is None else query
    if expected_query not in MEMORY_PREVIEW_PRESETS.values():
        return None
    if context_payload.get("query") != expected_query:
        return None
    raw_items = context_payload.get("items")
    if not isinstance(raw_items, list):
        return None
    moment = now if isinstance(now, datetime) else datetime.now(timezone.utc)
    moment = (
        moment.replace(tzinfo=timezone.utc)
        if moment.tzinfo is None else moment.astimezone(timezone.utc)
    )
    visible: dict[tuple[str, str], list[tuple[dict, dict, int]]] = {}
    for tier in ("working", "episodic", "semantic"):
        section = sections.get(tier) if isinstance(sections, dict) else None
        rows = section.get("items") if isinstance(section, dict) else None
        raw_loaded = _memory_raw_items(loaded_payload, tier, current_thread)
        if not isinstance(rows, list) or not isinstance(raw_loaded, list):
            continue
        for index, (raw, row) in enumerate(zip(raw_loaded, rows), start=1):
            if not isinstance(raw, dict) or not isinstance(row, dict):
                continue
            if raw.get("tier") != tier:
                continue
            memory_id = _memory_identifier(raw.get("memory_id"))
            if memory_id is None:
                continue
            visible.setdefault((tier, memory_id), []).append((raw, row, index))
    result = []
    for raw in raw_items:
        item = raw if isinstance(raw, dict) else {}
        tier = item.get("tier")
        if not isinstance(tier, str) or tier not in MEMORY_TIERS:
            result.append({
                "tier": None,
                "tier_label": "层级未知",
                "matched": False,
                "position": None,
            })
            continue
        memory_id = _memory_identifier(item.get("memory_id"))
        candidates = visible.get((tier, memory_id), []) if memory_id is not None else []
        position = None
        if len(candidates) == 1:
            loaded_raw, loaded_row, index = candidates[0]
            returned_content = item.get("content")
            loaded_content = loaded_raw.get("content")
            if (
                loaded_row.get("status") == MEMORY_STATUS_VALID
                and _memory_preview_item_valid(loaded_raw, tier, current_thread, moment)
                and _memory_preview_item_valid(item, tier, current_thread, moment)
                and _nonempty_str(returned_content)
                and _nonempty_str(loaded_content)
                and returned_content == loaded_content
                and _memory_preview_validity_fields(item)
                == _memory_preview_validity_fields(loaded_raw)
            ):
                position = index
        row = {
            "tier": tier,
            "tier_label": MEMORY_TIERS[tier],
            "matched": position is not None,
            "position": position,
        }
        if position is not None:
            score_text = _memory_preview_score_text(item)
            if score_text is not None:
                row["score"] = score_text
        result.append(row)
    return result


def _memory_preview_links(rows) -> dict[tuple[str, int], list[int]]:
    links: dict[tuple[str, int], list[int]] = {}
    for return_index, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or row.get("matched") is not True:
            continue
        tier = row.get("tier")
        position = row.get("position")
        if (
            not isinstance(tier, str)
            or tier not in MEMORY_TIERS
            or row.get("tier_label") != MEMORY_TIERS[tier]
            or not isinstance(position, int)
            or isinstance(position, bool)
            or position < 1
        ):
            continue
        links.setdefault((tier, position), []).append(return_index)
    return {
        key: sorted(set(indices))
        for key, indices in links.items()
    }


def _memory_preview_link_caption(indices: list[int]) -> str:
    return f"本次示例召回第 {'、'.join(str(index) for index in indices)} 条"


def _memory_relation_info(raw, status: str) -> dict:
    item = raw if isinstance(raw, dict) else {}
    return {
        "memory_id": _memory_identifier(item.get("memory_id")),
        "fact_key": _memory_identifier(item.get("fact_key")),
        "occurred_at": _parse_datetime(item.get("occurred_at")),
        "status": status,
        "superseded_by": _memory_identifier(item.get("superseded_by")),
        "supersedes": _memory_identifier(item.get("supersedes")),
    }


def _memory_relations(raw_items, rows) -> list[dict]:
    """Resolve direct supersession pointers against the loaded semantic rows."""
    size = len(raw_items)
    result = [
        {"replaces": None, "replaced_by": None, "relation_note": None}
        for _ in range(size)
    ]
    if size == 0:
        return result
    infos = [
        _memory_relation_info(raw, rows[index]["status"])
        for index, raw in enumerate(raw_items)
    ]
    id_counts: dict[str, int] = {}
    for info in infos:
        memory_id = info["memory_id"]
        if memory_id is not None:
            id_counts[memory_id] = id_counts.get(memory_id, 0) + 1
    index_by_id = {
        info["memory_id"]: index
        for index, info in enumerate(infos)
        if info["memory_id"] is not None and id_counts[info["memory_id"]] == 1
    }

    def note(index: int, message: str) -> None:
        if result[index]["relation_note"] is None:
            result[index]["relation_note"] = message

    def resolve(source_index: int, target_id: str) -> tuple[int | None, str | None]:
        info = infos[source_index]
        if target_id == info["memory_id"]:
            return None, MEMORY_RELATION_UNVERIFIED
        target_index = index_by_id.get(target_id)
        if target_index is None or target_index == source_index:
            return None, MEMORY_RELATION_UNVERIFIED
        target = infos[target_index]
        if target["memory_id"] is None or id_counts.get(target["memory_id"], 0) > 1:
            return None, MEMORY_RELATION_UNVERIFIED
        if target["fact_key"] is None or info["fact_key"] is None:
            return None, MEMORY_RELATION_UNVERIFIED
        if target["fact_key"] != info["fact_key"]:
            return None, MEMORY_RELATION_UNVERIFIED
        if target["occurred_at"] is None or info["occurred_at"] is None:
            return None, MEMORY_RELATION_UNVERIFIED
        return target_index, None

    edges: dict[tuple[int, int], str] = {}

    for index, info in enumerate(infos):
        has_superseded_by = info["superseded_by"] is not None
        has_supersedes = info["supersedes"] is not None
        if not has_superseded_by and not has_supersedes:
            if info["status"] in {MEMORY_STATUS_SUPERSEDED, MEMORY_STATUS_SUPERSEDED_BY_NEWER}:
                note(index, MEMORY_RELATION_INCOMPLETE)
            continue
        if info["status"] == MEMORY_STATUS_EXPIRED:
            note(index, MEMORY_RELATION_EXPIRED)
            continue
        if info["memory_id"] is None or id_counts.get(info["memory_id"], 0) > 1:
            note(index, MEMORY_RELATION_UNVERIFIED)
            continue
        if has_superseded_by and has_supersedes and info["superseded_by"] == info["supersedes"]:
            note(index, MEMORY_RELATION_CONFLICT)
            continue
        if info["status"] in {MEMORY_STATUS_SUPERSEDED, MEMORY_STATUS_SUPERSEDED_BY_NEWER} and not has_superseded_by:
            note(index, MEMORY_RELATION_INCOMPLETE)

        if has_superseded_by:
            target_index, error = resolve(index, info["superseded_by"])
            if error is not None:
                note(index, error)
            elif info["status"] == MEMORY_STATUS_SUPERSEDED:
                target = infos[target_index]
                if target["occurred_at"] < info["occurred_at"]:
                    note(index, MEMORY_RELATION_CONFLICT)
                elif target["status"] not in {MEMORY_STATUS_VALID, MEMORY_STATUS_SUPERSEDED}:
                    note(index, MEMORY_RELATION_CONFLICT)
                elif target["supersedes"] != info["memory_id"]:
                    note(index, MEMORY_RELATION_INCOMPLETE)
                else:
                    edges[(index, target_index)] = "bidirectional"
            elif info["status"] == MEMORY_STATUS_SUPERSEDED_BY_NEWER:
                target = infos[target_index]
                if target["occurred_at"] <= info["occurred_at"]:
                    note(index, MEMORY_RELATION_CONFLICT)
                elif target["status"] not in {MEMORY_STATUS_VALID, MEMORY_STATUS_SUPERSEDED}:
                    note(index, MEMORY_RELATION_CONFLICT)
                elif target["supersedes"] == info["memory_id"]:
                    note(index, MEMORY_RELATION_CONFLICT)
                else:
                    edges[(index, target_index)] = "unidirectional"
            else:
                note(index, MEMORY_RELATION_CONFLICT)

        if has_supersedes:
            target_index, error = resolve(index, info["supersedes"])
            if error is not None:
                note(index, error)
            elif info["status"] not in {MEMORY_STATUS_VALID, MEMORY_STATUS_SUPERSEDED}:
                note(index, MEMORY_RELATION_CONFLICT)
            else:
                target = infos[target_index]
                if target["status"] != MEMORY_STATUS_SUPERSEDED:
                    note(index, MEMORY_RELATION_CONFLICT)
                elif target["occurred_at"] > info["occurred_at"]:
                    note(index, MEMORY_RELATION_CONFLICT)
                elif target["superseded_by"] != info["memory_id"]:
                    note(index, MEMORY_RELATION_INCOMPLETE)
                else:
                    edges[(target_index, index)] = "bidirectional"

    blocked_indices = {
        index for index, relation in enumerate(result)
        if relation["relation_note"] is not None
    }
    for old_index, new_index in list(edges):
        if old_index in blocked_indices or new_index in blocked_indices:
            del edges[(old_index, new_index)]

    adjacency: dict[int, list[int]] = {}
    for old_index, new_index in edges:
        adjacency.setdefault(old_index, []).append(new_index)
    nodes = set(adjacency)
    for targets in adjacency.values():
        nodes.update(targets)
    indegree = {node: 0 for node in nodes}
    for old_index, new_index in edges:
        indegree[new_index] += 1
    queue = [node for node in nodes if indegree[node] == 0]
    acyclic_nodes = set()
    while queue:
        node = queue.pop()
        acyclic_nodes.add(node)
        for target in adjacency.get(node, []):
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    cycle_nodes = nodes - acyclic_nodes
    for old_index, new_index in list(edges):
        if old_index in cycle_nodes or new_index in cycle_nodes:
            note(old_index, MEMORY_RELATION_CYCLE)
            note(new_index, MEMORY_RELATION_CYCLE)
            del edges[(old_index, new_index)]

    for (old_index, new_index), mode in edges.items():
        result[old_index]["replaced_by"] = {
            "index": new_index + 1,
            "status": infos[new_index]["status"],
            "mode": mode,
        }
        if mode == "bidirectional":
            result[new_index]["replaces"] = {
                "index": old_index + 1,
                "status": infos[old_index]["status"],
                "mode": mode,
            }
    return result


def memory_sections(payload, *, current_thread: str | None = None,
                    now: datetime | None = None,
                    current_run_ids=None) -> dict[str, dict]:
    """Return whitelisted, read-only memory rows grouped by the three tiers."""
    moment = now if isinstance(now, datetime) else datetime.now(timezone.utc)
    moment = moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)
    if isinstance(current_run_ids, (set, frozenset, list, tuple)):
        run_ids = {value for value in current_run_ids if _nonempty_str(value)}
    else:
        run_ids = set()
    sections = {}
    for tier in ("working", "episodic", "semantic"):
        raw_items = _memory_raw_items(payload, tier, current_thread)
        if raw_items is None:
            sections[tier] = {"known": False, "items": []}
            continue
        sections[tier] = {
            "known": True,
            "items": [
                _memory_row(tier, raw, current_thread, moment, run_ids)
                for raw in raw_items
            ],
        }
    semantic_raw = _memory_raw_items(payload, "semantic", current_thread)
    if semantic_raw is not None:
        relations = _memory_relations(semantic_raw, sections["semantic"]["items"])
        for row, relation in zip(sections["semantic"]["items"], relations):
            row.update(relation)
    return sections


def _code_label(value) -> str:
    code = str(value) if value is not None else ""
    return TOOL_CODE_NAMES.get(code, "其他状态码")


def _safe_tool_label(value) -> str:
    if not isinstance(value, str):
        return TOOL_NAMES["unknown"]
    try:
        return TOOL_NAMES.get(value, TOOL_NAMES["unknown"])
    except Exception:
        return TOOL_NAMES["unknown"]


def _missing_code_label(value) -> str:
    if not isinstance(value, str) or not value.strip():
        return "原因未记录"
    try:
        return TOOL_CODE_NAMES.get(value, "其他状态码")
    except Exception:
        return "其他状态码"


def _missing_audit_record(index: int, step: dict) -> dict:
    try:
        status = step.get("status")
        code = step.get("code")
    except Exception:
        status = code = None
    if isinstance(status, str) and status == "ok":
        return {
            "order": index + 1,
            "status": TOOL_STATUS_NAMES["ok"],
            "reason": "成功记录与缺失声明矛盾，需核对，不认定失败",
            "success": True,
        }
    if isinstance(status, str) and status in {"failed", "rejected"}:
        return {
            "order": index + 1,
            "status": TOOL_STATUS_NAMES[status],
            "reason": _missing_code_label(code),
            "success": False,
        }
    return {
        "order": index + 1,
        "status": "未知状态",
        "reason": "无法确认失败或拒绝",
        "success": False,
    }


def missing_evidence_rows(missing_tools, audit) -> list[dict]:
    """Link declared missing evidence to same-tool audit entries in original order."""
    if not isinstance(missing_tools, list):
        return []
    steps = audit if isinstance(audit, list) else []
    rows = []
    for raw_tool in missing_tools:
        known = isinstance(raw_tool, str) and raw_tool in TOOL_EVIDENCE_SOURCE
        attempts = []
        if known:
            for index, raw_step in enumerate(steps):
                if not isinstance(raw_step, dict):
                    continue
                try:
                    step_tool = raw_step.get("tool")
                except Exception:
                    continue
                if isinstance(step_tool, str) and step_tool == raw_tool:
                    attempts.append(_missing_audit_record(index, raw_step))
        rows.append({
            "tool": raw_tool if known else None,
            "label": _safe_tool_label(raw_tool),
            "known": known,
            "attempts": attempts,
            "has_success": any(attempt["success"] for attempt in attempts),
        })
    return rows


def _missing_inventory_declared(missing_tools) -> bool:
    return (
        isinstance(missing_tools, list)
        and any(isinstance(tool, str) and tool == "inventory_status" for tool in missing_tools)
    )


def _show_missing_evidence(report: dict, status: str) -> None:
    missing_tools = report.get("missing_tools")
    if missing_tools is None or not isinstance(missing_tools, list):
        st.caption("缺少依据：未知")
        return
    if not missing_tools:
        return
    names = "、".join(_safe_tool_label(tool) for tool in missing_tools)
    st.caption("缺少依据：" + names)
    inventory_missing = _missing_inventory_declared(missing_tools)
    if status == "completed":
        st.caption("报告标记已完成但声明缺少依据，需核对，不认定失败。")
    if status in {"partial", "incomplete", "completed"}:
        for row in missing_evidence_rows(missing_tools, report.get("audit")):
            if not row["known"]:
                st.caption(f"缺失依据关联：{row['label']} · 无法确认对应审计记录")
                continue
            st.caption(f"缺失依据关联：{row['label']}")
            if not row["attempts"]:
                st.caption("没有可核记录，无法确认失败或拒绝原因。")
                continue
            for attempt in row["attempts"]:
                st.caption(
                    f"审计序号 {attempt['order']} · {attempt['status']} · {attempt['reason']}"
                )
        if status in {"partial", "incomplete"}:
            st.caption("说明：全局停止原因仅描述任务整体，不等同于某个具体工具失败。")
    if inventory_missing:
        st.caption(
            "库存依据缺失：无法判断是否低于安全库存，不给出补货结论；"
            "报告中已有的销售与制度证据仍按原样保留。"
        )


def _index_evidence(evidence) -> dict[str, list[dict]]:
    index: dict[str, list[dict]] = {}
    for item in _as_list(evidence):
        if not isinstance(item, dict):
            continue
        evidence_id = item.get("evidence_id")
        if not isinstance(evidence_id, str) or not evidence_id.strip():
            continue
        index.setdefault(evidence_id, []).append(item)
    return index


def _section_ids(sections) -> set[str]:
    ids = set()
    for section in _as_list(sections):
        if not isinstance(section, dict):
            continue
        evidence_id = section.get("evidence_id")
        if isinstance(evidence_id, str) and evidence_id.strip():
            ids.add(evidence_id)
    return ids


def _section_refs(sections) -> dict[str, list[int]]:
    refs: dict[str, list[int]] = {}
    for index, section in enumerate(_as_list(sections)):
        if not isinstance(section, dict):
            continue
        evidence_id = section.get("evidence_id")
        if _nonempty_str(evidence_id):
            refs.setdefault(evidence_id, []).append(index)
    return refs


def _match_evidence(step: dict, evidence_index: dict[str, list[dict]],
                    section_refs: dict[str, list[int]],
                    ok_counts: dict[str, int]) -> tuple[dict | None, str]:
    status = str(step.get("status") or "")
    tool = str(step.get("tool") or "")
    if status != "ok":
        return None, "not_ok"
    if tool == "authorize_task":
        return None, "no_evidence_tool"
    expected = TOOL_EVIDENCE_SOURCE.get(tool)
    if expected is None:
        return None, "unknown_tool"
    evidence_id = step.get("evidence_id")
    if not isinstance(evidence_id, str) or not evidence_id.strip():
        return None, "missing_id"
    items = evidence_index.get(evidence_id) or []
    if not items:
        return None, "dangling"
    if len(items) > 1:
        return None, "duplicate_evidence"
    item = items[0]
    if item.get("source_type") != expected:
        return None, "source_mismatch"
    refs = section_refs.get(evidence_id, [])
    if not refs:
        return None, "no_section"
    if ok_counts.get(evidence_id, 0) > 1:
        return None, "ambiguous"
    if len(refs) > 1:
        return item, "ambiguous_section"
    return item, "matched"


def _section_title(section) -> str:
    title = section.get("title") if isinstance(section, dict) else None
    return str(title) if title else "未命名章节"


def _ok_evidence_indices(steps: list) -> dict[str, list[int]]:
    indices: dict[str, list[int]] = {}
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or step.get("status") != "ok":
            continue
        if step.get("tool") not in TOOL_EVIDENCE_SOURCE:
            continue
        evidence_id = step.get("evidence_id")
        if isinstance(evidence_id, str) and evidence_id.strip():
            indices.setdefault(evidence_id, []).append(index)
    return indices


def evidence_links(audit, evidence, sections) -> dict:
    """Resolve unique report-section <-> tool-call links using EA-037F rules."""
    steps = _as_list(audit)
    section_list = _as_list(sections)
    evidence_index = _index_evidence(evidence)
    section_refs = _section_refs(sections)
    ok_steps = _ok_evidence_indices(steps)
    ok_counts = {evidence_id: len(indices) for evidence_id, indices in ok_steps.items()}

    calls = []
    for index, raw_step in enumerate(steps):
        step = raw_step if isinstance(raw_step, dict) else {}
        _item, match_reason = _match_evidence(step, evidence_index, section_refs, ok_counts)
        link = {
            "index": index,
            "order": index + 1,
            "matched": False,
            "reason": match_reason,
            "reason_text": TOOL_MATCH_REASONS.get(match_reason, "无法确认报告依据"),
            "section_index": None,
            "section_title": None,
        }
        if match_reason == "matched":
            evidence_id = step.get("evidence_id")
            refs = section_refs.get(evidence_id, [])
            link.update(
                matched=True,
                reason="matched",
                reason_text="已唯一关联报告章节",
                section_index=refs[0],
                section_title=_section_title(section_list[refs[0]]),
            )
        calls.append(link)

    section_links = []
    for index, raw_section in enumerate(section_list):
        link = {
            "index": index,
            "matched": False,
            "reason": "unknown_section",
            "reason_text": SECTION_MATCH_REASONS["unknown_section"],
            "call_index": None,
            "call_order": None,
            "tool": None,
        }
        if not isinstance(raw_section, dict):
            section_links.append(link)
            continue
        evidence_id = raw_section.get("evidence_id")
        if not isinstance(evidence_id, str) or not evidence_id.strip():
            link.update(reason="missing_id", reason_text=SECTION_MATCH_REASONS["missing_id"])
            section_links.append(link)
            continue
        items = evidence_index.get(evidence_id) or []
        if not items:
            link.update(reason="dangling", reason_text=SECTION_MATCH_REASONS["dangling"])
            section_links.append(link)
            continue
        if len(items) > 1:
            link.update(
                reason="duplicate_evidence",
                reason_text=SECTION_MATCH_REASONS["duplicate_evidence"],
            )
            section_links.append(link)
            continue
        item = items[0]
        source_type = item.get("source_type") if isinstance(item, dict) else None
        if source_type not in TOOL_EVIDENCE_SOURCE.values():
            link.update(reason="unknown_source", reason_text=SECTION_MATCH_REASONS["unknown_source"])
            section_links.append(link)
            continue
        matched_steps = ok_steps.get(evidence_id, [])
        if not matched_steps:
            link.update(reason="no_call", reason_text=SECTION_MATCH_REASONS["no_call"])
            section_links.append(link)
            continue
        if len(matched_steps) > 1:
            link.update(reason="ambiguous", reason_text=SECTION_MATCH_REASONS["ambiguous"])
            section_links.append(link)
            continue
        step_index = matched_steps[0]
        step = steps[step_index] if isinstance(steps[step_index], dict) else {}
        _item, match_reason = _match_evidence(step, evidence_index, section_refs, ok_counts)
        if match_reason != "matched":
            section_reason = match_reason if match_reason in SECTION_MATCH_REASONS else "no_call"
            link.update(
                reason=section_reason,
                reason_text=SECTION_MATCH_REASONS[section_reason],
            )
            section_links.append(link)
            continue
        tool = str(step.get("tool") or "")
        link.update(
            matched=True,
            reason="matched",
            reason_text=SECTION_MATCH_REASONS["matched"],
            call_index=step_index,
            call_order=step_index + 1,
            tool=TOOL_NAMES.get(tool, TOOL_NAMES["unknown"]),
        )
        section_links.append(link)
    return {"calls": calls, "sections": section_links}


def _strict_sales_evidence(item: dict) -> tuple[tuple[sales_summary, SalesData] | None, str | None]:
    if not isinstance(item, dict) or item.get("source_type") != "sql":
        return None, "销售证据来源不是 SQL"
    if item.get("snapshot") != SNAPSHOT:
        return None, "销售证据固定快照不一致或缺失"
    if item.get("query_id") != "daily_sales_v1":
        return None, "销售证据查询版本不是 daily_sales_v1"
    parameters = item.get("parameters")
    data = item.get("data")
    if not isinstance(parameters, dict) or set(parameters) != {"day", "region"}:
        return None, "销售查询参数不符合严格契约"
    if not isinstance(data, dict) or set(data) != {"order_count", "units", "revenue_cents"}:
        return None, "销售数据不符合严格契约"
    if any(type(data[key]) is not int for key in ("order_count", "units", "revenue_cents")):
        return None, "销售数据不符合严格契约"
    try:
        params = sales_summary.model_validate(parameters)
    except Exception:
        return None, "销售查询参数不符合严格契约"
    try:
        values = SalesData.model_validate(data)
    except Exception:
        return None, "销售数据不符合严格契约"
    digest_error = _content_hash_error(item, values)
    if digest_error is not None:
        return None, digest_error
    return (params, values), None


def _report_evidence_links(report: dict) -> tuple[list, dict] | None:
    audit = report.get("audit")
    evidence = report.get("evidence")
    sections = report.get("sections")
    if not all(isinstance(value, list) for value in (audit, evidence, sections)):
        return None
    links = evidence_links(audit, evidence, sections)["calls"]
    evidence_index = _index_evidence(evidence)
    return links, evidence_index


def _verified_report_evidence_from_links(
    report: dict, tool: str, source_type: str,
    links: list, evidence_index: dict,
) -> dict | None:
    audit = report.get("audit")
    if not isinstance(audit, list):
        return None
    matched = []
    for index, step in enumerate(audit):
        if not isinstance(step, dict) or step.get("tool") != tool:
            continue
        link = links[index] if index < len(links) else None
        if not isinstance(link, dict) or not link.get("matched"):
            continue
        items = evidence_index.get(step.get("evidence_id")) or []
        if len(items) != 1 or not isinstance(items[0], dict):
            continue
        item = items[0]
        if item.get("source_type") == source_type:
            matched.append(item)
    return matched[0] if len(matched) == 1 else None


def _verified_report_evidence(report: dict, tool: str, source_type: str) -> dict | None:
    parsed = _report_evidence_links(report)
    if parsed is None:
        return None
    links, evidence_index = parsed
    return _verified_report_evidence_from_links(
        report, tool, source_type, links, evidence_index,
    )


def _overview_scope_notice(report: dict, task: dict | None = None) -> str | None:
    if not isinstance(report, dict) or report.get("status") not in {"completed", "partial"}:
        return None
    if task is not None and not isinstance(task, dict):
        return None
    if isinstance(task, dict) and task.get("kind") not in {None, "overview"}:
        return None
    missing_tools = report.get("missing_tools")
    if not isinstance(missing_tools, list):
        return None
    if any(
        tool == "sales_summary" or tool == "inventory_status"
        for tool in missing_tools
    ):
        return None
    sales_item = _verified_report_evidence(report, "sales_summary", "sql")
    inventory_item = _verified_report_evidence(report, "inventory_status", "api")
    if sales_item is None or inventory_item is None:
        return None
    sales_contract, _ = _strict_sales_evidence(sales_item)
    if sales_contract is None:
        return None
    sales_params, _ = sales_contract
    inventory_summary, _ = _inventory_threshold_result(inventory_item, verified=True)
    if inventory_summary is None:
        return None
    if isinstance(task, dict):
        if "day" in task and task["day"] != sales_params.day:
            return None
        if "region" in task and task["region"] != sales_params.region:
            return None
        if "sku" in task and task["sku"] != inventory_summary["SKU"]:
            return None
    sku = inventory_summary["SKU"]
    return (
        f"口径提示：销售为 {sales_params.day} {sales_params.region}的日地区汇总（不是商品明细）；"
        f"库存为 {sku} 的独立商品快照（可用 {inventory_summary['可用量']}，"
        f"安全库存 {inventory_summary['安全库存']}）。"
        f"不能据销售汇总归因到 {sku}；低于安全库存本身不证明账实不符，也不触发盘点差异登记。"
    )


def _has_inventory_evidence(evidence: list) -> bool:
    for item in evidence:
        if not isinstance(item, dict):
            return True
        if item.get("source_type") == "api":
            return True
        endpoint = item.get("endpoint")
        if isinstance(endpoint, str) and "inventory" in endpoint.lower():
            return True
        data = item.get("data")
        if isinstance(data, dict) and _INVENTORY_DATA_KEYS.intersection(data):
            return True
    return False


def _has_inventory_section_conflict(report: dict) -> bool:
    sections = report.get("sections")
    evidence = report.get("evidence")
    if not isinstance(sections, list) or not isinstance(evidence, list):
        return True
    evidence_ids = set()
    for item in evidence:
        if not isinstance(item, dict):
            return True
        evidence_id = item.get("evidence_id")
        if not _nonempty_str(evidence_id):
            return True
        evidence_ids.add(evidence_id)
    for section in sections:
        if not isinstance(section, dict):
            return True
        title = section.get("title")
        text = section.get("text")
        evidence_id = section.get("evidence_id")
        if not all(_nonempty_str(value) for value in (title, text, evidence_id)):
            return True
        if "库存" in title or "安全库存" in text or "在库" in text:
            return True
        if evidence_id not in evidence_ids:
            return True
    return False


def _inventory_requery_notice(
    report, task, *, role: str = "",
) -> str | None:
    if role != "analyst":
        return None
    if not isinstance(report, dict) or report.get("status") != "partial":
        return None
    missing_tools = report.get("missing_tools")
    if (not isinstance(missing_tools, list) or len(missing_tools) != 1
            or missing_tools[0] != "inventory_status"):
        return None
    if not isinstance(task, dict) or task.get("kind") != "overview":
        return None
    if set(task) - {"kind", "question", "day", "region", "sku"}:
        return None
    if not _valid_task_shape(task):
        return None
    day, region, sku = task.get("day"), task.get("region"), task.get("sku")
    if (day not in BUSINESS_DAYS or region not in BUSINESS_REGIONS
            or sku not in INVENTORY_SKUS):
        return None
    if report.get("stop_reason") != "missing_evidence":
        return None
    retries = report.get("retries")
    reused_results = report.get("reused_results")
    if isinstance(retries, bool) or not isinstance(retries, int) or retries != 1:
        return None
    if (isinstance(reused_results, bool) or not isinstance(reused_results, int)
            or reused_results != 0):
        return None
    audit = report.get("audit")
    if not isinstance(audit, list) or not audit:
        return None
    inventory_members: list[tuple[int, dict, int | None]] = []
    for order, step in enumerate(audit, start=1):
        if not isinstance(step, dict):
            return None
        tool = step.get("tool")
        status = step.get("status")
        code = step.get("code")
        if not isinstance(tool, str) or tool not in TOOL_NAMES:
            return None
        if not isinstance(status, str) or status not in TOOL_STATUS_NAMES:
            return None
        if not isinstance(code, str) or not code:
            return None
        if tool != "inventory_status":
            continue
        if status != "failed" or code != "inventory_timeout":
            return None
        if step.get("evidence_id") not in (None, ""):
            return None
        identity = _retry_identity(step)
        attempt = _strict_retry_attempt(step)
        if identity is None or attempt is None:
            return None
        inventory_members.append((order, step, attempt))
    if len(inventory_members) != 2:
        return None
    first_step, retry_step = inventory_members[0][1], inventory_members[1][1]
    if (inventory_members[0][2], inventory_members[1][2]) != (1, 2):
        return None
    if _retry_identity(first_step) != _retry_identity(retry_step):
        return None
    if not _valid_retry_group(inventory_members):
        return None
    if (_retry_reused_flag(first_step) is not False
            or _retry_reused_flag(retry_step) is not False):
        return None
    evidence = report.get("evidence")
    if not isinstance(evidence, list) or _has_inventory_evidence(evidence):
        return None
    if _has_inventory_section_conflict(report):
        return None
    return INVENTORY_REQUERY_NOTICE_TEMPLATE.format(
        day=day, region=region, sku=sku,
    )


_SAME_SCOPE_TASK_KEYS = frozenset({"kind", "question", "day", "region", "sku"})


def _strict_completed_overview_record(
    report: dict, *, day: str, region: str, sku: str,
) -> dict | None:
    evidence = report.get("evidence")
    audit = report.get("audit")
    sections = report.get("sections")
    if not all(isinstance(value, list) for value in (evidence, audit, sections)):
        return None
    seen_ids: set[str] = set()
    sales_items: list[dict] = []
    inventory_items: list[dict] = []
    for item in evidence:
        if not isinstance(item, dict):
            return None
        evidence_id = item.get("evidence_id")
        if not _nonempty_str(evidence_id) or evidence_id in seen_ids:
            return None
        seen_ids.add(evidence_id)
        source_type = item.get("source_type")
        if source_type == "sql":
            sales_items.append(item)
        elif source_type == "api":
            inventory_items.append(item)
        elif source_type != "document":
            return None
    if len(sales_items) != 1 or len(inventory_items) != 1:
        return None
    parsed = _report_evidence_links(report)
    if parsed is None:
        return None
    links, evidence_index = parsed
    verified_sales = _verified_report_evidence_from_links(
        report, "sales_summary", "sql", links, evidence_index,
    )
    if verified_sales is None or verified_sales is not sales_items[0]:
        return None
    sales_contract, _ = _strict_sales_evidence(verified_sales)
    if sales_contract is None:
        return None
    sales_params, sales_values = sales_contract
    if (
        sales_params.day != day
        or sales_params.region != region
        or sales_params.day not in BUSINESS_DAYS
        or sales_params.region not in BUSINESS_REGIONS
    ):
        return None
    verified_inventory = _verified_report_evidence_from_links(
        report, "inventory_status", "api", links, evidence_index,
    )
    if verified_inventory is None or verified_inventory is not inventory_items[0]:
        return None
    inventory_summary, _ = _inventory_threshold_result(verified_inventory, verified=True)
    if inventory_summary is None:
        return None
    if inventory_summary.get("SKU") != sku or sku not in INVENTORY_SKUS:
        return None
    data = verified_inventory.get("data")
    if not isinstance(data, dict):
        return None
    return {
        "day": sales_params.day,
        "region": sales_params.region,
        "sku": sku,
        "order_count": sales_values.order_count,
        "units": sales_values.units,
        "revenue_cents": sales_values.revenue_cents,
        "snapshot": inventory_summary["固定快照"],
        "available": inventory_summary["可用量"],
        "safety_stock": inventory_summary["安全库存"],
        "difference": inventory_summary["安全库存差额（可用量−安全库存）"],
        "comparison": inventory_summary["阈值对比"],
        "on_hand": data.get("on_hand"),
        "reserved": data.get("reserved"),
    }


def _strict_completed_overview_evidence(
    report: dict, *, day: str, region: str, sku: str,
) -> bool:
    return _strict_completed_overview_record(
        report, day=day, region=region, sku=sku,
    ) is not None


def _same_scope_completed_run(
    row, *, day: str, region: str, sku: str, current_started: datetime,
) -> bool:
    candidate_task = row.get("task")
    if not isinstance(candidate_task, dict):
        return False
    if set(candidate_task) - _SAME_SCOPE_TASK_KEYS:
        return False
    if not _valid_task_shape(candidate_task) or candidate_task.get("kind") != "overview":
        return False
    if (
        candidate_task.get("day") != day
        or candidate_task.get("region") != region
        or candidate_task.get("sku") != sku
    ):
        return False
    started = _strict_tz_datetime(row.get("started_at"))
    if started is None or not started > current_started:
        return False
    report = row.get("report")
    if not isinstance(report, dict) or not _report_matches_run(row):
        return False
    if not _valid_report_shape(report):
        return False
    if report.get("status") != "completed" or report.get("missing_tools") != []:
        return False
    return _strict_completed_overview_evidence(report, day=day, region=region, sku=sku)


def _same_scope_history_matches(
    runs, *, current_run_id, task, role: str = "",
) -> tuple[int, list[int] | None]:
    if role != "analyst":
        return 0, None
    if not _nonempty_str(current_run_id) or not isinstance(task, dict):
        return 0, None
    if task.get("kind") != "overview" or set(task) - _SAME_SCOPE_TASK_KEYS:
        return 0, None
    if not _valid_task_shape(task):
        return 0, None
    day, region, sku = task.get("day"), task.get("region"), task.get("sku")
    if (day not in BUSINESS_DAYS or region not in BUSINESS_REGIONS
            or sku not in INVENTORY_SKUS):
        return 0, None
    rows = runs if isinstance(runs, list) else []
    counts: dict[str, int] = {}
    for row in rows:
        if isinstance(row, dict) and _nonempty_str(row.get("run_id")):
            counts[row["run_id"]] = counts.get(row["run_id"], 0) + 1
    if counts.get(current_run_id) != 1:
        return 0, None
    current_started = None
    for row in rows:
        if isinstance(row, dict) and row.get("run_id") == current_run_id:
            current_started = _strict_tz_datetime(row.get("started_at"))
            break
    if current_started is None:
        return 0, None
    option_positions: dict[str, int] = {}
    mapping_verifiable = True
    for row in rows:
        if not isinstance(row, dict) or not _nonempty_str(row.get("run_id")):
            mapping_verifiable = False
            continue
        run_id = row["run_id"]
        if run_id in option_positions:
            mapping_verifiable = False
            continue
        option_positions[run_id] = len(option_positions) + 1
    matched = 0
    positions: list[int] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        run_id = row.get("run_id")
        if not _nonempty_str(run_id) or run_id == current_run_id:
            continue
        if counts.get(run_id) != 1:
            continue
        if _same_scope_completed_run(
            row, day=day, region=region, sku=sku, current_started=current_started,
        ):
            matched += 1
            position = option_positions.get(run_id)
            if position is None:
                mapping_verifiable = False
            else:
                positions.append(position)
    if not mapping_verifiable:
        return matched, None
    return matched, sorted(positions)


def _same_scope_history_count(
    runs, *, current_run_id, task, role: str = "",
) -> int:
    count, _ = _same_scope_history_matches(
        runs, current_run_id=current_run_id, task=task, role=role,
    )
    return count


def _same_scope_history_notice(
    report, task, *, runs=None, current_run_id=None, role: str = "",
) -> str | None:
    if _inventory_requery_notice(report, task, role=role) is None:
        return None
    count, positions = _same_scope_history_matches(
        runs, current_run_id=current_run_id, task=task, role=role,
    )
    if count <= 0:
        return None
    notice = SAME_SCOPE_HISTORY_NOTICE_TEMPLATE.format(count=count)
    if positions:
        listed = "、".join(str(position) for position in positions)
        notice += SAME_SCOPE_HISTORY_POSITION_TEMPLATE.format(positions=listed)
    return notice


def _overview_task_scope(task) -> tuple[str, str, str] | None:
    if not isinstance(task, dict) or set(task) - _SAME_SCOPE_TASK_KEYS:
        return None
    if not _valid_task_shape(task) or task.get("kind") != "overview":
        return None
    day, region, sku = task.get("day"), task.get("region"), task.get("sku")
    if (day not in BUSINESS_DAYS or region not in BUSINESS_REGIONS
            or sku not in INVENTORY_SKUS):
        return None
    return day, region, sku


def _completed_overview_comparison_record(run) -> dict | None:
    if not isinstance(run, dict):
        return None
    run_id = run.get("run_id")
    if not _nonempty_str(run_id):
        return None
    scope = _overview_task_scope(run.get("task"))
    if scope is None:
        return None
    day, region, sku = scope
    report = run.get("report")
    if not isinstance(report, dict) or not _report_matches_run(run):
        return None
    if not _valid_report_shape(report):
        return None
    if report.get("status") != "completed" or report.get("missing_tools") != []:
        return None
    record = _strict_completed_overview_record(
        report, day=day, region=region, sku=sku,
    )
    if record is None:
        return None
    result = dict(record)
    result["run_id"] = run_id
    return result


def _conflict_field_groups(
    entries: list[tuple[int, dict]],
    field_specs: tuple[tuple[str, str], ...],
) -> list[dict]:
    conflicts: list[dict] = []
    for label, key in field_specs:
        groups: dict[object, list[int]] = {}
        for position, record in entries:
            groups.setdefault(record.get(key), []).append(position)
        if len(groups) < 2:
            continue
        ordered_groups = sorted(
            (sorted(positions) for positions in groups.values()),
            key=lambda positions: positions[0],
        )
        conflicts.append({"field": label, "groups": ordered_groups})
    return conflicts


def _inventory_conflict_groups_text(groups) -> str:
    return "；".join(
        "第 " + "、".join(str(position) for position in positions) + " 条"
        for positions in groups
    )


def _inventory_conflict_lines(summary: dict) -> list[str]:
    lines = []
    for conflict in summary.get("sales", []):
        lines.append(INVENTORY_CONFLICT_SALES_LINE_TEMPLATE.format(
            field=conflict["field"],
            groups=_inventory_conflict_groups_text(conflict["groups"]),
        ))
    for entry in summary.get("inventory", []):
        for conflict in entry["fields"]:
            lines.append(INVENTORY_CONFLICT_SKU_LINE_TEMPLATE.format(
                sku=entry["sku"],
                field=conflict["field"],
                groups=_inventory_conflict_groups_text(conflict["groups"]),
            ))
    return lines


def _inventory_scope_failure_reason(report, task) -> str:
    if not isinstance(report, dict) or not isinstance(task, dict):
        return INVENTORY_SCOPE_REASON_REVIEW
    if not _valid_report_shape(report):
        return INVENTORY_SCOPE_REASON_REVIEW
    status = report.get("status")
    missing_tools = report.get("missing_tools")
    if status == "completed":
        if missing_tools or report.get("stop_reason") != "done":
            return INVENTORY_SCOPE_REASON_REVIEW
        return INVENTORY_SCOPE_REASON_UNVERIFIED
    if status != "partial":
        return INVENTORY_SCOPE_REASON_REVIEW
    if not missing_tools:
        return INVENTORY_SCOPE_REASON_REVIEW
    if _inventory_scope_report_contradicts(report):
        return INVENTORY_SCOPE_REASON_REVIEW
    if _inventory_requery_notice(report, task, role="analyst") is not None:
        return INVENTORY_SCOPE_REASON_TIMEOUT
    return INVENTORY_SCOPE_REASON_INCOMPLETE


def _inventory_scope_report_contradicts(report: dict) -> bool:
    status = report.get("status")
    stop_reason = report.get("stop_reason")
    missing_tools = report.get("missing_tools")
    evidence = report.get("evidence")
    audit = report.get("audit")
    sections = report.get("sections")
    if not all(
        isinstance(value, list)
        for value in (missing_tools, evidence, audit, sections)
    ):
        return True
    if status == "partial":
        if stop_reason in {"done", "permission_denied"} or not evidence:
            return True
    elif status == "completed":
        return bool(missing_tools) or stop_reason != "done"
    else:
        return True
    if any(not isinstance(tool, str) for tool in missing_tools):
        return True
    missing_set = set(missing_tools)
    if len(missing_set) != len(missing_tools):
        return True
    if any(tool not in TOOL_EVIDENCE_SOURCE for tool in missing_set):
        return True
    sources = set(TOOL_EVIDENCE_SOURCE.values())
    evidence_sources: dict[str, str] = {}
    for item in evidence:
        if not isinstance(item, dict):
            return True
        evidence_id = item.get("evidence_id")
        if not _nonempty_str(evidence_id) or evidence_id in evidence_sources:
            return True
        source_type = item.get("source_type")
        if not isinstance(source_type, str) or source_type not in sources:
            return True
        evidence_sources[evidence_id] = source_type
        for tool, source in TOOL_EVIDENCE_SOURCE.items():
            if tool in missing_set and source == source_type:
                return True
    if "inventory_status" in missing_set and _has_inventory_evidence(evidence):
        return True
    for step in audit:
        if not isinstance(step, dict):
            return True
        if step.get("status") == "ok":
            tool = step.get("tool")
            if not isinstance(tool, str) or tool in missing_set:
                return True
    for section in sections:
        if not isinstance(section, dict):
            return True
        title = section.get("title")
        text = section.get("text")
        evidence_id = section.get("evidence_id")
        if not all(_nonempty_str(value) for value in (title, text, evidence_id)):
            return True
        if evidence_id not in evidence_sources:
            return True
        source_type = evidence_sources[evidence_id]
        for tool, source in TOOL_EVIDENCE_SOURCE.items():
            if tool in missing_set and source == source_type:
                return True
        for tool in missing_set:
            label = TOOL_NAMES.get(tool, "")
            if label and label in title:
                return True
        if "inventory_status" in missing_set and (
            "库存" in title or "安全库存" in text or "在库" in text
        ):
            return True
    return False


def _inventory_scope_details(scope: dict) -> str:
    parts = []
    missing = scope.get("missing") or []
    if missing:
        parts.append(INVENTORY_SCOPE_MISSING_TEMPLATE.format(
            skus="、".join(missing),
        ))
    failed = scope.get("failed") or []
    if failed:
        records = "、".join(
            INVENTORY_SCOPE_RECORD_TEMPLATE.format(
                sku=sku, position=position, reason=reason,
            )
            for position, sku, reason in failed
        )
        parts.append(INVENTORY_SCOPE_FAILED_TEMPLATE.format(records=records))
    return "".join(parts)


def _inventory_scope_lines(summary: dict, *, insufficient: bool = False) -> list[str]:
    scope = summary.get("scope")
    if not isinstance(scope, dict):
        return []
    template = (
        INVENTORY_SCOPE_INSUFFICIENT_TEMPLATE if insufficient
        else INVENTORY_SCOPE_COVERAGE_TEMPLATE
    )
    return [
        template.format(
            trusted=scope["trusted"],
            total=scope["total"],
            details=_inventory_scope_details(scope),
        ),
        INVENTORY_SCOPE_BOUNDARY_CAPTION,
    ]


def _inventory_threshold_brief_lines(summary: dict) -> list[str]:
    if summary.get("status") != "ready":
        return []
    brief = summary.get("threshold_brief")
    if not isinstance(brief, dict):
        return []
    low = brief.get("low")
    equal = brief.get("equal")
    verified = brief.get("verified")
    if (
        not isinstance(low, list)
        or not isinstance(equal, list)
        or isinstance(verified, bool)
        or not isinstance(verified, int)
        or verified <= 0
    ):
        return []

    def item_text(entry) -> str | None:
        if not isinstance(entry, dict):
            return None
        sku = entry.get("sku")
        difference = entry.get("difference")
        positions = entry.get("positions")
        if (
            sku not in INVENTORY_SKUS
            or isinstance(difference, bool)
            or not isinstance(difference, int)
            or not isinstance(positions, list)
            or not positions
            or any(
                isinstance(position, bool)
                or not isinstance(position, int)
                or position < 1
                for position in positions
            )
        ):
            return None
        return INVENTORY_THRESHOLD_BRIEF_ITEM_TEMPLATE.format(
            sku=sku,
            difference=_signed_integer(difference),
            positions="、".join(str(position) for position in positions),
        )

    def items_text(entries: list) -> str | None:
        rendered = []
        for entry in entries:
            text = item_text(entry)
            if text is None:
                return None
            rendered.append(text)
        return "、".join(rendered) if rendered else INVENTORY_THRESHOLD_BRIEF_NONE

    low_text = items_text(low)
    equal_text = items_text(equal)
    if low_text is None or equal_text is None:
        return []
    scope = summary.get("scope")
    missing = scope.get("missing") if isinstance(scope, dict) else None
    missing_skus = [
        sku for sku in (missing or [])
        if isinstance(sku, str) and sku in INVENTORY_SKUS
    ]
    if missing_skus:
        unverified = INVENTORY_THRESHOLD_BRIEF_UNVERIFIED_TEMPLATE.format(
            skus="、".join(missing_skus),
        )
    else:
        unverified = INVENTORY_THRESHOLD_BRIEF_UNVERIFIED_NONE
    return [
        INVENTORY_THRESHOLD_BRIEF_TEMPLATE.format(
            low_count=len(low),
            verified=verified,
            low_items=low_text,
            equal_items=equal_text,
            unverified=unverified,
        ),
        INVENTORY_THRESHOLD_BRIEF_BOUNDARY_CAPTION,
    ]


def _inventory_comparison(runs, *, current_run_id) -> dict:
    if not _nonempty_str(current_run_id) or not isinstance(runs, list):
        return {"status": "unavailable", "reason": "会话窗口无效"}
    option_positions: dict[str, int] = {}
    for row in runs:
        if not isinstance(row, dict) or not _nonempty_str(row.get("run_id")):
            return {"status": "unavailable", "reason": "会话列表来源无法核实"}
        run_id = row["run_id"]
        if run_id in option_positions:
            return {"status": "unavailable", "reason": "会话列表来源无法核实"}
        option_positions[run_id] = len(option_positions) + 1
    if current_run_id not in option_positions:
        return {"status": "unavailable", "reason": "当前记录不在已加载窗口"}
    current_row = next(row for row in runs if row["run_id"] == current_run_id)
    current = _completed_overview_comparison_record(current_row)
    if current is None:
        return {"status": "unavailable", "reason": "当前报告不是可核实的完整业务概览"}
    day, region = current["day"], current["region"]
    records: list[tuple[int, dict]] = []
    in_scope_skus: set[str] = set()
    trusted_skus: set[str] = set()
    failed_records: list[tuple[int, str, str]] = []
    for row in runs:
        if not isinstance(row, dict):
            continue
        run_id = row.get("run_id")
        position = option_positions[run_id]
        if run_id == current_run_id:
            records.append((position, current))
            in_scope_skus.add(current["sku"])
            trusted_skus.add(current["sku"])
            continue
        scope = _overview_task_scope(row.get("task"))
        if scope is None or scope[0] != day or scope[1] != region:
            continue
        sku = scope[2]
        bound = isinstance(row.get("report"), dict) and _report_matches_run(row)
        record = _completed_overview_comparison_record(row) if bound else None
        if record is not None:
            records.append((position, record))
            in_scope_skus.add(record["sku"])
            trusted_skus.add(record["sku"])
        elif bound:
            in_scope_skus.add(sku)
            failed_records.append((
                position, sku,
                _inventory_scope_failure_reason(
                    row.get("report"), row.get("task"),
                ),
            ))
    sales_conflicts = _conflict_field_groups(
        records,
        (("订单数", "order_count"), ("件数", "units"), ("销售额", "revenue_cents")),
    )
    grouped: dict[str, list[tuple[int, dict]]] = {}
    for position, record in records:
        grouped.setdefault(record["sku"], []).append((position, record))
    inventory_conflicts: list[dict] = []
    for sku in INVENTORY_SKUS:
        members = grouped.get(sku)
        if not members:
            continue
        fields = _conflict_field_groups(
            members,
            (
                ("在库", "on_hand"),
                ("预留", "reserved"),
                ("安全库存", "safety_stock"),
                ("固定快照", "snapshot"),
            ),
        )
        if fields:
            inventory_conflicts.append({"sku": sku, "fields": fields})
    if sales_conflicts or inventory_conflicts:
        reasons = []
        if sales_conflicts:
            reasons.append("同销售范围销售汇总不一致")
        if inventory_conflicts:
            reasons.append("同快照同商品库存字段不一致")
        return {
            "status": "conflict",
            "reason": "；".join(reasons),
            "sales": sales_conflicts,
            "inventory": inventory_conflicts,
        }
    scope = None
    if len(in_scope_skus) >= 2:
        scope = {
            "day": day,
            "region": region,
            "trusted": len(trusted_skus),
            "total": len(in_scope_skus),
            "missing": [
                sku for sku in INVENTORY_SKUS
                if sku in in_scope_skus and sku not in trusted_skus
            ],
            "failed": sorted(failed_records),
        }
    if current["sku"] not in grouped or len(grouped) < 2:
        result = {"status": "insufficient", "reason": "不足两个可信商品"}
        if scope is not None:
            result["scope"] = scope
        return result
    rows = []
    low_items = []
    equal_items = []
    for sku in INVENTORY_SKUS:
        members = grouped.get(sku)
        if not members:
            continue
        positions = sorted(position for position, _ in members)
        record = members[0][1]
        difference = record["difference"]
        brief_item = {
            "sku": sku,
            "difference": difference,
            "positions": positions,
        }
        if difference < 0:
            low_items.append(brief_item)
        elif difference == 0:
            equal_items.append(brief_item)
        rows.append({
            "商品": sku,
            "可用量": record["available"],
            "安全库存": record["safety_stock"],
            "差额（可用量−安全库存）": _signed_integer(difference),
            "阈值关系": f"{record['comparison']}安全库存",
            "来源序号": "第 " + "、".join(str(position) for position in positions) + " 条",
        })
    return {
        "status": "ready",
        "day": day,
        "region": region,
        "snapshot": current["snapshot"],
        "order_count": current["order_count"],
        "units": current["units"],
        "revenue_cents": current["revenue_cents"],
        "rows": rows,
        "threshold_brief": {
            "low": low_items,
            "equal": equal_items,
            "verified": len(grouped),
        },
        "scope": scope,
    }


def _sales_missing_evidence_label(missing_tools) -> str | None:
    if not isinstance(missing_tools, list):
        return None
    labels = []
    for tool in missing_tools:
        if not isinstance(tool, str):
            continue
        label = TOOL_NAMES[tool] if tool in TOOL_EVIDENCE_SOURCE else TOOL_NAMES["unknown"]
        if label not in labels:
            labels.append(label)
    return "、".join(labels) if labels else None


def _sales_report_state_label(report) -> str:
    if report is None:
        return "报告尚未生成"
    if not isinstance(report, dict):
        return "状态未知"
    status = report.get("status")
    if not isinstance(status, str) or status not in STATUSES:
        return "状态未知"
    if status == "partial":
        missing = _sales_missing_evidence_label(report.get("missing_tools"))
        if missing:
            return f"{STATUSES[status]}（缺少依据：{missing}）"
    return STATUSES[status]


def _sales_record_from_run(run: dict) -> tuple[dict | None, str | None]:
    if not isinstance(run, dict):
        return None, "运行记录无效"
    run_id = run.get("run_id")
    if not _nonempty_str(run_id):
        return None, "运行标识无效"
    task = run.get("task")
    report = run.get("report")
    if report is None:
        return None, "报告尚未生成"
    if not isinstance(report, dict):
        return None, "状态未知"
    if report.get("task_id") != run_id:
        return None, "运行与报告的任务标识不一致"
    status = report.get("status")
    if not isinstance(status, str) or status not in STATUSES:
        return None, "状态未知"
    if status != "completed":
        return None, _sales_report_state_label(report)
    missing_tools = report.get("missing_tools")
    if missing_tools is not None and not isinstance(missing_tools, list):
        return None, "报告结构无效"
    if missing_tools:
        missing = _sales_missing_evidence_label(missing_tools) or TOOL_NAMES["unknown"]
        return None, f"{STATUSES[status]}但缺少依据：{missing}"
    if not isinstance(task, dict) or task.get("kind") not in {"sales", "overview"}:
        return None, "任务类型不是销售或业务概览"
    day = task.get("day")
    region = task.get("region")
    if day not in {"2026-06-01", "2026-06-02"} or region not in {"华东", "华南"}:
        return None, "任务缺少有效销售日期或地区"
    audit = report.get("audit")
    evidence = report.get("evidence")
    sections = report.get("sections")
    if not all(isinstance(value, list) for value in (audit, evidence, sections)):
        return None, "报告证据结构无效"
    successful_sales = [
        index for index, step in enumerate(audit)
        if isinstance(step, dict)
        and step.get("tool") == "sales_summary"
        and step.get("status") == "ok"
    ]
    if not successful_sales:
        return None, "未找到成功绑定的销售证据"
    if len(successful_sales) != 1:
        return None, "销售证据存在歧义（多次成功调用）"
    sql_items = [
        item for item in evidence
        if isinstance(item, dict) and item.get("source_type") == "sql"
    ]
    if not sql_items:
        return None, "未找到销售 SQL 证据"
    if len(sql_items) != 1:
        return None, "销售证据存在歧义（多条 SQL 证据）"
    sales_step = audit[successful_sales[0]]
    link = evidence_links(audit, evidence, sections)["calls"][successful_sales[0]]
    if not link.get("matched"):
        return None, "销售证据未成功唯一绑定"
    section_index = link.get("section_index")
    if (isinstance(section_index, bool) or not isinstance(section_index, int)
            or not 0 <= section_index < len(sections)):
        return None, "销售证据未成功唯一绑定"
    sales_item = sql_items[0]
    section = sections[section_index]
    if not isinstance(section, dict):
        return None, "销售证据未成功唯一绑定"
    evidence_id = sales_item.get("evidence_id")
    call_evidence_id = sales_step.get("evidence_id")
    section_evidence_id = section.get("evidence_id")
    if (
        not all(_nonempty_str(value) for value in (
            evidence_id, call_evidence_id, section_evidence_id,
        ))
        or len({evidence_id, call_evidence_id, section_evidence_id}) != 1
    ):
        return None, "销售证据未成功唯一绑定"
    contract, reason = _strict_sales_evidence(sales_item)
    if contract is None:
        return None, reason
    params, values = contract
    if params.day != day or params.region != region:
        return None, "任务日期或地区与销售证据不一致"
    return {
        "run_id": run_id,
        "day": params.day,
        "region": params.region,
        "order_count": values.order_count,
        "units": values.units,
        "revenue_cents": values.revenue_cents,
        "section_index": section_index,
        "section_number": section_index + 1,
        "section_title": _section_title(sections[section_index]),
        "call_index": link["index"],
        "call_number": link["order"],
        "evidence_id": evidence_id,
        "call_evidence_id": call_evidence_id,
        "section_evidence_id": section_evidence_id,
        "content_hash": sales_item.get("content_hash"),
        "snapshot": sales_item.get("snapshot"),
        "query_id": sales_item.get("query_id"),
    }, None


def _sales_comparison(current_run: dict, other_run: dict) -> dict:
    current, reason = _sales_record_from_run(current_run)
    if current is None:
        return {"status": "unavailable", "reason": f"当前记录：{reason}"}
    other, reason = _sales_record_from_run(other_run)
    if other is None:
        return {"status": "unavailable", "reason": f"另一条记录：{reason}"}
    if current["region"] != other["region"]:
        return {
            "status": "unavailable",
            "reason": f"地区不同（{current['region']} / {other['region']}），只能比较同地区",
        }
    if current["day"] == other["day"]:
        return {
            "status": "unavailable",
            "reason": f"销售日期相同（{current['day']}），只能比较不同日期",
        }
    if current["day"] < other["day"]:
        earlier, later = current, other
    else:
        earlier, later = other, current
    revenue_cents = later["revenue_cents"] - earlier["revenue_cents"]
    difference = {
        "order_count": later["order_count"] - earlier["order_count"],
        "units": later["units"] - earlier["units"],
        "revenue_cents": revenue_cents,
        "revenue_yuan": _format_cents_as_yuan(revenue_cents),
    }
    breakdown = _sales_breakdown(earlier, later)
    return {
        "status": "ready",
        "region": current["region"],
        "earlier": earlier,
        "later": later,
        "difference": difference,
        "breakdown": breakdown,
    }


def _sales_navigation_fingerprint(record: dict) -> str:
    material = repr((
        record.get("run_id"),
        record.get("day"),
        record.get("region"),
        record.get("section_index"),
        record.get("call_index"),
        record.get("order_count"),
        record.get("units"),
        record.get("revenue_cents"),
        record.get("evidence_id"),
        record.get("call_evidence_id"),
        record.get("section_evidence_id"),
        record.get("content_hash"),
        record.get("snapshot"),
        record.get("query_id"),
    ))
    return sha256(material.encode("utf-8")).hexdigest()


def _unique_loaded_run(runs: list[dict], run_id) -> dict | None:
    if not _nonempty_str(run_id):
        return None
    matches = [
        run for run in _as_list(runs)
        if isinstance(run, dict) and run.get("run_id") == run_id
    ]
    return matches[0] if len(matches) == 1 else None


def _sales_navigation_side(summary: dict, side: str) -> dict | None:
    if side == "earlier":
        record = summary.get("earlier")
    elif side == "later":
        record = summary.get("later")
    else:
        return None
    return record if isinstance(record, dict) else None


def _queue_sales_source_navigation(
    identity: str, thread_id: str, current_run_id: str, selected_run_id: str,
    target_run_id: str, side: str, earlier_run_id: str, later_run_id: str,
    earlier_fingerprint: str, later_fingerprint: str,
) -> None:
    if side not in {"earlier", "later"}:
        return
    if not all(_nonempty_str(value) for value in (
        identity, thread_id, current_run_id, selected_run_id, target_run_id,
        earlier_run_id, later_run_id, earlier_fingerprint, later_fingerprint,
    )):
        return
    if len({current_run_id, selected_run_id}) != 2:
        return
    if {current_run_id, selected_run_id} != {earlier_run_id, later_run_id}:
        return
    if earlier_run_id == later_run_id or target_run_id not in {earlier_run_id, later_run_id}:
        return
    if (target_run_id == earlier_run_id) != (side == "earlier"):
        return
    st.session_state[SALES_SOURCE_NAV_KEY] = {
        "identity": identity,
        "thread": thread_id,
        "current_run_id": current_run_id,
        "selected_run_id": selected_run_id,
        "target_run_id": target_run_id,
        "side": side,
        "earlier_run_id": earlier_run_id,
        "later_run_id": later_run_id,
        "earlier_fingerprint": earlier_fingerprint,
        "later_fingerprint": later_fingerprint,
    }


def _consume_sales_source_navigation(
    identity: str, thread_id: str, runs: list[dict], run_key: str,
) -> None:
    intent = st.session_state.pop(SALES_SOURCE_NAV_KEY, None)
    if intent is None:
        return
    target_record = None
    target_run = None
    valid = False
    side = None
    target_run_id = None
    previous_current = st.session_state.get(run_key)
    if isinstance(intent, dict):
        side = intent.get("side")
        target_run_id = intent.get("target_run_id")
        current_run_id = intent.get("current_run_id")
        selected_run_id = intent.get("selected_run_id")
        earlier_run_id = intent.get("earlier_run_id")
        later_run_id = intent.get("later_run_id")
        earlier_fingerprint = intent.get("earlier_fingerprint")
        later_fingerprint = intent.get("later_fingerprint")
        if (
            intent.get("identity") == identity
            and intent.get("thread") == thread_id
            and _nonempty_str(previous_current)
            and previous_current == current_run_id
            and _nonempty_str(selected_run_id)
            and selected_run_id != current_run_id
            and st.session_state.get(SALES_COMPARISON_SELECTION_KEY) == selected_run_id
            and side in {"earlier", "later"}
            and all(_nonempty_str(value) for value in (
                target_run_id, earlier_run_id, later_run_id,
                earlier_fingerprint, later_fingerprint,
            ))
            and earlier_run_id != later_run_id
            and {current_run_id, selected_run_id} == {earlier_run_id, later_run_id}
            and target_run_id in {earlier_run_id, later_run_id}
            and (target_run_id == earlier_run_id) == (side == "earlier")
        ):
            current_run = _unique_loaded_run(runs, current_run_id)
            selected_run = _unique_loaded_run(runs, selected_run_id)
            target_run = _unique_loaded_run(runs, target_run_id)
            if current_run is None or selected_run is None or target_run is None:
                pass
            else:
                summary = _sales_comparison(current_run, selected_run)
                if summary.get("status") == "ready":
                    earlier = summary.get("earlier")
                    later = summary.get("later")
                    if (
                        isinstance(earlier, dict)
                        and isinstance(later, dict)
                        and earlier.get("run_id") == earlier_run_id
                        and later.get("run_id") == later_run_id
                        and _sales_navigation_fingerprint(earlier) == earlier_fingerprint
                        and _sales_navigation_fingerprint(later) == later_fingerprint
                    ):
                        side_record = _sales_navigation_side(summary, side)
                        side_fingerprint = (
                            earlier_fingerprint if side == "earlier" else later_fingerprint
                        )
                        if (
                            isinstance(side_record, dict)
                            and side_record.get("run_id") == target_run_id
                            and _sales_navigation_fingerprint(side_record) == side_fingerprint
                        ):
                            target_record = side_record
                            valid = True
    if not valid:
        _clear_evidence_state()
        st.warning(SALES_SOURCE_NAV_INVALID_WARNING)
        return
    cross_report = target_run_id != previous_current
    if cross_report:
        _clear_evidence_state()
    else:
        _clear_state_with_prefixes(
            "source-", "trace-call-", "section-focus-", "trace-nav-",
            EVIDENCE_NAV_PREFIX,
        )
    st.session_state[run_key] = target_run_id
    report = target_run.get("report")
    report_id = report.get("task_id") if isinstance(report, dict) else None
    key_hash = sha256(
        f"{thread_id}:{target_run_id}|{report_id}".encode("utf-8")
    ).hexdigest()[:16]
    st.session_state[f"trace-call-{key_hash}"] = target_record["call_index"]
    st.session_state[f"section-focus-{key_hash}"] = target_record["section_index"]
    side_label = "前日" if side == "earlier" else "后日"
    if cross_report:
        st.info(
            f"已切换到{side_label}销售记录并定位对应销售依据；"
            "原比较选择已清除，未自动重算或提交。"
        )
    else:
        st.caption(
            f"已定位当前记录中的{side_label}销售依据；"
            "比较选择保持不变，未重算或提交。"
        )


def _round_half_away_from_zero(value: Fraction) -> int:
    if value < 0:
        return -_round_half_away_from_zero(-value)
    whole, remainder = divmod(value.numerator, value.denominator)
    if remainder * 2 >= value.denominator:
        whole += 1
    return whole


def _format_fraction_cents(value: Fraction) -> str:
    if value.denominator == 1:
        return f"{value.numerator} 分"
    return f"{value.numerator}/{value.denominator} 分"


def _format_average_cents(revenue_cents: int, order_count: int) -> str:
    average = Fraction(revenue_cents, order_count)
    displayed = _format_cents_as_yuan(_round_half_away_from_zero(average))
    if average.denominator == 1:
        return displayed
    return f"约 {displayed}（精确 {_format_fraction_cents(average)}）"


def _sales_breakdown(earlier: dict, later: dict) -> dict:
    earlier_orders = earlier["order_count"]
    later_orders = later["order_count"]
    earlier_revenue = earlier["revenue_cents"]
    later_revenue = later["revenue_cents"]
    contradictions = []
    for label, side in (("前日", earlier), ("后日", later)):
        orders = side["order_count"]
        units = side["units"]
        revenue = side["revenue_cents"]
        if orders == 0 and (units != 0 or revenue != 0):
            contradictions.append(f"{label}零笔但件数或销售额非零")
        if units == 0 and revenue != 0:
            contradictions.append(f"{label}零件但销售额非零")
        if orders > 0 and units < orders:
            contradictions.append(
                f"{label}件数少于订单笔数（daily_sales_v1 每笔一行且每笔件数为正整数）"
            )
        if orders == 1 and units > 0 and revenue % units != 0:
            contradictions.append(
                f"{label}单笔销售额分不能被件数整除（daily_sales_v1 单笔金额=件数×单价）"
            )
    if contradictions:
        return {
            "status": "unavailable",
            "reason": f"销售数据存在矛盾（{'；'.join(contradictions)}），不拆分",
        }
    if earlier_orders == 0 or later_orders == 0:
        return {
            "status": "unavailable",
            "reason": "任一日订单笔数为零，无法计算平均每单金额，不拆分，不补零",
        }
    count_raw = Fraction((later_orders - earlier_orders) * earlier_revenue, earlier_orders)
    total_difference = later_revenue - earlier_revenue
    average_raw = Fraction(total_difference) - count_raw
    count_cents = _round_half_away_from_zero(count_raw)
    average_cents = total_difference - count_cents
    tail_to_average = Fraction(average_cents) - average_raw
    return {
        "status": "ready",
        "earlier_order_count": earlier_orders,
        "later_order_count": later_orders,
        "earlier_average_cents": Fraction(earlier_revenue, earlier_orders),
        "later_average_cents": Fraction(later_revenue, later_orders),
        "count_effect_raw_cents": count_raw,
        "average_effect_raw_cents": average_raw,
        "count_effect_cents": count_cents,
        "average_effect_cents": average_cents,
        "count_effect_yuan": _format_cents_as_yuan(count_cents),
        "average_effect_yuan": _format_cents_as_yuan(average_cents),
        "total_difference_cents": total_difference,
        "tail_to_average_cents": tail_to_average,
    }


def _is_reused(step: dict) -> bool:
    return (
        isinstance(step, dict)
        and step.get("reused") is True
        and step.get("status") == "ok"
    )


def _tool_summary(step: dict, match_reason: str) -> str:
    status = step.get("status")
    code = str(step.get("code") or "")
    tool = str(step.get("tool") or "")
    if status == "ok":
        if tool == "authorize_task":
            return "权限校验通过"
        if tool not in TOOL_EVIDENCE_SOURCE:
            return "工具调用成功，无法确认报告采纳"
        if match_reason == "matched":
            if _is_reused(step):
                return "已复用保存结果并纳入报告"
            return f"{TOOL_NAMES.get(tool, TOOL_NAMES['unknown'])}结果已纳入报告"
        reason = TOOL_MATCH_REASONS.get(match_reason, "无法确认")
        if _is_reused(step):
            return f"已复用本次任务保存的结果，未能确认采纳（{reason}）"
        return f"调用成功，但未能确认采纳（{reason}）"
    if status == "rejected":
        return TOOL_REJECTED_SUMMARIES.get(code, "已拒绝执行，未运行该工具")
    if status == "failed":
        return TOOL_FAILED_SUMMARIES.get(code, "执行失败，未取得有效结果")
    return "状态未知"


def _adoption_text(status: str, match_reason: str) -> str:
    if match_reason == "matched":
        return "已纳入报告"
    if match_reason == "not_ok":
        if status in {"failed", "rejected"}:
            return f"未纳入（{TOOL_MATCH_REASONS['not_ok']}）"
        return "无法确认（调用状态未知）"
    if match_reason == "no_evidence_tool":
        return "不适用（该工具不产生报告依据）"
    return f"未能确认采纳（{TOOL_MATCH_REASONS.get(match_reason, '无法确认')}）"


def _strict_retry_attempt(step: dict) -> int | None:
    attempt = step.get("attempt")
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt <= 0:
        return None
    return attempt


def _retry_identity(step: dict) -> tuple[str, str, str] | None:
    execution_key = step.get("execution_key")
    call_id = step.get("call_id")
    tool = step.get("tool")
    if not all(_nonempty_str(value) for value in (execution_key, call_id, tool)):
        return None
    return execution_key, call_id, tool


def _retry_result(step: dict) -> str:
    status = str(step.get("status") or "")
    result = f"{TOOL_STATUS_NAMES.get(status, '未知状态')} · {_code_label(step.get('code'))}"
    return f"{result} · 已复用" if _is_reused(step) else result


def _retry_reused_flag(step: dict) -> bool | None:
    if "reused" not in step:
        return False
    value = step.get("reused")
    return value if isinstance(value, bool) else None


def _valid_retry_group(members: list[tuple[int, dict, int | None]]) -> bool:
    if len(members) != 2:
        return False
    (_first_order, first_step, first_attempt), (_retry_order, retry_step, retry_attempt) = members
    first_status = first_step.get("status")
    retry_status = retry_step.get("status")
    first_code = first_step.get("code")
    retry_code = retry_step.get("code")
    if first_attempt != 1 or retry_attempt != 2:
        return False
    if not isinstance(first_status, str) or first_status != "failed":
        return False
    if not isinstance(first_code, str) or first_code not in RETRYABLE_FAILURE_CODES:
        return False
    if not isinstance(retry_status, str) or retry_status not in {"failed", "ok"}:
        return False
    if not _nonempty_str(retry_code):
        return False
    if retry_status == "ok" and retry_code != "ok":
        return False
    if retry_status == "failed" and retry_code == "ok":
        return False
    first_reused = _retry_reused_flag(first_step)
    retry_reused = _retry_reused_flag(retry_step)
    if first_reused is None or retry_reused is None:
        return False
    if first_reused:
        return False
    if retry_status == "failed" and retry_reused:
        return False
    return True


def _retry_links(steps: list) -> dict[int, dict]:
    groups: dict[tuple[str, str, str], list[tuple[int, dict, int | None]]] = {}
    for order, raw_step in enumerate(steps, start=1):
        step = raw_step if isinstance(raw_step, dict) else {}
        identity = _retry_identity(step)
        if identity is None:
            continue
        groups.setdefault(identity, []).append(
            (order, step, _strict_retry_attempt(step))
        )

    links: dict[int, dict] = {}
    for members in groups.values():
        if len(members) < 2 or not _valid_retry_group(members):
            continue
        first_order, first_step, _attempt = members[0]
        first_result = _retry_result(first_step)
        retries = members[1:]
        retry_summary = "、".join(
            f"审计序号 {order}（{_retry_result(step)}）"
            for order, step, _attempt in retries
        )
        links[first_order] = {
            "role": "首次失败",
            "first_failure_order": first_order,
            "retry_orders": [order for order, _step, _attempt in retries],
            "link": (
                f"首次失败（审计序号 {first_order} · {first_result}）；"
                f"后续重试{retry_summary}"
            ),
        }
        for order, step, _attempt in retries:
            links[order] = {
                "role": "重试",
                "first_failure_order": first_order,
                "retry_orders": [order],
                "link": (
                    f"首次失败审计序号 {first_order}（{first_result}）；"
                    f"本次重试审计序号 {order}（{_retry_result(step)}）"
                ),
            }
    return links


def _verified_retry_targets(rows: list[dict]) -> dict[int, int]:
    by_order = {
        row["order"]: row for row in rows
        if isinstance(row, dict)
        and isinstance(row.get("order"), int)
        and not isinstance(row.get("order"), bool)
    }
    targets: dict[int, int] = {}
    for order, row in by_order.items():
        role = row.get("retry_role")
        if role == "首次失败":
            retry_orders = row.get("retry_orders")
            if not isinstance(retry_orders, list) or len(retry_orders) != 1:
                continue
            target = retry_orders[0]
        elif role == "重试":
            target = row.get("retry_first_failure_order")
        else:
            continue
        if isinstance(target, bool) or not isinstance(target, int):
            continue
        other = by_order.get(target)
        if other is None or other.get("retry_role") not in {"首次失败", "重试"}:
            continue
        if other.get("retry_role") == role:
            continue
        if role == "首次失败":
            if other.get("retry_first_failure_order") != order:
                continue
        elif other.get("retry_orders") != [order]:
            continue
        targets[order] = target
    return targets


def _retry_pair_fingerprint(audit, first_order: int, retry_order: int) -> str | None:
    steps = _as_list(audit)
    if first_order == retry_order:
        return None
    if not (1 <= first_order <= len(steps) and 1 <= retry_order <= len(steps)):
        return None
    parts = []
    for order in (first_order, retry_order):
        step = steps[order - 1]
        if not isinstance(step, dict):
            return None
        identity = _retry_identity(step)
        if identity is None:
            return None
        reused = _retry_reused_flag(step)
        if reused is None:
            return None
        parts.append([
            order,
            list(identity),
            _strict_retry_attempt(step),
            step.get("status"),
            step.get("code"),
            reused,
        ])
    encoded = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return sha256(encoded.encode("utf-8")).hexdigest()


def _queue_retry_navigation(
    key_hash: str, scope: str, report_id: str,
    source_order: int, target_order: int,
    source_role: str, target_role: str,
    pair_fingerprint: str,
) -> None:
    st.session_state[f"trace-nav-{key_hash}"] = {
        "scope": scope,
        "report_id": report_id,
        "source_order": source_order,
        "target_order": target_order,
        "source_role": source_role,
        "target_role": target_role,
        "pair_fingerprint": pair_fingerprint,
    }


def _evidence_fingerprint(value) -> str:
    if not isinstance(value, dict):
        return ""
    try:
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return ""
    return sha256(encoded.encode("utf-8")).hexdigest()


def _evidence_navigation_intent(
    direction: str, key_hash: str, link: dict, *,
    scope: str, report_id: str, identity: str,
    thread: str | None, run_id: str | None,
    audit, evidence, sections, evidence_index: dict | None = None,
    call_index: int | None = None, section_index: int | None = None,
) -> dict | None:
    if not isinstance(link, dict) or not link.get("matched"):
        return None
    steps = _as_list(audit)
    section_list = _as_list(sections)
    index = evidence_index if isinstance(evidence_index, dict) else _index_evidence(evidence)
    if direction == "to_section":
        if (
            isinstance(call_index, bool) or not isinstance(call_index, int)
            or call_index < 0 or call_index >= len(steps)
        ):
            return None
        target_section_index = link.get("section_index")
        if (
            isinstance(target_section_index, bool)
            or not isinstance(target_section_index, int)
            or target_section_index < 0
            or target_section_index >= len(section_list)
        ):
            return None
        step = steps[call_index]
        section = section_list[target_section_index]
        if not isinstance(step, dict) or not isinstance(section, dict):
            return None
        evidence_id = step.get("evidence_id")
        if not _nonempty_str(evidence_id):
            return None
        items = index.get(evidence_id) or []
        if len(items) != 1:
            return None
        return {
            "direction": "to_section",
            "key_hash": key_hash,
            "scope": scope,
            "report_id": report_id,
            "identity": identity,
            "thread": thread,
            "run_id": run_id,
            "source_call_index": call_index,
            "target_section_index": target_section_index,
            "evidence_id": evidence_id,
            "call_fingerprint": _evidence_fingerprint(step),
            "section_fingerprint": _evidence_fingerprint(section),
            "evidence_fingerprint": _evidence_fingerprint(items[0]),
        }
    if direction == "to_call":
        if (
            isinstance(section_index, bool) or not isinstance(section_index, int)
            or section_index < 0 or section_index >= len(section_list)
        ):
            return None
        target_call_index = link.get("call_index")
        if (
            isinstance(target_call_index, bool)
            or not isinstance(target_call_index, int)
            or target_call_index < 0
            or target_call_index >= len(steps)
        ):
            return None
        section = section_list[section_index]
        step = steps[target_call_index]
        if not isinstance(section, dict) or not isinstance(step, dict):
            return None
        evidence_id = section.get("evidence_id")
        if not _nonempty_str(evidence_id):
            return None
        items = index.get(evidence_id) or []
        if len(items) != 1:
            return None
        return {
            "direction": "to_call",
            "key_hash": key_hash,
            "scope": scope,
            "report_id": report_id,
            "identity": identity,
            "thread": thread,
            "run_id": run_id,
            "source_section_index": section_index,
            "target_call_index": target_call_index,
            "evidence_id": evidence_id,
            "call_fingerprint": _evidence_fingerprint(step),
            "section_fingerprint": _evidence_fingerprint(section),
            "evidence_fingerprint": _evidence_fingerprint(items[0]),
        }
    return None


def _queue_evidence_navigation(intent) -> None:
    if not isinstance(intent, dict):
        return
    key_hash = intent.get("key_hash")
    if not _nonempty_str(key_hash):
        return
    st.session_state[f"{EVIDENCE_NAV_PREFIX}{key_hash}"] = dict(intent)


def _resolve_evidence_navigation(
    intent, *, key_hash: str, scope: str, report_id: str,
    identity: str, thread: str | None, run_id: str | None,
    audit, evidence, sections,
) -> tuple[int | None, int | None] | None:
    if not isinstance(intent, dict):
        return None
    if (
        intent.get("key_hash") != key_hash
        or intent.get("scope") != scope
        or intent.get("report_id") != report_id
        or intent.get("identity") != identity
        or intent.get("thread") != thread
        or intent.get("run_id") != run_id
    ):
        return None
    direction = intent.get("direction")
    if direction not in {"to_section", "to_call"}:
        return None
    if not (
        isinstance(audit, list)
        and isinstance(evidence, list)
        and isinstance(sections, list)
    ):
        return None
    evidence_id = intent.get("evidence_id")
    if not _nonempty_str(evidence_id):
        return None
    items = _index_evidence(evidence).get(evidence_id) or []
    if len(items) != 1:
        return None
    if _evidence_fingerprint(items[0]) != intent.get("evidence_fingerprint"):
        return None
    links = evidence_links(audit, evidence, sections)
    call_links = links.get("calls")
    section_links = links.get("sections")
    if not (isinstance(call_links, list) and isinstance(section_links, list)):
        return None
    if direction == "to_section":
        source_call_index = intent.get("source_call_index")
        target_section_index = intent.get("target_section_index")
        if (
            isinstance(source_call_index, bool) or not isinstance(source_call_index, int)
            or source_call_index < 0 or source_call_index >= len(audit)
            or source_call_index >= len(call_links)
            or isinstance(target_section_index, bool)
            or not isinstance(target_section_index, int)
            or target_section_index < 0 or target_section_index >= len(sections)
            or target_section_index >= len(section_links)
        ):
            return None
        step = audit[source_call_index]
        section = sections[target_section_index]
        if not isinstance(step, dict) or not isinstance(section, dict):
            return None
        if _evidence_fingerprint(step) != intent.get("call_fingerprint"):
            return None
        if _evidence_fingerprint(section) != intent.get("section_fingerprint"):
            return None
        call_link = call_links[source_call_index]
        section_link = section_links[target_section_index]
        if (
            not isinstance(call_link, dict) or not call_link.get("matched")
            or not isinstance(section_link, dict) or not section_link.get("matched")
            or call_link.get("section_index") != target_section_index
            or section_link.get("call_index") != source_call_index
            or step.get("evidence_id") != evidence_id
            or section.get("evidence_id") != evidence_id
        ):
            return None
        return source_call_index, call_link.get("section_index")
    source_section_index = intent.get("source_section_index")
    target_call_index = intent.get("target_call_index")
    if (
        isinstance(source_section_index, bool) or not isinstance(source_section_index, int)
        or source_section_index < 0 or source_section_index >= len(sections)
        or source_section_index >= len(section_links)
        or isinstance(target_call_index, bool) or not isinstance(target_call_index, int)
        or target_call_index < 0 or target_call_index >= len(audit)
        or target_call_index >= len(call_links)
    ):
        return None
    section = sections[source_section_index]
    step = audit[target_call_index]
    if not isinstance(section, dict) or not isinstance(step, dict):
        return None
    if _evidence_fingerprint(section) != intent.get("section_fingerprint"):
        return None
    if _evidence_fingerprint(step) != intent.get("call_fingerprint"):
        return None
    section_link = section_links[source_section_index]
    call_link = call_links[target_call_index]
    if (
        not isinstance(section_link, dict) or not section_link.get("matched")
        or not isinstance(call_link, dict) or not call_link.get("matched")
        or section_link.get("call_index") != target_call_index
        or call_link.get("section_index") != source_section_index
        or section.get("evidence_id") != evidence_id
        or step.get("evidence_id") != evidence_id
    ):
        return None
    return section_link.get("call_index"), None


def _consume_evidence_navigation(
    key_hash: str, audit, evidence, sections, *,
    scope: str | None, report_id: str | None,
    identity: str, thread: str | None, run_id: str | None,
) -> None:
    intent = st.session_state.pop(f"{EVIDENCE_NAV_PREFIX}{key_hash}", None)
    if intent is None:
        return
    focus_key = f"section-focus-{key_hash}"
    selected_key = f"trace-call-{key_hash}"
    resolved = _resolve_evidence_navigation(
        intent,
        key_hash=key_hash,
        scope=scope or "",
        report_id=report_id or "",
        identity=identity,
        thread=thread,
        run_id=run_id,
        audit=audit,
        evidence=evidence,
        sections=sections,
    )
    if resolved is None:
        st.session_state.pop(focus_key, None)
        return
    trace_call_index, section_focus_index = resolved
    if trace_call_index is not None and section_focus_index is not None:
        if selected_key not in st.session_state:
            st.session_state.pop(focus_key, None)
            return
        selected = st.session_state.get(selected_key)
        if (
            isinstance(selected, bool) or not isinstance(selected, int)
            or selected != trace_call_index
        ):
            st.session_state.pop(focus_key, None)
            return
        st.session_state[focus_key] = section_focus_index
        return
    if trace_call_index is not None:
        st.session_state[selected_key] = trace_call_index
        st.session_state.pop(focus_key, None)


def _clear_other_evidence_navigation(key_hash: str) -> None:
    current = f"{EVIDENCE_NAV_PREFIX}{key_hash}"
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and key.startswith(EVIDENCE_NAV_PREFIX) and key != current:
            st.session_state.pop(key, None)


def _clear_evidence_navigation_state() -> None:
    _clear_state_with_prefixes(EVIDENCE_NAV_PREFIX)


def tool_trace_rows(audit: list[dict], evidence: list[dict] | None = None,
                    sections: list[dict] | None = None) -> list[dict]:
    steps = _as_list(audit)
    evidence_index = _index_evidence(evidence)
    section_refs = _section_refs(sections)
    ok_counts = {
        evidence_id: len(indices)
        for evidence_id, indices in _ok_evidence_indices(steps).items()
    }
    links = evidence_links(audit, evidence, sections)["calls"]
    retry_links = _retry_links(steps)

    rows = []
    for order, raw_step in enumerate(steps, start=1):
        step = raw_step if isinstance(raw_step, dict) else {}
        status = str(step.get("status") or "")
        tool = str(step.get("tool") or "")
        link = links[order - 1] if order - 1 < len(links) else {}
        match_reason = str(link.get("reason") or "unknown_tool")
        match_item, _ = _match_evidence(step, evidence_index, section_refs, ok_counts)
        safe_evidence = None
        if match_reason in {"matched", "ambiguous_section"} and match_item is not None:
            safe_evidence = {
                key: value for key, value in match_item.items()
                if key not in {"evidence_id", "execution_key", "call_id"}
            }
        retry = retry_links.get(order) or {}
        rows.append({
            "order": order,
            "tool": TOOL_NAMES.get(tool, TOOL_NAMES["unknown"]),
            "status": TOOL_STATUS_NAMES.get(status, "未知状态"),
            "elapsed": _format_elapsed(step.get("elapsed_ms")),
            "summary": _tool_summary(step, match_reason),
            "attempt": _safe_attempt(step.get("attempt")),
            "code_label": _code_label(step.get("code")),
            "reused": _is_reused(step),
            "match_reason": TOOL_MATCH_REASONS.get(match_reason, "无法确认报告依据"),
            "adoption": _adoption_text(status, match_reason),
            "evidence": safe_evidence,
            "retry_role": retry.get("role"),
            "retry_first_failure_order": retry.get("first_failure_order"),
            "retry_orders": retry.get("retry_orders", []),
            "retry_link": retry.get("link"),
        })
    return rows


def _pick_fields(source, spec: dict) -> dict:
    if not isinstance(source, dict):
        return {}
    picked = {}
    for key, rule in spec.items():
        if key not in source:
            continue
        value = source[key]
        if isinstance(rule, dict):
            nested = _pick_fields(value, rule.get("fields") or {})
            if nested:
                picked[rule.get("label") or key] = nested
        elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
            picked[rule] = value
    return picked


def _add_derived_evidence_fields(kind: str, item: dict, fields: dict) -> dict:
    raw_data = item.get("data")
    if raw_data is None:
        raw_data = {}
    if not isinstance(raw_data, dict):
        return fields
    business = fields.get("业务数据")
    business = dict(business) if isinstance(business, dict) else {}
    if kind == "sql":
        business["销售额（元）"] = _format_cents_as_yuan(raw_data.get("revenue_cents"))
    elif kind == "api":
        business["可用量"] = _available_quantity(raw_data.get("on_hand"), raw_data.get("reserved"))
    fields["业务数据"] = business
    return fields


def _source_read_binding(
    *, key_prefix: str, key_hash: str, scope: str, report_id: str,
    identity: str, thread: str | None, run_id: str | None,
    item: dict, source_id: str, version_id: str, unit_id: str,
) -> str:
    payload = {
        "key_prefix": key_prefix,
        "key_hash": key_hash,
        "scope": scope,
        "report_id": report_id,
        "identity": identity,
        "thread": thread,
        "run_id": run_id,
        "source_id": source_id,
        "version_id": version_id,
        "unit_id": unit_id,
        "item_fingerprint": _evidence_fingerprint(item),
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return sha256(encoded.encode("utf-8")).hexdigest()


def _queue_source_read(intent) -> None:
    if not isinstance(intent, dict):
        return
    key_hash = intent.get("key_hash")
    key_prefix = intent.get("key_prefix")
    binding = intent.get("binding")
    if not (_nonempty_str(key_hash) and _nonempty_str(key_prefix) and _nonempty_str(binding)):
        return
    st.session_state[f"{SOURCE_READ_PREFIX}{key_hash}"] = dict(intent)


def _clear_source_read_state() -> None:
    _clear_state_with_prefixes(SOURCE_READ_PREFIX)


def _same_source_locator_id(expected: str, actual: str) -> bool:
    if not (_nonempty_str(expected) and _nonempty_str(actual)):
        return False
    try:
        return UUID(expected) == UUID(actual)
    except (ValueError, AttributeError, TypeError):
        return False


def _verified_source_text(reply, *, source_id: str, version_id: str, unit_id: str) -> str | None:
    if not isinstance(reply, dict):
        return None
    document_id = reply.get("document_id")
    returned_version_id = reply.get("version_id")
    returned_unit_id = reply.get("unit_id")
    source_text = reply.get("source_text")
    text_sha256 = reply.get("text_sha256")
    if not (
        isinstance(document_id, str)
        and isinstance(returned_version_id, str)
        and isinstance(returned_unit_id, str)
        and isinstance(source_text, str)
        and isinstance(text_sha256, str)
    ):
        return None
    if not (
        _same_source_locator_id(source_id, document_id)
        and _same_source_locator_id(version_id, returned_version_id)
        and _same_source_locator_id(unit_id, returned_unit_id)
    ):
        return None
    try:
        computed_digest = text_hash(source_text)
    except UnicodeEncodeError:
        return None
    if text_sha256 != computed_digest:
        return None
    return source_text


def _verified_source_excerpt(source_text: str, document) -> tuple[int, int, str] | None:
    if not isinstance(source_text, str) or not isinstance(document, dict):
        return None
    locator = document.get("locator")
    locator = locator if isinstance(locator, dict) else {}
    start = locator.get("start")
    end = locator.get("end")
    content = document.get("content")
    content_hash = document.get("content_hash")
    if not (isinstance(start, int) and not isinstance(start, bool)):
        return None
    if not (isinstance(end, int) and not isinstance(end, bool)):
        return None
    if not (isinstance(content, str) and content.strip()):
        return None
    if not isinstance(content_hash, str):
        return None
    if not (0 <= start < end <= len(source_text)):
        return None
    excerpt = source_text[start:end]
    if excerpt != content:
        return None
    try:
        computed_digest = text_hash(content)
    except UnicodeEncodeError:
        return None
    if content_hash != computed_digest:
        return None
    return start, end, excerpt


def _show_evidence(token: str, item: dict, key_prefix: str, *, verified: bool = False,
                   inventory_missing: bool = False, key_hash: str = "",
                   scope: str = "", report_id: str = "", identity: str = "",
                   thread: str | None = None, run_id: str | None = None) -> None:
    if not isinstance(item, dict):
        st.caption("依据内容未知。")
        return
    kind = item.get("source_type")
    if kind == "document":
        document = item.get("document")
        document = document if isinstance(document, dict) else {}
        locator = document.get("locator")
        locator = locator if isinstance(locator, dict) else {}
        source_id = document.get("source_id")
        version_id = locator.get("version_id")
        unit_id = locator.get("unit_id")
        has_version = _nonempty_str(version_id)
        start = locator.get("start_line")
        end = locator.get("end_line")
        start_text = start if isinstance(start, int) and not isinstance(start, bool) else "未知"
        end_text = end if isinstance(end, int) and not isinstance(end, bool) else "未知"
        caption = (
            f"原文第 {start_text}–{end_text} 行"
        )
        page_label = locator.get("page_label")
        page = locator.get("page")
        if isinstance(page_label, str) and page_label.strip():
            caption += f" · 页码 {page_label}"
        elif isinstance(page, int) and not isinstance(page, bool):
            caption += f" · 第 {page} 页"
        caption += " · 有版本定位信息" if has_version else " · 缺少版本定位信息"
        st.caption(caption)
        heading_path = locator.get("heading_path")
        if isinstance(heading_path, list):
            headings = [part for part in heading_path if isinstance(part, str) and part.strip()]
            if headings:
                st.caption("原文章节：" + " / ".join(headings))
        complete_locator = (
            _nonempty_str(source_id) and _nonempty_str(version_id) and _nonempty_str(unit_id)
        )
        intent_key = f"{SOURCE_READ_PREFIX}{key_hash}"
        pending = st.session_state.get(intent_key)
        pending_here = (
            isinstance(pending, dict)
            and pending.get("key_hash") == key_hash
            and pending.get("key_prefix") == key_prefix
        )
        if pending_here:
            st.session_state.pop(intent_key, None)
        if complete_locator:
            binding = _source_read_binding(
                key_prefix=key_prefix, key_hash=key_hash,
                scope=scope, report_id=report_id, identity=identity,
                thread=thread, run_id=run_id, item=item,
                source_id=source_id, version_id=version_id, unit_id=unit_id,
            )
            read_allowed = bool(pending_here and pending.get("binding") == binding)
            if pending_here and not read_allowed:
                st.warning(SOURCE_READ_INVALIDATED_MESSAGE)
            st.button(
                "读取完整原文单元",
                key=f"source-{key_prefix}",
                on_click=_queue_source_read,
                args=({"key_hash": key_hash, "key_prefix": key_prefix, "binding": binding},),
            )
            if read_allowed:
                path = f"/agent/sources/{source_id}/{version_id}/{unit_id}"
                try:
                    reply = request(token, "GET", path)
                except UIError as error:
                    st.warning(_source_error_message(error))
                else:
                    source_text = _verified_source_text(
                        reply, source_id=source_id, version_id=version_id, unit_id=unit_id,
                    )
                    if source_text is None:
                        st.warning(SOURCE_RESPONSE_UNVERIFIED_MESSAGE)
                    elif source_text.strip():
                        st.text(source_text)
                        excerpt = _verified_source_excerpt(source_text, document)
                        if excerpt is None:
                            st.caption(SOURCE_EXCERPT_UNAVAILABLE_MESSAGE)
                        else:
                            excerpt_start, excerpt_end, excerpt_text = excerpt
                            st.caption(
                                f"引用片段位置：字符区间 [{excerpt_start}, {excerpt_end})"
                                f"（从 0 起、左闭右开），换算为可读第 {excerpt_start + 1}–{excerpt_end} 个字符"
                            )
                            st.caption("引用片段（纯文本）：")
                            st.text(excerpt_text)
                            st.caption(SOURCE_EXCERPT_VERIFIED_NOTE)
                    else:
                        st.text("未返回原文内容。")
                        st.caption(SOURCE_EXCERPT_UNAVAILABLE_MESSAGE)
        else:
            if pending_here:
                st.warning(SOURCE_READ_INVALIDATED_MESSAGE)
            st.caption("原文定位信息不完整，无法读取完整单元。")
        return
    spec = EVIDENCE_BUSINESS_FIELDS.get(kind) if isinstance(kind, str) else None
    if spec is None:
        st.caption("来源类型未知。")
        return
    snapshot = item.get("snapshot")
    snapshot_text = snapshot if isinstance(snapshot, str) and snapshot.strip() else "未知"
    st.caption(f"数据快照 {snapshot_text}")
    source = item
    if kind == "api" and isinstance(item.get("endpoint"), str):
        source = dict(item)
        source["endpoint"] = item["endpoint"].split("?", 1)[0].split("#", 1)[0]
    fields = _add_derived_evidence_fields(kind, item, _pick_fields(source, spec))
    inventory_summary, inventory_reason = _inventory_threshold_result(
        item, verified=verified and not inventory_missing
    )
    if inventory_summary is not None:
        business = fields.get("业务数据")
        business = dict(business) if isinstance(business, dict) else {}
        business["安全库存对比"] = inventory_summary
        fields["业务数据"] = business
    if fields:
        st.json(fields, expanded=False)
    else:
        st.caption("业务字段缺失。")
    if kind == "api":
        if inventory_missing and _suspected_inventory_api(item):
            st.caption(
                "安全库存对比：未形成肯定结论（库存依据声明缺失，与已展示快照冲突，需核对，不给出阈值结论）。"
            )
        elif inventory_summary is None:
            if _suspected_inventory_api(item):
                reason = f"（{inventory_reason}）" if inventory_reason else ""
                st.caption(f"安全库存对比：未形成肯定结论{reason}。")
                if inventory_reason and inventory_reason.startswith("证据摘要"):
                    st.caption(CONTENT_HASH_DISCLAIMER)
        else:
            st.caption(_inventory_threshold_caption(inventory_summary))
            st.caption(CONTENT_HASH_DISCLAIMER)
            st.caption("安全库存对比仅比较当前固定快照；不预测缺货、不生成采购量、不发起业务操作。")
            st.caption("销售按日及地区汇总，库存按商品独立查询；低于阈值不等于账实不符，也不触发 24 小时差异登记制度。")


def show_tool_trace(token: str, audit, evidence: list[dict] | None = None,
                    sections: list[dict] | None = None, scope: str | None = None,
                    report_id: str | None = None, missing_tools=None, *,
                    identity: str = "", thread: str | None = None,
                    run_id: str | None = None) -> None:
    st.subheader("工具调用链")
    if not isinstance(audit, list):
        st.caption("未提供工具调用记录。")
        return
    rows = tool_trace_rows(audit, evidence, sections)
    retry_targets = _verified_retry_targets(rows)
    if not rows:
        st.caption("本次任务没有工具调用记录。")
        return
    inventory_missing = _missing_inventory_declared(missing_tools)
    counts = {label: sum(1 for row in rows if row["status"] == label) for label in TOOL_STATUS_NAMES.values()}
    unknown = sum(1 for row in rows if row["status"] not in TOOL_STATUS_NAMES.values())
    summary = f"共 {len(rows)} 条审计记录 · 成功 {counts['成功']} · 拒绝 {counts['已拒绝']} · 失败 {counts['失败']}"
    if unknown:
        summary += f" · 未知 {unknown}"
    reused_count = sum(1 for row in rows if row["reused"])
    summary += f" · 其中已确认复用 {reused_count} 条"
    st.caption(summary)
    key_hash = sha256(f"{scope or ''}|{report_id or ''}".encode()).hexdigest()[:16]
    for row in rows:
        with st.container(border=True):
            elapsed_label = row["elapsed"]
            if row["reused"]:
                elapsed_label = (
                    "已复用 · 原记录耗时未知" if row["elapsed"] == "耗时未知"
                    else f"已复用 · 原记录耗时 {row['elapsed']}"
                )
            heading = f"**{row['order']}. {row['tool']}** · {row['status']} · {elapsed_label}"
            if row["retry_role"]:
                heading += f" · {row['retry_role']}"
            st.markdown(heading)
            st.caption(f"结果摘要：{row['summary']}")
            if row["retry_link"]:
                st.caption(f"重试关联：{row['retry_link']}")
            with st.expander("调用细节"):
                attempt = f"第 {row['attempt']} 次尝试" if row["attempt"] else "尝试次数未知"
                detail = f"{attempt} · 状态码 {row['code_label']}"
                if row["reused"]:
                    detail += " · 已复用保存结果"
                    detail += (
                        " · 原记录耗时未知" if row["elapsed"] == "耗时未知"
                        else f" · 原记录耗时 {row['elapsed']}"
                    )
                st.caption(detail)
                st.caption(f"报告采纳：{row['adoption']}")

    choice = st.selectbox(
        "查看单次调用依据",
        list(range(len(rows))),
        format_func=lambda index: f"第 {rows[index]['order']} 条 · {rows[index]['tool']} · {rows[index]['status']}",
        key=f"trace-call-{key_hash}",
    )
    links = evidence_links(audit, evidence, sections)["calls"]
    selected_index = choice if isinstance(choice, int) and 0 <= choice < len(rows) else 0
    selected = rows[selected_index]
    selected_link = links[selected_index] if selected_index < len(links) else None
    with st.container(border=True):
        st.markdown(f"**第 {selected['order']} 条调用依据** · {selected['tool']} · {selected['status']}")
        if selected["retry_link"]:
            st.caption(f"重试关联：{selected['retry_link']}")
        retry_target = retry_targets.get(selected["order"])
        if retry_target is not None:
            target_row = rows[retry_target - 1]
            source_role = selected["retry_role"]
            target_role = target_row["retry_role"]
            first_order, retry_order = (
                (selected["order"], retry_target)
                if source_role == "首次失败"
                else (retry_target, selected["order"])
            )
            fingerprint = _retry_pair_fingerprint(audit, first_order, retry_order)
            if fingerprint is not None:
                label = "查看重试记录" if source_role == "首次失败" else "查看首次失败"
                st.button(
                    label,
                    key=f"retry-nav-{key_hash}-{selected['order']}",
                    on_click=_queue_retry_navigation,
                    args=(
                        key_hash, scope or "", report_id or "",
                        selected["order"], retry_target,
                        source_role, target_role, fingerprint,
                    ),
                )
        if selected_link and selected_link["matched"]:
            section_index = selected_link["section_index"]
            st.caption(f"对应报告章节：第 {section_index + 1} 节 · {selected_link['section_title']}")
            jump_intent = _evidence_navigation_intent(
                "to_section", key_hash, selected_link,
                scope=scope or "", report_id=report_id or "",
                identity=identity, thread=thread, run_id=run_id,
                audit=audit, evidence=evidence, sections=sections,
                call_index=selected_index,
            )
            st.button(
                "定位对应章节",
                key=f"jump-section-{key_hash}-{selected['order']}",
                on_click=_queue_evidence_navigation,
                args=(jump_intent,),
            )
        elif selected_link:
            if selected_link["reason"] == "not_ok":
                if selected["status"] in {"失败", "已拒绝"}:
                    st.caption("采纳判定：未采纳（该次调用未成功）")
                else:
                    st.caption("采纳判定：无法确认（调用状态未知）")
            elif selected_link["reason"] == "no_evidence_tool":
                st.caption("采纳判定：不适用（该工具不产生报告依据）")
            else:
                st.caption(f"采纳判定：未能确认采纳（{selected_link['reason_text']}）")
            if selected["evidence"] is not None:
                st.caption(f"未匹配到唯一报告章节：{selected_link['reason_text']}")
        if selected["evidence"] is not None:
            kind = selected["evidence"].get("source_type")
            label = "对应依据" if selected_link and selected_link["matched"] else "引用依据（未确认唯一关联）"
            st.caption(f"{label}：{SOURCE_NAME.get(kind, '未知来源')}")
            _show_evidence(
                token, selected["evidence"], f"{key_hash}-call-{selected['order']}",
                verified=bool(selected_link and selected_link["matched"]),
                inventory_missing=inventory_missing,
                key_hash=key_hash, scope=scope or "", report_id=report_id or "",
                identity=identity, thread=thread, run_id=run_id,
            )
        else:
            st.caption(f"未匹配到报告依据：{selected['match_reason']}")


def _show_sections(token: str, sections, evidence, key_hash: str, audit=None,
                   missing_tools=None, *, scope: str | None = None,
                   report_id: str | None = None, identity: str = "",
                   thread: str | None = None, run_id: str | None = None) -> None:
    if not isinstance(sections, list):
        st.caption("报告章节未知。")
        return
    if not sections:
        st.caption("本次报告没有业务章节。")
        return
    evidence_index = _index_evidence(evidence)
    links = evidence_links(audit, evidence, sections)["sections"]
    inventory_missing = _missing_inventory_declared(missing_tools)
    focus = st.session_state.get(f"section-focus-{key_hash}")
    focused_index = (
        focus if isinstance(focus, int) and not isinstance(focus, bool) and 0 <= focus < len(sections)
        else None
    )
    for index, raw_section in enumerate(sections):
        if not isinstance(raw_section, dict):
            st.caption("章节内容未知。")
            continue
        title = raw_section.get("title")
        text = raw_section.get("text")
        link = links[index] if index < len(links) else {"matched": False, "reason_text": "章节内容未知"}
        is_focused = focused_index == index
        with st.container(border=True):
            if is_focused:
                st.caption("▶ 当前定位章节")
            st.subheader(str(title) if title else "未命名章节")
            st.text(str(text) if text not in (None, "") else "内容未知")
            evidence_id = raw_section.get("evidence_id")
            if not isinstance(evidence_id, str) or not evidence_id.strip():
                st.caption("未关联依据")
                st.caption("采纳判定：未能确认采纳（章节未引用证据）")
                continue
            items = evidence_index.get(evidence_id)
            if not items:
                st.caption("未找到对应依据")
                st.caption("采纳判定：未能确认采纳（报告依据中找不到对应记录）")
                continue
            if len(items) > 1:
                st.warning("报告包含重复证据标识，未自动覆盖。")
                st.caption("未匹配到唯一工具调用：报告依据标识重复，未自动覆盖")
                st.caption("采纳判定：未能确认采纳（报告依据标识重复）")
                for dup_index, item in enumerate(items, start=1):
                    kind = item.get("source_type") if isinstance(item, dict) else None
                    with st.expander(f"{SOURCE_NAME.get(kind, '未知来源')} · 重复记录 {dup_index}"):
                        _show_evidence(
                            token, item, f"{key_hash}-{index}-{dup_index}", verified=False,
                            inventory_missing=inventory_missing,
                            key_hash=key_hash, scope=scope or "", report_id=report_id or "",
                            identity=identity, thread=thread, run_id=run_id,
                        )
                continue
            if link.get("matched"):
                st.caption(f"关联工具调用：第 {link['call_order']} 条 · {link['tool']} · 成功")
                jump_intent = _evidence_navigation_intent(
                    "to_call", key_hash, link,
                    scope=scope or "", report_id=report_id or "",
                    identity=identity, thread=thread, run_id=run_id,
                    audit=audit, evidence=evidence, sections=sections,
                    evidence_index=evidence_index, section_index=index,
                )
                st.button(
                    "定位对应调用",
                    key=f"jump-call-{key_hash}-{index}",
                    on_click=_queue_evidence_navigation,
                    args=(jump_intent,),
                )
            else:
                st.caption(f"未匹配到唯一工具调用：{link.get('reason_text', '无法确认')}")
                st.caption(f"采纳判定：未能确认采纳（{link.get('reason_text', '无法确认')}）")
            item = items[0]
            kind = item.get("source_type") if isinstance(item, dict) else None
            with st.expander(SOURCE_NAME.get(kind, "未知来源"), expanded=is_focused):
                _show_evidence(
                    token, item, f"{key_hash}-{index}", verified=bool(link.get("matched")),
                    inventory_missing=inventory_missing,
                    key_hash=key_hash, scope=scope or "", report_id=report_id or "",
                    identity=identity, thread=thread, run_id=run_id,
                )


def _show_execution_record(report: dict) -> None:
    with st.expander("任务执行记录"):
        task_id = report.get("task_id")
        st.caption(f"任务 ID {task_id if task_id else '未知任务'} · {_format_seconds(report.get('elapsed_ms'))}")
        model_calls = report.get("model_calls")
        input_tokens = report.get("input_tokens")
        output_tokens = report.get("output_tokens")
        st.caption(
            f"模型调用 {model_calls if model_calls is not None else '未知'} 次 · "
            f"输入 {input_tokens if input_tokens is not None else '未知'} Token · "
            f"输出 {output_tokens if output_tokens is not None else '未知'} Token"
        )
        dropped_calls = report.get("dropped_calls")
        if dropped_calls is None:
            st.caption("超出预算的提议：未知")
        elif dropped_calls:
            st.caption(f"超出预算的提议 {dropped_calls} 条")
        agent_steps = report.get("agent_steps")
        if agent_steps is not None:
            if not isinstance(agent_steps, list):
                st.caption("Agent 步骤：未知")
            elif not agent_steps:
                st.caption("Agent 步骤：未记录")
            else:
                roles = [_agent_step_role(step) for step in agent_steps]
                st.caption(
                    "Agent 步骤（按报告原顺序，可能含恢复前历史；步骤记录耗时不等同工具审计、模型调用或任务总时长，"
                    "不做相加推导）"
                )
                st.caption("Agent 角色路径：" + " → ".join(roles))
                for index, (step, role) in enumerate(zip(agent_steps, roles), start=1):
                    st.caption(f"Agent 步骤 {index} · {role} · {_agent_step_elapsed(step)}")
        retries = report.get("retries")
        reused_results = report.get("reused_results")
        if retries is not None or reused_results is not None:
            retry_text = retries if retries is not None else "未知"
            reused_text = reused_results if reused_results is not None else "未知"
            st.caption(f"重试 {retry_text} 次 · 恢复时复用结果 {reused_text} 条")


def _agent_step_role(step) -> str:
    if not isinstance(step, dict):
        return "未知角色"
    try:
        name = step.get("name")
    except Exception:
        return "未知角色"
    if not isinstance(name, str):
        return "未知角色"
    try:
        return AGENT_STEP_ROLES.get(name, "未知角色")
    except Exception:
        return "未知角色"


def _agent_step_elapsed(step) -> str:
    if not isinstance(step, dict):
        return "耗时未知"
    try:
        return _format_elapsed(step.get("elapsed_ms"))
    except Exception:
        return "耗时未知"


def _clear_state_with_prefixes(*prefixes: str) -> None:
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and any(key.startswith(prefix) for prefix in prefixes):
            st.session_state.pop(key, None)


def _clear_sales_comparison_state() -> None:
    _clear_state_with_prefixes(SALES_COMPARISON_PREFIX)


def _clear_evidence_state() -> None:
    _clear_state_with_prefixes(
        "source-", "trace-call-", "section-focus-", "trace-nav-",
        EVIDENCE_NAV_PREFIX, SALES_SOURCE_NAV_PREFIX,
    )
    _clear_sales_comparison_state()


def _clear_memory_state() -> None:
    st.session_state.pop(MEMORY_STATE_KEY, None)
    st.session_state.pop(MEMORY_PENDING_RUN_KEY, None)
    st.session_state.pop(MEMORY_PREVIEW_STATE_KEY, None)
    st.session_state.pop(MEMORY_PREVIEW_GUARD_KEY, None)


def _clear_identity_state() -> None:
    _clear_memory_state()
    _clear_pending_submit()
    for key in ("enterprise_report", "enterprise_thread", "pending_thread", "pending_run", "report_token"):
        st.session_state.pop(key, None)
    _clear_state_with_prefixes(
        "enterprise_run-", HISTORY_EVICTED_PREFIX, "source-", "trace-call-", "section-focus-",
        "trace-nav-", EVIDENCE_NAV_PREFIX,
        SALES_COMPARISON_PREFIX,
    )


def _clear_thread_state(keep: str | None = None) -> None:
    _clear_memory_state()
    pending = st.session_state.get(PENDING_SUBMIT_KEY)
    if not (keep is not None and isinstance(pending, dict) and pending.get("thread") == keep):
        _clear_pending_submit()
    _clear_state_with_prefixes(
        "enterprise_run-", HISTORY_EVICTED_PREFIX, "source-", "trace-call-", "section-focus-",
        "trace-nav-", EVIDENCE_NAV_PREFIX,
        SALES_COMPARISON_PREFIX,
    )


def _clear_pending_submit() -> None:
    st.session_state.pop(PENDING_SUBMIT_KEY, None)


def _clear_run_selection() -> None:
    _clear_evidence_state()
    _clear_pending_submit()


def _pending_submit_for(identity: str, thread: str | None) -> dict | None:
    state = st.session_state.get(PENDING_SUBMIT_KEY)
    if not isinstance(state, dict):
        if state is not None:
            _clear_pending_submit()
        return None
    if state.get("identity") != identity:
        _clear_pending_submit()
        return None
    if thread is not None and state.get("thread") != thread:
        _clear_pending_submit()
        return None
    return state


def _task_matches_payload(task, payload) -> bool:
    if not isinstance(task, dict) or not isinstance(payload, dict):
        return False
    for key, expected in payload.items():
        if key not in task:
            return False
        actual = task[key]
        if isinstance(expected, str) and isinstance(actual, str):
            if actual.strip() != expected.strip():
                return False
        elif actual != expected:
            return False
    return True


def _start_pending_submit(
    identity: str, thread: str, run_id: str, payload: dict, error: str,
) -> dict:
    state = {
        "identity": identity,
        "thread": thread,
        "run_id": run_id,
        "payload": dict(payload),
        "phase": "uncertain",
        "error": error,
    }
    st.session_state[PENDING_SUBMIT_KEY] = state
    return state


def _reconcile_pending_submit(identity: str, thread: str | None, runs: list[dict]) -> dict | None:
    state = _pending_submit_for(identity, thread)
    if state is None:
        return None
    if thread is None or state.get("thread") != thread:
        return state
    if _valid_run_rows(runs, expected_run_id=state.get("run_id")) is None:
        state["phase"] = "reconcile_failed"
        st.session_state[PENDING_SUBMIT_KEY] = state
        return state
    run_id = state.get("run_id")
    match = next(
        (row for row in _as_list(runs) if isinstance(row, dict) and row.get("run_id") == run_id),
        None,
    )
    if match is None:
        phase = "not_found"
    elif not _task_matches_payload(match.get("task"), state.get("payload")):
        phase = "mismatch"
    else:
        report = match.get("report")
        if report is None:
            phase = "incomplete"
        else:
            phase = {
                "completed": "completed",
                "partial": "partial",
                "denied": "denied",
                "incomplete": "report_incomplete",
            }[report["status"]]
    state["phase"] = phase
    st.session_state[PENDING_SUBMIT_KEY] = state
    return state


def _pending_kind_label(pending: dict) -> str:
    payload = pending.get("payload")
    kind = payload.get("kind") if isinstance(payload, dict) else None
    return MODES.get(kind, "未知任务")


def _pending_short_run(pending: dict) -> str:
    run_id = pending.get("run_id")
    return run_id[:8] if isinstance(run_id, str) and run_id else "未知"


def _show_pending_submit(pending: dict) -> None:
    phase = pending.get("phase")
    run_short = _pending_short_run(pending)
    st.subheader("本次提交核对")
    st.caption(
        f"任务类型：{_pending_kind_label(pending)} · 运行 {run_short} · "
        "仅只读核对，不自动重新提交或恢复。"
    )
    if phase == "completed":
        st.success("已核对到本次提交在服务端生成的报告，未新建运行。")
    elif phase in {"partial", "denied", "report_incomplete"}:
        report_status = "incomplete" if phase == "report_incomplete" else phase
        st.warning(
            "已核对到本次提交在服务端生成的报告，"
            f"实际状态：{STATUSES[report_status]}。未新建运行。"
        )
    elif phase == "incomplete":
        st.warning("本次提交已在服务端创建但尚未完成。已禁止新提交；如需继续，请手动点击“继续任务”。")
    elif phase == "not_found":
        st.warning("尚未在服务端找到本次提交记录，结果仍不确定。未自动重新提交，也未展示历史报告。")
    elif phase == "mismatch":
        st.warning("服务端该运行标识对应的任务与本次提交不一致，未关联，也未展示历史报告。")
    elif phase == "reconcile_failed":
        st.warning("读取服务端运行记录失败，提交结果仍不确定。未自动重新提交或恢复。")
    else:
        st.warning("提交结果未确认。未自动重新提交或恢复，请手动刷新核对。")
    error = pending.get("error")
    if phase not in PENDING_REPORT_PHASES and isinstance(error, str) and error:
        st.caption(f"最近一次错误：{error}")
    if phase not in PENDING_REPORT_PHASES:
        refresh_col, exit_col = st.columns(2)
        if refresh_col.button("刷新核对", key=f"pending-refresh-{run_short}"):
            st.rerun()
        if phase in PENDING_UNRESOLVED_PHASES:
            if exit_col.button("放弃本次提交", key=f"pending-abandon-{run_short}"):
                _clear_pending_submit()
                _clear_evidence_state()
                st.rerun()
    if phase in PENDING_UNRESOLVED_PHASES:
        st.caption(
            "放弃本次提交仅停止本地核对，不能取消服务端可能已开始的执行；"
            "若服务端实际已创建运行，之后重新提交可能产生重复任务。"
        )
    if phase in {"not_found", "mismatch", "reconcile_failed"}:
        st.caption("可点击侧栏“新建会话”另开路径；放弃本次提交前不会开放新提交。")


def _sync_evidence_focus(key_hash: str, audit, evidence, sections) -> None:
    focus_key = f"section-focus-{key_hash}"
    if focus_key not in st.session_state:
        return
    focus = st.session_state.get(focus_key)
    section_list = _as_list(sections)
    if (isinstance(focus, bool) or not isinstance(focus, int)
            or focus < 0 or focus >= len(section_list)
            or not isinstance(section_list[focus], dict)):
        st.session_state.pop(focus_key, None)
        return
    selected = st.session_state.get(f"trace-call-{key_hash}", 0)
    links = evidence_links(audit, evidence, sections)["calls"]
    if (isinstance(selected, bool) or not isinstance(selected, int)
            or selected < 0 or selected >= len(links)
            or not links[selected]["matched"]
            or links[selected]["section_index"] != focus):
        st.session_state.pop(focus_key, None)


def _consume_retry_navigation(
    key_hash: str, audit, evidence, sections, *, scope: str | None, report_id: str | None,
) -> None:
    intent = st.session_state.pop(f"trace-nav-{key_hash}", None)
    if not isinstance(intent, dict):
        return
    if intent.get("scope") != (scope or "") or intent.get("report_id") != (report_id or ""):
        return
    source_order = intent.get("source_order")
    target_order = intent.get("target_order")
    source_role = intent.get("source_role")
    target_role = intent.get("target_role")
    fingerprint = intent.get("pair_fingerprint")
    if (
        isinstance(source_order, bool) or not isinstance(source_order, int)
        or isinstance(target_order, bool) or not isinstance(target_order, int)
        or source_order < 1 or target_order < 1
        or source_role not in {"首次失败", "重试"}
        or target_role not in {"首次失败", "重试"}
        or source_role == target_role
        or not _nonempty_str(fingerprint)
    ):
        return
    selected_key = f"trace-call-{key_hash}"
    if selected_key not in st.session_state:
        return
    selected_index = st.session_state.get(selected_key)
    if (
        isinstance(selected_index, bool) or not isinstance(selected_index, int)
        or selected_index != source_order - 1
    ):
        return
    rows = tool_trace_rows(audit, evidence, sections)
    if source_order > len(rows) or target_order > len(rows):
        return
    targets = _verified_retry_targets(rows)
    if targets.get(source_order) != target_order or targets.get(target_order) != source_order:
        return
    if (
        rows[source_order - 1].get("retry_role") != source_role
        or rows[target_order - 1].get("retry_role") != target_role
    ):
        return
    first_order, retry_order = (
        (source_order, target_order)
        if source_role == "首次失败"
        else (target_order, source_order)
    )
    if _retry_pair_fingerprint(audit, first_order, retry_order) != fingerprint:
        return
    st.session_state[selected_key] = target_order - 1
    _sync_evidence_focus(key_hash, audit, evidence, sections)


def _clear_other_retry_navigation(key_hash: str) -> None:
    current = f"trace-nav-{key_hash}"
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and key.startswith("trace-nav-") and key != current:
            st.session_state.pop(key, None)


def _clear_retry_navigation_state() -> None:
    _clear_state_with_prefixes("trace-nav-")


def show_report(token: str, result: dict, scope: str | None = None,
                task: dict | None = None, role: str = "",
                runs: list[dict] | None = None, run_id: str | None = None,
                identity: str | None = None, thread: str | None = None) -> None:
    st.subheader("业务报告")
    report = result if isinstance(result, dict) else {}
    status = str(report.get("status") or "")
    if status == "completed":
        st.success(STATUSES.get(status, "已完成"))
    else:
        label = STATUSES.get(status, "状态未知")
        message = STOP_MESSAGES.get(report.get("stop_reason"), "")
        st.warning(f"{label}。{message}" if message else label)
    _show_missing_evidence(report, status)
    if scope_notice := _overview_scope_notice(report, task=task):
        st.caption(scope_notice)
    if requery_notice := _inventory_requery_notice(report, task, role=role):
        st.caption(requery_notice)
        if history_notice := _same_scope_history_notice(
            report, task, runs=runs, current_run_id=run_id, role=role,
        ):
            st.caption(history_notice)

    task_id = report.get("task_id")
    report_id = str(task_id) if task_id else ""
    key_hash = sha256(f"{scope or ''}|{report_id}".encode()).hexdigest()[:16]
    resolved_identity = (
        identity if isinstance(identity, str) and identity
        else (sha256(token.encode()).hexdigest() if isinstance(token, str) else "")
    )
    if thread is None and isinstance(scope, str) and scope != "single" and ":" in scope:
        thread = scope.split(":", 1)[0]
    _clear_other_retry_navigation(key_hash)
    _clear_other_evidence_navigation(key_hash)
    _consume_retry_navigation(
        key_hash, report.get("audit"), report.get("evidence"), report.get("sections"),
        scope=scope, report_id=report_id,
    )
    _consume_evidence_navigation(
        key_hash, report.get("audit"), report.get("evidence"), report.get("sections"),
        scope=scope, report_id=report_id, identity=resolved_identity,
        thread=thread, run_id=run_id,
    )
    _sync_evidence_focus(
        key_hash, report.get("audit"), report.get("evidence"), report.get("sections")
    )
    _show_sections(
        token, report.get("sections"), report.get("evidence"), key_hash,
        audit=report.get("audit"), missing_tools=report.get("missing_tools"),
        scope=scope, report_id=report_id, identity=resolved_identity,
        thread=thread, run_id=run_id,
    )
    show_tool_trace(
        token, report.get("audit"), report.get("evidence"), report.get("sections"),
        scope=scope, report_id=report_id, missing_tools=report.get("missing_tools"),
        identity=resolved_identity, thread=thread, run_id=run_id,
    )
    stale_source_read = False
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and key.startswith(SOURCE_READ_PREFIX):
            st.session_state.pop(key, None)
            stale_source_read = True
    if stale_source_read:
        st.warning(SOURCE_READ_INVALIDATED_MESSAGE)
    _show_execution_record(report)


def _memory_error_message(error: Exception) -> str:
    message = str(error)
    if "无权" in message or "HTTP 403" in message:
        return "记忆读取失败：当前角色无权查看记忆。"
    if "访问令牌无效" in message or "HTTP 401" in message:
        return "记忆读取失败：访问令牌无效。"
    if "暂时无法连接" in message or "超时" in message or "timed out" in message.lower():
        return "记忆读取失败：记忆服务暂不可用。"
    if "HTTP 404" in message:
        return "记忆功能未启用或不可用。"
    return "记忆读取失败，未取得记忆内容。"


def _memory_state_matches(state, identity: str, thread: str | None) -> bool:
    return (
        isinstance(state, dict)
        and state.get("identity") == identity
        and state.get("thread") == thread
        and state.get("loaded") is True
    )


def _memory_preview_state_matches(state, identity: str, thread: str | None,
                                  role: str = "",
                                  query: str = MEMORY_PREVIEW_QUERY) -> bool:
    return (
        role == "analyst"
        and isinstance(state, dict)
        and state.get("identity") == identity
        and state.get("role") == role
        and state.get("thread") == thread
        and state.get("query") == query
        and state.get("loaded") is True
    )


def _memory_preview_error_message(error: Exception) -> str:
    message = str(error)
    if "无权" in message or "HTTP 403" in message:
        return "召回预览失败：当前角色无权查看记忆。"
    if "访问令牌无效" in message or "HTTP 401" in message:
        return "召回预览失败：访问令牌无效。"
    if "暂时无法连接" in message or "超时" in message or "timed out" in message.lower():
        return "召回预览失败：记忆服务暂不可用。"
    if "HTTP 404" in message:
        return "记忆召回预览未启用或不可用。"
    return "召回预览失败，未取得预览结果。"


def _load_memory(token: str, identity: str, thread: str | None) -> dict:
    _clear_memory_state()
    state = {"identity": identity, "thread": thread, "loaded": True, "payload": None, "error": None}
    params = {"include_inactive": "true"}
    if thread:
        params["thread_id"] = thread
    try:
        payload = request(token, "GET", "/agent/memories", params=params)
    except Exception as error:
        state["error"] = _memory_error_message(error)
    else:
        if isinstance(payload, dict):
            state["payload"] = payload
        else:
            state["error"] = "记忆数据未知。"
    st.session_state[MEMORY_STATE_KEY] = state
    return state


def _load_memory_preview(token: str, identity: str, thread: str | None,
                         role: str = "",
                         query: str = MEMORY_PREVIEW_QUERY) -> dict | None:
    st.session_state.pop(MEMORY_PREVIEW_STATE_KEY, None)
    guard = st.session_state.get(MEMORY_PREVIEW_GUARD_KEY)
    if (
        role != "analyst"
        or query not in MEMORY_PREVIEW_PRESETS.values()
        or guard != {"identity": identity, "role": role, "thread": thread}
        or not _memory_state_matches(st.session_state.get(MEMORY_STATE_KEY), identity, thread)
    ):
        return None
    state = {
        "identity": identity,
        "role": role,
        "thread": thread,
        "query": query,
        "loaded": True,
        "payload": None,
        "error": None,
    }
    if not _nonempty_str(thread):
        state["error"] = "记忆召回预览仅在当前线程可用。"
        st.session_state[MEMORY_PREVIEW_STATE_KEY] = state
        return state
    params = {
        "query": query,
        "thread_id": thread,
        "limit": MEMORY_PREVIEW_LIMIT,
    }
    try:
        payload = request(token, "GET", "/agent/memories/context", params=params)
    except Exception as error:
        state["error"] = _memory_preview_error_message(error)
    else:
        if isinstance(payload, dict) and isinstance(payload.get("items"), list):
            state["payload"] = payload
        else:
            state["error"] = "召回预览数据未知。"
    st.session_state[MEMORY_PREVIEW_STATE_KEY] = state
    return state


def _show_memory_preview(preview: dict, loaded_payload, sections,
                         thread: str,
                         query: str = MEMORY_PREVIEW_QUERY) -> dict[tuple[str, int], list[int]]:
    error = preview.get("error")
    if error:
        if "未启用" in error:
            st.caption(error)
        else:
            st.warning(error)
        return {}
    payload = preview.get("payload")
    raw_items = payload.get("items") if isinstance(payload, dict) else None
    if isinstance(raw_items, list) and len(raw_items) > MEMORY_PREVIEW_LIMIT:
        st.caption("召回预览数据未知。")
        return {}
    rows = _memory_preview_rows(
        payload, loaded_payload, sections, thread, query=query,
    )
    if rows is None:
        st.caption("召回预览数据未知。")
        return {}
    matched_count = sum(1 for row in rows if row.get("matched") is True)
    unmatched_count = len(rows) - matched_count
    st.caption(f"服务实际返回 {len(rows)} 条（按返回顺序展示）。")
    st.caption(
        f"返回项关联：已关联 {matched_count} 条，未关联 {unmatched_count} 条。"
        "未关联仅表示未与当前已加载列表严格对应，不等于未召回，"
        "也不代表进入历史载荷或模型采纳。"
    )
    if len(rows) >= MEMORY_PREVIEW_LIMIT:
        st.caption(
            f"本次返回已达到 limit={MEMORY_PREVIEW_LIMIT} 条上限；"
            "仅凭返回条数无法确认是否发生截断。"
        )
    else:
        st.caption(
            f"本次预览请求上限为 limit={MEMORY_PREVIEW_LIMIT} 条；"
            f"当前返回 {len(rows)} 条。"
        )
    if not rows:
        st.caption("本次示例问题未召回记忆。")
        return {}
    score_shown = False
    for index, row in enumerate(rows, start=1):
        if row["matched"]:
            line = (
                f"第 {index} 条 · {row['tier_label']} · "
                f"对应已加载列表第 {row['position']} 条"
            )
            if score_text := row.get("score"):
                line += f" · 词面相关分 {score_text}"
                score_shown = True
            st.caption(line)
        else:
            st.caption(f"第 {index} 条 · {row['tier_label']} · 未关联")
    if score_shown:
        st.caption(MEMORY_PREVIEW_SCORE_NOTE)
    return _memory_preview_links(rows)


def _set_memory_locate_intent(
    identity: str, thread: str | None, run_id: str,
) -> None:
    st.session_state[MEMORY_PENDING_RUN_KEY] = {
        "identity": identity,
        "thread": thread,
        "run_id": run_id,
    }


def show_memory(
    token: str, identity: str, thread: str | None = None,
    runs: list[dict] | None = None, *, role: str = "",
) -> None:
    st.subheader("记忆（只读）")
    st.caption("仅在明确点击后读取当前身份的记忆；本区不提供写入或删除入口。")
    state = st.session_state.get(MEMORY_STATE_KEY)
    if not _memory_state_matches(state, identity, thread):
        _clear_memory_state()
        state = None
    if role != "analyst":
        st.session_state.pop(MEMORY_PREVIEW_STATE_KEY, None)
    st.session_state[MEMORY_PREVIEW_GUARD_KEY] = {
        "identity": identity, "role": role, "thread": thread,
    }
    if state is None:
        st.caption("尚未读取。点击“加载记忆”按需读取；重绘或切换不会自动请求。")
        st.button(
            "加载记忆", key="memory-load", on_click=_load_memory,
            args=(token, identity, thread),
        )
        return
    label = "重试读取" if state.get("error") else "刷新记忆"
    st.button(
        label, key="memory-refresh", on_click=_load_memory,
        args=(token, identity, thread),
    )
    error = state.get("error")
    if error:
        if "未启用" in error:
            st.caption(error)
        else:
            st.warning(error)
        return
    payload = state.get("payload")
    if not isinstance(payload, dict):
        st.caption("记忆数据未知。")
        return
    current_run_ids, mismatched_run_ids = _history_run_binding_sets(runs)
    window_runs = _memory_window_runs(runs)
    selected_run_id = (
        st.session_state.get(_history_run_key(thread)) if _nonempty_str(thread) else None
    )
    if not _nonempty_str(selected_run_id):
        selected_run_id = None
    sections = memory_sections(
        payload, current_thread=thread, current_run_ids=current_run_ids,
    )
    summary_parts = []
    for tier in ("working", "episodic", "semantic"):
        section = sections[tier]
        if section["known"]:
            summary_parts.append(f"{MEMORY_TIERS[tier]} {len(section['items'])} 条")
        else:
            summary_parts.append(f"{MEMORY_TIERS[tier]} 未知")
    st.caption(" · ".join(summary_parts))
    preview_links: dict[tuple[str, int], list[int]] = {}
    if _nonempty_str(thread) and role == "analyst":
        st.markdown("**示例问题记忆召回预览**")
        preset_labels = list(MEMORY_PREVIEW_PRESETS)
        selected_preset = st.selectbox(
            "示例问题预设", options=preset_labels, key=MEMORY_PREVIEW_PRESET_KEY,
        )
        if selected_preset not in MEMORY_PREVIEW_PRESETS:
            selected_preset = preset_labels[0]
        selected_query = MEMORY_PREVIEW_PRESETS[selected_preset]
        st.caption(f"示例问题：{selected_query}")
        st.caption(
            "仅演示示例问题的记忆召回，不代表本次任务实际载荷或模型采纳；"
            "不写入，也不触发模型或业务执行。"
        )
        preview = st.session_state.get(MEMORY_PREVIEW_STATE_KEY)
        if not _memory_preview_state_matches(
            preview, identity, thread, role, selected_query,
        ):
            st.session_state.pop(MEMORY_PREVIEW_STATE_KEY, None)
            preview = None
        if st.button(MEMORY_PREVIEW_BUTTON, key="memory-preview"):
            preview = _load_memory_preview(
                token, identity, thread, role, selected_query,
            )
        if preview is not None:
            preview_links = _show_memory_preview(
                preview, payload, sections, thread, selected_query,
            )
    for tier in ("working", "episodic", "semantic"):
        label = MEMORY_TIERS[tier]
        section = sections[tier]
        if not section["known"]:
            st.caption(f"{label}：未知")
            continue
        if not section["items"]:
            if tier == "working":
                st.caption(f"{label}：暂无与当前会话匹配的记录")
            else:
                st.caption(f"{label}：暂无记录")
            continue
        raw_items = _memory_raw_items(payload, tier, thread) or []
        st.markdown(f"**{label}** · {len(section['items'])} 条")
        if tier == "semantic":
            st.caption(
                "替代关系仅依据当前已加载列表内的直接指向展示；"
                "可见记忆不代表已进入规划器或被模型采纳。"
            )
        for index, row in enumerate(section["items"], start=1):
            raw = raw_items[index - 1] if index - 1 < len(raw_items) else None
            with st.container(border=True):
                st.markdown(f"**{row['tier_label']} {index}** · {row['status']}")
                if links := preview_links.get((tier, index)):
                    st.caption(_memory_preview_link_caption(links))
                st.text(row["content"])
                st.caption(f"来源：{row['source']} · 归属范围：{row['scope']}")
                st.caption(f"有效期：{row['validity']} · 失效原因：{row['reason']}")
                if tier == "semantic":
                    if replaced_by := row.get("replaced_by"):
                        if replaced_by.get("mode") == "unidirectional":
                            st.caption(
                                f"替代关系：本行已被第 {replaced_by['index']} 条直接替代"
                                f"（该条状态：{replaced_by['status']}；"
                                "迟到记录单向指向，对方不回指本行）。"
                            )
                        else:
                            st.caption(
                                f"替代关系：本行已被第 {replaced_by['index']} 条直接替代"
                                f"（该条状态：{replaced_by['status']}；双向关系）。"
                            )
                    if replaces := row.get("replaces"):
                        st.caption(
                            f"替代关系：本行直接替代第 {replaces['index']} 条"
                            f"（该条状态：{replaces['status']}；双向关系）。"
                        )
                    if row.get("relation_note"):
                        st.caption(row["relation_note"])
                raw_thread_id = raw.get("thread_id") if isinstance(raw, dict) else None
                raw_run_id = raw.get("run_id") if isinstance(raw, dict) else None
                run_id = _memory_run_id(raw, thread, current_run_ids)
                source_label = _memory_source_label(
                    raw, thread, window_runs, selected_run_id,
                )
                if row["locatable"] and run_id is not None and source_label is not None:
                    st.caption(source_label)
                    source_report_status = _memory_source_report_status(
                        raw, thread, window_runs,
                    )
                    if source_report_status is not None:
                        st.caption(source_report_status)
                    source_sku = _memory_source_sku(raw, thread, window_runs)
                    if source_sku is not None:
                        st.caption(_memory_source_sku_caption(source_sku))
                    st.button(
                        "定位来源运行",
                        key=f"memory-locate-{tier}-{index}",
                        on_click=_set_memory_locate_intent,
                        args=(identity, thread, run_id),
                    )
                elif (
                    _memory_thread_matches(raw_thread_id, thread)
                    and _nonempty_str(raw_run_id)
                    and raw_run_id in mismatched_run_ids
                ):
                    st.caption(MEMORY_LOCATE_BINDING_UNVERIFIED_CAPTION)
                elif tier in {"episodic", "semantic"}:
                    if _memory_thread_matches(raw_thread_id, thread):
                        st.caption("来源运行无法确认，未提供定位入口。")
                    else:
                        st.caption("来源不属于当前会话，不可跨会话定位。")
                else:
                    st.caption("来源运行无法确认，未提供定位入口。")
                with st.expander(f"记忆详情 · {row['tier_label']} {index}"):
                    st.caption(f"发生时间：{row['occurred_at']} · 记录时间：{row['created_at']}")
                    st.caption(f"类型：{row['kind']} · 置信度：{row['confidence']}")
                    st.caption(f"状态：{row['status']} · 有效期：{row['validity']}")
                    st.caption(f"失效原因：{row['reason']}")


def _sales_comparison_scope(identity: str, thread_id: str, current_run_id: str, runs: list[dict]) -> str:
    material = repr((identity, thread_id, current_run_id, runs))
    return sha256(material.encode("utf-8")).hexdigest()


def _sales_comparison_option_label(run: dict, *, window_position: int | None = None) -> str:
    if not isinstance(run, dict):
        return "未知任务 · 范围未知 · 未知 · 状态未知"
    run_id = run.get("run_id") if isinstance(run, dict) else None
    task = run.get("task") if isinstance(run, dict) and isinstance(run.get("task"), dict) else {}
    report = run.get("report") if isinstance(run, dict) else None
    kind = MODES.get(task.get("kind"), "未知任务")
    day = task.get("day")
    region = task.get("region")
    scope = f"{day} {region}" if isinstance(day, str) and isinstance(region, str) else "范围未知"
    state = _sales_report_state_label(report)
    short_id = run_id[:8] if isinstance(run_id, str) and run_id else "未知"
    label = f"{kind} · {scope} · {short_id} · {state}"
    if window_position is None:
        return label
    return f"{label} · 窗口第 {window_position} 条"


def _sales_comparison_option_labels(by_id: dict[str, dict]) -> dict[str, str]:
    ordered = list(by_id.items())
    base = {run_id: _sales_comparison_option_label(run) for run_id, run in ordered}
    counts: dict[str, int] = {}
    for label in base.values():
        counts[label] = counts.get(label, 0) + 1
    return {
        run_id: (
            _sales_comparison_option_label(run, window_position=position)
            if counts[base[run_id]] > 1 else base[run_id]
        )
        for position, (run_id, run) in enumerate(ordered, start=1)
    }


def _thread_run_label(run: dict, runs: list[dict]) -> str:
    run_id = run.get("run_id") if isinstance(run, dict) else None
    identifier = run_id if isinstance(run_id, str) else "未知"
    short_id = identifier[:8]
    same_prefix = sum(
        1 for other in runs
        if isinstance(other, dict)
        and isinstance(other.get("run_id"), str)
        and other["run_id"][:8] == short_id
    )
    if same_prefix > 1:
        short_id = f"{identifier[:8]}…{identifier[-4:]}" if len(identifier) > 12 else identifier
    task = run.get("task") if isinstance(run, dict) and isinstance(run.get("task"), dict) else {}
    kind = MODES.get(task.get("kind"), "未知任务")
    return f"{kind} · {short_id}"


def _signed_integer(value: int) -> str:
    return f"{value:+d}" if value else "0"


def _sales_side_caption(label: str, side: dict) -> str:
    return (
        f"{label} {side['day']} {side['region']}：{side['order_count']} 笔订单，"
        f"{side['units']} 件，销售额 {_format_cents_as_yuan(side['revenue_cents'])} · "
        f"对应第 {side['section_number']} 节「{side['section_title']}」"
        f" / 第 {side['call_number']} 条调用（sales_summary）"
    )


def _history_window_caption(count: int) -> str:
    caption = f"已加载 {count} 条会话记录 · 仅显示最近 {HISTORY_WINDOW_LIMIT} 条"
    if count >= HISTORY_WINDOW_LIMIT:
        return caption + "（达到上限不代表一定有更早记录，也不代表记录已删除）。"
    return caption + "。"


def _history_evicted_key(thread_id: str) -> str:
    return f"{HISTORY_EVICTED_PREFIX}{thread_id}"


def _history_run_key(thread_id: str) -> str:
    return f"enterprise_run-{thread_id}"


def _history_saved_run_key(thread_id: str) -> str:
    return f"enterprise_run-saved-{thread_id}"


def _remember_history_selection(thread_id: str | None) -> None:
    if not _nonempty_str(thread_id):
        return
    selected = st.session_state.get(_history_run_key(thread_id))
    if isinstance(selected, str) and selected:
        st.session_state[_history_saved_run_key(thread_id)] = selected


def _report_matches_run(run) -> bool:
    if not isinstance(run, dict):
        return False
    report = run.get("report")
    run_id = run.get("run_id")
    return (
        isinstance(report, dict)
        and _nonempty_str(run_id)
        and report.get("task_id") == run_id
    )


def _report_binding_mismatch(run) -> bool:
    if not isinstance(run, dict):
        return False
    return run.get("report") is not None and not _report_matches_run(run)


def _history_run_binding_sets(runs) -> tuple[set[str], set[str]]:
    locatable: set[str] = set()
    mismatched: set[str] = set()
    grouped: dict[str, list[dict]] = {}
    for run in _as_list(runs):
        if not isinstance(run, dict) or not _nonempty_str(run.get("run_id")):
            continue
        grouped.setdefault(run["run_id"], []).append(run)
    for run_id, rows in grouped.items():
        if len(rows) != 1:
            continue
        run = rows[0]
        if _report_binding_mismatch(run):
            mismatched.add(run_id)
        else:
            locatable.add(run_id)
    return locatable, mismatched


def show_sales_comparison(
    identity: str, thread_id: str, current_run_id: str, runs: list[dict],
) -> None:
    st.subheader("销售报告只读比较")
    by_id = {
        run["run_id"]: run for run in runs
        if isinstance(run, dict) and _nonempty_str(run.get("run_id"))
    }
    scope = _sales_comparison_scope(identity, thread_id, current_run_id, runs)
    previous_selection = st.session_state.get(SALES_COMPARISON_SELECTION_KEY)
    if st.session_state.get(SALES_COMPARISON_SCOPE_KEY) != scope:
        _clear_sales_comparison_state()
        st.session_state[SALES_COMPARISON_SCOPE_KEY] = scope
        if (isinstance(previous_selection, str) and previous_selection
                and previous_selection not in by_id):
            st.warning(
                f"已选比较记录已移出最近 {HISTORY_WINDOW_LIMIT} 条加载窗口；已清除比较选择，"
                "未自动替换为其他记录，也不显示旧差额。移出窗口不代表记录已删除。"
            )
    if current_run_id not in by_id:
        return
    options = [
        run_id for run_id, run in by_id.items()
        if run_id != current_run_id and not _report_binding_mismatch(run)
    ]
    if not options:
        st.caption("当前会话没有另一条已加载记录可供比较。")
        return
    selected_state = st.session_state.get(SALES_COMPARISON_SELECTION_KEY)
    if selected_state is not None and selected_state not in options:
        st.session_state.pop(SALES_COMPARISON_SELECTION_KEY, None)
    option_labels = _sales_comparison_option_labels(by_id)
    selectbox_options = {
        "format_func": lambda run_id: option_labels[run_id],
        "key": SALES_COMPARISON_SELECTION_KEY,
    }
    if SALES_COMPARISON_SELECTION_KEY not in st.session_state:
        selectbox_options.update(index=None, placeholder="请选择另一条本线程已加载记录")
    selected = st.selectbox("选择另一条历史记录", options, **selectbox_options)
    if selected is None:
        st.caption("请显式选择另一条历史记录；未选择时不生成差额，不自动换基准。")
        return
    summary = _sales_comparison(by_id[current_run_id], by_id[selected])
    if summary["status"] != "ready":
        st.warning(f"销售报告比较：不出差额（{summary['reason']}）。")
        if "证据摘要" in summary["reason"]:
            st.caption(CONTENT_HASH_DISCLAIMER)
        return
    earlier = summary["earlier"]
    later = summary["later"]
    difference = summary["difference"]
    st.caption(
        f"比较口径：同地区 {summary['region']} · {earlier['day']} → {later['day']}（后日减前日）。"
    )
    st.caption(_sales_side_caption("前日", earlier))
    st.caption(_sales_side_caption("后日", later))
    nav_sides = (
        ("earlier", "查看前日销售依据", earlier),
        ("later", "查看后日销售依据", later),
    )
    if all(_unique_loaded_run(runs, side.get("run_id")) is not None for _, _, side in nav_sides):
        nav_columns = st.columns(2)
        for column, (side_name, label, side) in zip(nav_columns, nav_sides):
            with column:
                button_hash = sha256(
                    f"{current_run_id}|{side['run_id']}|{side_name}".encode("utf-8")
                ).hexdigest()[:12]
                st.button(
                    label,
                    key=f"{SALES_SOURCE_NAV_PREFIX}button-{button_hash}",
                    on_click=_queue_sales_source_navigation,
                    args=(
                        identity,
                        thread_id,
                        current_run_id,
                        selected,
                        side["run_id"],
                        side_name,
                        earlier["run_id"],
                        later["run_id"],
                        _sales_navigation_fingerprint(earlier),
                        _sales_navigation_fingerprint(later),
                    ),
                )
    st.caption(
        f"差额（后日−前日）：订单笔数 {_signed_integer(difference['order_count'])} 笔 · "
        f"件数 {_signed_integer(difference['units'])} 件 · 金额 {difference['revenue_yuan']}"
    )
    breakdown = summary["breakdown"]
    if breakdown["status"] == "ready":
        st.caption(
            "拆分来源沿用上方两日销售证据："
            f"前日第 {earlier['section_number']} 节「{earlier['section_title']}」"
            f" / 第 {earlier['call_number']} 条调用（sales_summary）；"
            f"后日第 {later['section_number']} 节「{later['section_title']}」"
            f" / 第 {later['call_number']} 条调用（sales_summary）。"
        )
        st.caption(
            "平均每单金额（按订单，不按客户或 SKU）："
            f"前日 {earlier['day']} = {_format_cents_as_yuan(earlier['revenue_cents'])} ÷ "
            f"{earlier['order_count']} 笔 = "
            f"{_format_average_cents(earlier['revenue_cents'], earlier['order_count'])}；"
            f"后日 {later['day']} = {_format_cents_as_yuan(later['revenue_cents'])} ÷ "
            f"{later['order_count']} 笔 = "
            f"{_format_average_cents(later['revenue_cents'], later['order_count'])}。"
            "分项按精确分数计算，未先舍入平均每单金额；展示值仅用于阅读。"
        )
        st.caption(
            "销售额变化算术拆分（固定先变笔数、再变每单金额）："
            f"笔数项 = (后日笔数 {later['order_count']} − 前日笔数 {earlier['order_count']}) × "
            f"前日平均每单金额 = {breakdown['count_effect_yuan']}；"
            f"每单金额项 = 后日笔数 {later['order_count']} × "
            f"(后日平均每单金额 − 前日平均每单金额) = {breakdown['average_effect_yuan']}。"
        )
        tail = breakdown["tail_to_average_cents"]
        tail_note = (
            f"尾差 {_format_fraction_cents(tail)} 归入每单金额项；" if tail else "无尾差；"
        )
        st.caption(
            f"分项核对：{breakdown['count_effect_yuan']} + ({breakdown['average_effect_yuan']}) = "
            f"{difference['revenue_yuan']}（精确等于原金额差额）。"
            "笔数项按半分远离零四舍五入到分，"
            f"{tail_note}每单金额项 = 原金额差额 − 已展示笔数项。"
        )
        st.caption(
            "拆分按订单（不按客户或 SKU）；固定先变笔数、再变每单金额的顺序会影响分摊结果；"
            "仅为算术拆分，不推断因果关系、趋势或库存变化。"
        )
    else:
        st.caption(f"销售额变化拆分：不拆分（{breakdown['reason']}）；保留上方原比较。")
    st.caption("仅比较同地区日销售汇总（不按 SKU）；不推断趋势、库存变化或因果关系，不发起业务请求。")
    st.caption(CONTENT_HASH_DISCLAIMER)


def show_inventory_comparison(
    current_run_id: str, runs: list[dict], *, role: str = "",
) -> None:
    if role != "analyst":
        return
    summary = _inventory_comparison(runs, current_run_id=current_run_id)
    if summary["status"] == "conflict":
        st.warning(INVENTORY_COMPARISON_CONFLICT_WARNING)
        st.caption(INVENTORY_CONFLICT_TRACE_TITLE)
        for line in _inventory_conflict_lines(summary):
            st.caption(line)
        return
    if summary["status"] == "insufficient":
        for line in _inventory_scope_lines(summary, insufficient=True):
            st.caption(line)
        return
    if summary["status"] != "ready":
        return
    st.subheader(INVENTORY_COMPARISON_TITLE)
    st.caption(INVENTORY_COMPARISON_SCOPE_TEMPLATE.format(
        day=summary["day"],
        region=summary["region"],
        order_count=summary["order_count"],
        units=summary["units"],
        revenue=_format_cents_as_yuan(summary["revenue_cents"]),
    ))
    st.caption(INVENTORY_COMPARISON_SNAPSHOT_TEMPLATE.format(
        snapshot=summary["snapshot"],
    ))
    st.table(summary["rows"])
    for line in _inventory_threshold_brief_lines(summary):
        st.caption(line)
    st.caption(INVENTORY_COMPARISON_SOURCE_TEMPLATE)
    st.caption(INVENTORY_COMPARISON_BOUNDARY_CAPTION)
    for line in _inventory_scope_lines(summary):
        st.caption(line)


def select_thread(token: str) -> str | None:
    threads = {row["thread_id"]: row for row in request(token, "GET", "/agent/threads")}
    if st.button("新建会话"):
        created = request(token, "POST", "/agent/threads")
        st.session_state["pending_thread"] = created["thread_id"]
        st.rerun()
    key = "enterprise_thread"
    if new := st.session_state.pop("pending_thread", None):
        _clear_thread_state(keep=new)
        st.session_state[key] = new
    return st.selectbox(
        "当前会话", list(threads), key=key,
        format_func=lambda key: f"{threads[key]['created_at'][:10]} · {key[:8]}",
        on_change=_clear_thread_state,
    ) if threads else None


def _consume_memory_locate_intent(
    identity: str, thread_id: str, run_ids: set[str],
) -> tuple[str | None, bool]:
    intent = st.session_state.pop(MEMORY_PENDING_RUN_KEY, None)
    if not isinstance(intent, dict):
        return None, False
    if intent.get("identity") != identity or intent.get("thread") != thread_id:
        return None, False
    run_id = intent.get("run_id")
    if _nonempty_str(run_id) and run_id in run_ids:
        return run_id, False
    return None, True


def show_thread_runs(
    token: str, thread_id: str, runs: list[dict], pending: dict | None = None,
    *, identity: str = "", role: str = "",
) -> None:
    by_id = {run["run_id"]: run for run in runs}
    key = _history_run_key(thread_id)
    saved_key = _history_saved_run_key(thread_id)
    _consume_sales_source_navigation(identity, thread_id, runs, key)
    if not runs:
        _remember_history_selection(thread_id)
        st.session_state.pop(key, None)
        _, locate_failed = _consume_memory_locate_intent(identity, thread_id, set())
        if locate_failed:
            st.warning(MEMORY_LOCATE_UNAVAILABLE_WARNING)
        st.info("提交任务后查看报告、引用与工具调用记录。")
        return
    saved_selection = st.session_state.pop(saved_key, None)
    if saved_selection is not None and key not in st.session_state:
        st.session_state[key] = saved_selection
    if new := st.session_state.pop("pending_run", None):
        if new in by_id:
            _clear_evidence_state()
            _clear_memory_state()
            st.session_state[key] = new
    located_memory = False
    locatable_run_ids, mismatched_run_ids = _history_run_binding_sets(runs)
    pending_locate = st.session_state.get(MEMORY_PENDING_RUN_KEY)
    locate_run_id, locate_failed = _consume_memory_locate_intent(
        identity, thread_id, locatable_run_ids,
    )
    pending_locate_run_id = (
        pending_locate.get("run_id") if isinstance(pending_locate, dict) else None
    )
    locate_binding_mismatch = (
        locate_failed
        and isinstance(pending_locate, dict)
        and pending_locate.get("identity") == identity
        and pending_locate.get("thread") == thread_id
        and _nonempty_str(pending_locate_run_id)
        and pending_locate_run_id in mismatched_run_ids
    )
    if locate_run_id is not None:
        _clear_evidence_state()
        st.session_state[key] = locate_run_id
        located_memory = True
    elif locate_failed:
        st.warning(MEMORY_LOCATE_UNAVAILABLE_WARNING)
        if locate_binding_mismatch:
            st.caption(MEMORY_LOCATE_BINDING_UNVERIFIED_CAPTION)
    if pending is not None and pending.get("run_id") in by_id:
        pending_run = pending["run_id"]
        if not located_memory and st.session_state.get(key) != pending_run:
            _clear_evidence_state()
            st.session_state[key] = pending_run
        if pending.get("phase") in PENDING_REPORT_PHASES:
            _clear_pending_submit()
    evicted_key = _history_evicted_key(thread_id)
    previous = st.session_state.get(key, _MISSING)
    if previous is not _MISSING and previous not in by_id:
        st.session_state[evicted_key] = True
        st.session_state.pop(key, None)
        _clear_evidence_state()
    elif isinstance(previous, str) and previous in by_id:
        st.session_state.pop(evicted_key, None)
    evicted = bool(st.session_state.get(evicted_key))
    if evicted:
        st.warning(
            f"原当前记录已移出最近 {HISTORY_WINDOW_LIMIT} 条加载窗口；已清除旧证据定位和比较状态，"
            "未自动切换到其他记录，请从会话记录中明确重新选择。移出窗口不代表记录已删除。"
        )
    st.caption(_history_window_caption(len(runs)))
    selectbox_options = {
        "format_func": lambda identifier: _thread_run_label(by_id[identifier], runs),
        "on_change": _clear_run_selection,
    }
    if evicted or previous is None:
        selectbox_options.update(index=None, placeholder="请选择已加载的会话记录")
    chosen = st.selectbox(
        "会话记录", list(by_id), key=key, **selectbox_options,
    )
    if chosen is None:
        return
    chosen_run = by_id[chosen]
    if chosen_run["report"] is None:
        st.info("这次任务尚未生成报告。继续时会复用已保存的工具结果。")
        if st.button("继续任务", key=f"resume-{chosen}"):
            with st.spinner("正在恢复任务…"):
                request(token, "POST", f"/agent/threads/{thread_id}/runs/{chosen}/resume")
            _clear_memory_state()
            st.rerun()
        return
    if _report_binding_mismatch(chosen_run):
        _clear_evidence_state()
        st.session_state.pop(MEMORY_PENDING_RUN_KEY, None)
        st.warning(REPORT_BINDING_UNVERIFIED_WARNING)
        return
    show_report(
        token, chosen_run["report"], scope=f"{thread_id}:{chosen}",
        task=chosen_run.get("task"), role=role, runs=runs, run_id=chosen,
        identity=identity, thread=thread_id,
    )
    if role == "analyst" and identity:
        show_sales_comparison(identity, thread_id, chosen, runs)
        show_inventory_comparison(chosen, runs, role=role)


def _render_workbench() -> None:
    st.set_page_config(page_title="EnterpriseAgent · 业务工作台", layout="wide", page_icon="📊")
    with st.sidebar:
        st.title("EnterpriseAgent")
        token = st.text_input("访问令牌", type="password")
        if not token:
            _clear_identity_state()
            st.info("输入分析员或制度查阅令牌。")
            return
        try:
            profile = request(token, "GET", "/agent/session")
            role = profile["role"]
            identity = sha256(token.encode()).hexdigest()
            if st.session_state.get("report_token") != identity:
                _clear_identity_state()
                st.session_state["report_token"] = identity
            threaded = profile.get("threads_enabled", False)
            thread = select_thread(token) if threaded else None
            st.caption("分析员" if role == "analyst" else "制度查阅")
            if role == "analyst" and st.button("载入演示制度"):
                request(token, "POST", "/agent/demo/policy")
                st.success("演示制度已可检索。")
        except (UIError, KeyError, TypeError, ValueError) as error:
            message = str(error) if isinstance(error, UIError) else "请求失败，未取得有效身份。"
            if (not isinstance(error, UIError) or "访问令牌无效" in message
                    or "无权" in message):
                _clear_identity_state()
            else:
                _clear_memory_state()
            st.error(message)
            return

    st.title("业务工作台")
    st.caption("青禾公司 · 合成业务快照")
    try:
        runs = request(token, "GET", f"/agent/threads/{thread}/runs") if thread else []
    except (UIError, ValueError) as error:
        message = str(error) if isinstance(error, UIError) else "请求失败，未取得会话记录。"
        if "访问令牌无效" in message or "无权" in message:
            _clear_identity_state()
        else:
            _remember_history_selection(thread)
            _clear_memory_state()
        st.error(message)
        pending = _pending_submit_for(identity, thread) if threaded else None
        if pending is not None and pending.get("thread") == thread:
            pending["phase"] = "reconcile_failed"
            pending["error"] = message
            st.session_state[PENDING_SUBMIT_KEY] = pending
            _show_pending_submit(pending)
        return
    if threaded and thread is not None:
        pending_existed = _pending_submit_for(identity, thread)
        expected_run_id = pending_existed.get("run_id") if pending_existed is not None else None
        valid_runs = _valid_run_rows(runs, expected_run_id=expected_run_id)
        if valid_runs is None:
            _remember_history_selection(thread)
            st.session_state.pop(MEMORY_PENDING_RUN_KEY, None)
            message = "服务端运行记录格式无法确认，提交结果仍不确定。"
            st.error(message)
            pending = _pending_submit_for(identity, thread)
            if pending is not None and pending.get("thread") == thread:
                pending["phase"] = "reconcile_failed"
                pending["error"] = message
                st.session_state[PENDING_SUBMIT_KEY] = pending
                _show_pending_submit(pending)
            return
        runs = valid_runs
    else:
        pending_existed = None
    pending = _reconcile_pending_submit(identity, thread, runs) if threaded else None
    blocked = pending is not None and pending.get("phase") in PENDING_BLOCKING_PHASES
    busy = any(run["report"] is None for run in runs) or blocked
    left, right = st.columns([1, 1.3], gap="large")
    with left:
        st.subheader("分析任务")
        available = list(MODES) if role == "analyst" else ["policy"]
        kind = st.selectbox("任务类型", available, format_func=MODES.__getitem__)
        with st.form(f"task-{kind}"):
            question = st.text_area("问题", DEFAULT_QUESTIONS[kind], max_chars=1400)
            payload = {"kind": kind, "question": question}
            if kind in {"overview", "sales"}:
                date_col, region_col = st.columns(2)
                payload["day"] = date_col.selectbox("销售日期", list(BUSINESS_DAYS))
                payload["region"] = region_col.selectbox("区域", list(BUSINESS_REGIONS))
            if kind in {"overview", "inventory"}:
                payload["sku"] = st.selectbox("商品", list(INVENTORY_SKUS))
                st.caption(
                    OVERVIEW_FORM_SCOPE_NOTICE
                    if kind == "overview"
                    else INVENTORY_FORM_SCOPE_NOTICE
                )
            if st.form_submit_button("生成报告", type="primary", disabled=busy):
                st.session_state.pop("enterprise_report", None)
                if threaded and pending_existed is not None:
                    st.caption("已忽略核对前触发的旧提交事件，未重复提交；请在核对结果确认后再明确发起新任务。")
                elif not question.strip():
                    st.warning("请输入问题。")
                else:
                    try:
                        with st.spinner("正在调用授权工具并核对来源…"):
                            if threaded:
                                if thread is None:
                                    thread = request(token, "POST", "/agent/threads")["thread_id"]
                                    st.session_state["pending_thread"] = thread
                                _clear_pending_submit()
                                run = str(uuid4())
                                try:
                                    request(token, "PUT", f"/agent/threads/{thread}/runs/{run}", json=payload)
                                except UIError as error:
                                    if error.uncertain:
                                        pending = _start_pending_submit(
                                            identity, thread, run, payload, str(error),
                                        )
                                    raise
                                st.session_state["pending_run"] = run
                                st.rerun()
                            else:
                                result = request(token, "POST", "/agent/tasks", json=payload)
                                _clear_evidence_state()
                                _clear_memory_state()
                                st.session_state["enterprise_report"] = result
                    except UIError as error:
                        st.error(str(error))
    with right:
        try:
            if threaded and thread:
                if pending is not None:
                    _show_pending_submit(pending)
                if pending is None or pending.get("phase") in PENDING_REPORT_PHASES | {"incomplete"}:
                    show_thread_runs(
                        token, thread, runs, pending=pending, identity=identity, role=role,
                    )
                else:
                    _remember_history_selection(thread)
                    st.session_state.pop(MEMORY_PENDING_RUN_KEY, None)
            elif result := st.session_state.get("enterprise_report"):
                st.session_state.pop(MEMORY_PENDING_RUN_KEY, None)
                show_report(token, result, scope="single", identity=identity)
            else:
                st.session_state.pop(MEMORY_PENDING_RUN_KEY, None)
                st.info("提交任务后查看报告、引用与工具调用记录。")
        except UIError as error:
            st.error(str(error))
    show_memory(token, identity, thread if threaded else None, runs=runs, role=role)


def main() -> None:
    try:
        _render_workbench()
    finally:
        _clear_retry_navigation_state()
        _clear_evidence_navigation_state()
        _clear_source_read_state()


if __name__ == "__main__":
    main()
