# EA-054 比较界面重跑计时验证

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-054-comparison-timing`
基准短 SHA：`f31f2ac5`（完整 40 位 SHA 见最终回执）
范围：仅新增离线测量脚本、测试辅助、脱敏归档与交接；未修改产品代码、依赖、种子或历史归档。断网合成，未触碰 holdout。

## 测量口径

- 时钟：`time.perf_counter (monotonic)`。起点为显式 `selectbox.select(target).run()` 之前，终点为该次 AppTest 重跑返回之后。
- 计时外：AppTest 启动、令牌登录、历史加载、固定当前报告、结果校验，以及通过切换当前记录再切回固定记录来清空比较选择。
- 四组均从未选择开始；每组固定当前报告为 `2026-06-01 华东` 已完成报告。成功组目标为同地区 `2026-06-02 华东` 已完成报告；拒算组目标为同地区 `2026-06-02 华东` 部分报告（缺少库存快照依据，但销售证据摘要有效）。
- 历史记录使用独立运行标识并通过 `SessionRun` 结构校验；销售证据 `content_hash` 与严格 `SalesData` 摘要一致；3 条与 25 条均按生产结构补齐。
- 历史载荷字节口径：byte length of the fake GET /agent/threads/thread-demo/runs response body: compact UTF-8 JSON (json.dumps(..., ensure_ascii=False, separators=(',', ':'))), including the complete 3- or 25-record history list。
- 请求口径：requests made from immediately before selectbox.select(target).run() through the AppTest rerun return; validation, selection clearing, and setup are excluded。当前预期为 `GET /agent/session, GET /agent/threads, GET /agent/threads/thread-demo/runs`，共 3 次只读 GET；同时核对无新增业务写入或重执。
- 预热单独记录且不计入统计；有效样本按平衡轮转顺序交错执行。失败与排除均保留在逐次样本和汇总中，不静默剔除。
- 不设置任何机器相关耗时门槛；本归档不用于推断真实浏览器、网络、数据库或线上瓶颈。

## 有效样本汇总

| 组别 | 历史条数 | 载荷字节 | 交互 | 尝试 | n（有效） | 排除 | 失败率 | P50 ms | P95 ms | 计时请求 min/max | 结果正确 | 无旧值 | 历史未变 | 无业务写入 |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| h3-success | 3 | 3040 | success | 30 | 30 | 0 | 0.00 | 40.35 | 53.69 | 3/3 | 30/30 | 30/30 | 30/30 | 30/30 |
| h3-partial | 3 | 3040 | partial | 30 | 30 | 0 | 0.00 | 40.25 | 52.92 | 3/3 | 30/30 | 30/30 | 30/30 | 30/30 |
| h25-success | 25 | 25106 | success | 30 | 30 | 0 | 0.00 | 39.92 | 53.40 | 3/3 | 30/30 | 30/30 | 30/30 | 30/30 |
| h25-partial | 25 | 25106 | partial | 30 | 30 | 0 | 0.00 | 40.03 | 52.93 | 3/3 | 30/30 | 30/30 | 30/30 | 30/30 |

P50 使用 `statistics.median`（偶数取中间两值均值）；P95 使用最近秩 `sorted[ceil(0.95 * n) - 1]`；均四舍五入到 2 位小数。逐次样本毫秒保留 6 位小数。

## 预热（不计入有效统计）

| 组别 | 尝试 | n（有效） | 排除 | 失败原因 |
| --- | ---: | ---: | ---: | --- |
| h3-success | 3 | 3 | 0 | — |
| h3-partial | 3 | 3 | 0 | — |
| h25-success | 3 | 3 | 0 | — |
| h25-partial | 3 | 3 | 0 | — |

## 失败与排除

- 有效测量阶段失败/排除：0 条。
- 预热阶段失败/排除：0 条。

## 环境与复现

- 环境：CPython 3.11.15，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0，`macOS-27.2.1-arm64-arm-64bit`。
- 断网：`network=false`；无浏览器、无真实数据库、无模型、无外部服务；使用 in-process `FakeWorkbenchAPI` 与固定合成报告。

```sh
UV_CACHE_DIR=/tmp/uv-cache2 uv sync --locked --offline --extra agent
UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --no-sync python scripts/comparison_timing.py --output docs/evaluation_runs/enterprise/ea-054-comparison-timing-20261228 --samples 30 --warmup 3
```

逐次样本见 [`samples.jsonl`](samples.jsonl)，预热样本见 [`warmup.jsonl`](warmup.jsonl)，机器可读汇总见 [`metrics.json`](metrics.json)，配置见 [`config.json`](config.json)。

## 边界与未核实项

- 仅验证 Streamlit AppTest 中从显式选择到本次重跑返回的合成路径；不代表真实浏览器渲染、真实网络、真实 PostgreSQL/Redis 或生产环境延迟。
- 历史载荷为 3 条与 25 条合成 `SessionRun` JSON；请求数为当前 UI 的只读 GET 计数，不代表线上流量。
- 同版双 job、runner 推送后的完整候选 SHA、初审与固定 SHA 终审由后续流程核实。
