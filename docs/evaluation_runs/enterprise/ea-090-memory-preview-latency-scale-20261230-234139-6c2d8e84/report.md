# EA-090 记忆预览随候选规模增长的离线耗时对照（ea-090-memory-preview-latency-scale-20261230-234139-6c2d8e84）

- 协议：`ea-090-memory-preview-latency-scale-v1`
- 分支：`sol/ea-090-memory-preview-latency-scale`
- 基线：`afbe2687`
- 创建时间：`2026-12-30T23:41:40.017762+00:00`
- 归档：`docs/evaluation_runs/enterprise/ea-090-memory-preview-latency-scale-20261230-234139-6c2d8e84`

## 口径

- 仅测两预设经进程内 `TestClient` 的 `GET /agent/memories/context?limit=8` 读取路径，区别于 EA-077/EA-078 的来源定位点击计时。
- 两档为独立临时 SQLite 记忆库：小档为 EA-089 合成种子（17 条写入），大档在同一种子外另加 200 条固定、同 owner、有效且与两题查询无词项交集的记忆。
- 候选数量取自真实选择函数实际收到的候选列表，不把写入量当候选量；建库、校验与预热均在计时外。
- 四组（小/大 × 默认题/库存题）各自预热，按平衡轮转交错计时，每组至少 30 次；单调时钟仅包住进程内 `TestClient` GET 到响应返回。
- 逐样本保留脱敏耗时与状态；异常或顺序错误不计成功且留在分母；P50 为 `statistics.median`，P95 为最近秩 `ceil(0.95 * n) - 1`，仅按有效样本计算。
- 不设机器耗时门槛，不外推线上、真实浏览器、真实网络/数据库/模型或模型采纳。

## 候选规模与顺序校验（计时外）

| 档位 | 预设 | working | episodic | semantic | 候选合计 | 入选数 | 顺序符合 EA-089 预期 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| small | default | 0 | 17 | 17 | 34 | 8 | 是 |
| small | inventory | 0 | 17 | 17 | 34 | 8 | 是 |
| large | default | 0 | 217 | 217 | 434 | 8 | 是 |
| large | inventory | 0 | 217 | 217 | 434 | 8 | 是 |

| 预设 | working 增量 | episodic 增量 | semantic 增量 | 两档顺序一致 |
| --- | ---: | ---: | ---: | --- |
| default | 0 | 200 | 200 | 是 |
| inventory | 0 | 200 | 200 | 是 |

- 大档新增固定记忆与两题查询交集（非零得分项）：`0`。
- 写入记录数（非候选数）：小档 `17`，大档 `217`。

## 正式实测

| 组别 | 标签 | 有效/总数 | 排除 | 失败率 | P50 ms | P95 ms | 最小 ms | 最大 ms | 状态 200 | 顺序一致 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| small_default | small/默认示例问题 | 30/30 | 0 | 0.00 | 1.35 | 1.39 | 1.32 | 1.4 | 30 | 30 |
| small_inventory | small/库存补货问题 | 30/30 | 0 | 0.00 | 1.25 | 1.3 | 1.21 | 1.3 | 30 | 30 |
| large_default | large/默认示例问题 | 30/30 | 0 | 0.00 | 5.9 | 5.98 | 5.85 | 5.98 | 30 | 30 |
| large_inventory | large/库存补货问题 | 30/30 | 0 | 0.00 | 5.14 | 5.19 | 5.09 | 5.21 | 30 | 30 |

## 预热（不计入有效统计）

| 组别 | 尝试 | 有效 | 排除 | 失败原因 |
| --- | ---: | ---: | ---: | --- |
| small_default | 3 | 3 | 0 | — |
| small_inventory | 3 | 3 | 0 | — |
| large_default | 3 | 3 | 0 | — |
| large_inventory | 3 | 3 | 0 | — |

## 失败与分母

- 失败样本数：`0`（逐条保留于 `samples.jsonl` 与 `metrics.json` 的 `failures`，不丢样、不调参续命）。
- 有效样本定义：`measurement_ok`（无异常、状态 200、时长有效）且 `contract_ok`（查询回显、limit 上限、入选内容顺序一致）。

## 环境与复现

- 环境：CPython 3.11.15，FastAPI 0.165.0，httpx 0.28.1，langgraph 1.2.23，Streamlit 1.67.0，pytest 9.2.0，`macOS-27.3.1-arm64-arm-64bit`。
- 断网：`network=false`；无浏览器、无真实数据库、无真实模型、无外部服务；独立临时 SQLite 记忆库 + 进程内 FastAPI `TestClient`。

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent python scripts/memory_preview_latency_scale.py --samples 30 --warmup 3
```

逐次样本见 [`samples.jsonl`](samples.jsonl)，预热样本见 [`warmup.jsonl`](warmup.jsonl)，机器可读汇总见 [`metrics.json`](metrics.json)，配置见 [`config.json`](config.json)。

## 边界与未核实项

- 仅验证进程内 `TestClient` 的 `/agent/memories/context` 读取路径在合成小/大候选规模下的离线耗时；不代表真实网络、浏览器、PostgreSQL/Redis、真实模型或生产延迟。
- 大档新增 200 条固定记忆通过真实 `POST /agent/memories/sessions` 写入，每条同时产生 1 条情景记忆与 1 条语义记忆，故各层实际候选增量以本报告“候选规模与顺序校验”为准。
- 未下载或运行公开集，未触碰 holdout，未改产品代码与既有档案，未安装依赖。
- runner 自动提交后的候选完整 SHA、同版双 job CI、初审与固定 SHA 终审由后续流程核实。
