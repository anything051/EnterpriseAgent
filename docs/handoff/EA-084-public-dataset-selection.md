# EA-084F2 公开数据集选型定点退修交接

内容版本：EA-084F2 `fcfd88ce`（固定内容版本；EA-084 `71c5c86` → EA-084F `2951074` → EA-084F2 `fcfd88ce`；本卡 EA-084F3 仅勘误版本元数据，最终交付 SHA 见回执；累计对照 `origin/main` `ff46e9ea`）
退修依据：EA-084F 退修信 `20261230T142625Z`；EA-084F2 定点退修信 `20261230T152653Z`
日期：2026-12-30（Asia/Shanghai）
范围：仅修原报告与交接；沿用原卡只读官方核查。联网仅查官方来源，未下载数据集、未跑评测、未注册、未付费、未安装、未触碰 holdout、未改产品代码/依赖/历史档案。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 退修项 1：HaluEval / ReviewAgent | 已完成 | 撤回"直接用 ReviewAgent 判幻觉/作对照基线"的推荐；区分外部分类基线 / 拟新增适配 / 现有 EA 能力；补可执行配对去重、盲化、分母（QA 60 对=120 条，可选对话 20 对=40 条）；撤回类型分层承诺；QA60 与对话20 条款统一 |
| 退修项 2：LongMemEval | 已完成 | oracle 仅作"已给证据"对照，带干扰检索改用 S（或 M）；补 k（Recall@5/10）、粒度（session/turn）、相关集合（`answer_session_ids` / `has_answer`）、去重、分母（70 含 10 拒答 → 检索分母 60，abstention 单列）；同步修正第 6 节简历表 |
| 退修项 3：§2 工具与成绩归属 | 已完成 | 区分 031/032 的 2 工具注册表与工作台固定工作流 3 工具；BIRD 跨库生成适配与现有固定工具分列；EX 不归作现有 EA 成绩；BIRD 许可冲突保留待澄清 |
| 退修项 4：逐套官方证据与表述 | 已完成 | 逐套补可定位官方证据（章节/表/README 小节、版本、日期）；代码/数据/底层/再分发分列；核实 HotpotQA 规模与划分（论文 Table 1 vs HF splits 表，差 117 未核实）；删去无依据"训练见过"断言；补冻结去重与判分，含 ToolBench 仅纸面子集及不可执行条件 |
| F2 退修项 1：§4.1 BIRD 许可 | 已完成 | 删除自行选定"按更严格的 CC BY-NC 处理"；写明 README 改 BY-SA、论文旧声明 BY-NC，NC 与 SA 义务不同不能互替；删二手生效日（2024-04-27）；许可未核清前不下载、不分发、不商用，不据此授予权利 |
| F2 退修项 2：§4.7 oracle 与指标、§4.5/4.7 冻结键 | 已完成 | 删"任何检索方法近似满分"，改为返回全部证据会话时会话 Recall 恒为 1、无法衡量排除干扰会话能力；补多相关项 Recall@k 定义与 Hit@k 另称；§4.5/4.7 补冻结键方案（版本、配对/问题及上下文哈希、抽样与打乱种子、盲评与评分映射分离） |
| F2 退修项 3：交接§7 贡献归属 | 已完成 | 更正"用户拍板退修红线"：用户确认仅为"做公开数据集选型"；技术退修由 Codex 决定、小黄派卡初审、AI 执行；个人复现待做 |
| 报告 | 已更新 | `docs/enterprise/ea-084-public-dataset-selection.md`（退修版） |
| 交接 | 已更新 | 本文件 |
| 下载/评测/代码改动 | 未做（按卡面红线） | 无数据集下载、无评测运行、无 `src/`/`tests/`/`data/`/`pyproject.toml`/`uv.lock` 改动 |

## 2. 入口和调用链

- 报告入口：`docs/enterprise/ea-084-public-dataset-selection.md`。
- 证据来源（只读）：`docs/evaluation_runs/enterprise/`、`docs/enterprise/EVIDENCE_PACK.md`、`docs/enterprise/031-tool-calling.md`、`docs/enterprise/032-multi-agent.md`、`docs/enterprise/033-tiered-memory.md`、`docs/enterprise/036-observability-loadtest.md`、`docs/enterprise_agent_demo.md`。
- 代码边界核对（只读）：`src/enterprise_rag/apps/enterprise_agent/orchestration/agents.py`（`ReviewAgent.review` 接口）、`tool_calling/registry.py` 与 `tool_calling/agent.py`（031/032 的 2 工具）、`contracts.py` 与 `agents/workflow.py`（工作台 3 固定工具）。
- 外部来源（只读）：各数据集官网/仓库/论文/README/许可证页，链接见报告第 8 节。
- 无代码入口、无运行时调用链；本卡不改动产品代码与测试。

## 3. 技术决策

- **ReviewAgent 能力边界**：实读 `orchestration/agents.py`，`ReviewAgent.review(question, intent, tools, outcomes, *, route_error=None)` 只接收工具结果，不接收候选答案；同问题换候选答案时输出不变。故撤回"用它判幻觉"，改为区分"现有能力（工具结果级门槛）/ 拟新增适配（候选答案级判定模块）/ 外部分类基线（外部 LLM 或 HaluEval 协议）"。
- **工具集分列**：实读 `tool_calling/registry.py`/`agent.py` 与 `agents/workflow.py`，031/032 是 `knowledge_search` + `business_sql` 两工具，工作台是 `sales_summary`/`inventory_status`/`warehouse_policy` 三固定工具；两者不混用。
- **LongMemEval 配置**：以官方 README "Dataset Format" 为准，oracle 只含证据会话，不能测带干扰检索；带干扰用 S（约 115k tokens/约 40 会话）或 M；检索评测跳过 30 道 abstention。
- **HaluEval 可执行条款**：以 README "Data Release" 字段列表为准（`right_*` + `hallucinated_*`，无类型字段），采用配对去重 + 固定种子盲化 + 明确分母（QA 120 / 对话 40）。
- **官方证据定位**：逐套核对论文表/节与 README 小节；未打开原文的项统一标「未核实」（如 ASQA 948、BIRD test 1,789、FEVER `gpl-3.0` 对应关系）。
- **污染表述**：删去"几乎肯定在训练语料"等无依据断言，统一写「未做模型记忆检测，污染风险未核实」。
- **BIRD 许可（F2 更正）**：不再自行择一"按更严格处理"；README 与论文 Datasheet 两来源均保留，适用版本/生效时间标未核实，核清前不下载、不分发、不商用（NC 与 SA 义务不同，不能互替）。
- **LongMemEval 指标口径（F2 更正）**：oracle 只保证证据会话齐全，返回全部证据会话时会话 Recall 恒为 1，不能衡量排除干扰会话能力；多相关项 Recall@k = 命中相关项数 / 全部相关项数再逐题平均，任一命中另称 Hit@k。
- **AI 提议 vs 用户确认**：用户确认的范围仅为"做公开数据集选型"；退修由 Codex 决定、小黄派卡初审、AI 执行；逐套证据定位、适配方案与工作量估计为 AI 工程判断，待审查。

## 4. 运行与测试

环境：macOS（Asia/Shanghai），内容版本 EA-084F2 `fcfd88ce`（固定内容版本；本卡 EA-084F3 仅勘误版本元数据，最终交付 SHA 见回执；不以本卡或旧卡活动分支名作为运行依据），父链 `ff46e9ea` → `71c5c86` → `2951074` → `fcfd88ce` → 本卡，累计对照 `origin/main` `ff46e9ea`。

| 类别 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_demo_docs_contract.py` | `18 passed`（2026-12-30 实跑：首跑 `18 passed, 3 warnings in 0.08s`，复跑 `18 passed in 0.01s`；沙盒默认 uv 缓存不可写，改 `/tmp/uv-cache`） |
| 空白检查 | `git diff --check` | 通过，无输出 |
| 敏感模式自查 | 对累计 diff 新增行扫描 `sk-`/`sk_` 密钥前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上十六进制 | 全部 0 命中（见回执） |

说明：本卡未下载数据集、未运行任何评测、未调用外部模型/API；第 2 节 EA 数字均来自仓内归档，未重跑。联网仅做官方只读核查（数据集官网、论文、README、许可证页）。

## 5. 问题与风险

- BIRD 许可证口径冲突未澄清（GitHub README 改 CC BY-SA 4.0 vs NeurIPS 2023 D&B Datasheet 写 CC BY-NC 4.0），适用版本/生效时间未核实；NC 与 SA 义务不同不能互替；核清前不下载、不分发、不商用，后续若公开仓分发数据需先取得作者书面确认。
- HaluEval 底层语料受限：QA 底层 HotpotQA CC BY-SA 4.0；对话 OpenDialKG 与通用 Alpaca 为 CC BY-NC 4.0；摘要 CNN/Daily Mail 卡片 Apache-2.0 但原文版权属 CNN/DM。
- LongMemEval / LoCoMo 的 QA 判分依赖 LLM judge（外部 API），与"不把数据喂给外部服务"的红线冲突；后续评测需另行审批或改本地判分并标注口径不同。
- LoCoMo 仓库 `LICENSE.txt` 为 CC BY-NC 4.0，未发现独立 MIT 代码许可（更正原报告"代码 MIT"）。
- ToolBench 需 RapidAPI 账号/费用/远程判分；本阶段仅纸面子集，不可执行。
- 所有污染风险未做模型记忆检测，统一标「未核实」；中文外推均为定性判断。
- 未验证边界：任何"计划样本数"都不是实测；本报告不宣称任何数据集已被 EA 评测或验证。

## 6. 后续接手

1. 先读 `docs/enterprise/ea-084-public-dataset-selection.md` 第 2 节（含 §2.1 工具集区分、§2.2 ReviewAgent 接口边界），确认 EA 现有证据口径与"022 属 CourseRAG"的红线。
2. 再读第 3–5 节，按推荐顺序决定下一张卡：BIRD dev 60 题（先澄清许可证、新增只读 SQLite + 跨库适配）或 HaluEval QA 60 对（新增候选答案级判定，不用现有 ReviewAgent）。
3. 若开 BIRD 卡：先写只读 SQLite 执行器与冻结清单脚本，数据不入库；用 `question_id` 白名单 + 文件 SHA-256 固定子集，再跑 EX（只写 BIRD 口径）。
4. 若开 HaluEval 卡：QA 60 对（120 条）+ 可选对话 20 对（40 条），配对去重、固定种子盲化、明确分母；输出 accuracy 与误拒/漏拒混淆矩阵；不承诺按幻觉类型分层。
5. 适合用户亲自做的小改动（考试后）：(a) 从 BIRD dev 中人工抽 10 题核对 EX 判分是否与人工判断一致；(b) 对 HaluEval QA 抽 10 对人工标注"是否被知识支持"，对比模型判读；(c) 决定是否就 BIRD 许可证冲突联系作者澄清。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | EA-084F 4 项退修；EA-084F2 定点修订（BIRD 许可表述、LongMemEval oracle/指标定义、§4.5/4.7 冻结键、贡献归属更正）；更新报告与交接 | `docs/enterprise/ea-084-public-dataset-selection.md`、本文件 |
| 用户已亲自完成 | 仅确认范围"做公开数据集选型"（未亲自做退修决策或代码/文档修改） | 任务卡背景与授权 |
| 技术退修决策（非用户亲自） | 退修项与红线由 Codex 决定、小黄派卡初审、AI 执行 | `20261230T142625Z`、`20261230T152653Z` 退修信 |
| 计划用户以后完成 | 个人复现选型核查与报告要点；许可证冲突澄清决策；BIRD/HaluEval 子集人工抽查；是否批准 LLM judge/外部账号相关评测 | 本文件第 6 节 |
