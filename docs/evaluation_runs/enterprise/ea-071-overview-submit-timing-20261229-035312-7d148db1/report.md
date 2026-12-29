# ea-071-overview-submit-timing-20261229-035312-7d148db1 概览次轮提交计时（断网合成）

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-071-overview-submit-timing`
基准短 SHA：`2f785577`（完整 40 位 SHA 见最终回执）
固定口径版本：`ea-071-overview-submit-timing-v1`；运行标识：`ea-071-overview-submit-timing-20261229-035312-7d148db1`；输出目录：`docs/evaluation_runs/enterprise/ea-071-overview-submit-timing-20261229-035312-7d148db1`（外部路径不记录目录名）。
范围：新增离线概览提交计时脚本、专项测试、脱敏归档与交接；未修改产品代码、依赖、锁文件、种子或历史归档。断网合成，未触碰 holdout。
旧档案（`ea-042-e2-timing-20261227`、`ea-054-comparison-timing-20261228`、`ea-063f-failure-timing-20261228-165622-c3fce5e6`）仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。

## 测量口径

- 时钟：`time.perf_counter (monotonic)`。起点为次轮表单提交按钮 `生成报告` 点击之前，终点为该次 AppTest 重跑返回之后。
- 每样本独立同等初态：全新进程内 FastAPI 应用、会话存储、记忆存储、AppTest 工作台、分析员登录、演示制度与会话；不复用上一采样状态。
- 首轮（不计时）：`2026-06-01` 华南 `C300` 概览成功；次轮（计时）：`2026-06-02` 华南 `C300`，分库存正常与库存持续失败两组。
- 两组：`normal`（库存正常，完成报告）与 `failure`（库存两次失败，符合契约的部分报告，`missing_tools=['inventory_status']`）。
- 计时窗口之外：首轮提交与校验、故障开关、次轮字段选择与问题输入、报告/证据/审计/旧值/请求校验、归档写入。
- 故障组部分结果符合契约即计为有效业务样本；业务状态（`completed` / `partial_missing_inventory`）与测量失败分列。
- 预热单列且不计入统计；正式测量按轮转平衡顺序交错执行，每轮两组各一次，并交替起始组。
- 固定每组尝试次数；失败与排除保留在逐次样本与汇总分母中，不静默剔除。
- P50 使用 `statistics.median`（偶数取中间两值均值）；P95 使用最近秩 `sorted[ceil(0.95 * n) - 1]`；均四舍五入到 2 位小数。逐次样本毫秒保留 6 位小数。
- 不设任何机器相关耗时阈值；不宣称线上性能或真实超时等待；本归档不用于推断真实浏览器、网络、数据库、模型或线上瓶颈。

## 正式实测

| 组别 | 标签 | 有效/总数 | 排除 | 失败率 | P50 ms | P95 ms | 业务状态 | 测量失败 | 业务契约失败 | 新增提交 | 同线程新运行 | 480 元销售 | 制度 | 库存结果 | 无旧库存 | 调用增量 | 无复用 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| normal | 次轮库存正常 | 30/30 | 0 | 0.00 | 79.62 | 111.98 | completed:30 | 0 | 0 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |
| failure | 次轮库存持续失败 | 30/30 | 0 | 0.00 | 324.79 | 436.51 | partial_missing_inventory:30 | 0 | 0 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |

## 预热（不计入有效统计）

| 组别 | 尝试 | 有效 | 排除 | 失败原因 |
| --- | ---: | ---: | ---: | --- |
| normal | 3 | 3 | 0 | — |
| failure | 3 | 3 | 0 | — |

## 业务状态与测量失败

- 业务状态按实际报告统计：`completed` 为库存正常完成；`partial_missing_inventory` 为两次库存失败且符合契约的部分报告。故障组的部分结果不算测量失败。
- 测量失败单列于 `metrics.json` 的 `measurement_failures`：动作/应用异常、无效时长、新增提交或同线程新运行不符、禁用请求、调用增量不符、库存/销售/制度证据被复用等。
- 业务契约失败单列于 `metrics.json` 的 `business_contract_failures`：报告契约、480 元销售证据、制度证据、库存结果、无旧库存或界面文本不符。
- 失败与排除逐条保留在 `samples.jsonl`、`metrics.json` 的 `failures` 与各组分母中。

## 环境与复现

- 环境：CPython 3.11.15，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0，`macOS-27.2.1-arm64-arm-64bit`。
- 断网：`network=false`；无浏览器、无真实数据库、无真实模型、无外部服务；使用进程内 FastAPI `TestClient`、合成 `DemoPlanner`、合成业务工具与固定演示快照。

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent python scripts/overview_submit_timing.py --samples 30 --warmup 3
```

逐次样本见 [`samples.jsonl`](samples.jsonl)，预热样本见 [`warmup.jsonl`](warmup.jsonl)，机器可读汇总见 [`metrics.json`](metrics.json)，配置见 [`config.json`](config.json)。

## 边界与未核实项

- 仅验证 Streamlit AppTest 中次轮 `生成报告` 点击到本次重跑返回的合成路径；不代表真实浏览器渲染、真实网络、真实 PostgreSQL/Redis/库存服务、真实模型或生产环境延迟。
- 计时窗口包含进程内 LangGraph 执行与 AppTest 重绘，但均为合成替身；不外推为线上提交耗时，也不涉及真实超时等待。
- 故障组计时窗口包含生产重试路径中 0.15 秒的固定重试间隔（`sessions.RETRY_DELAY`）；它是本地固定退避，不是真实网络超时等待，也不外推线上超时。
- 同版双 job、runner 推送后的完整候选 SHA、初审与固定 SHA 终审由后续流程核实。
