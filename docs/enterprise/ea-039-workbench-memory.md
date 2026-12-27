# EA-039F 工作台只读记忆退修交接

> 分支：`sol/ea-039f-workbench-memory`
> 基线：`900fce0`（EA-038F；父链 `900fce0` ← `b94def1` ← `c412345`）
> 继承候选：`ff2fd68`（EA-039 工作台记忆首轮交付）
> 日期：2026-12-27
> 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory.py` 与本文件；未改动记忆写入/删除、共享复用语义、API 路由、鉴权、评分、原文检查与恢复语义，未新增依赖，未访问真实数据、外部服务或 holdout。
> 贡献归属：AI 按 EA-039F 任务卡完成实现、离线合成测试与本地验证；负责人仅确认退修方向与优先级，未把 AI 实现、测试或文档记作负责人亲自完成。
> 候选提交：继承 `ff2fd68`；本退修由 runner 密钥扫描后自动暂存提交，未合并 `main`、未推送。完整版本链见最终回执。

## 1. 本轮实际实现

1. **显式点击读取**：记忆区初始只显示“加载记忆”按钮，不自动请求 `GET /agent/memories`。点击后通过 `on_click` 回调加载；重绘、登录、切换令牌或线程均不自动读取。加载成功后显示“刷新记忆”，失败后显示“重试读取”。
2. **会话内只读与局部降级**：记忆状态只保存在 `st.session_state["enterprise_memory"]`，按身份摘要与当前线程绑定；不新增全局缓存、写入或删除入口。请求异常、超时、403、404 与非对象响应只在记忆区提示，不阻断报告、任务表单或 037/038 证据区。
3. **异常与身份清理**：清空令牌、会话 401/403、换令牌、线程切换时调用 `_clear_identity_state` 或 `_clear_thread_state`，同时清理旧记忆数据、挂起来源选择、运行选择与 037/038 选择状态；会话或会话列表请求提前返回时至少清理记忆缓存。刷新前先移除旧状态，失败不会残留旧正文。清空后以同一令牌重新登录也不会复用旧记忆。
4. **线程与来源隔离**：`working` 只展示 `thread_id` 明确等于当前线程的记录；缺失、错配或非对象工作项不显示正文，也不标为当前会话。`episodic` / `semantic` 保留同身份跨线程记录，并分别标注当前会话、其他历史会话或来源会话未知。
5. **同线程来源定位**：只有记忆项的 `thread_id` 等于当前线程，且 `run_id` 确实存在于当前线程的运行列表时，才显示“定位来源运行”。点击只挂起目标运行并在重绘前校验线程与运行归属，随后选择对应历史运行；不跨线程打开，不重复提交，不自动恢复，也不触发记忆写入。
6. **统一状态与白名单**：`_memory_state` 统一计算 active、失效原因与到期时间，过期时状态和原因统一为“已过期”，不再同时出现“已过期/未失效”。未设置到期只显示“未设置到期时间”，不承诺长期有效；缺失或非法字段保守显示“状态未知”“到期时间未知”“原因未知”“未知”。内容用 `st.text` 普通文本渲染；输出行只保留白名单字段，令牌、身份/owner 摘要、记忆/线程/运行/来源标识、fact key、哈希与未知字段均不透传。
7. **测试**：专项测试由 6 项扩展为 11 项离线合成测试（纯函数 + Streamlit AppTest），实际点击覆盖显式加载/刷新/重试、失败清旧、退出与无效再登录、工作项线程过滤、跨线程来源标注、同线程来源定位、禁用/空/超时/拒绝仍可看报告、037/038 双向定位联动、请求次数与无写删。

## 2. 入口和调用链

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()`，在任务表单与报告区之后调用 `show_memory(token, identity, thread if threaded else None, runs=runs)`。
- 请求链路：`show_memory` 的“加载记忆/刷新记忆/重试读取”按钮 → `on_click=_load_memory` → 既有 `request(token, "GET", "/agent/memories", params=...)`；参数为 `include_inactive=true`，有当前线程时附加 `thread_id`。
- 展示链路：`memory_sections(payload, current_thread=..., current_run_ids=...)` → `_memory_raw_items` 过滤工作项 → `_memory_row` → `_memory_state` / `_memory_source` / `_memory_scope` / `_memory_run_id` 等纯展示辅助；页面只渲染白名单后的行字典。
- 状态键：`st.session_state["enterprise_memory"]` 保存 `identity`、`thread`、`loaded`、`payload` 或 `error`；`st.session_state["enterprise_memory_pending_run"]` 保存待定位运行（含线程守卫），在 `show_thread_runs` 创建运行选择框之前消费。
- 来源定位链路：记忆行“定位来源运行”按钮 → 写入挂起运行并 `st.rerun()` → `show_thread_runs` 校验 `pending["thread"] == thread_id` 且 `pending["run_id"] in by_id` → 清理 037/038 选择并选中目标运行 → `show_report` 展示对应章节、工具调用链与依据。未匹配或跨线程时无按钮，也不会自动提交或恢复。
- 清理链路：`_clear_memory_state` 清理记忆缓存与挂起来源；`_clear_thread_state` 额外清理运行与 037/038 选择；`_clear_identity_state` 额外清理报告、线程、令牌绑定与全部运行/证据选择。空令牌、身份错误、换令牌、线程切换和提前返回均走对应清理路径。

## 3. 技术决策

- **显式点击而非自动加载**：自动加载会在登录或重绘时产生非用户意图的读取。改用按钮 `on_click` 回调，使点击后同一轮重绘即可显示新结果与“刷新/重试”按钮，同时避免在脚本主体中重复发起请求。由 AI 按退修方向实现。
- **会话级缓存而非全局缓存**：仅使用 `st.session_state`，并用身份摘要与线程双键校验；任何身份/线程变化都清空，避免跨用户或跨会话残留。由 AI 按退修方向实现。
- **工作项严格线程过滤**：即使服务端已按 `thread_id` 过滤，前端仍按 `thread_id` 精确复核，防止缺失或错配记录被误标为当前会话。
- **统一状态函数**：把 active、失效原因、到期时间收敛到 `_memory_state`，状态与原因同源，避免“已过期/未失效”矛盾；对缺失字段采用保守文案。
- **挂起运行定位**：Streamlit 中直接修改已实例化选择框的会话键可能冲突，因此按钮只写挂起目标，在下一次重绘、选择框创建前校验并消费；线程不匹配或运行不存在时丢弃，满足同线程限制且不自动恢复。
- **只读边界**：记忆区仅发出 `GET /agent/memories`，不调用 `POST /agent/memories/sessions`、`DELETE /agent/memories/{id}`、任务提交或恢复接口。由 AI 按任务卡红线实现。

## 4. 运行与测试

### 4.1 环境

- Python 3.11.15，项目 `.venv`；`uv 0.11.10`；断网缓存 `UV_CACHE_DIR=/tmp/uv-cache`。
- 首次在未建虚拟环境时直接 `uv run` 曾尝试联网解析构建依赖并失败；随后执行 `UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv sync --locked --offline --extra agent` 成功，以下测试均在断网条件下通过。未改 `uv.lock`，未新增依赖。

### 4.2 卡面锁定专项

命令：

```bash
UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv run pytest -q tests/unit/test_workbench_memory.py
```

结果：**11 passed in 2.66s**（0 failed / 0 skipped），退出码 0。

覆盖：显式点击加载、重绘不重复请求、线程切换清缓存、刷新/失败重试、500/超时/403 清旧值、空令牌与无效令牌再登录、同令牌重登不复用、工作项线程过滤、跨线程来源标注、普通文本与字段白名单、同线程来源定位、禁用/空/超时/拒绝仍可看报告、037/038 双向定位联动、请求次数与无写删。

### 4.3 工作台回归

命令：

```bash
UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv run --no-sync pytest -q \
  tests/unit/test_workbench_memory.py \
  tests/unit/test_workbench_trace.py \
  tests/unit/test_workbench_evidence.py
```

结果：**41 passed in 8.21s**（0 failed / 0 skipped），退出码 0。

### 4.4 全量非 live 回归

命令：

```bash
UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv run --locked --offline --no-sync \
  pytest -m 'not live' -q
```

首次结果：**1 failed, 605 passed, 40 skipped, 5 deselected, 10 subtests passed in 44.14s**。唯一失败为既有 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 15 秒超时；单独复跑该用例为 **1 passed in 0.80s**。

随后全量重跑结果：**606 passed, 40 skipped, 0 failed, 5 deselected, 10 subtests passed in 20.07s**，退出码 0。40 个 skip 均为未配置迁移后测试数据库的数据库用例；未将 skip 计为通过。

### 4.5 静态检查

- `git diff --check`：退出码 0，无行尾空白或补丁格式错误。
- 对基线 `900fce0` 到当前工作区的累计差异做敏感形态自查（常见密钥前缀与云密钥前缀、私钥标题、UUID、长十六进制字面量、短横线后长 slug）：**0 命中**；扫描命令未写入仓库文件。
- 本轮未改依赖，未重复执行 `uv lock --check` 与构建；锁文件与依赖状态未核实。

### 4.6 未验证项（缺环境）

- **同版双 job CI 实跑：未完成**。本机无可用 Docker daemon，无法执行 `.github/workflows/ci.yml` 的 `test` 与 `release-containers` job；远端 CI 结果未核实。
- **真实浏览器桌面与窄屏截图：未生成**。沙盒不允许本地端口绑定，且按卡面要求未安装替代浏览器组件；真实浏览器双宽布局与折叠体验未核实，本轮以 Streamlit AppTest 组件树交互实测为准。

## 5. 问题与风险

- Docker 双 job CI、迁移后数据库测试与 release 容器仍需在具备 Docker daemon 的环境补跑。
- 真实浏览器双宽布局、窄屏换行与滚动定位仍需在允许本地端口绑定的环境复核。
- 记忆正文本身来自当前身份可读的 API 响应；白名单与脱敏只阻止元数据/标识泄漏，不改变正文对同一身份的展示语义。
- 记忆列表沿用 API 默认 `limit=50`，当前未做分页或筛选；若后续增加筛选，需重新核对显式点击与请求次数边界。
- 来源定位落到同线程的对应运行并展示 037/038 报告/工具链/证据；记忆模型没有 section/evidence 标识，因此不会自动聚焦到某个章节或调用。
- 既有 `test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 偶发超时仍在，本轮未修改该无关用例。

## 6. 后续接手与三步演示

### 6.1 工具链 → 证据双向定位 → 记忆三步演示

1. **工具链**：打开业务工作台并进入有工具调用的报告，在“工具调用链”查看调用摘要、状态、耗时与“调用细节”，确认成功/拒绝/失败及报告采纳口径。
2. **证据双向定位**：在报告章节点击“定位对应调用”跳到对应工具调用；在工具调用链点击“定位对应章节”跳回报告章节，并展开对应依据核对字段白名单、金额/可用量派生值与脱敏结果。
3. **记忆**：点击“加载记忆”后才读取当前身份记忆；核对工作记忆只显示当前线程精确匹配项、情景/语义标明当前/其他历史会话来源；对同线程且 `run_id` 匹配的记忆点击“定位来源运行”，观察其回到对应历史运行且不触发提交/恢复；点击“刷新记忆”或失败后的“重试读取”核对请求次数与旧值清理。

### 6.2 阅读与复现顺序

1. 先读 `ui.py` 的 `memory_sections`、`_memory_raw_items`、`_memory_row`、`_memory_state`、`_memory_run_id`、`_load_memory`、`show_memory`、`show_thread_runs` 与 `main()` 的清理链路。
2. 运行 `tests/unit/test_workbench_memory.py` 复现显式加载、线程过滤、失败重试与来源定位；再运行 037/038 专项测试核对双向定位联动。
3. 在具备环境时补跑 Docker 双 job CI 与真实浏览器双宽验证；记录真实结果后再决定是否合并。

### 6.3 适合负责人亲自做的小改动

- 调整中文状态/来源/不可定位提示文案，并补充对应断言。
- 在不改变显式点击边界的前提下增加记忆层级筛选或只读排序。
- 在真实浏览器中复核窄屏换行、折叠区和来源定位后的滚动体验。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | EA-039F 退修实现、统一状态与白名单、显式加载/失败清理、同线程来源定位、11 项离线合成测试、41 项工作台回归、全量非 live 回归、静态自查与本文档 | `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory.py`、本文件 |
| 负责人已亲自完成 | 仅确认 EA-039F 退修方向与优先级（任务卡）；未将 AI 实现、测试或文档记作负责人亲自完成 | 任务卡与项目协作规则 |
| 计划负责人以后完成 | 亲自复现专项测试、在具备环境时复核真实浏览器双宽与 Docker 双 job CI、按需调整展示文案 | 待办 |
