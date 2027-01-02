# EA-112 交接：引用片段定位对齐

> 注：EA-112 候选 `c42e0dee` 经终审退修，专项测试中 B 成功响应定位 ID 与样本区间问题已由 `EA-112F`（见 `docs/handoff/EA-112F-policy-excerpt-test-fixes.md`）修复；生产实现未改，原交接其余描述仍适用。

- 任务卡：EA-112（EA 技术负责人 20270102T091201Z 回信范围，base 为 EA-111F 合并后 main `4e04bca8`）
- 分支：`sol/ea-112-policy-excerpt-alignment`
- 基准（卡面 `base:`）：`4e04bca810a2a7c774348cb904e563cd4a7ff059`
- 状态：已在企业工作台显式原文回查成功并通过既有 EA-110/111F 核对后，按报告依据自带的零基左闭右开字符区间核对引用片段，在完整原文旁以纯文本显示引用片段、可读字符范围换算与边界说明；片段缺失/异常/不符时保留完整原文回查并提示无法定位引用，不另显可疑片段、不标记定位一致；单元核对失败仍不显示正文。已补专项合成 AppTest、演示与文档契约及本交接。本地无 pytest/streamlit 依赖环境，按硬约束未建/未装/未同步、未裸跑 `uv run`，未本地实跑 pytest/AppTest；同版非 live 双 job 待 runner 推送后 CI 实跑。未改后端、权限、共享契约、依赖、CI 或数据；未合并 main、未推送。

## 1. 本阶段实际实现

1. **引用片段核对（`src/enterprise_rag/apps/enterprise_agent/ui.py`）**：
   - 新增 `_verified_source_excerpt(source_text, document)`：仅接受非 bool 整数 `locator.start`/`locator.end`、非空 `document.content` 字符串与字符串 `document.content_hash`；要求 `0 <= start < end <= len(source_text)`，拒绝负数、越界、倒置、空区间与空片段；仅按 `source_text[start:end]` 与 `document.content` 逐字相等，并核对 `text_hash(document.content) == document.content_hash`（片段自身摘要，不使用完整单元摘要代替，不通过全文搜索猜测位置）。
   - 新增常量 `SOURCE_EXCERPT_UNAVAILABLE_MESSAGE` 与 `SOURCE_EXCERPT_VERIFIED_NOTE`。
2. **企业工作台展示（同文件 `_show_evidence`）**：
   - 仅在显式点击“读取完整原文单元”成功、且 `_verified_source_text` 通过后，保留 `st.text(source_text)` 完整原文；随后调用 `_verified_source_excerpt`。
   - 核对通过时，以纯文本追加显示“引用片段位置：字符区间 `[start, end)`（从 0 起、左闭右开），换算为可读第 start+1–end 个字符”、`st.text(excerpt)` 引用片段，以及 `SOURCE_EXCERPT_VERIFIED_NOTE`（定位一致仅表示片段与对应切片及片段摘要一致，不代表来源真实性或业务结论已获支持）。
   - 单元核对通过但片段缺失、范围异常、切片不符或片段摘要不符时，仍显示完整原文，并显示 `SOURCE_EXCERPT_UNAVAILABLE_MESSAGE` 说明无法定位引用，不显示可疑片段、不显示定位一致说明；单元核对失败（`_verified_source_text` 返回 `None`）仍只提示 `SOURCE_RESPONSE_UNVERIFIED_MESSAGE`，不显示原文或片段。
   - 复用同一次显式点击读取结果，不新增按钮、请求、缓存、权限或后端变更；内容只经 `st.text` 输出，不作为指令或 HTML 解释。
3. **专项合成 AppTest（`tests/unit/test_policy_excerpt_alignment.py`）**：
   - 纯函数覆盖：同句重复仅按指定区间定位、bool/非整数/负数/越界/倒置/空区间/空片段拒绝、片段摘要必须等于 `text_hash(content)` 而非完整单元摘要、切片不符时不全文搜索。
   - 真实契约：使用 `Candidate` + `DocumentLocator` + `evidence_from_candidate` + `PolicyEvidence` 序列化报告依据，响应由真实 `SourceView.model_dump_json()` 构造。
   - AppTest 覆盖：章节区与调用区、中文多行与非 ASCII（含 `¥`、`—`、`café`）、同句重复指定位置、单元摘要一致但指定片段错位、片段摘要错误、异常范围与旧记录缺项（缺 content/content_hash/start/end）、单元核对失败仍隐藏正文、重复展示与切换/刷新不残留；断言正常显式点击 1 次 GET、刷新不重取、不泄漏内部 UUID。
   - 保留既有 EA-110/111F、403/404、EA-109F 基线测试文件不改动。
4. **演示与文档契约**：
   - `docs/enterprise_agent_demo.md` 三分钟演示第 4 步及新增“引用片段定位对齐（EA-112）”章节同步规则、换算、失败降级与边界。
   - `tests/unit/test_demo_docs_contract.py` 新增 `test_demo_describes_policy_excerpt_alignment` 锁定演示措辞与代码符号。
5. **未改动**：未改后端 `api.py`、`core/citations.py`、`core/documents.py`、共享契约、依赖、CI 或数据；未触 holdout，未下载运行公开集，EA-036 未动。

## 2. 入口和调用链

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py::main` → `_render_workbench` → `show_report` → `_show_sections` / `show_tool_trace` → `_show_evidence`。
- 原文读取链：显式点击 `读取完整原文单元` → EA-110 一次性意图绑定校验 → `request(token, "GET", f"/agent/sources/{source_id}/{version_id}/{unit_id}")` → `_verified_source_text`（EA-111F 三项 UUID 值相等 + 完整单元 `text_sha256`）。
- 片段核对链：`_verified_source_text` 通过 → `_verified_source_excerpt(source_text, document)` → 校验整数范围/非空片段/切片逐字相等/`text_hash(content) == content_hash` → 成功显示完整原文、范围换算与纯文本片段；失败显示完整原文与无法定位提示。
- 数据来源：报告依据沿用 `core/citations.py::Evidence` 的 `document.content`、`document.content_hash` 与 `document.locator.start/end`；原文响应沿用 `SourceView` 的 `source_text`。

## 3. 技术决策

| 决策 | 采用方案 | 替代方案 | 选择依据与局限 | 决策来源 |
|---|---|---|---|---|
| 片段定位方式 | 严格使用报告依据 `locator.start/end` 切片 `source_text[start:end]` 核对 | 在完整原文中 `find(content)` 猜位置；或仅显示完整原文 | 任务卡要求复用既有零基左闭右开字符区间，不全文搜索；同句重复时只能定位报告指定位置。局限：旧记录缺 start/end 时只能提示无法定位，不猜测。 | 按任务卡 |
| 摘要口径 | 仅比较 `text_hash(content)` 与 `content_hash` | 用完整单元 `text_sha256` 代替片段摘要 | 任务卡明确禁止整单元摘要代替；两者口径不同，完整单元一致不代表片段摘要正确。 | 按任务卡 |
| 失败降级 | 单元核对通过但片段失败：保留完整原文并显示固定无法定位提示；单元核对失败：仍隐藏正文 | 片段失败时连完整原文也不显示；或显示可疑片段 | 保留 EA-110/111F 既有单元回查体验，同时避免把可疑片段标为定位一致或已验证。 | 按任务卡 |
| 展示方式 | `st.text` 纯文本显示完整原文与片段，固定中文 caption 显示位置换算与边界 | `st.markdown` 高亮或 HTML 片段 | 原文可能含任意字符，纯文本避免被解释为 Markdown/HTML 或指令；不新增缓存或请求。 | AI 工程决定（按任务卡纯文本约束） |
| 位置换算 | 同时展示零基左闭右开 `[start, end)` 与可读第 start+1–end 个字符 | 只显示内部偏移 | 明确换算关系，避免零基/一基混淆。 | 按任务卡 |

## 4. 运行与测试

| 项目 | 实际执行 | 结果 / 环境 |
|---|---|---|
| AST 解析（`ui.py`、`test_policy_excerpt_alignment.py`、`test_demo_docs_contract.py`） | `python3` 读取并 `ast.parse` | `AST_OK 3` |
| `_verified_source_excerpt` 辅助函数实测 | 系统 Python 3.13.13 从 `ui.py` 提取函数，构造同句重复、bool/非整数/越界/倒置/空片段/错摘要/错切片等用例 | `HELPER_CHECKS_OK` |
| `git diff --check` | 仓库根目录 | 退出 0（`DIFF_CHECK_OK`） |
| 新增行敏感形状扫描 | 正则覆盖 `sk-`、`xox*`、`Bearer` 后 12+、`AKIA`、私钥头、password/secret/api_key/access_token 赋值 | 0 命中（含新增测试与交接文件，见回执） |
| 本地 pytest / AppTest（专项、原文绑定、原文响应、证据、演示契约、记忆与全量非 live） | 未执行 | **本地未验证（未核实）**：系统 Python 3.13.13 无 `pytest`/`streamlit`，工作区无 `.venv`；按硬约束未建/未装/未同步、未裸跑 `uv run` |
| 同版非 live 双 job（`test` 与 `release-containers`） | 未本地触发 | **未核实**：本地不能推送；由 runner 提交推送后同版 CI 实跑 |
| 真实浏览器 / 模型 / 服务 | 未执行 | **未验证**：本卡仅离线合成测试与静态/辅助函数检查 |

- 预期行为（未实测，待 CI 核实）：正常显式点击恰好 1 次原文 GET；失效点击 0 次；普通刷新不重取；403/404 与超时只显示本地失败提示且不自动重试；EA-109 四步 12 条 GET 与两轮 48 次基线不变；片段核对通过显示范围换算与纯文本片段；片段失败保留完整原文并提示无法定位；单元失败仍隐藏正文。

## 5. 问题与风险

- 本地无预置依赖环境，新增与既有 AppTest 未实跑；需同版 CI 验证新增 `PolicyEvidence`/`SourceView` 契约测试、重复句定位、异常范围参数化、重复展示与切换断言。
- 旧记录缺少 `content`、`content_hash`、`locator.start/end` 时只能显示完整原文并提示无法定位引用，不猜测片段位置；这是按“不全文搜索”的预期取舍。
- 定位一致仅证明报告片段与本次读取原文单元对应切片及片段摘要一致，不证明来源真实性，也不证明业务结论已获支持。
- 未运行公开集或 holdout，未下载数据，EA-036 未动；未合并 main、未推送。

## 6. 后续接手

1. 先读本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_verified_source_excerpt` 与 `_show_evidence` 文档分支、`tests/unit/test_policy_excerpt_alignment.py`。
2. 在已备环境运行：`pytest -q tests/unit/test_policy_excerpt_alignment.py` → `tests/unit/test_source_response_consistency.py` → `tests/unit/test_source_read_binding.py` → `tests/unit/test_workbench_evidence.py` → `tests/unit/test_demo_docs_contract.py` → 记忆与全量非 live。
3. 适合用户亲自做的小改动：把测试中指定片段起点改到同句第一次出现处，观察位置换算随之变化；把片段 `content_hash` 改为完整单元摘要，观察出现“无法定位引用”；把 `locator.start` 改为 `True`，观察异常范围被拒绝。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
|---|---|---|
| AI 已完成 | 新增片段核对辅助函数与纯文本展示/失败降级；新增专项合成 AppTest（真实 Evidence/SourceView 契约、中文多行与非 ASCII、同句重复、错位、错摘要、异常范围、旧记录缺项、重复展示与切换）；同步演示、文档契约与交接；完成 AST/辅助函数/diff/敏感形状自查 | 本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_policy_excerpt_alignment.py`、`tests/unit/test_demo_docs_contract.py`、`docs/enterprise_agent_demo.md`、本地命令输出 |
| 用户已亲自完成 | 本阶段无（用户仅确认任务范围/方向，未亲自修改代码或运行测试） | — |
| 计划用户以后完成 | 考试后在已备环境实跑专项与相关回归，核对同版 CI 双 job 与基线请求数，并独立完成至少一项上述小改动 | 待后续记录 |

## 8. 回执摘要（改了什么 / 证据 / 风险与未核实项）

- **改了什么**：`ui.py` 新增 `_verified_source_excerpt`，在显式原文读取成功且单元核对通过后按 `locator.start/end` 核对片段切片与片段摘要，在完整原文旁以纯文本显示引用片段、可读字符范围换算和“定位一致不代表来源真实性或业务结论支持”说明；片段缺失/异常/不符时保留完整原文并提示无法定位，单元核对失败仍隐藏正文。新增 `tests/unit/test_policy_excerpt_alignment.py`、演示文档章节与文档契约测试、本交接。未改后端、权限、共享契约、依赖或 CI。
- **证据（测试输出与关键数字）**：base `4e04bca810a2a7c774348cb904e563cd4a7ff059`；`AST_OK 3`；`HELPER_CHECKS_OK`；`git diff --check` 退出 0；新增行敏感形状扫描 0 命中；系统 Python 无 `pytest`/`streamlit`，工作区无 `.venv`。本地 pytest/AppTest、同版非 live 双 job、真实浏览器/模型/服务均**未本地验证（未核实）**，以 runner 推送后同版 CI 为准。
- **风险与未核实项**：本地无预置依赖环境未实跑新增与既有 AppTest；旧记录缺片段字段时只提示无法定位不猜测位置；定位一致不代表来源真实性或业务结论支持；未运行公开集或 holdout，EA-036 未动；候选完整 SHA 由 runner 自动暂存提交生成（未核实）。
