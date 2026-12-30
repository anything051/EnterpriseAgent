# EA-084 公开数据集选型核查交接

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-084-public-dataset-selection`
基线：`ff46e9ea`（EA-083F 交付；完整 40 位 SHA 见最终回执）
范围：仅新增选型报告 `docs/enterprise/ea-084-public-dataset-selection.md` 与本交接；未下载数据集、未跑评测、未改产品代码/依赖/历史档案、未注册账号、未付费、未上传数据、未接触 holdout。联网仅查官方只读来源（数据集官网、论文、许可证原文）。
贡献归属：AI 按任务卡完成核查、选型报告与交接；方向与红线来自任务卡与 2026-12-30 技术负责人终审信；未记录用户亲自编写、运行或复核。

## 1. 本阶段实际实现

- 新增 `docs/enterprise/ea-084-public-dataset-selection.md`：
  - 第 2 节先盘点 EA 自身已归档证据（E0/E1、E1/E2 可靠性、031、032、033、036、037、V1.0、EA-079～083F），按模块、版本、数据与评分口径分列，并明确 022 A–D 120 题属 CourseRAG、不计入 EA。
  - 第 3–4 节逐套核查 10 个候选：BIRD、Spider、ALCE、HotpotQA、HaluEval、FEVER、LongMemEval、LoCoMo、API-Bank、ToolBench；每套给出官方来源（核查日 2026-12-30）、许可证（代码/数据/底层语料分开）、规模与语言、与 EA 模块的输入输出映射与评分口径、50–100 题建议子集与冻结/去重/评分/防污染方案、适配工作量、污染风险、中文外推边界与限制。
  - 第 5–8 节给出排序推荐、简历/面试能讲与不能讲边界、未知/未核实清单与参考来源。
- 未完成/待验证：任何数据集的下载、冻结、实际评测均未执行；本报告中的样本数均为计划值，不是实测。

## 2. 入口和调用链

- 报告入口：`docs/enterprise/ea-084-public-dataset-selection.md`。
- 证据来源（只读）：`docs/evaluation_runs/enterprise/`、`docs/enterprise/EVIDENCE_PACK.md`、`docs/enterprise/033-tiered-memory.md`、`docs/enterprise/036-observability-loadtest.md`、`docs/enterprise_agent_demo.md`。
- 外部来源（只读）：各数据集官网/仓库/论文，链接见报告第 8 节。
- 无代码入口、无运行时调用链；本卡不改动 `src/`、`tests/`、`data/`、`migrations/`、`pyproject.toml`、`uv.lock`。

## 3. 技术决策

- **先盘点 EA 证据再谈公开集**：任务卡要求纠正"用 CourseRAG 022 A–D 数字当 EA 背书"的口径；报告把 EA 现有证据与公开集候选分开，所有 EA 数字注明归档路径与边界。
- **许可证分三层记录**：BIRD 存在 CC BY-SA 4.0 与 CC BY-NC 4.0 的官方口径冲突；API-Bank 存在根 MIT 与子目录 Apache-2.0 并存；LoCoMo 数据为 CC BY-NC 4.0；ToolBench 受 RapidAPI 条款约束。统一按"更严格口径处理、原始数据不入库、再分发前先澄清"记录。
- **推荐顺序按"本地可判分 + 与 EA 现有模块贴合 + 无外部账号/费用"筛选**：先 BIRD（SQL，EX 本地 SQLite 执行）与 HaluEval（幻觉识别，纯文本二分类）；Spider 作冒烟备选；ToolBench、LongMemEval-M、LoCoMo、HotpotQA fullwiki、Spider 2.0 本阶段不推荐或暂缓。
- **未知显式列出**：未打开原文的许可证、未确认的仓库链接、CodaLab 可用性、样本数二手口径等均标「未核实」，不用二手摘要冒充官方口径。
- **AI 提议 vs 用户确认**：选型清单与核查范围来自任务卡（用户 2026-12-30 拍板）；排序推荐、适配方案与工作量估计为 AI 工程判断，待审查。

## 4. 运行与测试

环境：macOS（Asia/Shanghai），分支 `sol/ea-084-public-dataset-selection`，基线 `ff46e9ea`（与 `origin/main` 一致）。

| 类别 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | `uv run pytest -q tests/unit/test_demo_docs_contract.py` | 见下方实测输出（本卡仅新增文档，预期全部通过） |
| 空白检查 | `git diff --check` | 待执行，预期无输出 |
| 敏感模式自查 | 对新增两文件扫描 `sk-`、`ghp_`、`AKIA`、私钥标记、32 位以上十六进制、UUID | 自查 0 命中（见回执） |

说明：本卡未下载数据集、未运行任何评测、未调用外部模型/API；第 2 节 EA 数字均来自仓内归档，未重跑。

## 5. 问题与风险

- BIRD 许可证口径冲突未澄清；若后续公开仓分发数据需先取得作者书面确认。
- HaluEval、ALCE、FEVER 的底层语料许可证未逐一核对；后续若取子集，需先核 CNN/Daily Mail、Alpaca、ASQA/QAMPARI/ELI5 的再分发条款。
- LongMemEval / LoCoMo 的 QA 判分依赖 LLM judge（外部 API），与本项目"不把数据喂给外部服务"的红线冲突；后续评测需另行审批或改本地判分并标注口径不同。
- ToolBench 需 RapidAPI 账号/费用/远程判分；LoCoMo 数据为非商用许可；二者本阶段明确不推荐。
- 所有污染风险为基于公开时间的推断，未做模型记忆检测；中文外推均为定性判断。
- 未验证边界：任何"计划样本数"都不是实测；本报告不宣称任何数据集已被 EA 评测或验证。

## 6. 后续接手

1. 先读 `docs/enterprise/ea-084-public-dataset-selection.md` 第 2 节，确认 EA 现有证据口径（E0/E1、031/032、033、036）与"022 属 CourseRAG"的红线。
2. 再读第 3–5 节，按推荐顺序决定下一张卡：BIRD dev 60 题（先澄清许可证）或 HaluEval QA 60 题。
3. 若开 BIRD 卡：先写只读 SQLite 执行器与冻结清单脚本，数据不入库；用 `question_id` 白名单 + 文件 SHA-256 固定子集，再跑 EX。
4. 若开 HaluEval 卡：只取 QA 子集，按幻觉类型分层 60 题，输出 accuracy 与误拒/漏拒混淆矩阵，并与 `ReviewAgent` 对照。
5. 适合用户亲自做的小改动（考试后）：(a) 从 BIRD dev 中人工抽 10 题核对 EX 判分是否与人工判断一致；(b) 对 HaluEval QA 抽 10 题人工标注"是否被知识支持"，对比模型判读；(c) 决定是否就 BIRD 许可证冲突联系作者澄清。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 核查 10 套候选的官方来源/许可证/规模/判分方式；盘点 EA 仓内证据；撰写选型报告与交接 | `docs/enterprise/ea-084-public-dataset-selection.md`、本文件 |
| 用户已亲自完成 | 2026-12-30 拍板派卡、确定"先选型不直接跑"与口径纠正红线 | 任务卡与 2026-12-30 技术负责人终审信 |
| 计划用户以后完成 | 许可证冲突澄清决策；BIRD/HaluEval 子集人工抽查；是否批准 LLM judge/外部账号相关评测 | 本文件第 6 节 |
