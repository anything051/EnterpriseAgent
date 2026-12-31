# EA-091 记忆选择器查询分词复用配对测量

- 协议：`ea-091-memory-selector-query-terms-v1`
- 分支：`sol/ea-091-memory-selector-query-terms`
- 基线提交（短 SHA）：`26fe2b45`
- 时间（UTC）：`2026-12-31T01:48:13.106788+00:00`
- 范围：paired offline in-process TestClient timing of GET /agent/memories/context limit=8 for the two fixed EA-088 preview presets on independent small (34 candidates) and large (434 candidates) temporary SQLite memory stores seeded from the fixed EA-089 synthetic facts; large adds 200 fixed same-owner active memories with no query overlap; compares the pre-EA-091 per-candidate query tokenization selector (before) with the EA-091 once-per-selection query tokenization selector (after) in adjacent pairs; no existing archive change, no token or identifier in the archive

## 配对口径

- 优化前（`before`）：逐候选调用 `relevance_score`，每项重算查询词项。
- 优化后（`after`）：每次选择只分词一次查询词项并复用，公式、ASCII 加分、阈值、舍入、分层与时间同分稳定性不变。
- 同一进程、同一临时 SQLite 存储、同一固定预设与候选规模；每轮相邻执行 before/after，配对顺序跨轮交替。
- 两组预设各固定 34/434 候选（working 0 + episodic 17/217 + semantic 17/217）；大档新增 200 条与查询词项无重叠的固定记忆。
- 候选数量与入选顺序在计时前按变体分别校验，顺序以 EA-089 固定 `EXPECTED_ORDERS` 判定；失败样本保留在分母中但不计入分位数。
- 基线为本轮同环境实测的 `before` 变体，不引用 EA-090 历史归档数字；不设机器耗时门槛，不外推线上延迟。

## 候选规模与顺序校验

| 档位 | 预设 | 变体 | working/episodic/semantic | 合计 | 入选 | 顺序符合固定预期 | 对照有效 |
| --- | --- | --- | --- | ---: | ---: | --- | --- |
| small | default | before | 0/17/17 | 34 | 8 | True | True |
| small | default | after | 0/17/17 | 34 | 8 | True | True |
| small | inventory | before | 0/17/17 | 34 | 8 | True | True |
| small | inventory | after | 0/17/17 | 34 | 8 | True | True |
| large | default | before | 0/217/217 | 434 | 8 | True | True |
| large | default | after | 0/217/217 | 434 | 8 | True | True |
| large | inventory | before | 0/217/217 | 434 | 8 | True | True |
| large | inventory | after | 0/217/217 | 434 | 8 | True | True |

- 对照有效：`True`；无效对照：`[]`。
- 同一预设两变体顺序一致：`{'default': True, 'inventory': True}`。

## 正式实测（每组每变体固定 30 次）

| 组别 | 变体 | 有效/总数 | 排除 | 失败率 | P50 ms | P95 ms | 最小 ms | 最大 ms | 状态 200 | 顺序一致 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| small_default | before | 30/30 | 0 | 0.00 | 1.34 | 1.39 | 1.3 | 1.39 | 30 | 30 |
| small_default | after | 30/30 | 0 | 0.00 | 1.14 | 1.19 | 1.1 | 1.25 | 30 | 30 |
| small_inventory | before | 30/30 | 0 | 0.00 | 1.25 | 1.33 | 1.22 | 1.36 | 30 | 30 |
| small_inventory | after | 30/30 | 0 | 0.00 | 1.11 | 1.16 | 1.08 | 1.17 | 30 | 30 |
| large_default | before | 30/30 | 0 | 0.00 | 5.9 | 6.09 | 5.8 | 6.1 | 30 | 30 |
| large_default | after | 30/30 | 0 | 0.00 | 3.42 | 3.59 | 3.34 | 26.59 | 30 | 30 |
| large_inventory | before | 30/30 | 0 | 0.00 | 5.09 | 5.25 | 5.05 | 5.29 | 30 | 30 |
| large_inventory | after | 30/30 | 0 | 0.00 | 3.38 | 3.45 | 3.35 | 3.46 | 30 | 30 |

## 配对差值（after - before，仅双方均有效样本）

| 组别 | 配对尝试 | 双方有效 | before P50 | after P50 | P50 差 | before P95 | after P95 | P95 差 | 配对差值 P50 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| small_default | 30 | 30 | 1.34 | 1.14 | -0.2 | 1.39 | 1.19 | -0.2 | -0.2 |
| small_inventory | 30 | 30 | 1.25 | 1.11 | -0.14 | 1.33 | 1.16 | -0.17 | -0.14 |
| large_default | 30 | 30 | 5.9 | 3.42 | -2.48 | 6.09 | 3.59 | -2.5 | -2.5 |
| large_inventory | 30 | 30 | 5.09 | 3.38 | -1.71 | 5.25 | 3.45 | -1.8 | -1.72 |

## 预热（不计入有效统计）

| 组别 | 尝试 | 有效 | 排除 | 失败原因 |
| --- | ---: | ---: | ---: | --- |
| small_default | 6 | 6 | 0 | — |
| small_inventory | 6 | 6 | 0 | — |
| large_default | 6 | 6 | 0 | — |
| large_inventory | 6 | 6 | 0 | — |

## 失败与分母

- 失败样本数：`0`（逐条保留于 `samples.jsonl` 与 `metrics.json` 的 `failures`，不丢样、不调参续命）。
- 有效样本定义：`measurement_ok`（无异常、状态 200、时长有效）且 `contract_ok`（结构合法、查询回显、limit 上限、入选内容顺序与 EA-089 固定预期一致）；非法 JSON、`items=[null]`、缺 `content`、非 200、请求异常均安全记入脱敏原因与分母，不计分位数。

## 环境与复现

- 环境：CPython 3.11.15，FastAPI 0.165.0，httpx 0.28.1，langgraph 1.2.23，Streamlit 1.67.0，pytest 9.2.0，`macOS-27.3.1-arm64-arm-64bit`。
- 断网：`network=false`；无浏览器、无真实数据库、无真实模型、无外部服务；独立临时 SQLite 记忆库 + 进程内 FastAPI `TestClient`。
- 种子/对照辅助复用来源：scripts/memory_preview_latency_scale.py (EA-090F, protocol ea-090-memory-preview-latency-scale-v1) seed/control helpers reused read-only for the fixed EA-089/EA-088 presets; EA-090 timing numbers are not used as a baseline。

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent python scripts/memory_selector_query_terms.py --samples 30 --warmup 3
```

逐次样本见 [`samples.jsonl`](samples.jsonl)，预热样本见 [`warmup.jsonl`](warmup.jsonl)，机器可读汇总见 [`metrics.json`](metrics.json)，配置见 [`config.json`](config.json)。

## 边界与未核实项

- 仅验证进程内 `TestClient` 的 `/agent/memories/context` 读取路径在合成小/大候选规模下的离线耗时；不代表真实网络、浏览器、PostgreSQL/Redis、真实模型或生产延迟。
- 候选数为合成种子下的读取路径实测值；大档新增 200 条固定记忆通过真实 `POST /agent/memories/sessions` 写入，每条同时产生 1 条情景记忆与 1 条语义记忆。
- 本测量不设机器耗时门槛；结果仅反映本机本轮同环境配对差异，不外推到其他硬件、数据集或线上。
- 未下载或运行公开集，未触碰 holdout，未改既有档案，未安装新依赖。
- runner 自动提交后的候选完整 SHA、同版双 job CI、初审与固定 SHA 终审由后续流程核实。
