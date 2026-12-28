# ea-063f-failure-timing-20261228-165622-c3fce5e6 工作台失败场景切换计时（断网合成）

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-063f-failure-timing`
基准短 SHA：`1be3936f`（完整 40 位 SHA 见最终回执）
固定口径版本：`ea-063f-failure-timing-v1`；运行标识：`ea-063f-failure-timing-20261228-165622-c3fce5e6`；输出目录：`docs/evaluation_runs/enterprise/ea-063f-failure-timing-20261228-165622-c3fce5e6`（外部路径不记录目录名）。
范围：新增离线工作台切换计时脚本、专项测试、脱敏归档与交接；未修改产品代码、依赖、锁文件、种子或历史归档。断网合成，未触碰 holdout。
旧档案（`ea-042-e2-timing-20261227`、`ea-054-comparison-timing-20261228`、`ea-063-failure-timing-20261228-154150-3dff5541`）仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。

## 测量口径

- 时钟：`time.perf_counter (monotonic)`。起点为工作台历史选择 `select(target).run()` 之前，终点为该次 AppTest 重跑返回之后。
- 固定同一 `overview` 任务输入；每次从同一条中性 `incomplete` 历史记录切到目标报告，计时后切回中性记录。
- 三组：`normal`（正常完成）、`transient`（库存超时重试成功，`retries=1`）、`permanent`（库存永久失败，部分报告，`missing_tools=['inventory_status']`）。
- 故障注入、报告预构造、服务执行、登录、准备、复位、校验与归档写入全部在计时窗口之外；不将服务执行耗时或旧样本重标为切换耗时。
- 预热单列且不计入统计；正式测量按轮转平衡顺序交错执行，每轮三组各一次，并轮换起始组。
- 固定每组尝试次数；失败与排除保留在逐次样本与汇总分母中，不静默剔除。
- P50 使用 `statistics.median`（偶数取中间两值均值）；P95 使用最近秩 `sorted[ceil(0.95 * n) - 1]`；均四舍五入到 2 位小数。逐次样本毫秒保留 6 位小数。
- 不设任何机器相关耗时阈值；不宣称优化收益；本归档不用于推断真实浏览器、网络、数据库、模型或线上瓶颈。

## 有效样本汇总

| 组别 | 标签 | 有效/总数 | 排除 | 失败率 | P50 ms | P95 ms | 目标状态 | 审计顺序 | 复用数 | 无缺失误报 | 库存阈值 | 无残留 | 无写入 | 复位 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| normal | 正常完成 | 30/30 | 0 | 0.00 | 50.47 | 63.72 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |
| transient | 库存超时重试成功 | 30/30 | 0 | 0.00 | 50.51 | 63.59 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |
| permanent | 库存永久失败部分报告 | 30/30 | 0 | 0.00 | 50.38 | 63.71 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |

## 请求与校验

- 计时窗口内请求：只读 GET `/agent/session`、`/agent/threads`、`/agent/threads/thread-demo/runs`；无任务提交、恢复、记忆写入、原文读取或历史修改。
- 逐次样本记录请求数、耗时、有效性、排除原因、目标状态、审计顺序与复用数、缺失依据、库存阈值、残留、复位与写入检查；字段见 `samples.jsonl`。
- 失败分母保留在 `metrics.json` 的 `groups.*.total`、`valid`、`excluded`、`failure_rate` 与 `failures` 中。

## 环境与复现

- Python 3.11.15，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0，`macOS-27.2.1-arm64-arm-64bit`。
- 断网：`network=false`；无浏览器、无真实数据库、无模型、无外部服务；使用进程内 `FakeWorkbenchAPI` 与固定合成报告。

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync python scripts/failure_timing.py --samples 30 --warmup 3
```

逐次样本见 [`samples.jsonl`](samples.jsonl)，预热样本见 [`warmup.jsonl`](warmup.jsonl)，机器可读汇总见 [`metrics.json`](metrics.json)，配置见 [`config.json`](config.json)。

## 边界与未核实项

- 仅验证 Streamlit AppTest 中工作台历史选择的合成路径；不代表真实浏览器渲染、真实网络、真实 PostgreSQL/Redis/库存服务或生产环境延迟。
- 报告为预构造的合成 `SessionRun`；故障注入与服务执行不在本计时窗口内，不能外推为服务性能或线上切换收益。
- 同版双 job、runner 推送后的完整候选 SHA、初审与固定 SHA 终审由后续流程核实。
