# EA-042 E2 同源分段计时验证（断网合成）

运行 `ea-042-e2-timing-20261227`，基准短 SHA `e5e5de3`。
本报告只包含断网合成替身测量，不连接真实模型、数据库、库存服务或网络，未触碰 holdout。

## 范围与计时口径

- 复用 EA-040 的合成 `overview` 任务与确定性 planner/tool 替身，固定输入为 `overview` / `2026-06-01` / `华东` / `A100`。
- 真实路径：`SessionService.start/resume` → 真实 `CoordinatedRun` LangGraph 节点 → `InMemorySaver` 检查点；只在测试侧包裹节点与 `sleep`，未修改 `src/`。
- 计时起点：调用 `SessionService.start` 或 `SessionService.resume` 之前；终点：调用返回之后。
- 顶层互斥切分：`plan`、`execute`、`report` 与 `remainder` 之和等于总墙钟；`planner` 嵌套在 `plan` 内，`tool`/`retry_wait` 嵌套在 `execute` 内，按区间并集计算，不重复相加。
- 未覆盖并计入 `remainder`：`supervisor`、LangGraph 调度与检查点写入、`prepare`/`save_report` 等节点外存储操作、夹具构造与 OS/GC 调度。
- 时钟：`time.perf_counter()`（单调时钟）逐次实测；虚拟时钟只用于测试计时算法，不作性能样本。
- 对账容差：内部区间对账 1.0 ms；单调总墙钟与报告 `elapsed_ms` 的墙钟差容差 100.0 ms。

## 分组与恢复语义

| 组别 | 说明 | 注入故障 | 预期状态 | 预期重试 | 预期复用 |
| --- | --- | --- | --- | --- | --- |
| normal | 正常 | 无 | completed | 0 | 0 |
| transient | 库存瞬态重试成功 | inventory_timeout | completed | 1 | 0 |
| permanent | 库存永久失败部分报告 | inventory_invalid | partial | 0 | 0 |
| resume | 真正恢复（复用已成功证据） | 无 | completed | 0 | 1 |

`transient` 与 `resume` 严格分开：`transient` 是同一运行内 `_journaled` 的库存瞬态失败重试（`retries=1`、`reused_results=0`）；`resume` 是先让已成功工具证据写入存储但阻止图检查点落盘，再调用 `SessionService.resume`，验证恢复时复用已成功证据（`reused_results=1`）且不重复执行该工具、不产生重试等待（`retries=0`）。

## 实测结果

### 样本量、失败率与质量

| 组别 | 尝试 | n（有效） | 排除 | 测量失败率 | 任务失败率 | 重试率 | 重试总数 | 复用总数 | 质量通过 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| normal | 30 | 30 | 0 | 0.0 | 0.0 | 0.0 | 0 | 0 | 30/30 |
| transient | 30 | 30 | 0 | 0.0 | 0.0 | 1.0 | 30 | 0 | 30/30 |
| permanent | 30 | 30 | 0 | 0.0 | 1.0 | 0.0 | 0 | 0 | 30/30 |
| resume | 30 | 30 | 0 | 0.0 | 0.0 | 0.0 | 0 | 30 | 30/30 |

任务失败率按报告状态非 `completed` 的比例计算；永久失败组的预期状态就是 `partial`，因此该组任务失败率为 `1.0`，其质量判据是“保留销售与制度证据、明确缺少库存且不编造库存章节”。

### 分位耗时（ms，P50 / P95）

| 组别 | 总墙钟 | plan | planner（嵌套） | tool（嵌套） | retry_wait（嵌套） | report | remainder |
| --- | --- | --- | --- | --- | --- | --- | --- |
| normal | 2.19 / 2.59 | 0.10 / 0.14 | 0.02 / 0.03 | 0.04 / 0.05 | 0.00 / 0.00 | 0.03 / 0.04 | 1.89 / 2.14 |
| transient | 303.72 / 312.10 | 0.44 / 0.87 | 0.10 / 0.14 | 0.26 / 0.32 | 292.37 / 299.61 | 0.20 / 0.60 | 8.61 / 10.43 |
| permanent | 2.52 / 7.21 | 0.10 / 0.24 | 0.02 / 0.05 | 0.03 / 0.07 | 0.00 / 0.00 | 0.03 / 0.08 | 2.25 / 6.27 |
| resume | 1.68 / 2.35 | 0.03 / 0.04 | 0.01 / 0.01 | 0.02 / 0.03 | 0.00 / 0.00 | 0.03 / 0.03 | 1.51 / 2.14 |

分位算法与 EA-034 E2 汇总一致：P50 为 `statistics.median`（偶数 n 取中间两值均值），P95 为最近秩 `sorted[ceil(0.95 * n) - 1]`，均四舍五入到 2 位小数；n=0 记为 null。完整逐次样本见 [`samples.jsonl`](samples.jsonl)，预热单列见 [`warmup.jsonl`](warmup.jsonl)，机器可读汇总见 [`metrics.json`](metrics.json)。

- `transient` 的 `sleep` 请求值为 150.00 ms（配置 `RETRY_DELAY=0.15s`），但本机单调时钟实测 `retry_wait_ms` P50/P95 为 292.37 / 299.61 ms；报告使用实测值，不用配置值替代。该调度超调属于当前运行环境，不能外推到其他环境。
- 合成替身调用很快，`normal`/`permanent`/`resume` 的 `remainder`（LangGraph 调度、检查点、存储等未覆盖环节）占主要部分；这是合成夹具的结构特征，不是在线 E2 瓶颈判断。

### 对账与质量核对

- `normal`：区间对账最大绝对误差 0.0 ms，在 1.0 ms 容差内 30/30；单调总墙钟与报告墙钟最大绝对差 0.196 ms，在 100.0 ms 容差内 30/30；证据一致 30/30，重复成功调用 0。
- `transient`：区间对账最大绝对误差 0.0 ms，在 1.0 ms 容差内 30/30；单调总墙钟与报告墙钟最大绝对差 1.716 ms，在 100.0 ms 容差内 30/30；证据一致 30/30，重复成功调用 0。
- `permanent`：区间对账最大绝对误差 0.0 ms，在 1.0 ms 容差内 30/30；单调总墙钟与报告墙钟最大绝对差 0.621 ms，在 100.0 ms 容差内 30/30；证据一致 30/30，重复成功调用 0。
- `resume`：区间对账最大绝对误差 0.0 ms，在 1.0 ms 容差内 30/30；单调总墙钟与报告墙钟最大绝对差 1.744 ms，在 100.0 ms 容差内 30/30；证据一致 30/30，重复成功调用 0。

所有有效样本均核对：成功工具不重复、缺少工具只出现在 `missing_tools` 且不生成对应章节/证据、章节与证据 ID 一一对应、`retries` 与审计尝试次数一致、`reused_results` 与审计复用标记一致。

## 与 EA-034 历史分列（不可直接比较）

EA-034 的 `enterprise-reliability-20261120` E2 归档为真实 Ollama `qwen3.5:9b` 与 PostgreSQL HTTP 端到端运行，n=6，P50/P95 为 `17799.3 / 27344.73 ms`（来源：`docs/evaluation_runs/enterprise/enterprise-reliability-20261120/report.md`）。
本卡是进程内合成替身、n=30、单调时钟分段测量，不能与上述数字合并、相减或比较，也不据此推断在线瓶颈、在线提速或生产 SLA。

## 失败与排除

- 有效测量阶段无失败或排除样本（0 条）。
- 预热单列：每组 3 次、共 12 次，未计入 n；预热失败 0 条。

## 复现

环境：CPython 3.11.15，`uv 0.11.10`，断网锁定依赖（含 `agent` extra）。

```sh
UV_CACHE_DIR=/tmp/uv-cache uv sync --locked --offline --extra agent
UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync python scripts/e2_timing.py --output docs/evaluation_runs/enterprise/ea-042-e2-timing-20261227
UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py
```

## 限制与未核实项

- 仅验证断网合成替身上的计时与质量契约；未验证真实模型、数据库、库存服务、网络、权限隔离或线上延迟。
- 合成数字不能代表真实 E2 性能，不能用于推断在线瓶颈或提速。
- 本卡未改 `src/`、依赖、锁文件、历史归档或真实数据；未合并 `main`、未推送。
- 同版双 job（CI `test` 与 `release-containers`）需 runner 推送后在同一候选 SHA 上核实，当前未核实。
