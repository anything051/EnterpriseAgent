# ea-063-failure-timing-20261228-154150-3dff5541 失败场景性能验证（断网合成）

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-063-failure-timing`
基准短 SHA：`1be3936f`（完整 40 位 SHA 见最终回执）
固定口径版本：`ea-063-failure-timing-v1`；运行标识：`ea-063-failure-timing-20261228-154150-3dff5541`；输出目录：`docs/evaluation_runs/enterprise/ea-063-failure-timing-20261228-154150-3dff5541`（外部路径不记录目录名）。
范围：新增离线失败场景计时脚本、专项测试、脱敏归档与交接；未修改产品代码、依赖、锁文件、种子或历史归档。断网合成，未触碰 holdout。
旧档案（`ea-042-e2-timing-20261227`、`ea-054-comparison-timing-20261228`）仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。

## 测量口径

- 时钟：`time.perf_counter (monotonic)`。起点为调用 `SessionService.start` 之前，终点为调用返回之后。
- 三组：`normal`（正常完成）、`transient`（库存超时重试成功，`retries=1`）、`permanent`（库存永久失败，部分报告，`missing_tools=['inventory_status']`）。
- 复用 EA-040 合成 `overview` 任务与确定性 planner/tool 替身，经真实 `SessionService` → `CoordinatedRun` LangGraph 节点 → `InMemorySaver` 检查点；未修改 `src/`。
- 预热单列且不计入统计；正式测量按轮转平衡顺序交错执行，每轮三组各一次，并轮换起始组。
- 固定每组尝试次数；失败与排除保留在逐次样本与汇总分母中，不静默剔除。
- P50 使用 `statistics.median`（偶数取中间两值均值）；P95 使用最近秩 `sorted[ceil(0.95 * n) - 1]`；均四舍五入到 2 位小数。逐次样本毫秒保留 3 位小数。
- 不设任何机器相关耗时阈值；不宣称优化收益；本归档不用于推断真实浏览器、网络、数据库、模型或线上瓶颈。

## 有效样本汇总

| 组别 | 标签 | 尝试 | n（有效） | 排除 | 失败率 | P50 ms | P95 ms | 质量通过 | 重试率 | 状态分布 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| normal | 正常 | 30 | 30 | 0 | 0.00 | 7.98 | 12.14 | 30/30 | 0.00 | completed:30 |
| transient | 库存瞬态重试成功 | 30 | 30 | 0 | 0.00 | 304.80 | 310.29 | 30/30 | 1.00 | completed:30 |
| permanent | 库存永久失败部分报告 | 30 | 30 | 0 | 0.00 | 9.38 | 11.26 | 30/30 | 0.00 | partial:30 |

## 分段耗时（有效样本）

| 组别 | 总墙钟 P50/P95 | plan P50/P95 | tool P50/P95 | retry_wait P50/P95 | report P50/P95 | remainder P50/P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| normal | 7.98 / 12.14 | 0.24 / 0.39 | 0.09 / 0.12 | 0.00 / 0.00 | 0.10 / 0.15 | 6.80 / 10.30 |
| transient | 304.80 / 310.29 | 0.44 / 0.55 | 0.25 / 0.30 | 293.95 / 300.04 | 0.26 / 0.35 | 8.30 / 9.90 |
| permanent | 9.38 / 11.26 | 0.29 / 0.41 | 0.08 / 0.10 | 0.00 / 0.00 | 0.11 / 0.14 | 8.55 / 10.21 |

## 预热（不计入有效统计）

| 组别 | 尝试 | n（有效） | 排除 |
| --- | ---: | ---: | ---: |
| normal | 3 | 3 | 0 |
| transient | 3 | 3 | 0 |
| permanent | 3 | 3 | 0 |

## 失败与排除

- 有效测量阶段失败/排除：0 条。
- 预热阶段失败/排除：0 条。

## 环境与复现

- 环境：CPython 3.11.15，LangGraph 1.2.23，pytest 9.2.0，`macOS-27.2.1-arm64-arm-64bit`。
- 断网：`network=false`；无浏览器、无真实数据库、无模型、无外部服务；使用进程内确定性替身与固定合成报告。

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync python scripts/failure_timing.py --samples 30 --warmup 3
```

逐次样本见 [`samples.jsonl`](samples.jsonl)，预热样本见 [`warmup.jsonl`](warmup.jsonl)，机器可读汇总见 [`metrics.json`](metrics.json)，配置见 [`config.json`](config.json)。

## 可比性与边界

- 本归档是断网合成替身在平衡交错顺序下的单调时钟测量；EA-042 使用顺序分组（含 resume 共四组），EA-034 使用真实 Ollama/PostgreSQL HTTP 且 n=6。三者口径不同，不可直接比较；不推断线上瓶颈、提速或优化收益。
- 仅验证断网合成替身上的计时与质量契约；不代表真实模型、数据库、库存服务、网络、权限隔离或线上延迟。
- 同版双 job、runner 推送后的完整候选 SHA、初审与固定 SHA 终审由后续流程核实。
