# EA-078F 记忆定位重绘退修交接

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-078f-memory-locate-rerun`
基线：`4990a1ae`（EA-078 候选；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`4990a1ae` ← `15f687d7` ← `5da55008` ← `923ccf42` ← `6cb25785` ← `a1f82faf` ← `e26371ee` ← `a6577a34`
范围：仅改专项测试 `tests/unit/test_memory_locate_timing.py` 与本交接；未改产品、脚本、既有档案、依赖或锁文件。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；EA-036 继续暂缓。
贡献归属：AI 按任务卡完成测试退修、回归复跑与扫描；任务方向、范围与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **恢复 EA-077 原档的独立回归锁定**：将原先被切到 078 的单一 `ARCHIVE_PREFIX` 改为 `ARCHIVE_SPECS` 两项固定规格（077 与 078 各锁定确切归档目录、协议版本、分支、基准短 SHA、窗口请求数与窗口短语），不再以「任选 3 或 6」或单一前缀匹配通过。
- **逐条硬断言两版窗口请求数**：`ea-077` 固定断言为 `6`（每组 total `180`，预热每组 total `18`），`ea-078` 固定断言为 `3`（每组 total `90`，预热每组 total `9`）；断言对全部 60 条正式样本与 6 条预热样本逐行检查 `timed_request_count`、`timed_get_count`、`timed_write_count=0`、`timed_memory_request_count=0`、`timed_unexpected_request_count=0`、`timed_duplicate_request_count=0`、`app_exception_count=0`、`app_error_count=0`、全部 delta 字段为 0、全部业务/窗口检查为真。
- **按各自协议、基准、组别、样本分母与预热独立复算**：分别校验 077/078 的 `protocol_version`、`branch`、`base_short_sha`、`run_id`、报告中的协议/基准/窗口短语；按 `working`/`episodic` 两组各自重算 30 条有效样本的 P50（中位数）、P95（最近秩）、min/max 与 `metrics.json` 对比；独立重算预热每组 3 条的 P50/P95/min/max、窗口请求总数与 delta 均值；确认两版均 60/60 有效、预热 6 条另列且 `included_in_stats=false`、失败列表为空。
- **保留当前实跑严格 3 次**：`_summary_record`、`_fake_window_checks`、`test_real_measurement_uses_clock_only_around_locate_click` 等当前实跑/合成断言仍严格为 3 次只读 GET，未放宽为 3 或 6。
- **敏感模式扫描同步覆盖两份固定归档**：`test_archived_files_have_no_identifiers_or_sensitive_patterns` 参数化覆盖 077 与 078，逐文件检查 7 类模式。
- **两版实测变化（来源：各自归档 `metrics.json` / `report.md`，仅离线 AppTest 观测）**：

  | 组别 | EA-077 有效 | EA-077 P50/P95 (ms) | EA-078 有效 | EA-078 P50/P95 (ms) |
  | --- | --- | --- | --- | --- |
  | working（工作记忆回查） | 30/30 | 75.84 / 111.90 | 30/30 | 64.71 / 98.22 |
  | episodic（情景记忆回查） | 30/30 | 77.19 / 112.61 | 30/30 | 65.27 / 98.58 |

  两版均 60/60 正式样本有效，预热各 6 条（每组 3 条）另列不计入统计；窗口请求 077 为 6 个只读 GET、078 为 3 个只读 GET，零写入、零重复请求、零失败。

- **未完成/待验证**：本地候选完整 SHA 的 runner 扫描与推送、推送后同版双 job CI、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、真实模型采纳、live 与 holdout 未验证。按卡面「无需重复生成实测」，未重跑计时脚本。

## 2. 入口和调用链

1. 卡面专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_locate_timing.py
   ```

2. 相关回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_memory_*.py tests/unit/test_workbench_*.py \
     tests/unit/test_demo_*.py tests/unit/test_overview_failure_rehearsal.py \
     tests/unit/test_comparison_*.py tests/unit/test_history_report_binding.py
   ```

3. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

4. 归档回归调用链：`ARCHIVE_SPECS`（077/078 固定目录与协议/基准/窗口规格）→ `_archive_dir(spec)` 校验前缀下仅命中该固定目录 → 读取 `config.json` / `metrics.json` / `samples.jsonl` / `warmup.jsonl` / `report.md` → 逐行断言窗口请求数与零写入 → 按组重算统计并与 `metrics.json` 对比 → 敏感模式扫描。当前实跑路径仍由 `timing.run_measurement` / `measure_session` 断言 3 次只读 GET。

## 3. 技术决策

- **用固定规格参数化替代单一前缀常量**：EA-078 把 `ARCHIVE_PREFIX` 切到 078，导致 077 归档失去回归检查且 6 次断言被 3 次替代。改为显式锁定两份归档的目录、协议、分支、基准与窗口请求数，既恢复 077 回归，也防止未来任一版本被静默放宽。AI 按任务卡退修要求实施。
- **用逐行硬断言而非仅汇总断言**：窗口请求数同时校验每条正式/预热样本、每组汇总（min/max/total）与配置/报告窗口短语，避免汇总被篡改或样本口径漂移漏检。AI 依据任务卡「逐条硬断言」要求实施。
- **统计独立重算**：不复用脚本的汇总结果作为唯一依据，直接以样本重算 P50/P95/min/max 与预热统计，再与归档 `metrics.json` 对比。AI 依据任务卡「按各自协议、基准、组别、样本分母和预热复算统计」要求实施。
- **不改产品与既有档案**：本卡仅退修测试与交接，不重跑实测、不覆盖 077/078 归档，保持实测数字与来源可追溯。AI 按任务卡范围实施。

## 4. 运行与测试

环境：CPython 3.11.15，pytest 9.2.0，离线依赖已同步至项目 `.venv`（`UV_CACHE_DIR=/tmp/uv-cache-full uv sync --offline --locked --extra agent`），`network=false`。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | 第 2 节第 1 条 | `24 passed in 5.04s`（pass 24 / skip 0 / fail 0），退出码 0 |
| 相关回归（29 文件） | 第 2 节第 2 条 | `288 passed in 91.01s`（pass 288 / skip 0 / fail 0），退出码 0 |
| 非 live 全量首轮 | 第 2 节第 3 条 | `1 failed, 1096 passed, 40 skipped, 5 deselected, 10 subtests passed in 163.79s`；失败为既有 CourseRAG AppTest 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`），退出码 1 |
| 失败用例隔离复跑 | 仅该用例 | `1 passed in 0.93s`，退出码 0 |
| 非 live 全量复跑 | 第 2 节第 3 条 | `1097 passed, 40 skipped, 5 deselected, 10 subtests passed in 136.82s`（pass 1097 / skip 40 / fail 0 / deselected 5），退出码 0 |
| 空白检查 | `git add -N` 后 `git diff --check` 再 `git reset` | 退出码 0，无输出 |
| 敏感模式扫描 | 改动测试 + 本交接 + 077/078 归档全文，7 类模式 | `files_scanned=2 patterns=7 hits=0`（工作区改动/新增文件）；归档扫描见测试参数化 |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮 CourseRAG AppTest 超时与 EA-071/EA-075F/EA-076F/EA-077/EA-078 记录同类，未改无关代码；隔离与完整复跑均通过，按原始结果保留。专项由 22 增至 24（两份归档参数化各新增 1 项），相关回归由 286 增至 288，全量由 1095 增至 1097。

## 5. 问题与风险

- 本卡只退修专项测试与交接；测试通过不代表产品、脚本或归档已重新实测，实测数字沿用 EA-077/EA-078 既有归档。
- 测试固定了两份归档的确切目录名；若未来新增同前缀重跑归档，需显式更新 `ARCHIVE_SPECS` 并复核口径，而不是静默扩成多档。
- 计时仅覆盖离线合成 AppTest 的「卡内定位点击→本次点击运行返回」；不代表真实浏览器布局/滚动、真实网络、真实 PostgreSQL/Redis/库存服务、真实模型或线上延迟。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑通过，仍需在 runner 固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、runner 敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读本文件与 `docs/handoff/EA-078-memory-locate-rerun.md`、`docs/handoff/EA-077-memory-locate-timing.md`，再对照 `tests/unit/test_memory_locate_timing.py` 的 `ARCHIVE_SPECS`、`_archive_dir`、两份 `test_archived_*` 参数化用例。
2. 复现顺序：先跑卡面专项，再跑相关回归，最后跑非 live 全量并分列 pass/skip/fail；若 CourseRAG AppTest 超时再次出现，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把 077 规格的 `window_requests` 临时改为 3，确认 077 硬断言失败而非通过；把 078 规格的 `window_requests` 改为 6，确认 078 硬断言失败；删除 `ea-077` 规格项，确认测试不再静默跳过 077 回归。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 恢复 077 归档独立回归锁定、077/078 窗口请求数逐条硬断言、独立重算统计与零写入校验、当前实跑 3 次断言保留、专项/相关回归/非 live 全量复跑、敏感扫描与本交接 | 本文件、`tests/unit/test_memory_locate_timing.py` diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现两版归档锁定与窗口请求硬断言，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-078f-memory-locate-rerun`
- 基线提交：`4990a1ae`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`4990a1ae` ← `15f687d7` ← `5da55008` ← `923ccf42` ← `6cb25785` ← `a1f82faf` ← `e26371ee` ← `a6577a34`
- 候选提交：本分支最终提交（完整 40 位 SHA 见最终回执）；本地未推送、未合并 `main`
- 累计 diff 清单：仅修改 `tests/unit/test_memory_locate_timing.py`；新增 `docs/handoff/EA-078F-memory-locate-rerun.md`；未改产品、脚本或既有档案
- 敏感模式扫描：7 类模式（`sk-` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制）自查 `hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、推送后同版双 job CI、小黄初审与固定 SHA 终审
