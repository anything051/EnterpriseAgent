# EA-057F 计时档案复现与防覆盖退修交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-057f-timing-archive`
基准：`12ab5c2b`（EA-057 候选；原始主线基准 `0e02e0a7`；完整 40 位 SHA 见最终回执）
父链：`12ab5c2b` ← `0e02e0a7` ← `5b220f68` ← `b58e783c` ← `38b7c75e` ← `f31f2ac5` ← `5f62a730`
范围：仅修改 `scripts/e2_timing.py`、`scripts/comparison_timing.py`、`tests/unit/test_e2_timing.py`、`tests/unit/test_comparison_timing.py`，新增本交接文件；未修改 `src/`、产品语义、依赖、锁文件、种子、历史 042/054 归档或真实数据；未合并 `main`、未推送。
贡献归属：AI 按任务卡完成退修实现、测试、扫描与文档；用户确认方向与红线，任务卡约束属团队；未记录用户亲自实现或逐卡复核。

## 1. 本阶段实际实现

- 默认运行分配与运行标识（两脚本一致）
  - 删除固定 `DEFAULT_OUTPUT` / `RUN_ID`；新增 `new_run_id`（UTC 时间戳 + 8 位小写十六进制短令牌）、`allocate_default_output`（`os.mkdir` 独占创建目录，碰撞自动重试）与固定 `PROTOCOL_VERSION`。
  - `e2_timing.py` 默认每次在 `ARCHIVE_ROOT` 下新建 `ea-057f-e2-timing-<时间>-<令牌>` 目录，且 `run_id` 与目录名一致；`comparison_timing.py` 同样新建 `ea-057f-comparison-timing-...` 目录。
  - 显式 `--output` 指向已使用或非空路径时仍返回 `2`，不修改原文件；显式空目录可首次写入。
- 复现命令与归档脱敏
  - `build_reproduce_command` 只从受控参数 `samples` / `warmup` 重建命令；命令不再携带 `--output`，直接运行会分配新的默认目录，不会写回已用或占位路径。
  - `build_config` 不再接受原始 `command` 字符串；归档保存 `protocol_version`、独立 `run_id`、`reproduce_parameters` 与重建后的 `reproduce_command`。
  - `display_output_path` 对仓库内路径保留仓库相对路径，对仓库外路径统一记为 `<external>`，不再记录外部末级目录名，避免泄漏用户路径或用户名。
- 断链与并发覆盖修复
  - `validate_output_dir` 在 `resolve()` 之前沿原始路径及祖先检查悬空符号链接，直接拒绝断链；同时捕获解析失败并转为 `ArchiveConflictError`。
  - 写入改为 `_exclusive_output_dir` 上下文：校验后在目标内以 `O_CREAT | O_EXCL` 独占创建锁文件，拿到锁后再核对目录仅含锁文件，写完后删除锁；并发写入同一空目录时只有一个写入者成功，另一个被拒绝且不覆盖文件。
- 测试补充
  - 临时目录模拟两次默认运行互异且独立 `run_id`、显式同路径冲突原文件字节不变、复现命令参数重解析并可直接运行、外部路径脱敏、断链拒绝、并发写入竞争冲突。
  - 保留历史 042/054 归档只读断言、旧运行标识与新标识分离、计时口径与权限/只读边界测试。

未完成/待验证：runner 自动提交后的候选完整 SHA、推送后的同版双 job、初审与固定 SHA 终审；真实模型/数据库/网络/live/holdout 未验证；`comparison_timing.py` 完整 30 样本 AppTest 测量未在本卡重跑（本卡按要求使用临时目录与测试替身）。

## 2. 入口和调用链

1. `e2_timing.py`：`main` → `parse_args` → `write_outputs` → 默认 `allocate_default_output` 或显式 `validate_output_dir` → `measure_group` → `build_config` → `build_metrics` → `_exclusive_output_dir` → 写 `config.json` / `samples.jsonl` / `warmup.jsonl` / `metrics.json` / `report.md`。
2. `comparison_timing.py`：`main` → `parse_args` → 默认 `allocate_default_output` 或显式 `validate_output_dir` → `run_measurement` → `build_config` → `build_metrics` → `write_archive` → `_exclusive_output_dir` → 写同名 5 个归档文件。
3. 保护判定：`_reject_broken_symlinks` 先于 `Path.resolve(strict=False)`；旧归档包含/被包含、`casefold` 前缀、`os.path.samefile`、非目录、非空目录与并发锁均抛 `ArchiveConflictError`。
4. 复现命令：`build_reproduce_command` 只输出 `--samples` 与 `--warmup`；直接运行会触发默认新目录分配。

## 3. 技术决策

- **每次默认运行独立目录与 `run_id`**：避免复现命令写回已用路径；`os.mkdir` 独占分配避免同名竞争；`run_id` 使用短令牌，避免触发长十六进制/UUID 扫描规则。
- **固定口径版本与运行标识分离**：`protocol_version` 固定描述测量口径，`run_id` 仅标识单次运行，避免把口径版本当作运行目录。
- **受控参数重建复现命令**：不保存原始命令行或外部路径；`samples` / `warmup` 经校验后重建，既可直接运行又不泄漏本机信息。
- **外部路径不记录末级名**：外部目录末级名可能包含用户名或临时任务名，统一记为 `<external>`，仓库内路径保留相对路径。
- **断链先于 resolve 检查**：`resolve(strict=False)` 会把悬空链接解析成不存在的目标而丢失链接信息，因此先按原始绝对路径及祖先检查。
- **独占锁替代检查后创建**：空目录校验与写入之间存在竞争窗口；在目标内用 `O_EXCL` 锁文件独占认领，再二次核对目录内容，避免并发覆盖。

## 4. 运行与测试

环境：macOS，CPython 3.11.15（项目 `.venv`），离线锁文件同步 `UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent`；未使用网络、外部服务、密钥或 holdout。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 专项（最终状态） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py tests/unit/test_comparison_timing.py` | `74 passed in 1.52s`，0 failed |
| 相关回归（最终状态） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py tests/unit/test_comparison_timing.py tests/unit/test_agent_graph_resume.py tests/integration/test_agent_resume.py tests/unit/test_workbench_resume.py tests/unit/test_canonical_mainline.py tests/unit/test_comparison_status.py tests/unit/test_comparison_rehearsal.py tests/unit/test_sales_comparison.py` | `160 passed, 7 skipped in 11.84s`，0 failed |
| 非 live 全量（首轮） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `889 passed, 1 failed, 40 skipped, 5 deselected, 10 subtests passed in 80.30s`；失败为既有无关用例 `test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 超时 |
| 失败用例隔离复跑 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.81s` |
| 非 live 全量（复跑） | 同首轮命令 | `890 passed, 40 skipped, 5 deselected, 10 subtests passed in 53.56s`，0 failed |
| e2 临时目录 CLI 冒烟 | 临时目录连续两次 `e2_timing.py --output <tmp>/run --samples 1 --warmup 0` | 首次退出 0、第二次退出 2 并拒绝覆盖；`output=<external>`，`reproduce_command` 无 `--output`；输出在临时目录并自动清理，合成数字不作性能结论 |
| diff 空白检查 | `git diff --check` | 通过（无输出） |
| 敏感模式扫描 | 对 5 个改动/新增文件及 `git diff` 新增行执行任务卡指定 7 类模式扫描 | `files_scanned=5 patterns=7 hits=0` |

## 5. 问题与风险

- 计时链仍为断网合成替身路径；未验证真实模型、数据库、库存服务、网络、权限隔离或线上延迟，合成数字不能外推为在线性能结论。
- `comparison_timing.py` 完整 30 样本 AppTest 测量未在本卡重跑；测量主逻辑未改动。
- 默认运行会在 `docs/evaluation_runs/enterprise` 下产生新的未跟踪目录；本卡未执行会落盘到仓库的默认测量，避免把临时测量产物带入提交。
- 候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审尚待后续流程核实。

## 6. 后续接手

1. 先读两个脚本中的 `new_run_id`、`allocate_default_output`、`_reject_broken_symlinks`、`_exclusive_output_dir`、`build_reproduce_command`，再对照两个测试文件中的临时目录与并发用例。
2. 复现顺序：卡面专项 → 比较计时回归 → 相关回归 → 非 live 全量；在临时目录验证两次默认运行产生不同目录与 `run_id`，显式同路径第二次返回 `2` 且首份文件不变。
3. 适合用户亲自做的小改动：把复现命令复制到仓库根运行一次，确认生成新目录而不是写回旧档案；检查 `config.json` / `metrics.json` / `report.md` 中 `protocol_version`、`run_id`、`output`、`reproduce_command` 是否一致；runner 推送后核对同版双 job。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 实现两脚本默认新目录/独立 `run_id`、受控复现命令、外部路径脱敏、断链与并发保护；补充测试；执行专项、回归、全量、diff 与扫描 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现默认分配、显式冲突与复现命令，核对归档元数据与推送后的双 job CI | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-057f-timing-archive`
- 基准：`12ab5c2b`（EA-057 候选；原始主线基准 `0e02e0a7`；完整 40 位 SHA 见最终回执）
- 父链：`12ab5c2b` ← `0e02e0a7` ← `5b220f68` ← `b58e783c` ← `38b7c75e` ← `f31f2ac5` ← `5f62a730`
- 继承链与主线差异：`origin/main` 为 `0e02e0a7`（与原始基线一致），HEAD 相对其领先 1 个已提交候选；叠加本卡工作区改动后累计涉及 2 个脚本、2 个测试文件、2 个交接文件（EA-057 与 EA-057F），未改 `src/`、依赖或历史归档。本地 `main` 引用为旧提交 `16680d4`，本卡未改动任何 `main` 引用。
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `scripts/e2_timing.py`、`scripts/comparison_timing.py`、`tests/unit/test_e2_timing.py`、`tests/unit/test_comparison_timing.py`；新增 `docs/handoff/EA-057F-timing-archive.md`
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、`comparison_timing.py` 完整 30 样本重跑、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
