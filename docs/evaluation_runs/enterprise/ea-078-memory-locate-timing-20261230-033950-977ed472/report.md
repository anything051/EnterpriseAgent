# ea-078-memory-locate-timing-20261230-033950-977ed472 记忆回查定位计时（断网合成）

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-078-memory-locate-rerun`
基准短 SHA：`15f687d7`（完整 40 位 SHA 见最终回执）
固定口径版本：`ea-078-memory-locate-timing-v1`；运行标识：`ea-078-memory-locate-timing-20261230-033950-977ed472`；输出目录：`docs/evaluation_runs/enterprise/ea-078-memory-locate-timing-20261230-033950-977ed472`（外部路径不记录目录名）。
范围：将工作台记忆定位点击改为 `on_click` 回调单次渲染（3 次只读 GET），并更新离线计时脚本、专项测试、脱敏归档与交接；未修改执行、权限、存储、API、依赖、锁文件、种子或历史归档。断网合成，未触碰 holdout。
旧档案（`ea-042-e2-timing-20261227`、`ea-054-comparison-timing-20261228`、`ea-063f-failure-timing-20261228-165622-c3fce5e6`、`ea-071-overview-submit-timing-20261229-035312-7d148db1`、`ea-072-overview-submit-breakdown-20261229-052741-c34d45a7`）仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。

## 测量口径

- 时钟：`time.perf_counter (monotonic)`。起点为可见目标记忆卡内 `定位来源运行` 按钮点击之前，终点为该次 AppTest 点击运行返回之后。
- 每样本独立同等初态：全新进程内 FastAPI 应用、会话存储、记忆存储、AppTest 工作台、分析员登录、演示制度与会话；不复用上一采样状态。
- 首轮（不计时）：`2026-06-02` 华南 `C300` 概览，库存首次 `inventory_timeout`、同运行重试成功；次轮（不计时）：`2026-06-01` 华东销售；随后显式点击 `加载记忆`，停在次轮销售并保持记忆已加载。
- 两组分别从工作记忆或情景记忆卡按可见层级、摘要与来源标签唯一选卡，点击卡内 `定位来源运行` 回到同一首轮概览；不按内部 `run_id` 下标选卡。
- 逐样本核验：实际选中首轮、来源标签更新为当前选中/其他运行、目标三章（销售汇总/库存快照/仓库制度原文）、库存成功证据、首次失败记录、只读快照不变，且无新提交/恢复/工具/模型调用/记忆写入/重复请求；错跳或异常计测量失败，样本不丢弃。
- 窗口请求口径：exactly one render pass from the button's on_click callback: that pass reads GET /agent/session, GET /agent/threads and GET /agent/threads/{thread_id}/runs (three read-only GETs total); no memory GET, no PUT/POST/DELETE, no resume, no task submission and no unexpected or extra duplicate request。
- 统计：P50 为 `statistics.median`；P95 为最近秩 `ceil(0.95 * n) - 1`；仅按有效样本计算；逐条样本保留 6 位小数毫秒，汇总四舍五入到 2 位小数；不设机器耗时门槛。
- 不宣称线上性能、真实浏览器渲染、真实网络/数据库/模型或模型采纳；本归档仅用于合成离线路径复算。

## 正式实测

| 组别 | 标签 | 有效/总数 | 排除 | 失败率 | P50 ms | P95 ms | 业务状态 | 测量失败 | 业务契约失败 | 实际选中 | 标签更新 | 目标三章 | 库存成功证据 | 首败记录 | 只读快照 | 无新提交/恢复/调用/写入 | 无重复请求 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| working | 工作记忆回查 | 30/30 | 0 | 0.00 | 64.71 | 98.22 | first_overview:30 | 0 | 0 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |
| episodic | 情景记忆回查 | 30/30 | 0 | 0.00 | 65.27 | 98.58 | first_overview:30 | 0 | 0 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |

## 预热（不计入有效统计）

| 组别 | 尝试 | 有效 | 排除 | 失败原因 |
| --- | ---: | ---: | ---: | --- |
| working | 3 | 3 | 0 | — |
| episodic | 3 | 3 | 0 | — |

## 业务状态与测量失败

- 业务状态按实际选中记录统计：`first_overview` 为首轮概览；`second_sales` 为仍停在次轮销售；`no_selection` 为未选中；`other_run` 为其他运行。
- 测量失败单列于 `metrics.json` 的 `measurement_failures`：错跳、动作/应用异常、无效时长、待定位意图残留、只读快照变化、新提交/恢复/工具/模型/记忆写入请求、窗口请求模式不符或重复请求等。
- 业务契约失败单列于 `metrics.json` 的 `business_contract_failures`：来源标签未更新、目标三章、库存成功证据、首败记录、报告契约或目标界面文本不符。
- 失败与排除逐条保留在 `samples.jsonl`、`metrics.json` 的 `failures` 与各组分母中；不丢样、不调参续命。

## 环境与复现

- 环境：CPython 3.11.15，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0，`macOS-27.3.1-arm64-arm-64bit`。
- 断网：`network=false`；无浏览器、无真实数据库、无真实模型、无外部服务；使用进程内 FastAPI `TestClient`、合成 `DemoPlanner`、合成业务工具、固定演示快照与内存 SQLite 记忆存储。

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent python scripts/memory_locate_timing.py --samples 30 --warmup 3
```

逐次样本见 [`samples.jsonl`](samples.jsonl)，预热样本见 [`warmup.jsonl`](warmup.jsonl)，机器可读汇总见 [`metrics.json`](metrics.json)，配置见 [`config.json`](config.json)。

## 边界与未核实项

- 仅验证 Streamlit AppTest 中记忆卡内 `定位来源运行` 点击到本次点击运行返回的合成路径；不代表真实浏览器渲染、真实网络、真实 PostgreSQL/Redis/库存服务、真实模型或生产环境延迟。
- 计时窗口包含 `on_click` 回调后单次进程内渲染与只读查询，均为合成替身；不外推为线上交互耗时，也不涉及真实模型采纳或真实超时等待。
- 首轮库存首次超时与重试由离线合成工具注入，重试路径包含生产固定退避；它不是真实网络超时等待。
- 同版双 job、runner 推送后的完整候选 SHA、初审与固定 SHA 终审由后续流程核实。
