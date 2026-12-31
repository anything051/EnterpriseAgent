# EA-090F 记忆预览耗时脚本健壮性退修交接

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-090f-memory-preview-latency-scale`
基线：`f64810b`（EA-090 退修提交；`main` 对照点 `afbe2687`，完整 40 位 SHA 见最终回执）
范围：仅修改离线测量脚本、其轻量契约测试并新增本交接；未改产品代码、既有归档（`docs/evaluation_runs/enterprise/ea-090-memory-preview-latency-scale-20261230-234139-6c2d8e84/` 保持只读）、依赖或锁文件；未下载或运行公开集，未触碰 holdout，未改 EA-036。
贡献归属：AI 按任务卡与退修信实现并执行专项/相关测试、扫描与格式自查并记录；方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 固定顺序判定基准 | 已完成 | 删除“小档实测顺序当基准”的 `baseline_orders = observed_orders["small"]`；两预设预热与正式计时均以 EA-089 固定 `EXPECTED_ORDERS[preset]` 判定 |
| 预校验无效对照 | 已完成 | 新增 `EXPECTED_CANDIDATE_COUNTS`（small 0/17/17，large 0/217/217）与 `evaluate_control`；预校验请求异常、非 200、非法 JSON、异常结构、查询回显不符、候选规模不符或顺序不符均标记 `control_ok=False`，汇总到 `validation.valid_control` 与 `validation.invalid_controls` |
| 响应健壮解析 | 已完成 | 新增 `_parse_context_payload`，统一处理 `items=[null]`、缺 `content`、`items` 非列表、非对象 JSON、非法 JSON、非 200 与请求异常；不抛出、不丢整轮、不计分位数、保留脱敏 `failure_reason` 与分母 |
| 脱敏失败原因 | 已完成 | 失败原因集合：`exception`、`non_200_status`、`invalid_duration`、`invalid_json`、`malformed_payload`、`missing_content`、`query_echo_mismatch`、`over_limit`、`order_mismatch`；记录只含类型名，不含响应正文或异常消息 |
| 合成响应反例测试 | 已完成 | 新增通过真实 `_timed_request` 判定与 `summarize_group`/`build_metrics` 汇总的反例：同错序、错题、异常结构、缺 content、非法 JSON、非 200、请求异常、后续恢复、无正文泄露；并验证固定基准不被小档错序污染、预校验异常/规模不符标记无效对照 |
| 原归档保持只读 | 已完成 | 未改动原 EA-090 归档任一文件；原数与原局限保留，本卡不新增归档 |
| 全量与其他流程 | 未执行/待核实 | 仅执行卡面专项与相关回归；全量非 live、runner 推送后同版双 job、初审与固定 SHA 终审由后续流程核实 |

## 2. 入口和调用链

- 测量入口：`scripts/memory_preview_latency_scale.py`（`main` → `run_measurement` → `_build_tier` → `seed_tier` → `capture_context` → `evaluate_control` → `_timed_request` → `_parse_context_payload` → `build_config` / `build_metrics` / `write_archive`）。
- 契约入口：`tests/unit/test_memory_preview_latency_scale.py`（22 项，含 2 项 live 实测复现：四组正常路径与固定顺序/候选数量、固定基准不被小档错序污染）。
- 真实读取链路不变：`WorkbenchHarness` → 进程内 `TestClient` → `/agent/memories/context` → `MemoryService.context` → `select_relevant_memories` → `render_context`。
- 计时窗口不变：`time.perf_counter_ns()` 仅包住进程内 `TestClient` GET 到响应返回；解析、校验与归档写入在窗口外。
- 判定顺序：`exception` → `non_200_status` → `invalid_duration` → `invalid_json` → `malformed_payload` / `missing_content` → `query_echo_mismatch` → `over_limit` → `order_mismatch`。

## 3. 技术决策

- **顺序基准改为固定预期**：任务卡要求小档实测顺序不得当真值；两预设分别以 EA-089 `EXPECTED_ORDERS` 判定，避免把被污染的实测顺序复制成“真值”。AI 按退修信实施。
- **预校验标记而非中断**：`capture_context` 对异常/畸形响应安全返回；`evaluate_control` 产出 `control_ok`，`run_measurement` 汇总 `valid_control`/`invalid_controls`。计时仍按固定预期继续，不因对照无效而崩溃或丢整轮。AI 提议，符合“标无效对照”。
- **结构错误细分原因**：`items` 非列表或元素非对象记 `malformed_payload`，元素缺 `content` 或非字符串记 `missing_content`；原因字符串固定脱敏，不含正文。AI 提议，便于审计且不泄露。
- **不新增归档**：退修卡明确“原归档只读、保留原数及局限”，故只修脚本/契约/交接，不重跑归档覆盖既有证据。

## 4. 运行与测试

环境：`UV_CACHE_DIR=/tmp/uv-cache-full`，CPython 3.11.15，pytest 9.2.0，项目 `.venv`（git 忽略），`--offline --locked --extra agent`。

### 4.1 卡面专项

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_memory_preview_latency_scale.py
```

结果：`22 passed in 1.60s`（含 live 实测项，未跳过）。

### 4.2 相关回归

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent pytest -q \
  tests/unit/test_memory_preview_latency_scale.py \
  tests/unit/test_workbench_memory_preview.py \
  tests/unit/test_memory_context_path.py \
  tests/unit/test_memory_context_truncation.py \
  tests/unit/test_memory_preview_links.py \
  tests/unit/test_memory_ranking_contrast.py \
  tests/unit/test_memory_retrieval_distractors.py
```

结果：`59 passed in 11.62s`。

### 4.3 live 实测校验数字（测试输出，非新归档）

`test_live_measurement_reproduces_candidate_counts_and_order_contract` 通过，断言：
- 候选数量：small working 0 / episodic 17 / semantic 17（合计 34）；large working 0 / episodic 217 / semantic 217（合计 434）；两预设一致。
- 候选增量：两预设均 working 0 / episodic 200 / semantic 200。
- 四组（small/large × default/inventory）均 `control_ok=True`、`valid_control=True`、入选 8 条、顺序符合 EA-089 固定预期、30 次正式样本全部 `valid=True` 且状态 200。
- 来源：本次 `pytest` 输出；归档数字仍以原只读归档为准。

### 4.4 格式与敏感模式自查

- 敏感模式扫描（禁 `sk` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥标记、UUID、32 位以上长十六进制）：对本卡改动与新增文件扫描，结果见第 8 节。
- `git diff --check` 与新增文件 `git diff --no-index --check /dev/null <file>`：见第 8 节。

## 5. 问题与风险

- **原归档不含新字段**：原 EA-090 归档的 `metrics.json` 无 `valid_control`/`baseline_source` 等新字段（按要求保持只读）；新字段仅对后续新运行生效。
- **未重跑归档**：本卡不生成新归档，因此未提供新的耗时 P50/P95 证据；live 测试只断言契约与计数，不设机器耗时门槛。
- **数值边界**：沿用原归档局限——进程内 `TestClient` + 临时 SQLite 的合成离线路径，不含真实网络/浏览器/PostgreSQL/Redis/真实模型/生产环境，不外推线上延迟。
- **working 层增量为 0**：请求线程无运行记录，沿用原归档局限，未验证带工作记忆候选的场景。
- **全量未跑**：本卡仅跑卡面专项与相关回归；同版双 job、初审与固定 SHA 终审由后续流程核实。
- **未触碰项**：未下载或运行公开集，未触碰 holdout，未改 EA-036，未改产品代码与既有档案，未新增依赖。

## 6. 后续接手

1. 阅读顺序：先看 `scripts/memory_preview_latency_scale.py` 的 `_parse_context_payload`、`capture_context`、`evaluate_control`、`_timed_request` 与 `run_measurement`；再看 `tests/unit/test_memory_preview_latency_scale.py` 的合成反例与固定基准测试。
2. 复现顺序：先跑第 4.1 节卡面专项，再跑第 4.2 节相关回归；如需新耗时证据，运行脚本会新建独立归档目录（不覆盖既有归档）。
3. 适合用户亲自做的小改动：把 `EXPECTED_CANDIDATE_COUNTS["large"]` 临时改错，观察 `valid_control` 是否变为 `False`；给 `_FakeResponse` 反例增加 `items=[{"content": None}]` 观察 `missing_content`；在真实 `run_measurement` 中临时把小档顺序打乱，确认固定 `EXPECTED_ORDERS` 仍作判定基准。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 脚本健壮性与固定基准修改、契约测试扩充、专项/相关回归、扫描与格式自查、本交接 | 本文件、仓库 diff、第 4 节命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及退修信 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job、初审与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-090f-memory-preview-latency-scale`
- 基线（父提交）：`f64810b`（EA-090 deliverable；完整 40 位 SHA 见最终回执）
- 对照 main 点：`afbe2687`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`f64810b` ← `afbe268` ← `d414409` ← `53f4ee8` ← `5ae0ba5` ← `7a24914` ← `b1d3948` ← `73e1563`；完整 40 位 SHA 见最终回执
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `scripts/memory_preview_latency_scale.py`、`tests/unit/test_memory_preview_latency_scale.py`；新增 `docs/handoff/EA-090F-memory-preview-latency-scale.md`；未改既有归档与产品代码
- 敏感模式扫描：见本次最终回执（执行方自查 0 命中）
- 未验证边界：runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审、真实网络/浏览器/数据库/模型、全量非 live、holdout
