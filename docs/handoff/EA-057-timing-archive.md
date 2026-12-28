# EA-057 防复现重写评测档案交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-057-timing-archive`
基准：`0e02e0a7`（EA-056F 候选；完整 40 位 SHA 见最终回执）
父链：`0e02e0a7` ← `5b220f68` ← `b58e783c` ← `38b7c75e` ← `f31f2ac5` ← `5f62a730`
范围：仅修改 `scripts/e2_timing.py`、`scripts/comparison_timing.py`、`tests/unit/test_e2_timing.py`、`tests/unit/test_comparison_timing.py`，新增本交接文件；未修改 `src/`、产品语义、依赖、锁文件、种子、历史 042/054 归档或真实数据；未合并 `main`、未推送。
贡献归属：AI 按任务卡完成实现、测试、扫描与文档；用户确认方向与红线，任务卡约束属团队；未记录用户亲自实现或逐卡复核。

## 1. 本阶段实际实现

- `scripts/e2_timing.py`
  - 默认输出改为独立目录 `docs/evaluation_runs/enterprise/ea-057-e2-timing-20261228`，运行标识改为 `ea-057-e2-timing-20261228`，新增分支与基准短 SHA（`0e02e0a7`）。
  - 新增 `validate_output_dir` / `prepare_output_dir` / `display_output_path` 与 `ArchiveConflictError`。
  - `write_outputs` 在测量前校验目标、写文件前再次校验并创建；`main` 捕获冲突后返回 `2`，不修改已有文件。
- `scripts/comparison_timing.py`
  - 默认输出改为独立目录 `docs/evaluation_runs/enterprise/ea-057-comparison-timing-20261228`，运行标识、分支、schema（`ea-057-comparison-timing-v1`）、UUID 命名空间与基准短 SHA 一并更新。
  - 新增同样的输出保护与路径脱敏逻辑；`main` 在测量前校验，`write_archive` 写前再次校验并创建。
- 防覆盖规则（两个脚本一致）：拒绝旧 042/054 目录及其子目录、旧目录祖先、符号链接/`..`/大小写等等价路径、已存在文件、非空目录与断裂符号链接；冲突发生在任何写入之前。
- 元数据一致性：`config.json`、`metrics.json`、`report.md` 共用同一 `run_id`、`branch`、`base_short_sha`、`output`、`reproduce_command`；报告标题与复现命令由配置生成，不再硬编码旧卡号、样本量或环境版本；新增「与旧归档分离」说明。
- 路径脱敏：输出位于仓库内时记录仓库相对路径，仓库外统一记录为 `<external>/<目录名>`；报告与配置不写入本机绝对路径或用户名。
- 旧档案只读兼容：未改动 `ea-042-e2-timing-20261227` 与 `ea-054-comparison-timing-20261228` 任何文件；测试仍读取旧归档，并把旧 `run_id` 断言改为旧标识字面量且确认与新 `RUN_ID` 不同。
- 测试覆盖：默认目录第二次写入被拒且首份文件不变、显式新目录成功、旧目录/子目录/等价路径保护、非空目标与文件目标冲突不改原文件、元数据一致与无本机绝对路径、仓库相对与外部路径渲染。

未完成/待验证：runner 自动提交后的候选完整 SHA、推送后的同版双 job CI、初审与固定 SHA 终审；真实模型/数据库/网络/live/holdout 未验证；`comparison_timing.py` 的完整 30 样本 AppTest 性能测量未在本卡重跑（本卡按任务卡只做临时目录模拟）。

## 2. 入口和调用链

1. `e2_timing.py`：`main` → `write_outputs` → `validate_output_dir` → `measure_group` → `build_config` → `build_metrics` → `prepare_output_dir` → 写 `config.json` / `samples.jsonl` / `warmup.jsonl` / `metrics.json` / `report.md`；`display_output_path` 负责复现命令与配置路径脱敏。
2. `comparison_timing.py`：`main` → `parse_args` → `validate_output_dir` → `run_measurement` → `build_config` → `build_metrics` → `write_archive` → `prepare_output_dir` → 写同名 5 个归档文件。
3. 保护判定：`Path.expanduser().resolve(strict=False)` 归一化后，对旧归档目录做包含/被包含判断、`casefold` 前缀比较与 `os.path.samefile`；目标已存在时要求是空目录，否则抛 `ArchiveConflictError`。
4. 复现命令：`UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py`。

## 3. 技术决策

- **独立新目录而非复用旧目录**：新运行标识与输出目录独立，旧 042/054 归档仅只读保留，避免复现时静默覆盖历史评测证据。
- **测量前与写入前双重校验**：`write_outputs` 先校验再测量，写前再校验并创建目录，冲突时既不耗时也不触碰原文件；`comparison_timing.main` 同样在测量前失败快速返回。
- **等价路径判定**：`resolve` 处理符号链接与 `..`，`casefold` 覆盖大小写不敏感文件系统，`samefile` 覆盖同一目录的硬/绑定等价；同时拒绝旧目录的祖先路径。
- **CLI 与写函数分层**：写函数抛 `ArchiveConflictError` 便于调用方与测试断言；CLI 捕获后打印错误并返回 `2`，避免半写入和 traceback。
- **路径脱敏策略**：配置与报告只记录仓库相对路径或 `<external>/<目录名>`，复现命令复用同一渲染函数，避免把本机绝对路径带进归档。
- **决策归属**：范围、红线与验收口径来自任务卡；具体异常类型、路径归一化与测试组织由 AI 提议并实现，待初审/终审确认。

## 4. 运行与测试

环境：CPython 3.11.15，`uv 0.11.10`，断网锁定依赖（含 `agent` extra），缓存 `/tmp/uv-cache-full`。未联网、未安装新依赖、未改锁文件。

| 检查 | 实际命令 | 结果 |
| --- | --- | --- |
| 语法检查 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync python -m py_compile scripts/e2_timing.py scripts/comparison_timing.py` | 通过 |
| 卡面专项 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py` | `48 passed in 0.71s`，0 failed |
| 比较计时回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_comparison_timing.py` | `17 passed in 0.78s`，0 failed |
| 专项+比较合并（最终状态） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py tests/unit/test_comparison_timing.py` | `65 passed in 1.57s`，0 failed |
| 相关回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py tests/unit/test_comparison_timing.py tests/unit/test_agent_graph_resume.py tests/integration/test_agent_resume.py tests/unit/test_workbench_resume.py tests/unit/test_canonical_mainline.py tests/unit/test_comparison_status.py tests/unit/test_comparison_rehearsal.py tests/unit/test_sales_comparison.py` | `151 passed, 7 skipped in 12.14s`，0 failed |
| 非 live 全量（首轮） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `880 passed, 1 failed, 40 skipped, 5 deselected, 10 subtests passed`；失败为既有无关用例 `test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 超时 |
| 失败用例隔离复跑 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.76s` |
| 非 live 全量（复跑） | 同首轮命令 | `881 passed, 0 failed, 40 skipped, 5 deselected, 10 subtests passed in 54.82s` |
| 非 live 全量（最终状态） | 同首轮命令 | `881 passed, 0 failed, 40 skipped, 5 deselected, 10 subtests passed in 54.39s` |
| e2 真实路径 1 样本冒烟 | 临时目录 `e2_timing.py --samples 1 --warmup 0` 连续两次 | 首次退出 0（4 组 `n=1 attempted=1 quality=1/1`），第二次退出 2 并拒绝覆盖；输出在临时目录、未入库，合成数字不作为性能结论 |
| diff 空白检查 | `git diff --check` | 通过（无输出） |
| 敏感模式扫描 | 对 5 个改动/新增文件及 `git diff` 新增行执行任务卡模式扫描 | 0 命中 |

## 5. 问题与风险

- 计时链仍为断网合成替身路径；未验证真实模型、数据库、库存服务、网络、权限隔离或线上延迟，合成数字不能外推为在线性能结论。
- `comparison_timing.py` 的完整 30 样本测量未在本卡重跑，仅以临时目录和合成空记录验证归档写入、保护与元数据一致性；测量主逻辑未改动。
- `e2_timing.py` 的相对 `--output` 现在按仓库根解析（与 `comparison_timing.py` 一致），从非仓库根目录调用时行为与旧版不同。
- 候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审尚待后续流程核实。

## 6. 后续接手

1. 先读两个脚本中的 `validate_output_dir` 与 `write_outputs` / `write_archive`，再对照 `tests/unit/test_e2_timing.py`、`tests/unit/test_comparison_timing.py` 的临时目录用例。
2. 复现顺序：卡面专项 → 比较计时回归 → 相关回归 → 非 live 全量；在临时目录连续运行两次 `e2_timing.py --samples 1 --warmup 0`，确认第二次返回 2 且首份文件字节不变。
3. 适合用户亲自做的小改动：在临时目录把输出指向旧 042 目录或其子目录确认被拒；检查 `config.json` / `metrics.json` / `report.md` 的 `run_id`、`output`、`reproduce_command` 是否一致；runner 推送后核对同版双 job 与候选 SHA。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 实现两个脚本的独立默认目录、防覆盖校验、路径脱敏与元数据统一；新增临时目录模拟测试；执行专项、回归、非 live 全量、diff 与扫描 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现保护与冲突行为，核对归档元数据与推送后的双 job CI | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-057-timing-archive`
- 基准：`0e02e0a7`（EA-056F 候选；完整 40 位 SHA 见最终回执）
- 父链：`0e02e0a7` ← `5b220f68` ← `b58e783c` ← `38b7c75e` ← `f31f2ac5` ← `5f62a730`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `scripts/e2_timing.py`、`scripts/comparison_timing.py`、`tests/unit/test_e2_timing.py`、`tests/unit/test_comparison_timing.py`；新增 `docs/handoff/EA-057-timing-archive.md`
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、`comparison_timing.py` 完整 30 样本重跑、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
