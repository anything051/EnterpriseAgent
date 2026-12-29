# ea-072-overview-submit-breakdown-20261229-052741-c34d45a7 概览提交分项计时（断网合成）

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-072-overview-submit-breakdown`
基准短 SHA：`2f80e6b5`（完整 40 位 SHA 见最终回执）
固定口径版本：`ea-072-overview-submit-breakdown-v1`；运行标识：`ea-072-overview-submit-breakdown-20261229-052741-c34d45a7`；输出目录：`docs/evaluation_runs/enterprise/ea-072-overview-submit-breakdown-20261229-052741-c34d45a7`（外部路径不记录目录名）。
范围：新增离线分项计时脚本、专项测试、脱敏归档与交接；未修改产品代码、依赖、锁文件、种子或历史归档。断网合成，未触碰 holdout。
旧档案（`ea-042-e2-timing-20261227`、`ea-054-comparison-timing-20261228`、`ea-063f-failure-timing-20261228-165622-c3fce5e6`、`ea-071-overview-submit-timing-20261229-035312-7d148db1`）仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。
新测单列：本归档只包含 EA-072 新采集的分项样本，不读取、不拼接 EA-071 的旧值。

## 测量口径

- 时钟：`time.perf_counter`（单调），三个嵌套窗口共用同一时钟。
- 外层：次轮表单提交按钮 `生成报告` 点击之前到该次 AppTest 重跑返回之后（`duration_ms`，即点击→重绘）。
- 中层：该点击窗口内唯一提交 `PUT` 的进程内往返（`put_roundtrip_ms`）。
- 内层：该 `PUT` 内生产重试路径实际调用的 `sleep`（`retry_sleep_actual_ms` 实耗；`retry_sleep_requested_ms` 请求值）。
- 包裹方式：仅测试侧包裹 `httpx.Client.request` 与 `sessions.sleep`，原样调用原实现、异常时 `finally` 恢复、不跳过等待。
- 正常组必须 0 次重试 `sleep`，持续失败组必须 1 次；`sleep` 区间必须落在 `PUT` 区间内，`PUT` 区间必须落在点击窗口内。
- 逐条可加回：`residual_click + put_roundtrip = click_to_rerun`，`residual_put + retry_sleep_actual = put_roundtrip`。
- 分项各自汇总：六个分项各自计算中位数与最近秩 P95，不对分位数做加减运算。
- 每样本独立同等初态：全新进程内 FastAPI 应用、会话存储、记忆存储、AppTest 工作台、分析员登录、演示制度与会话。
- 首轮（不计时）：`2026-06-01` 华南 `C300` 概览成功；次轮（计时）：`2026-06-02` 华南 `C300`，分库存正常与库存持续失败两组。
- 沿用 EA-071 业务校验；故障组符合契约的部分报告计为有效业务样本；测量失败与业务契约失败分列。
- 预热单列且不计入统计；正式测量按轮转平衡顺序交错执行，每轮两组各一次，并交替起始组；失败与排除保留在分母中。
- P50 使用 `statistics.median`；P95 使用最近秩 `sorted[ceil(0.95 * n) - 1]`；均四舍五入到 2 位小数。逐次样本毫秒保留 6 位小数。
- 不设机器耗时阈值；不外推线上性能或真实超时等待；本归档不用于推断真实浏览器、网络、数据库、模型或线上瓶颈。

## 正式实测（分项各自汇总）

| 组别 | 标签 | 有效/总数 | 排除 | 失败率 | 点击→重绘 P50/P95 | PUT 往返 P50/P95 | sleep 实耗 P50/P95 | sleep 请求 P50/P95 | 点击残差 P50/P95 | PUT 残差 P50/P95 | 业务状态 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| normal | 次轮库存正常 | 30/30 | 0 | 0.00 | 83.21/122.13 | 4.83/5.28 | 0.00/0.00 | 0.00/0.00 | 78.38/117.27 | 4.83/5.28 | completed:30 |
| failure | 次轮库存持续失败 | 30/30 | 0 | 0.00 | 274.79/351.14 | 170.80/217.58 | 162.95/208.50 | 150.00/150.00 | 91.48/131.15 | 7.39/9.79 | partial_missing_inventory:30 |

## 分项校验与可加回

| 组别 | PUT 唯一 | sleep 次数符合 | 区间包含 | sleep 请求值 | sleep 实耗 | 分项可加回 | 最大点击加回误差 ms | 最大 PUT 加回误差 ms | 测量失败 | 业务契约失败 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| normal | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 0.00 | 0.00 | 0 | 0 |
| failure | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 0.00 | 0.00 | 0 | 0 |

## EA-071 业务校验沿用

| 组别 | 新增提交 | 同线程新运行 | 480 元销售 | 制度 | 库存结果 | 无旧库存 | 调用增量 | 无复用 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| normal | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |
| failure | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |

## 预热（不计入有效统计）

| 组别 | 尝试 | 有效 | 排除 | 失败原因 |
| --- | ---: | ---: | ---: | --- |
| normal | 3 | 3 | 0 | — |
| failure | 3 | 3 | 0 | — |

## 业务状态与测量失败

- 业务状态按实际报告统计：`completed` 为库存正常完成；`partial_missing_inventory` 为两次库存失败且符合契约的部分报告。故障组的部分结果不算测量失败。
- 测量失败单列于 `metrics.json` 的 `measurement_failures`：动作/应用异常、无效时长、PUT 数量不符、重试 sleep 次数/请求值/实耗不符、区间不包含、分项加回失败，以及 EA-071 的提交/运行/证据/调用/复用等校验失败。
- 业务契约失败单列于 `metrics.json` 的 `business_contract_failures`：报告契约、480 元销售证据、制度证据、库存结果、无旧库存或界面文本不符。
- 失败与排除逐条保留在 `samples.jsonl`、`metrics.json` 的 `failures` 与各组分母中。

## 环境与复现

- 环境：CPython 3.11.15，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0，`macOS-27.3.1-arm64-arm-64bit`。
- 断网：`network=false`；合成 `DemoPlanner`、合成业务工具与固定演示快照。

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent python scripts/overview_submit_breakdown.py --samples 30 --warmup 3
```

逐次样本见 [`samples.jsonl`](samples.jsonl)，预热样本见 [`warmup.jsonl`](warmup.jsonl)，机器可读汇总见 [`metrics.json`](metrics.json)，配置见 [`config.json`](config.json)。

## 边界与未核实项

- 仅验证 Streamlit AppTest 中次轮 `生成报告` 点击到本次重跑返回的合成路径；不代表真实浏览器渲染、真实网络、真实 PostgreSQL/Redis/库存服务、真实模型或生产环境延迟。
- 分项计时中的 PUT 往返为进程内 TestClient 路径；重试 sleep 为本地固定 0.15 秒退避，不是真实网络超时等待，也不外推线上超时。
- 分项汇总只描述本次合成样本；分位数各自独立计算，不能跨分项相加或相减。
- 同版双 job、runner 推送后的完整候选 SHA、初审与固定 SHA 终审由后续流程核实。
