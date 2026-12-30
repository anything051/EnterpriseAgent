# EA-079F 记忆归档共存退修交接

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-079f-memory-archive-replay`
基线：`7df3d329`（EA-079 候选；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`7df3d329` ← `147d54bc` ← `4990a1ae` ← `15f687d7` ← `5da55008` ← `923ccf42` ← `6cb25785` ← `a1f82faf`
范围：仅退修专项测试 `tests/unit/test_memory_locate_timing.py` 并新增本交接；未改产品、脚本、既有档案、依赖、锁文件、权限或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；EA-036 继续暂缓。
贡献归属：AI 按任务卡与 20261230T061946Z 退修信完成专项测试退修、回归复跑、空白检查、敏感扫描与本交接；任务方向、范围与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **删除全局同前缀唯一限制**：`test_archive_specs_lock_fixed_directories_and_window_baselines` 不再断言 `family == [spec["directory"]]`；改为仅锁定固定完整目录名、家族前缀一致性与窗口基线（077=6、078=3），同前缀额外目录合法。
- **保留固定名称与精确读取**：`_archive_dir(spec, root=...)` 直接拼接 `archive_root / spec["directory"]`，先断言目录名等于固定完整目录名，再断言目录存在；不扫描家族前缀、不按时间戳选最新、不猜测替代目录。固定原件缺失或被移名时，即使存在同前缀较新/较旧目录，也抛出 `missing fixed archive directory`。
- **完整校验路径抽取为可复用小函数**：`_verify_full_measurement(archive, spec)` 负责规格守卫（协议版本、分支、基准短 SHA、窗口短语、样本/预热规格、run_id）与逐条样本检查及按组统计复算（P50/P95/min/max、窗口请求 min/max/total、delta 均值、预热另列）；`_verify_sensitive_patterns(archive)` 负责 7 类敏感模式与内部标识扫描；`_verify_archive_root(archive_root, spec)` 依次执行目录解析、规格守卫+统计复算、脱敏检查。
- **两版共存正向用例**：`test_fixed_archive_coexists_with_same_prefix_newer_and_older_directories` 参数化覆盖 077 与 078；在隔离临时目录复制固定档案，并放置同前缀较旧（`20200101-000000-deadbeef`）与较新（`20991231-235959-deadbeef`）目录（其 `protocol_version` 被故意改错，若误选任一兄弟目录则校验失败），`_verify_archive_root` 仍精确读取并完整通过固定档案。
- **负向拒绝用例（两版参数化）**：
  - `test_fixed_archive_missing_or_renamed_fails_with_same_prefix_siblings`：固定原件删除或被移名后，即使仍有多个同前缀目录，`_archive_dir` 必须失败，禁止选最新替代。
  - `test_archive_verification_rejects_wrong_protocol_version`：固定档案 `protocol_version` 改错后规格守卫拒绝。
  - `test_archive_verification_rejects_single_row_window_request_swap`：077 单条样本 6→3、078 单条样本 3→6 均被拒绝。
  - `test_archive_verification_recomputes_statistics_and_rejects_drift`：单条样本 `duration_ms` 改动导致与 `metrics.json` 统计不一致时被复算守卫拒绝。
  - `test_archive_verification_rejects_sensitive_patterns`：向固定档案副本注入运行时拼接的 `ghp_` 合成标记时被脱敏检查拒绝。
- **保留当前实跑严格 3 次**：既有 `test_real_measurement_uses_clock_only_around_locate_click` 及合成断言仍严格为 3 次只读 GET；078 真实归档仍严格断言 3 次（total 90），077 仍严格断言 6 次（total 180），未放宽。
- **纠正旧交接错误说明**：旧 EA-079 交接称「新增同前缀重跑归档会失败、需更新 `ARCHIVE_SPECS`」已失效并纠正为：额外同前缀目录合法，无需更新 `ARCHIVE_SPECS`；重跑可用 `--output` 指向一个全新、独立的输出路径（不得覆盖既有档案或受保护的历史归档路径），也可走默认分配生成新的同前缀目录，固定原件校验只读取固定完整目录名。
- **双档实测数据（来源：各自固定目录 `metrics.json`，沿用既有归档，未重新计时）**：

  | 归档 | 协议版本 | 基准短 SHA | 组别 | 有效 | P50/P95 (ms) | 窗口只读 GET |
  | --- | --- | --- | --- | --- | --- | --- |
  | `ea-077-memory-locate-timing-20261230-021247-b928bc6f` | `ea-077-memory-locate-timing-v1` | `5da55008` | working | 30/30 | 75.84 / 111.90 | min=max=6，total=180 |
  | 同上 | 同上 | 同上 | episodic | 30/30 | 77.19 / 112.61 | min=max=6，total=180 |
  | `ea-078-memory-locate-timing-20261230-033950-977ed472` | `ea-078-memory-locate-timing-v1` | `15f687d7` | working | 30/30 | 64.71 / 98.22 | min=max=3，total=90 |
  | 同上 | 同上 | 同上 | episodic | 30/30 | 65.27 / 98.58 | min=max=3，total=90 |

- **未完成/待验证**：runner 敏感扫描与自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、真实模型采纳、live 与 holdout 未验证。按卡面未重新计时。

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

4. 归档校验调用链：`ARCHIVE_SPECS`（077/078 固定完整目录名与协议/基准/窗口规格）→ `_archive_dir(spec, root=...)` 精确拼接固定目录名并校验存在 → `_verify_full_measurement` 做规格守卫与统计复算 → `_verify_sensitive_patterns` 做脱敏扫描；`_verify_archive_root` 将三者串成完整校验路径，供正向共存用例与全部负向用例共用。真实归档用例仍分别调用 `_verify_full_measurement` 与 `_verify_sensitive_patterns`。

## 3. 技术决策

- **精确路径而非家族扫描**：直接读取 `archive_root / spec["directory"]`，从机制上排除“选最新”或“按前缀猜目录”；同前缀兄弟目录只作为共存噪声，不参与候选选择。决策由 AI 按退修信实现。
- **正负向共用完整校验路径**：把规格守卫、统计复算与脱敏检查抽成共享函数，避免负向用例只测一个重新实现的子集；`_verify_archive_root` 保证两版在临时目录里真正跑完完整路径。决策由 AI 提议并实现。
- **兄弟目录故意置为无效**：共存正向用例里较新/较旧目录改错 `protocol_version`，从而证明校验读到的是固定原件而非任一兄弟目录；同时不改动真实归档，保持只读。
- **旧交接更正**：额外同前缀目录合法，未来重跑可用 `--output` 指向全新独立路径，不需要更新 `ARCHIVE_SPECS`；只有固定原件被改名/删除或内容/版本漂移时才应失败。
- **未改产品与脚本**：退修信限定仅改专项测试与交接；产品、计时脚本、既有档案与历史文件均未触碰。

## 4. 运行与测试

环境：CPython 3.11.15，pytest 9.2.0，离线依赖从 `/tmp/uv-cache-full` 同步到项目 `.venv`（`uv sync --offline --extra agent --extra course`），`network=false`。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | 第 2 节第 1 条 | `38 passed in 5.50s`（pass 38 / skip 0 / fail 0），退出码 0 |
| 相关回归（29 文件） | 第 2 节第 2 条 | `302 passed in 87.01s`（pass 302 / skip 0 / fail 0），退出码 0 |
| 非 live 全量首轮 | 第 2 节第 3 条 | `1 failed, 1110 passed, 40 skipped, 5 deselected, 10 subtests passed in 162.53s`；失败为既有 CourseRAG AppTest 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`），退出码 1 |
| 失败用例隔离复跑 | 仅该用例 | `1 passed in 0.89s`，退出码 0 |
| 非 live 全量复跑 | 第 2 节第 3 条 | `1111 passed, 40 skipped, 5 deselected, 10 subtests passed in 135.81s`（pass 1111 / skip 40 / fail 0 / deselected 5），退出码 0 |
| 空白检查 | 见下方命令 | 无空白错误输出 |
| 累计敏感扫描 | 见下方命令，改动测试 + 本交接 | `files_scanned=2 patterns=7 hits=0` |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮 CourseRAG AppTest 超时与 EA-071/EA-075F/EA-076F/EA-077/EA-078/EA-078F/EA-079 记录同类，未改无关代码；隔离与完整复跑均通过，按原始结果保留。专项由 26 增至 38（新增 6 个参数化用例 × 2 版），相关回归由 290 增至 302，全量由 1099 增至 1111。

## 5. 问题与风险

- 本卡只退修专项测试与交接；测试通过不代表产品、脚本或归档已重新实测，实测数字沿用 EA-077/EA-078 既有固定归档。
- 固定原件目录名仍是硬约束：固定目录被改名或删除时必须失败；额外同前缀目录合法，不再要求全局唯一，也不会被选作替代。
- 计时仅覆盖离线合成 AppTest 的「卡内定位点击→本次点击运行返回」；不代表真实浏览器布局/滚动、真实网络、真实 PostgreSQL/Redis/库存服务、真实模型或线上延迟。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑通过，仍需在 runner 固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、runner 敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读本文件与 `docs/handoff/EA-079-memory-archive-replay.md`（旧版被退修说明，注意第 5 节旧「新增同前缀目录会失败」已由本卡纠正）、`docs/handoff/EA-078F-memory-locate-rerun.md`，再对照 `tests/unit/test_memory_locate_timing.py` 的 `ARCHIVE_SPECS`、`_archive_dir`、`_verify_archive_root`、共存与负向用例。
2. 复现顺序：先跑卡面专项，再跑相关回归，最后跑非 live 全量并分列 pass/skip/fail；若 CourseRAG AppTest 超时再次出现，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：在临时目录为固定档案添加一个同前缀较新目录，确认共存用例仍通过；把固定原件目录改名，确认测试明确报缺失而不是选最新目录；把 078 单条样本的 3 改成 6，确认负向用例拒绝。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 删除全局同前缀唯一限制、保留固定目录精确读取、新增两版共存与缺失/改名/版本错误/6↔3 单条/统计漂移/脱敏负向用例、纠正旧交接 `--output` 说明、专项/相关回归/非 live 全量复跑、空白检查、敏感扫描与本交接 | 本文件、`tests/unit/test_memory_locate_timing.py` diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现共存合法与固定原件缺失必败语义，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-079f-memory-archive-replay`
- 基线提交：`7df3d329`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`7df3d329` ← `147d54bc` ← `4990a1ae` ← `15f687d7` ← `5da55008` ← `923ccf42` ← `6cb25785` ← `a1f82faf`
- 候选提交：本分支最终提交（完整 40 位 SHA 见最终回执）；本地未推送、未合并 `main`
- 累计 diff 清单：修改 `tests/unit/test_memory_locate_timing.py`；新增 `docs/handoff/EA-079F-memory-archive-replay.md`；未改产品、脚本或既有档案
- 敏感模式扫描：7 类模式（`sk-` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制）自查 `hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 终审
