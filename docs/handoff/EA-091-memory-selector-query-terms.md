# EA-091 记忆选择器单次查询分词复用交接

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-091-memory-selector-query-terms`
基线：`26fe2b45`（EA-090F 交付提交；完整 40 位 SHA 见最终回执）
范围：修改记忆选择器实现、新增专项测试、新增隔离配对测量脚本与脱敏归档、新增本交接；未改公开接口、公式、ASCII 加分、阈值、舍入、分层与时间同分稳定性，未引入跨请求缓存或 086 重排，未改权限/存储/检索语义，未改既有档案，未下载或运行公开集，未触碰 holdout，未安装新依赖，未触碰 EA-036。
贡献归属：AI 按任务卡实现并执行专项/相关/同版非 live 全量测试、配对实测、敏感模式与格式自查并记录；方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 查询词项单次分词复用 | 已完成 | `select_relevant_memories` 在每次选择开始时计算一次 `_terms(query)`，逐候选复用；`relevance_score` 公开接口保留，内部复用同一打分函数 |
| 打分语义保持 | 已完成 | 抽出 `_score_with_query_terms`，保留原共享词项公式、ASCII 长度 >=3 加分、`MIN_RELEVANCE` 阈值、`round(..., 4)`、分层与时间同分稳定排序；不跨请求缓存 |
| 独立旧逻辑对照测试 | 已完成 | 新增 `tests/unit/test_memory_selector_query_terms.py`：独立旧逻辑对照逐项分数与输出顺序，覆盖 `MemoryItem`/dict、生成器、空查询、空候选、非正 limit、同分（分层/时间/稳定输入序）、跨查询隔离、原输入不变、ASCII 加分/阈值/舍入，并单独核查询分词次数（每次选择 1 次、空查询 0 次、公开 `relevance_score` 仍逐次分词） |
| 隔离配对测量 | 已完成 | 新增 `scripts/memory_selector_query_terms.py`，同进程同环境同临时 SQLite，真实 `/agent/memories/context` 路径，两固定预设 34/434 候选，before/after 相邻配对、每组单独预热、每组每变体 30 次，核固定顺序、候选量、分母、失败与可复算 P50/P95 |
| 脱敏证据归档 | 已完成 | 新增 `docs/evaluation_runs/enterprise/ea-091-memory-selector-query-terms-20261231-014811-12a75c9f/`（config/metrics/report/samples/warmup，5 文件；无 token、owner、thread、run、memory、fact_key、正文或查询串） |
| 归档契约测试 | 已完成 | 专项测试校验协议/分支/基线、5 文件、脱敏字段、8 组对照候选量与顺序、240 条正式样本与 24 条预热样本、失败为 0、P50/P95/配对差值可从 `samples.jsonl` 复算 |
| 回归 | 已完成 | 085–090F 相关回归与同版非 live 全量已执行，详见第 4 节；全量中 1 项既有 AppTest 超时，单独复跑通过 |
| runner 推送后流程 | 未验证 | 候选完整 SHA、同版双 job、初审与固定 SHA 终审由后续流程核实 |

## 2. 入口和调用链

- 实现入口：`src/enterprise_rag/apps/enterprise_agent/memory/service.py`
  - `_terms` / `_record_text`（未改）
  - `_score_with_query_terms(query_terms, record)`：给定已分词查询词项计算单条分数（原公式）
  - `relevance_score(query, record)`：公开接口，内部 `_terms(query)` 后调用上述函数
  - `select_relevant_memories(records, query, limit=5)`：入口处判空与 limit；随后 `query_terms = _terms(query)` 一次，逐项 `_score_with_query_terms(query_terms, record)`，阈值过滤、复制记录并写入分数、按原排序键排序取前 `limit`
- 真实读取链路：`WorkbenchHarness` → 进程内 `TestClient` → `GET /agent/memories/context` → `MemoryService.context` → `select_relevant_memories` → `render_context`。
- 测量入口：`scripts/memory_selector_query_terms.py`（`main` → `run_measurement` → `_build_tier` → `scale.seed_tier` → 计时前双变体 `capture_context`/`evaluate_control` → 分组预热 → 相邻配对 `_timed_request` → `build_config`/`build_metrics`/`write_archive`）。
- 专项测试入口：`tests/unit/test_memory_selector_query_terms.py`（9 项）。
- 种子/对照辅助来源：只读复用 `scripts/memory_preview_latency_scale.py`（EA-090F，协议 `ea-090-memory-preview-latency-scale-v1`）的固定 EA-089/EA-088 种子与响应解析/对照函数；未使用 EA-090 归档耗时作为本轮基线。

## 3. 技术决策

- **只复用单次选择内的查询词项**：`query_terms` 仅在 `select_relevant_memories` 栈帧内存在，不写入模块级或请求级缓存，避免跨查询/跨请求串扰。AI 按任务卡实施。
- **保留 `relevance_score` 逐次分词语义**：公开函数保持原签名和“每次调用计算查询词项”的行为，避免外部调用方语义变化；仅选择器内部走复用路径。AI 按任务卡“保留公开接口”实施。
- **保留原排序与阈值路径**：未改动 `tier_rank`、`_timestamp`、稳定排序、`MIN_RELEVANCE`、`round(..., 4)` 与 ASCII 加分；专项测试用独立旧逻辑逐项对照。AI 按任务卡实施。
- **隔离配对而非历史归档对照**：测量脚本在脚本内实现 `before`（逐候选调用 `relevance_score`）与 `after`（当前实现），同一进程/存储/轮次相邻执行，跨轮交替顺序；不把旧归档数字当基线，不设机器门槛。AI 按任务卡实施。
- **归档只存脱敏字段**：样本仅保留组别、变体、轮次、耗时、状态与契约判定布尔值；不保存候选正文、查询串、记忆/线程/用户/运行标识。AI 提议，符合密钥与隐私红线。

## 4. 运行与测试

环境：`UV_CACHE_DIR=/tmp/uv-cache-full`，CPython 3.11.15，pytest 9.2.0，项目 `.venv`（git 忽略），`uv run --offline --locked --extra agent`（仅使用本机只读缓存，未新增依赖）。

### 4.1 卡面专项

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent pytest -q tests/unit/test_memory_selector_query_terms.py
```

结果：`9 passed in 0.08s`。

### 4.2 相关回归（085–090F）

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent pytest -q \
  tests/unit/test_memory_selector_query_terms.py \
  tests/unit/test_memory_preview_latency_scale.py \
  tests/unit/test_workbench_memory_preview.py \
  tests/unit/test_memory_context_path.py \
  tests/unit/test_memory_context_truncation.py \
  tests/unit/test_memory_preview_links.py \
  tests/unit/test_memory_ranking_contrast.py \
  tests/unit/test_memory_retrieval_distractors.py \
  tests/unit/test_tiered_memory.py
```

结果：`83 passed in 9.35s`。

### 4.3 同版非 live 全量

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent pytest -q -m 'not live'
```

结果：`1 failed, 1186 passed, 40 skipped, 5 deselected, 10 subtests passed in 180.00s`。
失败为既有 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`（AppTest 超时）；单独复跑：

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal
```

结果：`1 passed in 0.90s`。与 EA-085 交接记录的同名偶发超时一致，非本卡改动引入；跳过项主要因未配置迁移测试库 `RAG_TEST_DATABASE_URL` 等外部条件，不当作通过。

### 4.4 隔离配对实测（本轮新归档）

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent python scripts/memory_selector_query_terms.py --samples 30 --warmup 3
```

结果（来源：`docs/evaluation_runs/enterprise/ea-091-memory-selector-query-terms-20261231-014811-12a75c9f/report.md` 与 `metrics.json`）：

- 对照有效 `True`，无效对照 `[]`；四组两变体候选数均为 small 0/17/17（合计 34）、large 0/217/217（合计 434），入选 8 条，顺序均符合 EA-089 固定预期；两变体顺序一致。
- 失败样本 `0`；每组每变体 `30/30` 有效，分母固定 30。
- `small_default`：before P50/P95 = 1.34/1.39 ms，after = 1.14/1.19 ms，P50 差 -0.20 ms，P95 差 -0.20 ms。
- `small_inventory`：before 1.25/1.33 ms，after 1.11/1.16 ms，P50 差 -0.14 ms，P95 差 -0.17 ms。
- `large_default`：before 5.90/6.09 ms，after 3.42/3.59 ms，P50 差 -2.48 ms，P95 差 -2.50 ms；after 组有 1 个 26.59 ms 最大值样本（保留，未剔除）。
- `large_inventory`：before 5.09/5.25 ms，after 3.38/3.45 ms，P50 差 -1.71 ms，P95 差 -1.80 ms。
- 配对差值 P50（after - before，仅双方有效）：-0.20 / -0.14 / -2.50 / -1.72 ms。
- 预热：四组各 6 次（两变体各 3 次），全部有效，未计入统计。

说明：以上为同机同环境合成离线读取路径的本轮配对结果，不设机器门槛，不代表真实网络/浏览器/数据库/模型或生产延迟。

### 4.5 格式与敏感模式自查

- 对完整 diff 新增行执行 7 类模式扫描（`sk` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥标记、UUID、32 位以上长十六进制）：`hits=0`；自查中已把完整 40 位基线 SHA 从仓内文件移除，仅保留短 SHA，完整 SHA 只写入最终回执。
- `git diff --check`：无输出。

## 5. 问题与风险

- **全量偶发超时**：`test_streamlit_login_streaming_citations_and_refusal` 在全量运行中超时、单跑通过；属于既有 AppTest 波动，本卡未改动该路径。
- **合成路径边界**：测量仅覆盖进程内 `TestClient` + 临时 SQLite 的合成读取路径，候选为 EA-089 固定种子（small 34 / large 434），不含真实网络、浏览器、PostgreSQL/Redis、真实模型或生产数据。
- **单次异常样本**：`large_default` after 有 1 个 26.59 ms 样本（可能为 GC/调度抖动），按规则保留在分位数与分母中，未剔除或调参。
- **working 层候选为 0**：沿用 EA-090F 请求线程无运行记录的场景，未验证带工作记忆候选的路径。
- **未验证项**：runner 自动提交后的候选完整 SHA、推送后同版双 job、初审与固定 SHA 终审、真实线上延迟、公开集与 holdout（按要求不下载、不运行、不触碰）。
- **未触碰项**：未改 EA-036、未改既有归档、未安装新依赖、未改公开接口与评分公式。

## 6. 后续接手

1. 阅读顺序：先看 `memory/service.py` 的 `_score_with_query_terms`、`relevance_score`、`select_relevant_memories`；再看 `tests/unit/test_memory_selector_query_terms.py` 的独立旧逻辑与分词次数/配对断言；最后看 `scripts/memory_selector_query_terms.py` 的 `legacy_select_relevant_memories`、`run_measurement` 与 `summarize_pairs`。
2. 复现顺序：先跑第 4.1 节专项，再跑第 4.2 节相关回归；如需重新测量，运行第 4.4 节命令会新建独立归档目录，不覆盖既有归档。
3. 适合用户亲自做的小改动：在 `select_relevant_memories` 中临时把 `query_terms` 改为循环内计算，观察专项的查询分词次数断言失败；在 `legacy_select_relevant_memories` 中临时调整候选顺序，观察固定顺序对照标记无效；在专项中临时把 `limit` 改为 0，观察空结果与旧逻辑对照。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 选择器查询词项复用实现、专项测试（独立旧逻辑/分词次数/配对/归档复算）、隔离配对测量脚本与脱敏归档、专项/相关/非 live 全量测试、敏感模式与格式自查、本交接 | 本文件、仓库 diff、第 4 节命令输出、新归档目录 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job、初审与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-091-memory-selector-query-terms`
- 基线（父提交）：`26fe2b45`（EA-090F deliverable；完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`26fe2b4` ← `f64810b` ← `afbe268` ← `d414409` ← `53f4ee8` ← `5ae0ba5` ← `7a24914` ← `b1d3948`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/memory/service.py`；新增 `tests/unit/test_memory_selector_query_terms.py`、`scripts/memory_selector_query_terms.py`、`docs/handoff/EA-091-memory-selector-query-terms.md`、`docs/evaluation_runs/enterprise/ea-091-memory-selector-query-terms-20261231-014811-12a75c9f/`（5 个脱敏归档文件）
- 敏感模式扫描：完整 diff 新增行 7 类模式 0 命中；`git diff --check` 无输出
- 未验证边界：runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审、真实网络/浏览器/数据库/模型、公开集与 holdout
