# EA-079 记忆归档精确复读交接

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-079-memory-archive-replay`
基线：`147d54bc`（EA-078F 已合并；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`147d54bc` ← `4990a1ae` ← `15f687d7` ← `5da55008` ← `923ccf42` ← `6cb25785` ← `a1f82faf` ← `e26371ee`
范围：仅改专项测试 `tests/unit/test_memory_locate_timing.py` 与本交接；未改产品、脚本、既有档案、依赖、锁文件、权限或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；EA-036 继续暂缓。
贡献归属：AI 按任务卡完成专项测试精确复读改造、相关回归、非 live 全量复跑、空白检查、敏感扫描与交接；任务方向、范围与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **改为固定完整目录名精确读取**：`_archive_dir(spec)` 不再按 `prefix` 扫描 `ARCHIVE_ROOT` 后猜测目录，而是直接拼接固定完整目录名 `ARCHIVE_ROOT / spec["directory"]`，先断言 `archive.name == spec["directory"]`，再断言目录存在；缺失时抛出带固定目录名的 `AssertionError`，不再走任何前缀匹配或替代候选。
- **新增基线锁定用例**：`test_archive_specs_lock_fixed_directories_and_window_baselines` 锁定 `ARCHIVE_SPECS` 恰为 `ea-077`/`ea-078` 两项，`window_requests` 分别固定为 `6`/`3`、`window_total` 为 `window_requests * 30`（180/90），并断言每个家族前缀下实际只存在该固定完整目录，出现额外或漂移目录时显式失败。
- **新增缺失/漂移负向用例**：`test_archive_dir_rejects_missing_and_drifted_directories` 在临时目录下验证：固定目录缺失时 `_archive_dir` 明确失败；仅存在同前缀但目录名漂移的目录时仍明确失败（不猜测替代）；固定完整目录存在时精确返回该目录。
- **沿用双档数据复核**：既有 `test_archived_full_measurement_matches_metrics_and_denominators` 与 `test_archived_files_have_no_identifiers_or_sensitive_patterns` 继续对两份固定完整目录逐条复核 077=6 次、078=3 次窗口请求契约、60 条正式样本 + 6 条预热样本、统计重算与敏感模式扫描；未重新计时、未改动任何归档。
- **双档基线复核结果（来源：各自固定目录 `metrics.json`，仅离线 AppTest 观测）**：

  | 归档 | 协议版本 | 基准短 SHA | 组别 | 有效 | P50/P95 (ms) | 窗口只读 GET |
  | --- | --- | --- | --- | --- | --- | --- |
  | `ea-077-memory-locate-timing-20261230-021247-b928bc6f` | `ea-077-memory-locate-timing-v1` | `5da55008` | working | 30/30 | 75.84 / 111.90 | min=max=6，total=180 |
  | 同上 | 同上 | 同上 | episodic | 30/30 | 77.19 / 112.61 | min=max=6，total=180 |
  | `ea-078-memory-locate-timing-20261230-033950-977ed472` | `ea-078-memory-locate-timing-v1` | `15f687d7` | working | 30/30 | 64.71 / 98.22 | min=max=3，total=90 |
  | 同上 | 同上 | 同上 | episodic | 30/30 | 65.27 / 98.58 | min=max=3，total=90 |

  两档预热各 6 条（每组 3 条）另列不计入统计；零写入、零重复请求、零失败。
- **未完成/待验证**：本地候选完整 SHA 的 runner 扫描与推送、推送后同版双 job CI、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、真实模型采纳、live 与 holdout 未验证。按卡面「不需重新计时」，未重跑计时脚本。

## 2. 入口和调用链

1. 卡面专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_memory_locate_timing.py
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

4. 归档读取调用链：`ARCHIVE_SPECS`（两份固定完整目录名与协议/基准/窗口规格）→ `_archive_dir(spec)` 直接校验固定完整目录存在 → 读取 `config.json` / `metrics.json` / `samples.jsonl` / `warmup.jsonl` / `report.md` → 逐行断言窗口请求数与零写入 → 按组重算统计并与 `metrics.json` 对比 → 敏感模式扫描；另由 `test_archive_specs_lock_fixed_directories_and_window_baselines` 与 `test_archive_dir_rejects_missing_and_drifted_directories` 锁定目录名与失败语义。

## 3. 技术决策

- **直接精确路径而非前缀发现**：前缀匹配会在目录改名或新增候选时依赖额外断言，容易被误解为“猜目录”；改为 `ARCHIVE_ROOT / spec["directory"]` 直接读取固定完整目录名，缺失即带明确信息失败。替代方案是继续前缀扫描，但无法直观体现“精确读取固定目录名”，故不采用。
- **目录漂移单独显式守卫**：`family_prefix` 仅用于漂移守卫测试（断言家族下只存在固定目录），不参与归档读取路径；这样既保证读取按固定全名，也能在新增/改名目录时显式失败而不是静默跳过。
- **负向用例使用临时目录**：通过 `monkeypatch` 把 `ARCHIVE_ROOT` 指向 `tmp_path`，不触碰真实归档即可验证缺失与漂移行为。
- **不重新计时**：任务卡明确“不需重新计时”，本卡仅复核既有 077/078 双档数据与契约；所有数字引用固定目录内既有 `metrics.json`，未产生新指标。

## 4. 运行与测试

环境：CPython 3.11.15，pytest 9.2.0，离线依赖已同步至项目 `.venv`（`UV_CACHE_DIR=/tmp/uv-cache-full uv sync --offline --locked --extra agent`），`network=false`。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | 第 2 节第 1 条 | `26 passed in 2.84s`（pass 26 / skip 0 / fail 0），退出码 0 |
| 相关回归（29 文件） | 第 2 节第 2 条 | `290 passed in 86.16s`（pass 290 / skip 0 / fail 0），退出码 0 |
| 非 live 全量首轮 | 第 2 节第 3 条 | `1 failed, 1098 passed, 40 skipped, 5 deselected, 10 subtests passed in 165.40s`；失败为既有 CourseRAG AppTest 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`），退出码 1 |
| 失败用例隔离复跑 | 仅该用例 | `1 passed in 0.93s`，退出码 0 |
| 非 live 全量复跑 | 第 2 节第 3 条 | `1099 passed, 40 skipped, 5 deselected, 10 subtests passed in 138.30s`（pass 1099 / skip 40 / fail 0 / deselected 5），退出码 0 |
| 空白检查 | 沙盒禁写 `.git`，改用 `git diff --check -- tests/unit/test_memory_locate_timing.py` 与 `git diff --no-index --check /dev/null docs/handoff/EA-079-memory-archive-replay.md` | 无空白错误输出（新增文件 `--no-index` 因内容差异返回 1，属预期） |
| 敏感模式扫描 | 改动测试 + 本交接，7 类模式 | `files_scanned=2 patterns=7 hits=0` |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮 CourseRAG AppTest 超时与 EA-071/EA-075F/EA-076F/EA-077/EA-078/EA-078F 记录同类，未改无关代码；隔离与完整复跑均通过，按原始结果保留。专项由 24 增至 26，相关回归由 288 增至 290，全量由 1097 增至 1099。

## 5. 问题与风险

- 本卡只改专项测试与交接；测试通过不代表产品、脚本或归档已重新实测，实测数字沿用 EA-077/EA-078 既有固定归档。
- 固定目录名与家族漂移守卫是硬断言：若未来新增同前缀重跑归档或改名，测试会显式失败，需要显式更新 `ARCHIVE_SPECS` 并复核口径，而不是静默扩成多档或猜测替代。
- 计时仅覆盖离线合成 AppTest 的“卡内定位点击→本次点击运行返回”；不代表真实浏览器布局/滚动、真实网络、真实 PostgreSQL/Redis/库存服务、真实模型或线上延迟。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑通过，仍需在 runner 固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、runner 敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读本文件与 `docs/handoff/EA-078F-memory-locate-rerun.md`、`docs/handoff/EA-078-memory-locate-rerun.md`、`docs/handoff/EA-077-memory-locate-timing.md`，再对照 `tests/unit/test_memory_locate_timing.py` 的 `ARCHIVE_SPECS`、`_archive_dir`、`test_archive_specs_lock_fixed_directories_and_window_baselines` 与 `test_archive_dir_rejects_missing_and_drifted_directories`。
2. 复现顺序：先跑卡面专项，再跑相关回归，最后跑非 live 全量并分列 pass/skip/fail；若 CourseRAG AppTest 超时再次出现，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把 `_archive_dir` 临时改回按 `family_prefix` 扫描，确认漂移负向用例失败；把 `ea-077` 的 `window_requests` 改为 3，确认 077 基线断言失败；临时重命名 078 固定归档目录，确认测试明确报缺失而不是静默跳过。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 将归档读取改为固定完整目录名精确读取、新增基线锁定与缺失/漂移负向测试、专项/相关回归/非 live 全量复跑、空白检查、敏感扫描与本交接 | 本文件、`tests/unit/test_memory_locate_timing.py` diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现固定完整目录读取与缺失/漂移显式失败，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-079-memory-archive-replay`
- 基线提交：`147d54bc`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`147d54bc` ← `4990a1ae` ← `15f687d7` ← `5da55008` ← `923ccf42` ← `6cb25785` ← `a1f82faf` ← `e26371ee`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未推送、未合并 `main`；候选完整 SHA 见最终回执
- 累计 diff 清单：仅修改 `tests/unit/test_memory_locate_timing.py`；新增 `docs/handoff/EA-079-memory-archive-replay.md`；未改产品、脚本或既有档案
- 敏感模式扫描：7 类模式（`sk-` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制）自查 `hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 终审
