# EA-090 记忆预览随候选规模增长的离线耗时对照交接

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-090-memory-preview-latency-scale`
基线：`afbe2687`（EA-089 合入后的 `main`；完整 40 位 SHA 见最终回执）
范围：仅新增离线测量脚本、轻量契约测试、独立新归档与本交接；未改产品代码、既有档案、依赖或锁文件，未下载或运行公开集，未触碰 holdout，未改 EA-036。
贡献归属：AI 按任务卡实现并执行专项、相关、同版非 live 全量、敏感模式自查并记录交接；方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 离线测量脚本 | 已完成 | 新增 `scripts/memory_preview_latency_scale.py`：两档独立临时 SQLite 记忆库（小档沿用 EA-089 合成种子，大档另加 200 条固定、同 owner、有效、无查询交集记忆），经进程内 `TestClient` 仅测两预设 `GET /agent/memories/context?limit=8` 读取路径 |
| 候选层与顺序校验 | 已完成 | 计时前通过真实选择函数入参捕获各层候选数：小档 working 0 / episodic 17 / semantic 17（合计 34），大档 working 0 / episodic 217 / semantic 217（合计 434），增量 0 / 200 / 200；两档两题入选内容顺序均与 EA-089 预期一致；新增 200 条与两题查询非零得分项为 0 |
| 分组预热与交错计时 | 已完成 | 四组（small/large × default/inventory）各自预热 3 次，按平衡轮转交错各计时 30 次；建库、校验、预热均在计时外；单调时钟仅包住进程内 `TestClient` GET 到响应返回 |
| 脱敏逐样本与统计 | 已完成 | 归档逐次 `duration_ms`、状态与校验布尔；异常/顺序错误计入失败且留在分母；P50 用 `statistics.median`、P95 用最近秩 `ceil(0.95*n)-1`；不设机器耗时门槛、不外推 |
| 新归档证据 | 已完成 | `docs/evaluation_runs/enterprise/ea-090-memory-preview-latency-scale-20261230-234139-6c2d8e84/`：`config.json`、`metrics.json`、`samples.jsonl`（120 行）、`warmup.jsonl`（12 行）、`report.md`；未改动任何既有归档 |
| 轻量契约测试 | 已完成 | 新增 `tests/unit/test_memory_preview_latency_scale.py`（9 项）：协议/种子/百分位/失败分母/归档契约/脱敏/写归档拒绝覆盖/一次 30 次实测复现 |
| 全量与其他流程 | 部分完成 | 专项、相关、同版非 live 全量（复跑通过）、扫描与 `diff --check` 已执行；runner 推送后的候选完整 SHA、同版双 job、初审与固定 SHA 终审由后续流程核实 |

## 2. 入口和调用链

- 测量入口：`scripts/memory_preview_latency_scale.py`（`main` → `run_measurement` → `_build_tier` → `seed_tier` → `capture_context` → `_timed_request` → `build_config` / `build_metrics` / `write_archive`）。
- 契约入口：`tests/unit/test_memory_preview_latency_scale.py`（9 项，含一次 `run_measurement(samples=30, warmup=1)` 实测复现；`langgraph` 缺失时该实测项自动跳过，归档契约项仍可运行）。
- 真实读取链路：`WorkbenchHarness` 构建 `create_enterprise_app` → 进程内 `TestClient` → 真实 bearer 鉴权与 `/agent/memories/context` 路由 → `MemoryService.context(owner_id, query, thread_id=..., limit=8)` → `SQLiteMemoryStore.list_episodic` / `list_semantic` → `select_relevant_memories` → `render_context`。
- 种子写入链路：`POST /agent/memories/sessions` → `MemoryService.record_session` → 每条显式事实产生 1 条 episodic + 1 条 semantic；小档 17 条写入，大档 217 条写入（写入量不等于候选量）。
- 候选计数：`capture_context` 临时包装 `enterprise_rag.apps.enterprise_agent.memory.service.select_relevant_memories`，记录真实选择函数收到的候选列表按 `tier` 计数后立即还原；仅用于计时外校验。
- 计时窗口：`time.perf_counter_ns()` 在 `client.get("/agent/memories/context", ...)` 前读取，响应对象返回后读取；JSON 解析、顺序校验与归档写入均在窗口外。

## 3. 技术决策

- **沿用 EA-089 合成种子而非另造数据**：直接导入 `VALID_FACTS`、`INTERFERENCE_DISTRACTORS`、`BELOW_THRESHOLD_DISTRACTORS`、`DUAL_PRESET_DEFAULT_FACTS` 与两组预期顺序，保证与 EA-087/EA-088/EA-089 口径一致。AI 提议，符合任务卡“沿用 089 合成种子”。
- **大档额外 200 条经真实写入路径**：每条显式事实同时生成 episodic 与 semantic，故实际候选增量为 episodic +200、semantic +200（合计 +400）；报告与归档明确区分“写入记录数 17/217”和“实际候选数 34/434”，不把写入量当候选量。AI 提议，符合“约 200 条固定、无查询交集、同 owner 有效记忆”。
- **新增记忆文本与查询零交集**：内容固定为“第 N 号归档箱甲存放纸质文件清单”，`fact_key` 为 `fact:scale_archive_NNN`；脚本与测试均校验其与两题 `relevance_score == 0.0`，因此不改变入选顺序。AI 提议。
- **四组平衡轮转**：`small_default`、`small_inventory`、`large_default`、`large_inventory` 各自预热，按轮次轮转起始组，30 轮内每个位置分布 7–8 次，降低顺序偏差。AI 提议。
- **失败口径沿用 EA-078**：`valid = measurement_ok and contract_ok`；异常、非 200、无效时长、查询回显/上限/顺序不符均不计成功且保留在分母与 `failures`。P50 用中位数、P95 用最近秩。AI 提议，符合任务卡。
- **归档只写新目录**：`write_archive` 用 `mkdir(exist_ok=False)` 拒绝覆盖已有目录；默认目录名带 UTC 时间戳与 8 位随机后缀；`--output` 在仓库外时只记录 `<external>`。AI 提议。
- **不改产品代码**：本次只新增脚本、测试、新归档与交接，复用现有 `/agent/memories/context` 与 `MemoryService`，未改接口、排序、权限或 UI。AI 提议，符合任务卡。

## 4. 运行与测试

环境自检：项目 `.venv` 由既有离线缓存 `/tmp/uv-cache-full` 按锁定文件物化，未联网、未新增/升级依赖、未改 `pyproject.toml` 或 `uv.lock`。CPython 3.11.15，FastAPI 0.165.0，httpx 0.28.1，langgraph 1.2.23，Streamlit 1.67.0，pytest 9.2.0，`macOS-27.3.1-arm64-arm-64bit`。

### 4.1 生成归档（实测）

- 命令：`UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent python scripts/memory_preview_latency_scale.py --samples 30 --warmup 3`
- 结果：退出码 0，输出 `wrote docs/evaluation_runs/enterprise/ea-090-memory-preview-latency-scale-20261230-234139-6c2d8e84`。
- 说明：首次试跑因校验 spy 关键字参数名写错（`limit_arg` 与 `limit`）导致预校验 500；修正后删除该次错误归档并重跑得到上述归档。错误归档未进入仓库。

### 4.2 专项测试

- 命令：`UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent pytest -q tests/unit/test_memory_preview_latency_scale.py`
- 结果：`9 passed in 1.06s`（`-v` 复跑 `9 passed in 0.88s`，无跳过）。

### 4.3 相关回归

- 命令：`UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent pytest -q tests/unit/test_memory_preview_latency_scale.py tests/unit/test_workbench_memory_preview.py tests/unit/test_memory_context_truncation.py tests/unit/test_memory_context_path.py tests/unit/test_memory_preview_links.py tests/unit/test_workbench_memory.py`
- 结果：`50 passed in 21.02s`。

### 4.4 同版非 live 全量

- 命令：`UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent pytest -q -m "not live"`
- 第一次：`1 failed, 1164 passed, 40 skipped, 5 deselected, 10 subtests passed in 174.93s`；失败项为 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`，与本卡改动无直接关联（首次输出仅保留尾部，未留存完整 traceback）。
- 单测复跑：该用例单跑 `1 passed in 0.79s`，整个文件 `6 passed in 1.31s`。
- 第二次全量：`1165 passed, 40 skipped, 5 deselected, 10 subtests passed in 152.81s`（退出码 0）。
- 跳过分列：`RAG_TEST_DATABASE_URL` 数据库相关 39 项；`ENTERPRISE_TEST_READER_URL` 数据库相关 1 项；5 项 live 用例按 `-m "not live"` 显式排除。未安装或启动数据库/外部服务。

### 4.5 实测关键数字（来源：新归档 `metrics.json` / `report.md`）

| 组别 | 候选（working/episodic/semantic） | 有效/总数 | P50 ms | P95 ms | 最小–最大 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| small_default | 0 / 17 / 17 | 30/30 | 1.35 | 1.39 | 1.32–1.40 |
| small_inventory | 0 / 17 / 17 | 30/30 | 1.25 | 1.30 | 1.21–1.30 |
| large_default | 0 / 217 / 217 | 30/30 | 5.90 | 5.98 | 5.85–5.98 |
| large_inventory | 0 / 217 / 217 | 30/30 | 5.14 | 5.19 | 5.09–5.21 |

- 四组均 0 失败、0 排除，状态 200 与顺序一致各 30/30；预热四组各 3/3 有效。
- 两档两题入选内容顺序一致且均符合 EA-089 预期；大档新增 200 条与两题查询非零得分项为 0。

### 4.6 格式与敏感模式自查

- `git diff --check`：无 tracked 改动；对 7 个新增文件逐一执行 `git diff --no-index --check /dev/null <file>`，无输出。
- 敏感模式扫描：覆盖 `scripts/memory_preview_latency_scale.py`、`tests/unit/test_memory_preview_latency_scale.py` 与新归档 5 个文件共 7 个文件；7 类模式（`sk` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥标记、UUID、32 位以上长十六进制）`hits=0`。
- 归档脱敏：不含 `ANALYST_TOKEN` 原文、`ea090_seed_`/`ea090_scale_`/`sem-` 等标识，不含 `memory_id`/`thread_id`/`owner_id`/`source`/`source_session`/`run_id`/`fact_key` 等逐样本字段。

## 5. 问题与风险

- **全量首次偶发失败**：`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 在全量首次运行失败、单跑与全量复跑通过；未定位根因，属本卡范围外，未修改该测试。
- **working 层增量为 0**：请求线程无运行记录，故两档 working 候选均为 0；本卡只验证 episodic/semantic 随候选规模增长，未验证带工作记忆候选的场景。
- **写入量与候选量口径**：大档 200 条额外记忆经真实 `record_session` 写入，每条产生 1 条 episodic + 1 条 semantic，实际候选增量各 200；归档以真实候选计数为准。
- **数值边界**：毫秒级结果为进程内 `TestClient` + 临时 SQLite 的合成离线路径，不含真实网络、浏览器、PostgreSQL/Redis、真实模型或生产环境；不外推为线上延迟，不宣称已达性能目标。
- **环境依赖**：若 runner 的 `uv run` 未物化 `--extra agent`，live 实测项会因缺 `langgraph` 跳过，归档契约项仍运行；本项目前 `.venv` 已用离线缓存物化 agent extra（`.venv/` 被 git 忽略）。
- **未验证流程**：runner 自动提交后的候选完整 SHA、推送后的同版双 job CI、小黄初审与 EA 技术负责人固定 SHA 终审均未由执行方验证；执行方未推送、未合并 `main`。
- **未触碰项**：未下载或运行公开集，未触碰 holdout，未改 EA-036，未改产品与既有档案，未新增依赖。

## 6. 后续接手

1. 阅读顺序：先看 `scripts/memory_preview_latency_scale.py` 的 `seed_tier`、`capture_context`、`run_measurement` 与 `build_report_md`；再看 `tests/unit/test_memory_preview_latency_scale.py` 的归档契约与实测复现用例；最后看新归档 `report.md` 与 `metrics.json`。
2. 复现顺序：在具备离线缓存的环境先跑卡面专项，再跑第 4.3 节相关回归；需要重新生成证据时运行第 4.1 节脚本（会新建独立归档目录，不覆盖既有归档）。
3. 适合用户亲自做的小改动：把大档额外记忆条数临时改为 0 或 400 并对比候选数与 P50/P95；给额外记忆加一条与查询共享词项的内容，观察顺序是否被干扰并核对脚本是否如实记录；在请求线程下写入一条运行记录，观察 working 层候选是否变为非 0。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 离线测量脚本、轻量契约测试、新归档实测证据、专项/相关/非 live 全量验证、敏感模式与格式自查、本交接 | 本文件、仓库 diff、第 4 节命令输出、新归档 `docs/evaluation_runs/enterprise/ea-090-memory-preview-latency-scale-20261230-234139-6c2d8e84/` |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job、初审与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-090-memory-preview-latency-scale`
- 基线提交：`afbe2687`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`afbe268` ← `d414409` ← `53f4ee8` ← `5ae0ba5` ← `7a24914` ← `b1d3948` ← `73e1563` ← `fcfd88c`；完整 40 位 SHA 见最终回执
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：新增 `scripts/memory_preview_latency_scale.py`、`tests/unit/test_memory_preview_latency_scale.py`、`docs/handoff/EA-090-memory-preview-latency-scale.md`、`docs/evaluation_runs/enterprise/ea-090-memory-preview-latency-scale-20261230-234139-6c2d8e84/{config.json,metrics.json,report.md,samples.jsonl,warmup.jsonl}`；无既有文件修改
- 敏感模式扫描：7 个文件 7 类模式 0 命中；`git diff --check` 与新增文件 `--no-index --check` 无输出
- 未验证边界：runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审、真实网络/浏览器/数据库/模型、live 用例与 holdout
