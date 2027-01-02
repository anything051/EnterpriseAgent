"""Documentation contracts for the EnterpriseAgent demo entry."""

from __future__ import annotations

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
DEMO = ROOT / "docs" / "enterprise_agent_demo.md"
UI = ROOT / "src" / "enterprise_rag" / "apps" / "enterprise_agent" / "ui.py"
API = ROOT / "src" / "enterprise_rag" / "apps" / "enterprise_agent" / "api.py"
MEMORY_STORE = ROOT / "src" / "enterprise_rag" / "apps" / "enterprise_agent" / "memory" / "store.py"
HISTORICAL_RELIABILITY_REPORT = (
    ROOT
    / "docs"
    / "evaluation_runs"
    / "enterprise"
    / "enterprise-reliability-20261120"
    / "report.md"
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _strip_fenced_code(text: str) -> str:
    return re.sub(r"```.*?```|~~~.*?~~~", "", text, flags=re.DOTALL)


def _slug(heading: str) -> str:
    text = re.sub(r"`([^`]*)`", r"\1", heading)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = text.strip().lower()
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE)
    text = re.sub(r"\s+", "-", text)
    return re.sub(r"-+", "-", text).strip("-")


def _anchors(path: Path) -> set[str]:
    headings = re.findall(r"^#{1,6}\s+(.+?)\s*#*\s*$", _read(path), flags=re.MULTILINE)
    return {_slug(heading) for heading in headings}


def _relative_links(path: Path) -> list[str]:
    body = _strip_fenced_code(_read(path))
    links = re.findall(r"\[[^\]]+\]\(([^)]+)\)", body)
    return [
        link.strip().strip("<>")
        for link in links
        if not link.strip().startswith(("http://", "https://", "mailto:"))
    ]


def _section(text: str, heading: str) -> str:
    match = re.search(rf"^(#{{1,6}})\s+{re.escape(heading)}\s*$", text, flags=re.MULTILINE)
    assert match is not None, f"missing section: {heading}"
    level = len(match.group(1))
    rest = text[match.end():]
    end = re.search(rf"^#{{1,{level}}}\s+", rest, flags=re.MULTILINE)
    return rest[:end.start()] if end else rest


def _numbered_items(section: str) -> list[str]:
    matches = list(re.finditer(r"(?ms)^\d+\.\s+(.*?)(?=^\d+\.\s+|\Z)", section))
    return [match.group(1).strip() for match in matches]


def _bash_blocks(text: str) -> list[str]:
    return re.findall(r"(?:```|~~~)bash\s*\n(.*?)\n(?:```|~~~)", text, flags=re.DOTALL)


def _normalize_command(command: str) -> str:
    return re.sub(r"\s+", " ", command.replace("\\\n", " ")).strip()


def test_readme_enterprise_entry_links_resolve_to_demo_anchors():
    readme = _read(README)
    assert "[EnterpriseAgent 三分钟演示](docs/enterprise_agent_demo.md#三分钟演示)" in readme
    assert "[断网合成验证](docs/enterprise_agent_demo.md#断网合成验证)" in readme
    demo_anchors = _anchors(DEMO)
    assert "三分钟演示" in demo_anchors
    assert "断网合成验证" in demo_anchors


def test_readme_and_demo_relative_links_exist():
    for source in (README, DEMO):
        for link in _relative_links(source):
            target_path, _, fragment = link.partition("#")
            target = (source.parent / target_path).resolve() if target_path else source.resolve()
            assert target.exists(), f"missing link target in {source.name}: {link}"
            if fragment and target.suffix == ".md":
                assert fragment in _anchors(target), f"missing anchor in {target.name}: {link}"


def test_demo_uses_real_workbench_button_labels():
    ui = _read(UI)
    demo = _read(DEMO)
    ui_buttons = set(re.findall(r'\.(?:button|form_submit_button)\(\s*"([^"]+)"', ui))
    required = {
        "载入演示制度",
        "生成报告",
        "继续任务",
        "刷新核对",
        "放弃本次提交",
        "新建会话",
        "定位对应调用",
        "定位对应章节",
        "读取完整原文单元",
        "加载记忆",
        "定位来源运行",
    }
    assert required <= ui_buttons
    for label in required:
        assert f"“{label}”" in demo
    assert "查看单次调用依据" in ui
    assert "查看单次调用依据" in demo


def test_demo_three_minute_sequence_locks_tasks_permissions_and_memory_jump():
    demo = _read(DEMO)
    section = _section(demo, "三分钟演示")
    items = _numbered_items(section)
    assert len(items) >= 6
    first, second, permission, evidence, memory, closing = items[:6]

    assert "三分钟排练预算" in section
    assert "不是实跑时长承诺" in section
    assert "新建会话" in section
    assert "若沿用已有会话" in section

    assert "任务类型" in first and "销售汇总" in first
    assert "2026-06-01" in first and "华东" in first
    assert "首轮不展示库存" in first
    assert "独立库存快照参考" in first
    assert "订单数 2 笔（筛选命中 2 笔；全快照共 5 笔，不是全快照总分母）" in first

    assert "业务概览" in second and "2026-06-02" in second and "华南" in second
    assert "商品" in second and "C300" in second
    assert "实际订单商品为 C300" in second
    assert "B200 不属于这笔华南销售订单" in second
    assert "独立库存查询" in second
    assert "订单数 1 笔（筛选命中 1 笔；全快照共 5 笔，不是全快照总分母）" in second
    assert "业务概览首屏口径提示" in second
    assert "销售为 2026-06-02 华南的日地区汇总（不是商品明细）" in second
    assert "库存为 C300 的独立商品快照（可用 10，安全库存 9）" in second
    assert "不能据销售汇总归因到 C300" in second
    assert "低于安全库存本身不证明账实不符，也不触发盘点差异登记" in second
    assert "仅在销售与库存证据均完成同报告唯一校验后显示" in second
    assert "单独销售、库存和制度模式不误标" in second
    assert "可用 5、安全库存 8（低于安全库存 3）" in second
    assert "不能据此认定 B200 实销 6 件或 0 件" in second
    assert "库存失败、缺失或错配时不沿用旧值" in second

    assert "制度查阅令牌" in permission and "制度查阅" in permission
    assert "若该身份尚无本人会话，侧栏不显示“当前会话”" in permission
    assert "若已有本人会话，则只显示该身份自己的会话与记录" in permission
    assert "不能一概假设“当前会话为空”" in permission
    assert "原分析员会话、报告与调用记录不可见" in permission
    assert "销售汇总、业务概览和库存快照入口不可见" in permission
    assert "重新输入分析员令牌" in permission
    assert "原会话和两条报告重新可见" in permission

    assert "查看单次调用依据" in evidence
    assert "定位对应调用" in evidence and "定位对应章节" in evidence
    assert "读取完整原文单元" in evidence

    assert "加载记忆" in memory
    assert "GET /agent/memories?include_inactive=true&thread_id=<当前会话>" in memory
    assert "定位来源运行" in memory
    assert (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 1 条 · 当前选中；仅可回查，不代表本轮采纳"
    ) in memory
    assert "当前选中" in memory and "其他运行" in memory
    assert "相同摘要可用已加载窗口第 N 条核对" in memory
    assert "缺字段显示“日期未知”或“区域未知”" in memory
    assert "不新增原始问题、内部编号或载荷回显" in memory
    assert "只有报告归属匹配时才标" in memory
    assert "来源运行（尚未生成报告）" in memory
    assert "按可见层级、摘要和标签唯一选卡并点击卡内“定位来源运行”" in memory
    assert "这次任务尚未生成报告" in memory
    assert "如首轮销售" in memory
    assert "不触发新提交、恢复或记忆写入" in memory
    assert "其他历史会话的记忆即使可列出，也不能跨会话定位" in memory

    assert "合成固定快照" in closing
    assert "不是订单明细" in closing
    assert "评测比率" in closing
    assert "正常演示不停止服务、不注入故障" in closing


def test_demo_optional_sales_comparison_encore_preserves_three_minute_flow():
    demo = _read(DEMO)
    three_minute = _section(demo, "三分钟演示")
    encore = _section(demo, "可选加演：同线程销售比较")

    assert "三分钟排练预算" in three_minute
    assert "2026-06-01" in three_minute and "华东" in three_minute
    assert "2026-06-02" in three_minute and "华南" in three_minute

    assert "不改变“三分钟演示”的两轮主流程与三分钟排练预算" in encore
    assert "deepseek-v4.1-flash" in encore
    assert "选择另一条历史记录" in encore
    assert "不出差额（地区不同（华南 / 华东），只能比较同地区）" in encore
    assert "2026-06-01 华南：1 笔订单，共 3 件，销售额 ¥300.00。" in encore
    assert "比较口径：同地区 华南 · 2026-06-01 → 2026-06-02（后日减前日）。" in encore
    assert "订单笔数 0 笔、件数 +3 件、金额 ¥180.00" in encore
    assert "对应第 1 节「销售汇总」 / 第 1 条调用（sales_summary）" in encore
    assert "安全库存对比：C300 · 可用量 10 · 安全库存 9 · 高于安全库存 1 · 固定快照 qh-2026-06-v1" in encore
    assert "固定快照阈值比较，不作因果归因" in encore
    assert "不推断趋势、库存变化或因果关系" in encore
    assert "切换运行或身份会清空比较选择" in encore
    assert "制度查阅令牌" in encore
    assert "tests/unit/test_comparison_rehearsal.py" in demo


def test_demo_optional_sales_breakdown_encore_locks_east_numbers_and_boundaries():
    demo = _read(DEMO)
    ui = _read(UI)
    section = _section(demo, "可选加演：同线程销售变化算术拆分（华东）")

    assert "不改变“三分钟演示”与“同线程销售比较”的既有步骤" in section
    assert "deepseek-v4.1-flash" in section
    assert "两项（订单笔数与平均每单金额）均发生变化" in section
    assert "2026-06-02 华东：1 笔订单，共 4 件，销售额 ¥600.00。" in section
    assert "比较口径：同地区 华东 · 2026-06-01 → 2026-06-02（后日减前日）。" in section
    assert "订单笔数 -1 笔 · 件数 -8 件 · 金额 -¥850.00" in section
    assert (
        "平均每单金额（按订单，不按客户或 SKU）：前日 2026-06-01 = ¥1,450.00 ÷ 2 笔 = ¥725.00；"
        "后日 2026-06-02 = ¥600.00 ÷ 1 笔 = ¥600.00。"
    ) in section
    assert "笔数项 = (后日笔数 1 − 前日笔数 2) × 前日平均每单金额 = -¥725.00" in section
    assert "每单金额项 = 后日笔数 1 × (后日平均每单金额 − 前日平均每单金额) = -¥125.00" in section
    assert "分项核对 -¥725.00 + (-¥125.00) = -¥850.00（精确等于原金额差额）" in section
    assert "固定先变笔数、再变每单金额的顺序会影响分摊结果" in section
    assert "按订单，不按客户或 SKU" in section
    assert "不是模型自行归因" in section
    assert "零笔边界" in section
    assert "不拆分、不补零" in section
    assert "销售报告比较：不出差额（地区不同（华南 / 华东），只能比较同地区）。" in section
    assert "按“当前 / 另一条”的顺序列出地区" in section
    assert "销售报告比较：不出差额（地区不同（华东 / 华南），只能比较同地区）。" in section
    assert "断网合成演练中“模型只负责触发工具调用”指测试替身 `DemoPlanner`" in section
    assert "不是真实模型，演练不调用模型服务" in section
    assert "切换运行或身份会清空比较选择" in section
    assert "不新增 PUT、resume、工具执行或记忆写入" in section

    assert "固定先变笔数、再变每单金额" in ui
    assert "拆分按订单（不按客户或 SKU）" in ui
    assert "仅为算术拆分，不推断因果关系、趋势或库存变化" in ui
    assert "任一日订单笔数为零，无法计算平均每单金额，不拆分，不补零" in ui
    assert "class DemoPlanner" in _read(ROOT / "tests/unit/test_demo_rehearsal.py")


def test_demo_optional_memory_rehearsal_encore_locks_three_paths_and_preview_boundary():
    demo = _read(DEMO)
    ui = _read(UI)
    section = _section(demo, "可选加演：记忆显式列表、固定题预览与规划器上下文")
    memory_section = _section(demo, "记忆：显式展示与服务端读取")

    assert "不改变“三分钟演示”及其余加演的既有步骤" in section
    assert "deepseek-v4.1-flash" in section
    assert "第二轮点击“生成报告”前不需要界面加载记忆" in section
    assert "`memory_context`" in section and "`thread_history`" in section
    assert "可以为空" in section
    assert "不把真实空结果补成非空" in section
    assert "GET /agent/memories?include_inactive=true&thread_id=<当前会话>" in section
    assert (
        "GET /agent/memories/context?query=<固定示例问题>&thread_id=<当前会话>&limit=8"
    ) in section
    assert "按实际返回顺序展示" in section
    assert "不假设预览返回与列表相同" in section
    assert "本次示例问题未召回记忆。" in section
    assert "不触发新提交、恢复、工具执行、模型调用或记忆写入" in section
    assert "刷新记忆" in section and "清除旧预览" in section
    assert "切换身份或线程会清除已加载列表与预览" in section
    assert "不代表本次或历史任务的实际载荷，也不证明真实模型采纳" in section
    assert "tests/unit/test_memory_rehearsal.py" in section
    assert "不重复已有单点测试" in section

    assert "**三条读取路径必须区分**" in memory_section
    assert "**工作台普通加载与刷新**" in memory_section
    assert "**工作台固定题预览 GET**" in memory_section
    assert "**任务执行中服务端读取**" in memory_section
    assert "不证明本次或历史任务的实际载荷，也不证明模型采纳" in memory_section
    assert "`thread_history`" in memory_section
    assert "允许真实为空" in memory_section
    assert "预览示例问题的记忆召回" in section
    assert "MEMORY_PREVIEW_BUTTON" in ui
    assert 'MEMORY_PREVIEW_BUTTON = "预览示例问题的记忆召回"' in ui
    assert '"/agent/memories/context"' in ui
    assert "刷新记忆" in ui


def test_demo_optional_overview_inventory_failure_encore_locks_partial_report_and_boundaries():
    demo = _read(DEMO)
    ui = _read(UI)
    section = _section(demo, "可选加演：同线程同 SKU 概览的库存持续失败")

    assert "不改变“三分钟演示”及其余加演的既有步骤" in section
    assert "只在断网合成 AppTest 演练中注入库存持续失败" in section
    assert "不在真实演示环境停止服务或制造故障" in section
    assert "deepseek-v4.1-flash" in section
    assert "2026-06-02" in section and "华南" in section and "C300" in section
    assert "同输入对照" in section and "销售日期变化" in section
    assert "2026-06-01" in section
    assert "2026-06-01 华南：1 笔订单，共 3 件，销售额 ¥300.00。" in section
    assert "2026-06-02 华南：1 笔订单，共 6 件，销售额 ¥480.00。" in section
    assert "控件与当轮口径一致" in section
    assert "两轮销售查询参数必须分别为当轮 `day`、`region`" in section
    assert "固定快照为 `qh-2026-06-v1`" in section
    assert "汇总数据、内容摘要、成功销售审计与第 1 节“销售汇总”章节逐轮绑定" in section
    assert "当前报告只显示本轮销售正文，不显示另一轮正文" in section
    assert "规划器 `thread_history` 与服务端记忆可以合法保留两轮记录" in section
    assert "未点击“加载记忆”前界面不发起 `/agent/memories` GET" in section
    assert "已取得部分结果。部分工具未能提供可核查的证据。" in section
    assert "缺少依据：库存快照" in section
    assert "缺失依据关联：库存快照" in section
    assert "审计序号 2 · 失败 · 库存服务不可用" in section
    assert "审计序号 3 · 失败 · 库存服务不可用" in section
    assert (
        "库存依据缺失：无法判断是否低于安全库存，不给出补货结论；"
        "报告中已有的销售与制度证据仍按原样保留。"
    ) in section
    assert "应有 4 条审计记录（成功 2、拒绝 0、失败 2、其中已确认复用 0 条）" in section
    assert "结果摘要：库存服务暂不可用，未取得有效结果" in section
    assert "第 1 次尝试 · 状态码 库存服务不可用" in section
    assert "第 2 次尝试 · 状态码 库存服务不可用" in section
    assert "采纳判定：未采纳（该次调用未成功）" in section
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in section
    assert "第 1 节“销售汇总”和第 2 节“仓库制度原文”" in section
    assert "定位对应章节" in section and "定位对应调用" in section
    assert "首轮库存不得作次轮依据" in section
    assert "两轮执行键按 `run_id` 隔离" in section
    assert "不因同 SKU 复用首轮结果" in section
    assert "往返切换不重复执行" in section
    assert "不新增 PUT、resume、工具执行、模型调用或记忆写入" in section
    assert "不代表真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型采纳或同版双 job 验收" in section
    assert "tests/unit/test_overview_failure_rehearsal.py" in section
    assert "不重复已有单点测试" in section

    assert "已取得部分结果" in ui
    assert "缺少依据：" in ui
    assert "缺失依据关联：" in ui
    assert "库存依据缺失：无法判断是否低于安全库存，不给出补货结论；" in ui
    assert "该次调用未成功，不参与报告采纳" in ui
    assert "未匹配到报告依据" in ui


def test_demo_optional_memory_trace_rehearsal_encore_locks_chain_and_boundaries():
    demo = _read(DEMO)
    ui = _read(UI)
    section = _section(demo, "可选加演：记忆回查、来源运行与重试记录串联")

    assert "不改变“三分钟演示”及其余加演的既有步骤" in section
    assert "只在断网合成 AppTest 演练中让库存工具首次超时、同一次运行内自动重试成功" in section
    assert "不在真实演示环境制造故障" in section
    assert "deepseek-v4.1-flash" in section
    assert "先提交首轮 `2026-06-02` 华南、`C300` 的业务概览，再提交次轮 `2026-06-01` 华东销售汇总" in section
    assert "inventory_timeout" in section
    assert "4 条审计记录（成功 3、拒绝 0、失败 1、其中已确认复用 0 条）" in section
    assert "重试 1 次 · 恢复时复用结果 0 条" in section
    assert "次轮销售报告只含销售证据，不继承首轮库存" in section
    assert "首轮概览的证据标识与执行键不得出现在次轮销售报告" in section
    assert "记忆条目只作为历史来源，不进入次轮报告依据、章节或审计" in section
    assert "首轮情景摘要包含 `2026-06-02` 华南销售、C300 库存与仓库制度正文" in section
    assert "GET /agent/memories?include_inactive=true&thread_id=<当前会话>" in section
    assert "工作记忆 2 条、情景记忆 2 条" in section
    assert "GET /agent/memories/context?query=<固定示例问题>&thread_id=<当前会话>&limit=8" in section
    assert "本次示例问题未召回记忆。" in section
    assert "工作记忆区按可见层级、摘要和标签唯一选卡，找到次轮销售条目" in section
    assert (
        "来源报告：销售汇总 · 2026-06-01 · 华东 · "
        "已加载窗口第 1 条 · 其他运行；仅可回查，不代表本轮采纳"
    ) in section
    assert "情景记忆区按可见层级、摘要和标签唯一选卡，找到首轮概览条目" in section
    assert (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 2 条 · 其他运行；仅可回查，不代表本轮采纳"
    ) in section
    assert "memory-locate-" not in section
    assert "按首轮 `run_id`" not in section
    assert "不得按全局按钮次序猜，也不得预置记忆载荷" in section
    assert "不触发新提交、恢复、工具执行、模型调用或记忆写入" in section
    assert "关联工具调用：第 3 条 · 库存快照 · 成功" in section
    assert "对应报告章节：第 2 节 · 库存快照" in section
    assert "对应依据：库存 HTTP API" in section
    assert "第 1 次尝试 · 状态码 库存查询超时" in section
    assert "采纳判定：未采纳（该次调用未成功）" in section
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in section
    assert "查看重试记录" in section
    assert "双向重试关联" in section
    assert "▶ 当前定位章节" in section
    assert "确认次轮报告、工具调用链与章节焦点均无首轮库存证据、焦点、重试关联或跳转残留" in section
    assert "记忆区仍保留历史来源" in section
    assert "来源标签随当前选中更新为“当前选中/其他运行”" in section
    assert "来源标签只对当前加载窗口内同身份、同会话、归属已核且唯一可定位的运行生成" in section
    assert "只有报告归属匹配时才标“来源报告”" in section
    assert "来源运行（尚未生成报告）" in section
    assert "切换会话或身份、窗口移出、重复歧义、报告错配与跨会话来源均不得误标或保留旧定位" in section
    assert "不新增 PUT、resume、工具执行、模型调用、任务尝试或记忆写入" in section
    assert "记忆列表与预览不因导航重新请求" in section
    assert "不代表真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型采纳或同版双 job 验收" in section
    assert "tests/unit/test_memory_trace_rehearsal.py" in section
    assert "tests/unit/test_memory_source_labels.py" in section
    assert "不重复已有单点测试" in section

    assert "查看首次失败" in ui and "查看重试记录" in ui
    assert "定位来源运行" in ui and "定位对应章节" in ui
    assert "memory-locate-{tier}-{index}" in ui
    assert "MEMORY_PREVIEW_BUTTON" in ui


def test_demo_describes_sales_as_aggregate_not_order_detail_or_eval_ratio():
    demo = _read(DEMO)
    assert "销售汇总是按销售日期和地区聚合的字段" in demo
    assert "本页只给出固定查询的聚合计数与全快照订单总数" in demo
    assert "全快照共 5 笔订单" in demo
    assert "不是全快照总分母" in demo
    assert "不计算评测比率" in demo
    assert "订单数 2 笔（筛选命中 2 笔；全快照共 5 笔，不是全快照总分母）" in demo
    assert "订单数 1 笔（筛选命中 1 笔；全快照共 5 笔，不是全快照总分母）" in demo
    assert "快照分母 2 笔" not in demo
    assert "快照分母 1 笔" not in demo
    assert "匹配 2 笔 / 快照 2 笔" not in demo
    assert "2026-06-02 华南实际订单商品为 C300" in demo
    assert "销售数字是聚合结果，不是界面返回的订单明细，也不是评测比率。" in demo
    assert "B200 不属于这笔华南销售订单" in demo


def test_demo_matches_idempotency_reconcile_and_manual_resume_contract():
    demo = _read(DEMO)
    ui = _read(UI)
    assert "同一线程 + 同一 `run_id` + 同一载荷" in demo
    assert "不是“相同任务文本”" in demo
    assert "相同任务重复提交时返回同一报告" not in demo
    assert "409 thread_conflict" in demo
    assert "不同 `run_id`" in demo
    assert "不自动重新提交或恢复" in demo
    assert "手动点击“继续任务”" in demo
    assert "POST /agent/threads/{thread_id}/runs/{run_id}/resume" in demo
    assert "放弃本次提交" in demo
    assert "可能产生重复任务" in demo
    assert "已有报告（含 `report.status=incomplete`）" in demo
    assert "不重新规划或执行业务工具" in demo
    assert "_record_memory" in demo
    assert "记忆已存在时不重复写" in demo
    assert "episodic 摘要缺失" in demo and "补记一次" in demo
    assert "不是同一个原子事务" in demo and "不宣称恰好一次" in demo
    assert "`report.status=incomplete` 是已生成报告，不算 `report=null` 的未完成运行" in demo
    assert "仅只读核对，不自动重新提交或恢复。" in ui
    assert "如需继续，请手动点击“继续任务”。" in ui
    assert "放弃本次提交仅停止本地核对，不能取消服务端可能已开始的执行；" in ui


def test_demo_distinguishes_missing_report_from_incomplete_report_status():
    demo = _read(DEMO)
    ui = _read(UI)
    section = _section(demo, "重复提交、只读核对与手动继续")
    assert "核对到 `incomplete`：禁止新提交" not in demo
    assert "| `report=null` | `incomplete` |" in section
    assert "只有这种情况由用户手动点击“继续任务”恢复" in section
    assert "| `report.status=incomplete` | `report_incomplete` |" in section
    assert "不能据此手动继续" in section
    assert 'if report is None:\n            phase = "incomplete"' in ui
    assert '"incomplete": "report_incomplete"' in ui
    assert 'PENDING_REPORT_PHASES = frozenset({"completed", "partial", "denied", "report_incomplete"})' in ui


def test_demo_memory_contract_matches_api_ui_and_four_boundaries():
    demo = _read(DEMO)
    api = _read(API)
    ui = _read(UI)
    store = _read(MEMORY_STORE)
    section = _section(demo, "记忆：显式展示与服务端读取")

    assert "enable_memory: bool = True" in api
    assert 'os.environ.get("ENTERPRISE_MEMORY_DB_PATH")' in api
    assert 'Path("runs/enterprise-memory") / f"{settings.app_id}.sqlite3"' in api
    assert "Path(self.path).parent.mkdir(parents=True, exist_ok=True)" in store

    assert "`enable_memory` 默认为 `True`" in section
    assert "`ENTERPRISE_MEMORY_DB_PATH`" in section
    assert "`runs/enterprise-memory/<app_id>.sqlite3`" in section
    assert "自动创建父目录并启用 WAL" in section
    assert "创建并读写该目录及 SQLite 文件" in section
    assert "`enable_memory=False` 时不注册 `/agent/memories` 路由" in section

    assert "只有点击“加载记忆”才请求" in section
    assert "GET /agent/memories?include_inactive=true&thread_id=<当前会话>" in section
    assert "页面重绘、切换历史运行或普通交互不会自动请求" in section
    assert "任务执行中服务端读取" in section
    assert "`SessionService._memory_context`" in section
    assert "`memory.context`" in section
    assert "最多 8 条" in section
    assert "工作记忆只对应当前会话" in section
    assert "情景记忆和语义记忆仍属于当前身份的全部历史会话" in section
    assert "跨会话来源没有“定位来源运行”入口" in section

    for phrase in (
        "记忆功能未启用或不可用。",
        "工作记忆：暂无与当前会话匹配的记录",
        "情景记忆：暂无记录",
        "语义记忆：暂无记录",
        "记忆读取失败：当前角色无权查看记忆。",
        "重试读取",
        "记忆读取失败：访问令牌无效。",
        "记忆读取失败：记忆服务暂不可用。",
    ):
        assert phrase in section
    for fragment in (
        "记忆功能未启用或不可用。",
        "暂无与当前会话匹配的记录",
        "暂无记录",
        "当前角色无权查看记忆",
        "重试读取",
        "访问令牌无效",
        "记忆服务暂不可用",
    ):
        assert fragment in ui

    for boundary in ("**可列出**", "**实际选入**", "**传入规划器**", "**真实模型是否采纳**"):
        assert boundary in section
    assert "工作 1 条、情景 8 条、语义 5 条" in section
    assert "实际选入 6 条" in section
    assert "真实模型是否采纳**：未核实" in section
    assert "[EA-044 记忆上下文真实路径交接](handoff/044-memory-context.md)" in section
    assert "按“三分钟演示”第 3 步切换为制度查阅令牌" in section
    assert "PUT、resume、记忆写入计数均不增加" in section


def test_demo_separates_normal_demo_from_offline_fault_injection():
    demo = _read(DEMO)
    normal = _section(demo, "三分钟演示")
    faults = _section(demo, "正常演示与离线故障对照")
    report = _read(HISTORICAL_RELIABILITY_REPORT)

    assert "正常演示使用健康服务，不注入故障" in normal
    assert "不在真实环境制造超时、坏 JSON、权限拒绝或进程故障" in faults
    assert "不应在真实演示环境执行这类故障注入" in faults
    assert "evaluate_reliability" in faults
    assert "[V0.6.0 faults.json](../data/enterprise_agent/evaluation/v0.6.0/faults.json)" in faults
    assert (
        "[EnterpriseAgent E1/E2 可靠性开发集（enterprise-reliability-20261120）]"
        "(evaluation_runs/enterprise/enterprise-reliability-20261120/report.md)"
    ) in faults
    assert "V0.6.0 / 数据集 `enterprise-reliability-dev-v0.6.0`" in faults
    assert "归档代码短 SHA 为 `b2f2452`" in faults
    assert "历史归档" in faults
    assert "不代表当前候选提交的重跑结果" in faults
    assert "enterprise-reliability-20261120" in report
    assert "b2f2452" in report


def test_offline_synthetic_verification_commands_match_readme_and_demo():
    readme = _read(README)
    demo = _read(DEMO)
    expected_focused = _normalize_command(
        "uv run --offline --locked --extra agent pytest -q "
        "tests/unit/test_demo_docs_contract.py "
        "tests/unit/test_demo_rehearsal.py "
        "tests/unit/test_comparison_rehearsal.py "
        "tests/unit/test_breakdown_rehearsal.py "
        "tests/unit/test_memory_rehearsal.py "
        "tests/unit/test_overview_failure_rehearsal.py "
        "tests/unit/test_workbench_reconcile.py "
        "tests/unit/test_workbench_resume.py "
        "tests/unit/test_workbench_scenarios.py"
    )
    expected_non_live = _normalize_command(
        "uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'"
    )

    readme_commands = {_normalize_command(block) for block in _bash_blocks(readme)}
    demo_commands = {_normalize_command(block) for block in _bash_blocks(demo)}
    assert expected_focused in readme_commands
    assert expected_focused in demo_commands
    assert expected_non_live in readme_commands
    assert expected_non_live in demo_commands
    readme_demo = _section(readme, "EnterpriseAgent 三分钟演示")
    demo_offline = _section(demo, "断网合成验证")
    assert "/tmp/uv-cache" not in readme_demo
    assert "/tmp/uv-cache" not in demo_offline
    assert "不要求固定缓存目录" in readme_demo
    assert "不要求固定缓存目录" in demo_offline
    for path in (
        "tests/unit/test_demo_docs_contract.py",
        "tests/unit/test_demo_rehearsal.py",
        "tests/unit/test_comparison_rehearsal.py",
        "tests/unit/test_breakdown_rehearsal.py",
        "tests/unit/test_memory_rehearsal.py",
        "tests/unit/test_overview_failure_rehearsal.py",
        "tests/unit/test_workbench_reconcile.py",
        "tests/unit/test_workbench_resume.py",
        "tests/unit/test_workbench_scenarios.py",
    ):
        assert (ROOT / path).exists()
        assert path in readme
        assert path in demo
    assert "以只读方式解析" in demo_offline
    assert "空白查阅身份与已有本人会话两种条件" in demo_offline
    assert "脱敏的预期/实际对照" in demo_offline
    assert "不包含令牌、UUID 或长哈希" in demo_offline
    assert "不当作浏览器、真实服务或时长实测" in demo_offline
    assert "tests/unit/test_breakdown_rehearsal.py" in demo
    assert "tests/unit/test_comparison_rehearsal.py" in demo
    assert "tests/unit/test_memory_rehearsal.py" in demo
    assert "tests/unit/test_overview_failure_rehearsal.py" in demo
    assert "RAG_RUN_LIVE=1" not in demo
    assert "skip 不计为通过" in readme
    assert "skip 不计为通过" in demo


def test_demo_describes_memory_source_sku_scope_boundaries():
    demo = _read(DEMO)
    section = _section(demo, "记忆来源商品范围（EA-081）")
    assert "库存查询商品：<白名单 SKU> · 仅表示请求范围，不代表销售归属或取数成功" in section
    assert "只取当前已核运行的结构化任务字段" in section
    assert "不回显原始问题、未知 SKU 或载荷" in section
    assert "单独销售、制度任务不显示该提示" in section
    assert "不代表销售归属或取数成功" in section
    assert "尚未生成报告或库存失败时不因此声称库存已核" in section
    assert "报告错配、重复歧义、跨会话来源、切换会话或身份时不显示或清除旧提示" in section
    assert "停在 B200 后点击一次“加载记忆”" in section
    assert "从情景记忆定位回 C300，再从工作记忆返回 B200" in section
    assert "每次定位只发出 3 次只读 GET，不重复加载记忆" in section
    assert "tests/unit/test_memory_sku_scope.py" in section
    assert "不代表真实浏览器、真实库存服务或真实模型" in section
    ui = _read(UI)
    assert "_memory_source_sku" in ui
    assert "库存查询商品：{sku} · 仅表示请求范围，不代表销售归属或取数成功" in ui


def test_demo_describes_memory_report_status_boundaries():
    demo = _read(DEMO)
    section = _section(demo, "记忆来源报告状态（EA-082）")
    assert (
        "来源报告状态：<已完成/已取得部分结果/未取得有效结果/当前角色无权执行/状态未知> · "
        "仅描述来源报告，不代表库存状态已确认或本轮采纳"
    ) in section
    assert "只复用既有报告状态映射与明确 `missing_tools` 白名单" in section
    assert "不读取自由文本" in section
    assert "部分报告仅在明确缺项时追加 `（缺少依据：<白名单工具中文名>）`" in section
    assert "未知工具只显示“未知工具”，不回显原始值" in section
    assert "无报告保留“来源运行（尚未生成报告）”原提示" in section
    assert "报告错配、重复歧义、跨会话来源、切换会话或身份时不显示或清除旧提示" in section
    assert "报告已完成不等同于库存已核或本轮采纳" in section
    assert "部分报告不继承旧库存、阈值、依据、焦点或口径提示" in section
    assert "历史记忆可保留" in section
    assert "同一线程、日期、区域与 C300 先完成一次概览" in section
    assert "再让库存持续超时完成第二次概览" in section
    assert "从部分报告回查完整报告，再返回部分报告" in section
    assert "每次定位只发出 3 次只读 GET" in section
    assert "tests/unit/test_memory_report_status.py" in section
    assert "不代表真实浏览器、真实库存服务或真实模型" in section
    ui = _read(UI)
    assert "_memory_source_report_status" in ui
    assert "来源报告状态：{state} · 仅描述来源报告，不代表库存状态已确认或本轮采纳" in ui


def test_demo_describes_requery_comparison_after_recovery():
    demo = _read(DEMO)
    section = _section(demo, "库存恢复后重新比较（EA-083）")
    assert "首轮 `2026-06-01` 华南销售汇总（1 单 3 件 ¥300.00）" in section
    assert "次轮 `2026-06-02` 华南 C300 业务概览在库存持续超时下生成部分报告" in section
    assert "失败审计记录两次 `inventory_timeout`" in section
    assert "失败审计记录两次 `inventory_timeout`（均为 failed，无成功库存依据）" in section
    assert "与首轮比较拒算" in section
    assert "第三轮以相同业务参数（`2026-06-02` 华南 C300）重新提交" in section
    assert "生成独立运行与独立证据/执行标识" in section
    assert "第三轮前快照前两份报告，第三轮后与回查后逐份核对未被改写" in section
    assert "第三轮有库存证据，与首轮可比：按日期差额 0 笔、+3 件、+180 元" in section
    assert "比较仅按同地区日销售汇总（不按 SKU），不归因于 C300" in section
    assert "原部分报告仍不可比" in section
    assert "旧比较差额与当前库存依据清除，失败审计与部分状态保留" in section
    assert "当前比较选择保持不变，点击部分卡前首轮仍选中且 0 笔、+3 件、+180 元差额可见" in section
    assert "历史记忆面板仍显示第三轮完整来源卡" in section
    assert "每次记忆定位只发出 3 次只读 GET，不重复加载记忆" in section
    assert "只有业务提交产生执行增量" in section
    assert "tests/unit/test_requery_comparison.py" in section
    assert "不代表真实浏览器、真实库存服务或真实模型" in section
    assert (ROOT / "tests/unit/test_requery_comparison.py").exists()


def test_demo_describes_comparison_source_navigation():
    demo = _read(DEMO)
    ui = _read(UI)
    section = _section(demo, "比较来源导航（EA-095）")

    assert "查看前日销售依据" in section
    assert "查看后日销售依据" in section
    assert "同身份、同线程、已加载且唯一的运行记录" in section
    assert "严格销售证据绑定" in section
    assert "不按列表顺序或相同调用序号猜测" in section
    assert "原比较双方" in section
    assert "同金额同位置下证据 ID 与引用同步换绑也会安全失效" in section
    assert "同日同前缀记录在比较下拉中以当前窗口序位区分" in section
    assert "选中值仍绑定具体运行而非序位" in section
    assert "原比较选择已清除，未自动重算或提交" in section
    assert "部分报告、报告/任务错配、重复证据或重复调用绑定不显示入口" in section
    assert "不跳到相邻记录，也不残留旧依据焦点" in section
    assert "tests/unit/test_comparison_source_navigation.py" in section
    assert "查看前日销售依据" in ui
    assert "查看后日销售依据" in ui
    assert (ROOT / "tests/unit/test_comparison_source_navigation.py").exists()


def test_demo_describes_comparison_memory_replay():
    demo = _read(DEMO)
    section = _section(demo, "比较—记忆—失败报告联动回查（EA-096）")

    assert "首轮 `2026-06-01` 华南销售汇总" in section
    assert "次轮 `2026-06-02` 华南 C300 业务概览在库存持续超时下生成部分报告" in section
    assert "第三轮同范围重新提交成功" in section
    assert "加载记忆并建立有效比较" in section
    assert "点击“加载记忆”一次（只读 `GET /agent/memories`）" in section
    assert "订单笔数 0 笔 · 件数 +3 件 · 金额 ¥180.00" in section
    assert "查看前日销售依据" in section
    assert "查看单次调用依据" in section
    assert "章节焦点落在“销售汇总”" in section
    assert "2026-06-01 华南：1 笔订单，共 3 件，销售额 ¥300.00。" in section
    assert "来源报告状态：已取得部分结果（缺少依据：库存快照）" in section
    assert "库存查询商品：C300" in section
    assert "已加载窗口第 2 条 · 其他运行" in section
    assert "定位来源运行" in section
    assert "库存服务超时，未取得有效结果" in section
    assert "缺少依据：库存快照" in section
    assert "无库存快照、无“安全库存对比”" in section
    assert "旧差额与旧定位焦点均不显示" in section
    assert "已定位当前记录中的后日销售依据；比较选择保持不变，未重算或提交。" in section
    assert "已切换到后日销售记录并定位对应销售依据；原比较选择已清除，未自动重算或提交。" in section
    assert "不误跳同日失败记录" in section
    assert "3 次只读 GET" in section
    assert "不新增 PUT/POST、恢复或记忆写入" in section
    assert "三份报告深快照与记忆 API 内容在回查前后保持一致" in section
    assert "测试取证直连请求不计入界面请求日志" in section
    assert "不代表真实浏览器布局/滚动、真实库存服务、真实模型或真实网络超时" in section
    assert "未运行公开集或 holdout" in section
    assert "tests/unit/test_comparison_memory_replay.py" in section
    assert (ROOT / "tests/unit/test_comparison_memory_replay.py").exists()


def test_demo_describes_inventory_requery_guidance():
    demo = _read(DEMO)
    ui = _read(UI)
    section = _section(demo, "库存缺项只读重查提示（EA-097）")

    assert "分析员同会话已选且唯一绑定的业务概览部分报告" in section
    assert "库存为唯一缺项" in section
    assert "审计中恰有两条同组库存调用（执行键与调用 ID 一致且非空）" in section
    assert "按序为第 1、2 次尝试且均为 `failed` + `inventory_timeout`（非复用、无关联证据）" in section
    assert "停止原因与重试计数一致（`stop_reason` 为 `missing_evidence`、`retries` 为 1、`reused_results` 为 0）" in section
    assert "报告中无任何库存证据" in section
    assert "章节与依据绑定无库存冲突" in section
    assert "报告未生成/已完成/拒绝/错绑" in section
    assert "任务含未知字段、单次/重复/乱序/异组/复用/畸形审计、停止原因或重试计数矛盾、成功库存证据或库存章节冲突、角色受限时均不显示" in section
    assert "至少一次" not in section
    assert "原任务白名单日期、区域与商品说明销售筛选" in section
    assert "独立商品快照范围" in section
    assert "先核对本会话已有记录避免重复" in section
    assert "手动核对“分析任务”表单并点击“生成报告”新建运行，旧报告保留" in section
    assert "不回显问题、运行/证据标识、原始参数或状态码" in section
    assert "不自动填表、提交或恢复" in section
    assert "不代表库存服务已恢复或发生故障、表单已回填或已有后续成功运行" in section
    assert "修改表单或回查历史不串范围" in section
    assert "选成功报告时提示消失，切回部分报告只解释该次运行" in section
    assert "tests/unit/test_inventory_requery_guidance.py" in section
    assert "不代表真实浏览器、真实库存服务或真实模型" in section
    assert "库存缺项只读重查提示" in ui
    assert "INVENTORY_REQUERY_NOTICE_TEMPLATE" in ui
    assert (ROOT / "tests/unit/test_inventory_requery_guidance.py").exists()


def test_demo_describes_same_scope_history_hint():
    demo = _read(DEMO)
    ui = _read(UI)
    section = _section(demo, "同范围历史记录只读提示（EA-098）")

    assert "仅分析员" in section
    assert "“库存缺项只读重查提示（EA-097）”可见时" in section
    assert "原报告判断与 EA-097 提示不变" in section
    assert "同会话已加载窗口（最近 25 条运行记录）" in section
    assert "排除当前记录自身" in section
    assert "严格同业务概览、同销售日期、同区域、同商品" in section
    assert "不按问题文本匹配" in section
    assert "窗口内 `run_id` 唯一且报告 `task_id` 与 `run_id` 一致" in section
    assert "明确带时区且按 UTC 比较严格晚于当前记录" in section
    assert "缺失、无时区、同刻或更早均不计入" in section
    assert "报告已完成且无缺项（`status` 为 `completed`、`missing_tools` 为空）" in section
    assert "销售与库存证据各自通过既有严格契约、内容摘要、唯一绑定与参数范围校验" in section
    assert "销售为唯一 `sql` 证据且参数日期/区域与任务一致" in section
    assert "库存为唯一 `api` 证据且商品与任务一致" in section
    assert "只展示可核实条数并引导从“会话记录”中逐条核对" in section
    assert "零条不追加提示" in section
    assert "不推断窗口外" in section
    assert "仅表示范围相同，不证明问题相同、存在重试关系、旧报告已补齐或服务已恢复" in section
    assert "不泄露运行/证据标识、问题文本、原始值或任务参数" in section
    assert "不加操作控件、不自动跳转、不发起请求、不写入状态" in section
    assert "三轮离线合成 AppTest" in section
    assert "回看第二轮可见“另有 1 条”，第三轮无提示" in section
    assert "不新增 PUT/POST/恢复或状态写入" in section
    assert "覆盖多条、缺失或同刻或更早时间、时区换算、跨范围、错绑、证据冲突、受限角色、切会话与窗口移出" in section
    assert "tests/unit/test_same_scope_history.py" in section
    assert "不代表真实浏览器、真实库存服务或真实模型" in section
    assert "SAME_SCOPE_HISTORY_NOTICE_TEMPLATE" in ui
    assert "同范围记录提示" in ui
    assert (ROOT / "tests/unit/test_same_scope_history.py").exists()


def test_demo_describes_same_scope_position_guidance():
    demo = _read(DEMO)
    ui = _read(UI)
    section = _section(demo, "同范围历史位置指引（EA-100）")

    assert "同范围历史记录只读提示（EA-098）”可见时" in section
    assert "同一提示末尾追加只读位置指引" in section
    assert "原计数、严格判定与边界不变" in section
    assert "同一次筛选" in section
    assert "每候选一次解析" in section
    assert "不二次遍历核验" in section
    assert "不缓存位置" in section
    assert "自上而下从 1 起" in section
    assert "当前未筛选列表的实际选项顺序为准" in section
    assert "包含当前记录与不合格选项占位" in section
    assert "不按开始时间重排" in section
    assert "刷新、重排或窗口变动后可能改变" in section
    assert "需打开对应记录核对" in section
    assert "不代表问题相同或服务已恢复" in section
    assert "无法核实选项映射" in section
    assert "只隐藏位置指引，保留原计数提示" in section
    assert "零条仍不追加" in section
    assert "不显示问题、运行/证据标识与原始参数" in section
    assert "不加控件、跳转、请求或状态写入" in section
    assert "三轮回看" in section
    assert "多个非连续匹配" in section
    assert "刷新重排或窗口移出" in section
    assert "切会话、受限角色、零条隐藏与无副作用" in section
    assert "满窗 25 条校验序号与计数、每合格候选 1 次解析" in section
    assert "tests/unit/test_same_scope_history.py" in section
    assert "不代表真实浏览器、真实库存服务或真实模型" in section
    assert "SAME_SCOPE_HISTORY_POSITION_TEMPLATE" in ui
    assert "位置指引" in ui


def test_demo_describes_inventory_snapshot_comparison():
    demo = _read(DEMO)
    section = _section(demo, "同快照跨商品库存只读对照（EA-101）")
    ui = _read(UI)

    assert "分析员选中同会话已加载窗口内一条已完成业务概览" in section
    assert "同销售日期与区域" in section
    assert "不同白名单 SKU" in section
    assert "同一固定库存快照" in section
    assert "唯一绑定" in section
    assert "沿用 EA-099 的单份报告一次解析" in section
    assert "销售汇总必须一致" in section
    assert "不相加、不归因到商品" in section
    assert "带符号差额" in section
    assert "未筛选“会话记录”列表来源序号" in section
    assert "同 SKU 同值重复记录合并为一行并并列来源序号" in section
    assert "提示需核对" in section
    assert "不任取最新记录" in section
    assert "不足两个可信商品时不展示表格" in section
    assert "独立固定快照" in section
    assert "不推断趋势、采购量或盘点差异" in section
    assert "不新增请求、写入、控件或权限" in section
    assert "B200 可用 5、安全库存 8、差额 -3" in section
    assert "C300 可用 10、安全库存 9、差额 +1" in section
    assert "6 件、¥480.00，不翻倍" in section
    assert "重复合并、销售与库存冲突、跨范围、失败缺项、错绑、摘要异常" in section
    assert "受限角色、切会话、窗口移出与无额外请求写入" in section
    assert "保留销售比较、EA-098F 至 EA-100 与 EA-096F2 回归" in section
    assert "tests/unit/test_inventory_snapshot_comparison.py" in section
    assert "不代表真实浏览器、真实库存服务或真实模型" in section
    assert "INVENTORY_COMPARISON_TITLE" in ui
    assert "INVENTORY_COMPARISON_CONFLICT_WARNING" in ui
    assert "同快照跨商品库存只读对照" in ui


def test_demo_describes_inventory_conflict_sources():
    demo = _read(DEMO)
    section = _section(demo, "同快照跨商品库存冲突只读溯源（EA-102）")
    ui = _read(UI)

    assert "保留原总警告与禁出表规则" in section
    assert "同一轮核验一次性收集销售与各白名单商品库存的全部冲突" in section
    assert "同销售日期与区域、白名单 SKU" in section
    assert "坏摘要、错绑、缺项、非白名单商品" in section
    assert "当前不合格或映射不可信窗口不参与、不显示" in section
    assert "销售只比较订单数、件数、销售额" in section
    assert "库存逐白名单 SKU 比较在库、预留、安全库存" in section
    assert "不能只比较可用量" in section
    assert "在库与预留同增而可用量相等仍判为冲突" in section
    assert "按同值归组列出本轮未筛选“会话记录”来源序号" in section
    assert "组间不指定谁正确" in section
    assert "不展示冲突数值、原文、内部标识或参数，不推荐采购" in section
    assert "冲突解除后恢复原对照表，受限角色不显示" in section
    assert "沿用 EA-099/EA-101 单份报告一次解析" in section
    assert "不新增请求、写入、控件、跨刷新缓存或权限/后端变更" in section
    assert "销售单独、库存单独（在库与预留同增而可用量相等）、两类并发" in section
    assert "同值重复加第三份异值、跨范围与坏摘要干扰" in section
    assert "实际选项重排、切会话、窗口移出、受限角色与冲突解除恢复表格" in section
    assert "并核只读与解析次数" in section
    assert "保留 101F 与历史、销售回归" in section
    assert "tests/unit/test_inventory_snapshot_comparison.py" in section
    assert "不代表真实浏览器、真实库存服务或真实模型" in section
    assert "INVENTORY_CONFLICT_TRACE_TITLE" in ui
    assert "INVENTORY_CONFLICT_SALES_LINE_TEMPLATE" in ui
    assert "INVENTORY_CONFLICT_SKU_LINE_TEMPLATE" in ui
    assert "冲突只读溯源" in ui


def test_demo_describes_inventory_scope_coverage():
    demo = _read(DEMO)
    section = _section(demo, "同快照跨商品库存核验范围说明（EA-103）")
    ui = _read(UI)

    assert "当前已加载窗口" in section
    assert "任务范围白名单完整且唯一绑定" in section
    assert "按 SKU 去重" in section
    assert "未查商品、错绑记录" in section
    assert "窗口外或跨范围记录不计入分母" in section
    assert "当前通过原严格校验、来源映射有效且存在至少两个范围内商品" in section
    assert "有可信报告的商品数与范围内商品总数" in section
    assert "未通过核验记录的商品与未筛选“会话记录”列表位置" in section
    assert "本轮未筛选会话记录列表，从 1 起" in section
    assert "避免误作对照表内行号" in section
    assert "未纳入不等于零库存" in section
    assert "同一 SKU 有好坏两份记录仍只计一种商品" in section
    assert "不因另有未通过记录判为整种商品缺失" in section
    assert "仅一项可信时不出表，只说明核验不足" in section
    assert "冲突优先" in section
    assert "不把冲突计作已确认结果" in section
    assert "不披露问题文本、运行/证据标识、原始参数或无效证据数值" in section
    assert "不重复解析、不缓存、不新增请求、写入、控件或权限" in section
    assert "A100 缺项" in section
    assert "B200/C300 可信的 2/3" in section
    assert "销售保留、库存持续超时、无库存成功证据或章节的缺项报告" in section
    assert "矛盾缺项报告反例" in section
    assert "后续 A100 成功变 3/3 但旧缺项未被改写" in section
    assert "坏摘要、单项可信、重复、错绑/跨范围、冲突、移出、切会话与受限身份" in section
    assert "核对选项、只读与解析次数" in section
    assert "保留 EA-101F/102、历史与销售回归" in section
    assert "tests/unit/test_inventory_snapshot_comparison.py" in section
    assert "不代表真实浏览器、真实库存服务或真实模型" in section
    assert "INVENTORY_SCOPE_COVERAGE_TEMPLATE" in ui
    assert "INVENTORY_SCOPE_INSUFFICIENT_TEMPLATE" in ui
    assert "核验范围说明" in ui


def test_demo_describes_inventory_coverage_replay():
    demo = _read(DEMO)
    section = _section(demo, "库存覆盖失败重查完整演练（EA-104）")

    assert "同一分析员、同一会话" in section
    assert "不预置报告，不直接注入报告或替换待验计算" in section
    assert "2026-06-02 华南 B200 成功概览、C300 成功概览" in section
    assert "A100 库存连续两次超时（`inventory_timeout`）的部分概览" in section
    assert "四轮均为独立运行（4 次 PUT、0 次恢复）" in section
    assert "唯一销售与库存证据、内容摘要与唯一调用绑定" in section
    assert "1 笔订单、6 件、¥480.00，不相加" in section
    assert "两次同组库存失败尝试（第 1、2 次，`inventory_timeout`、无证据、非复用）" in section
    assert "停止原因为 `missing_evidence`、重试 1、复用 0" in section
    assert "旧缺项报告在后续成功只新增记录、不被改写" in section
    assert "第三轮回选可信概览核验范围为 2/3" in section
    assert "第四轮成功概览核验 3/3，旧 A100 缺项位置仍在" in section
    assert "B200 可用 5/安全库存 8/差额 -3" in section
    assert "C300 可用 10/安全库存 9/差额 +1" in section
    assert "A100 可用 13/安全库存 10/差额 +3" in section
    assert "均按固定种子独立断言" in section
    assert "从可见情景记忆定位旧 A100 缺项报告" in section
    assert "卡片无库存成功证据、来源报告状态为部分结果" in section
    assert "报告无库存证据或库存章节" in section
    assert "只读重查提示准确指向 A100 范围" in section
    assert "同范围记录提示按实际选项位置指向后一次同范围 A100 成功记录" in section
    assert "再从“会话记录”选中该成功记录复核完整三商品对照表与旧缺项位置" in section
    assert "每次界面操作仅发出会话、会话列表、运行列表 3 次只读 GET" in section
    assert "仅显式“加载记忆”额外一次只读 `GET /agent/memories`" in section
    assert "无 PUT/POST、恢复、业务请求或记忆写入" in section
    assert "四份报告深快照、记忆 API 与规划器/工具/尝试/运行计数不变" in section
    assert "测试取证直连请求与界面读取分开记录，不计入界面请求日志" in section
    assert "不代表真实浏览器布局/滚动、真实库存服务、真实模型或真实网络超时" in section
    assert "tests/unit/test_inventory_coverage_replay.py" in section


def test_demo_describes_inventory_scope_failure_reasons():
    demo = _read(DEMO)
    section = _section(demo, "核验范围未通过记录逐条只读原因（EA-105）")
    ui = _read(UI)

    assert "在 EA-103 的核验范围说明区域内为每条“未通过核验的记录”补充逐条只读原因" in section
    assert "保留原计数、来源位置、冲突优先与禁出表规则" in section
    assert "不改 canonical E2 业务语义、评分与历史归档" in section
    assert "不新增请求、写入、控件、缓存、权限或后端改动" in section
    assert "原因判定复用既有同次判定、不额外解析证据" in section
    assert "按 `agents/sessions.py` 的 missing 与 present 互斥语义排除矛盾报告" in section
    assert "仅在无矛盾的部分报告中，EA-097F 严格条件确认该次库存恰有同组第 1、2 次 `inventory_timeout` 失败" in section
    assert "严格双超时：非复用、无库存证据、无库存章节且停止原因/重试计数一致" in section
    assert "非复用、无库存证据、无库存章节且停止原因/重试计数一致" in section
    assert "“该次库存连续超时”" in section
    assert "其余部分报告标“结果不完整”" in section
    assert "状态为已完成但未通过原严格校验（如内容摘要不符）标“完整报告依据未通过核验”" in section
    assert "声明缺项却有对应成功审计/证据或章节、部分结果却 `stop_reason=done`、已完成却声明缺失工具或停止原因为 `missing_evidence` 等明确矛盾" in section
    assert "含声明缺库存却有非 api 来源携带库存 endpoint 或 on_hand 等库存字段" in section
    assert "或状态不明/报告结构不合法（含 evidence.source_type 为列表或成功审计 tool 为字典等内层类型异常），均优先保守标“待核对”" in section
    assert "合法缺其他工具（如缺销售但保留库存证据）不判矛盾" in section
    assert "显示只用四种白名单短语" in section
    assert "“结果不完整”“完整报告依据未通过核验”“待核对”" in section
    assert "白名单 SKU 与实际“会话记录”列表序号" in section
    assert "不显示问题、运行/证据标识、原始错误、工具名、原始请求或无效数值" in section
    assert "内部标识与原始请求不回显" in section
    assert "`SKU（第 N 条：原因）`" in section
    assert "同一 SKU 多条记录可并列不同原因" in section
    assert "重排按实际选项位置更新、移出后记录与原因一并消失" in section
    assert "单项可信时仍不出对照表、只说明核验不足" in section
    assert "冲突优先时仍不输出对照表与核验范围说明（含原因）" in section
    assert "切会话按新窗口重算，受限角色不显示" in section
    assert "回看与原因判定不发起请求或写入、不修改报告、记忆或计数" in section
    assert "沿用单份报告一次解析，不重复解析、不新增缓存或控件" in section
    assert "EA-105F 退修补充：声明缺项却保留对应成功审计/证据/章节反例、真实缺销售但保留库存成功、部分结果却停止原因为 done、已完成却停止原因为 missing_evidence 等静态矛盾用例" in section
    assert "EA-105F2 退修补充：内层 evidence.source_type 为列表、成功审计 tool 为字典、声明缺库存却有非 api 来源携带库存 endpoint 或 on_hand 等库存字段的待核对反例，以及同窗正常记录可用、无异常、无原值泄漏校验" in section
    assert "单项、冲突与受限角色拆为独立 AppTest，重排移出与切会话只用原 fake 并核对切换前后选项、选中项与对应 runs GET" in section
    assert "坏摘要、单次超时、矛盾证据、同 SKU 多条原因不同、重排移出、单项可信、冲突优先、切会话、受限角色" in section
    assert "EA-104 四轮演练在 2/3 与 3/3 均准确保留旧 A100 的“该次库存连续超时”历史原因" in section
    assert "保留 EA-103F、EA-097F、EA-104、历史与销售回归" in section
    assert "不代表真实浏览器、真实模型或真实库存服务" in section
    assert "不推断故障、不建议自动重试，也不代表当前缺货或服务状态" in section
    assert "未运行公开集或 holdout" in section
    assert "tests/unit/test_inventory_snapshot_comparison.py" in section
    assert "tests/unit/test_inventory_coverage_replay.py" in section
    assert "INVENTORY_SCOPE_RECORD_TEMPLATE" in ui
    assert "INVENTORY_SCOPE_REASON_TIMEOUT" in ui
    assert "INVENTORY_SCOPE_REASON_INCOMPLETE" in ui
    assert "INVENTORY_SCOPE_REASON_UNVERIFIED" in ui
    assert "INVENTORY_SCOPE_REASON_REVIEW" in ui
    assert "_inventory_scope_failure_reason" in ui


def test_demo_describes_inventory_threshold_brief():
    demo = _read(DEMO)
    section = _section(demo, "低于安全库存只读归纳（EA-107）")
    ui = _read(UI)

    assert "在分析员的 ready 库存对照表旁追加一条带核验范围的只读归纳" in section
    assert "复用同次已核验去重商品与整数差额，不解析格式化文案、不重复查证" in section
    assert "不新增请求、控件、写入、缓存、权限或后端变更" in section
    assert "冲突、核验不足、不可用及受限角色不展示" in section
    assert "固定按白名单商品顺序列出低于项 SKU、带符号整数差额与原“会话记录”来源序号" in section
    assert "同 SKU 重复快照并列来源序号" in section
    assert "并报低于项数/已核验商品数" in section
    assert "等于安全库存单独辨别、不计入低于" in section
    assert "无低于项仅限已核验范围" in section
    assert "未核验商品不参与本归纳、不推断其达标" in section
    assert "不合计不同商品缺口、不按区域或销售归因、不提供采购数量，也不暗示实时缺货" in section
    assert "本归纳只读，不发起请求或修改记录" in section
    assert "B200 差额 -3" in section
    assert "核验范围从 2/3 到 3/3 时低于项为 1/2 到 1/3" in section
    assert "旧 A100 超时记录不重复计数" in section
    assert "等于、无低于且有缺证、多项低于、重复快照、冲突、切换与重排移出、受限角色、标识不泄漏、只读与解析次数" in section
    assert "保留 EA-106 解析次数、EA-105F2 与销售回归" in section
    assert "tests/unit/test_inventory_threshold_brief.py" in section
    assert "不代表真实浏览器、真实库存服务或真实模型" in section
    assert "未运行公开集或 holdout" in section
    assert "INVENTORY_THRESHOLD_BRIEF_TEMPLATE" in ui
    assert "INVENTORY_THRESHOLD_BRIEF_BOUNDARY_CAPTION" in ui
    assert "_inventory_threshold_brief_lines" in ui
    assert "threshold_brief" in ui


def test_demo_describes_threshold_evidence_replay():
    demo = _read(DEMO)
    section = _section(demo, "阈值依据回查与旧记忆回退演练（EA-108）")

    assert "在 EA-104 的四轮离线合成场景之后" in section
    assert "低于安全库存归纳" in section
    assert "B200 的实际来源序号" in section
    assert "按“会话记录”未筛选下拉列表的第 N 个选项位置选中对应记录" in section
    assert "不按预知运行 ID、短标识或标签猜测" in section
    assert "独立核对任务商品为 B200、报告已完成且唯一绑定同一运行" in section
    assert "定位对应调用" in section
    assert "对应报告章节：第 2 节 · 库存快照" in section
    assert "对应依据：库存 HTTP API" in section
    assert "数据快照 qh-2026-06-v1" in section
    assert "定位对应章节" in section
    assert "▶ 当前定位章节" in section
    assert "在库 7 − 预留 2 = 可用量 5，5 − 安全库存 8 = 差额 -3" in section
    assert "排除销售依据" in section
    assert "A100、C300 同名“库存快照”局部依据" in section
    assert "不提供采购数量、不预测缺货、不暗示实时缺货、不发起业务操作" in section
    assert "从可见“情景记忆”中旧 A100 超时记录卡片点击“定位来源运行”" in section
    assert "记忆面板仍保留历史 B200 卡" in section
    assert "当前报告切回 A100 部分结果" in section
    assert "旧 B200 的章节焦点、调用选择、库存依据与低于安全库存归纳都不残留在当前报告" in section
    assert "两次 `inventory_timeout` 失败审计" in section
    assert "共 4 条审计记录、成功 2、拒绝 0、失败 2、其中已确认复用 0 条" in section
    assert "4 遍渲染 × 3 条只读 GET" in section
    assert "= 12 条 GET" in section
    assert "逐步为 3/3/3/3" in section
    assert "6 遍渲染 × 3 条只读 GET" in section
    assert "= 18 条 GET" in section
    assert "EA-108 旧版分母为 6 遍渲染 × 3 条只读 GET = 18 条 GET" in section
    assert "一次性回调意图" in section
    assert "不直接沿用旧索引" in section
    assert "意图只消费一次，不保存原始报告、凭据或问题" in section
    assert "换版失效、切换与同 ID 跨报告反例" in section
    assert "全程仅首次显式“加载记忆”1 次" in section
    assert "无 PUT/POST、无恢复或业务写入" in section
    assert "测试直读取证直连进程内客户端，不计入界面请求日志" in section
    assert "保留 EA-107F/104、记忆与调用定位回归" in section
    assert "不代表真实浏览器布局/滚动、真实库存服务、真实模型或真实网络超时" in section
    assert "未运行公开集或 holdout" in section
    assert "tests/unit/test_inventory_coverage_replay.py" in section
    assert (ROOT / "tests/unit/test_inventory_coverage_replay.py").exists()


def test_demo_describes_source_read_binding():
    demo = _read(DEMO)
    section = _section(demo, "原文回查点击绑定一致性（EA-110）")
    ui = _read(UI)

    assert "一次性点击意图" in section
    assert "source-{key_prefix}" in section
    assert "不把原文、令牌或真实标识写进键或新增缓存" in section
    assert "身份、会话、运行、展示位置" in section
    assert "文档定位与证据指纹" in section
    assert "恰好一次 `GET /agent/sources/...`" in section
    assert "普通刷新不自动读取" in section
    assert "报告章节区与调用区、重复展示" in section
    assert "同 ID 换版、重排、移出、切换身份/会话、缺定位时失效" in section
    assert "不请求任一原文、不展示旧内容、不自动重试" in section
    assert "403 或超时仍只显示本地失败提示且不自动重试" in section
    assert "不影响 EA-109 四步 12 条 GET 与两轮 48 次基线" in section
    assert "tests/unit/test_source_read_binding.py" in section
    assert (ROOT / "tests/unit/test_source_read_binding.py").exists()
    assert "不代表真实浏览器、真实模型、真实服务或真实网络" in section
    assert "未运行公开集或 holdout" in section
    assert "_source_read_binding" in ui
    assert "_queue_source_read" in ui
    assert "SOURCE_READ_INVALIDATED_MESSAGE" in ui


def test_demo_describes_source_response_consistency():
    demo = _read(DEMO)
    section = _section(demo, "原文响应一致性核对（EA-111 / EA-111F）")
    ui = _read(UI)

    assert "document_id" in section
    assert "version_id" in section
    assert "unit_id" in section
    assert "SourceView.text_sha256" in section
    assert "完整单元文本口径" in section
    assert "不使用检索片段 `content_hash` 代替完整单元摘要" in section
    assert "三项定位均须可解析为 UUID 并按 UUID 值相等" in section
    assert "保留合法大小写表示" in section
    assert "同值非法字符串同样拒绝" in section
    assert "中文多行原文" in section
    assert "缺少关键字段、字段类型异常、三项定位任一不一致、定位非 UUID 或同值非法字符串、摘要不符或正文变动" in section
    assert "不显示原文或任何内部值" in section
    assert "无法核对，未显示原文" in section
    assert "不回退到旧内容、不重试、不新增请求" in section
    assert "孤立代理码位" in section
    assert "无法按严格 UTF-8 编码" in section
    assert "不做字符替换、不泄漏原文或堆栈、不重试" in section
    assert "章节区、调用区与重复展示位置各自独立核对" in section
    assert "失效点击仍为 0 次原文 GET" in section
    assert "显式点击恰好 1 次" in section
    assert "普通刷新不重取" in section
    assert "403/404 与超时仍只显示本地失败提示且不自动重试" in section
    assert "不影响 EA-109 四步 12 条 GET 与两轮 48 次基线" in section
    assert "不是来源真实性验证" in section
    assert "未改后端、权限或共享契约" in section
    assert "tests/unit/test_source_response_consistency.py" in section
    assert "真实 `SourceView` 构造与 JSON 序列化成功响应" in section
    assert "不同合法 UUID 错配与同值非法字符串反例" in section
    assert (ROOT / "tests/unit/test_source_response_consistency.py").exists()
    assert "不代表真实浏览器、真实模型、真实服务或真实网络" in section
    assert "未运行公开集或 holdout" in section
    assert "_verified_source_text" in ui
    assert "SOURCE_RESPONSE_UNVERIFIED_MESSAGE" in ui
    assert "text_hash" in ui
    assert "UnicodeEncodeError" in ui


def test_demo_describes_policy_excerpt_alignment():
    demo = _read(DEMO)
    section = _section(demo, "引用片段定位对齐（EA-112）")
    three_minute = _section(demo, "三分钟演示")
    ui = _read(UI)

    assert "零基左闭右开" in section
    assert "[locator.start, locator.end)" in section
    assert "拒绝 bool、非整数、负数、越界、倒置或空区间" in section
    assert "逐字相等" in section
    assert "text_hash(document.content)" in section
    assert "不使用完整单元摘要代替片段摘要" in section
    assert "不通过全文搜索猜测位置" in section
    assert "换算为可读第 start+1–end 个字符" in section
    assert "不代表来源真实性或业务结论已获支持" in section
    assert "只提示无法定位引用，不另显可疑片段" in section
    assert "单元核对失败仍不显示原文或片段" in section
    assert "同句重复仅按指定区间切片核对" in section
    assert "重复展示、切换与刷新不残留上次片段" in section
    assert "恰好 1 次 `GET /agent/sources/...`" in section
    assert "失效点击 0 次" in section
    assert "EA-109 四步 12 条 GET 与两轮 48 次基线" in section
    assert "tests/unit/test_policy_excerpt_alignment.py" in section
    assert (ROOT / "tests/unit/test_policy_excerpt_alignment.py").exists()
    assert "真实 `Evidence` / `SourceView` 契约" in section
    assert "不代表真实浏览器、真实模型、真实服务或真实网络" in section
    assert "未运行公开集或 holdout" in section
    assert "_verified_source_excerpt" in ui
    assert "SOURCE_EXCERPT_UNAVAILABLE_MESSAGE" in ui
    assert "SOURCE_EXCERPT_VERIFIED_NOTE" in ui

    assert "零基左闭右开字符区间" in three_minute
    assert "不代表来源真实性或业务结论已获支持" in three_minute
