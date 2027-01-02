# EA-113 交接：EA-112F 同版 CI test job 重跑补证

- 任务卡：EA-113（EA 技术负责人 20270102T121721Z PENDING 信，仅补证据、不改候选）
- 分支：`sol/ea-113-ci-test-rerun-evidence`
- 基准（卡面 `base:`）：`9ba7b09a9300e045760cb3cd9c35f6140f291977`（EA-112F 候选，未合并）
- 状态：已确认无同版续跑后，对 run `53291975882` 执行唯一一次 `--failed` 重跑，attempt 2 全绿；本分支仅新增本交接，未改生产实现、测试、断言、CI 工作流、依赖或数据；未合并 main、未推送。

## 1. 本阶段实际实现

1. **前置核查（重跑前）**：
   - `gh run view 53291975882 --repo anything051/EnterpriseAgent --json attempt,status,conclusion,jobs`：`attempt=1`、`status=completed`、`conclusion=cancelled`；`release-containers` job `165038264259` success；`test` job `165038264542` cancelled（步骤 `Test locked runtime` cancelled）。
   - `gh run list --repo anything051/EnterpriseAgent --commit 9ba7b09a9300e045760cb3cd9c35f6140f291977 --limit 20`：同 SHA 仅此一条 run（attempt 1、cancelled），**无续跑在进行或已完成**。
2. **唯一一次重跑**：
   - 执行 `gh run rerun 53291975882 --failed --repo anything051/EnterpriseAgent`（退出码 0）。
   - 仅 `test` job 重跑；`release-containers` 沿用 attempt 1 的成功结果（job 记录 `165057494902`，起止时间 `11:37:57Z`–`11:39:26Z` 与 attempt 1 一致，未重新构建/认证）。
3. **重跑后结果**：attempt 2 `status=completed`、`conclusion=success`（`run_started_at=2027-01-02T12:34:39Z`，`updated_at=2027-01-02T12:46:14Z`）；新 `test` job `165057492430` success，步骤 `Test locked runtime` 运行 `12:34:48Z`–`12:46:12Z`（约 11 分 24 秒），未触及 15 分钟上限。
4. **未改动**：未改工作流/生产/测试/断言/依赖/数据；未触 holdout、未下载公开集、EA-036 未动；未再次重跑。

## 2. 入口和调用链

- 查询命令：`gh run view 53291975882 --repo anything051/EnterpriseAgent --json attempt,status,conclusion,jobs`；`gh api repos/anything051/EnterpriseAgent/actions/runs/53291975882`。
- 重跑命令：`gh run rerun 53291975882 --failed --repo anything051/EnterpriseAgent`。
- 日志拉取：`XDG_CACHE_HOME=/tmp/ea113-ghcache gh run view 53291975882 --repo anything051/EnterpriseAgent --log --job <job_id>`（默认缓存目录 `~/.cache/gh` 在沙盒中不可写，改用 `/tmp` 缓存后成功）。
- CI 测试命令（job 日志内）：`uv lock --check`、`uv build --wheel`、`uv run --locked --extra course --extra agent pytest -m 'not live'`。

## 3. 技术决策

| 决策 | 采用方案 | 替代方案 | 选择依据与局限 | 决策来源 |
|---|---|---|---|---|
| 是否重跑 | 确认 attempt=1 且同 SHA 无其他 run 后，执行一次 `--failed` | 不重跑、直接记录 | 卡面要求先查续跑，确认无后续跑一次 | 按任务卡 |
| 重跑范围 | 仅 `--failed`（只重跑 `test` job） | 全量重跑 run | 复用已成功的 `release-containers` 容器与认证 6/6 证据 | 按任务卡 |
| 日志缓存 | `XDG_CACHE_HOME=/tmp/ea113-ghcache` | 改 `~/.cache/gh` 权限 | 沙盒内仅 `/tmp` 可写，避免越权改动宿主目录 | AI 工程决定 |

## 4. 运行与测试

| 项目 | 命令/方式 | 结果 | 备注 |
|---|---|---|---|
| run 现状（重跑前） | `gh run view 53291975882 --json attempt,status,conclusion,jobs` | attempt 1 / completed / cancelled；release-containers success；test cancelled | 无同版续跑（`gh run list --commit 9ba7b09a` 仅 1 条） |
| 重跑触发 | `gh run rerun 53291975882 --failed` | 退出码 0，生成 attempt 2 | 仅此一次 |
| run 终值（attempt 2） | `gh api .../actions/runs/53291975882` | `run_attempt=2`、`status=completed`、`conclusion=success`、`head_sha=9ba7b09a9300e045760cb3cd9c35f6140f291977`、`updated_at=2027-01-02T12:46:14Z` | — |
| test job（attempt 2） | job `165057492430` | completed / success；步骤 `Test locked runtime` `12:34:48Z`–`12:46:12Z`（684s） | 未超 15 分钟上限 |
| release-containers job（复用） | job `165057494902` | completed / success（`11:37:57Z`–`11:39:26Z`，与 attempt 1 同一执行） | 认证冒烟 6/6 全通过：`course_login_success`、`course_login_wrong_password_rejected`、`course_list_authorized`、`enterprise_thread_list_authorized`、`course_token_rejected_by_enterprise`、`enterprise_token_rejected_by_course` |
| pytest 收集/选中 | test job 日志 | `collected 1624 items / 5 deselected / 1619 selected`；平台 `linux`、Python `3.11.15`、pytest `9.2.0` | — |
| pytest 终值 | test job 日志末行 | **`1619 passed, 5 deselected, 4 warnings in 662.06s (0:11:02)`** | 无 failed / skipped / error |
| 专项计数（日志点阵） | test job 日志 | `test_policy_excerpt_alignment.py` 27 passed；`test_source_read_binding.py` 12；`test_source_response_consistency.py` 21；`test_workbench_scenarios.py` 8（此前 attempt 1 中断于该文件 98% 处，本次完整跑完并达 100%） | 逐文件点阵统计，与总计数一致 |
| warnings（4 条） | test job 日志 `warnings summary` | 3 条 `jieba` `DeprecationWarning`（`jieba/__init__.py:44`、`:46`、`jieba/finalseg/__init__.py:78`）；1 条 `UserWarning`：EA-106 inventory comparison cost summary（`tests/unit/test_inventory_comparison_cost.py`） | 均为既有非阻断警告，无新增失败 |
| 敏感形状自查 / `git diff --check` | 见下节风险说明 | 新增行敏感形状 0 命中；`git diff --check` 退出 0 | 仅本交接文件为新增 |

## 5. 问题与风险

- 本次仅补齐同版 CI 证据；`release-containers` 与认证 6/6 复用 attempt 1 成功结果，未在 attempt 2 重新构建镜像，此点如实记录。
- `test` 步骤本次耗时约 11 分 24 秒，距 15 分钟上限余量约 3.5 分钟；若后续提交增加测试量或 runner 变慢，仍可能触及上限。
- 4 条 warnings 为既有第三方/性能摘要告警，不阻断通过，未做处理（不在本卡范围）。
- 真实浏览器 / 真实模型 / 真实外部服务仍**未验证**（CI 仅跑 `-m 'not live'` 非 live 套件）。
- 未合并 main、未推送；本卡分支不合并。

## 6. 后续接手

1. 读本文件第 4 节即可获得同版完整证据：run `53291975882` attempt 2、test job `165057492430`、`1619 passed, 5 deselected, 4 warnings in 662.06s`。
2. 如需复核：`gh run view 53291975882 --repo anything051/EnterpriseAgent --json attempt,status,conclusion,jobs`；`XDG_CACHE_HOME=/tmp/ea113-ghcache gh run view 53291975882 --log --job 165057492430 | tail -30`。
3. 适合用户亲自做的小改动：把 attempt 2 的测试总耗时与 15 分钟上限的余量记录进 CI 时长看板；或本地复跑 `pytest -m 'not live' tests/unit/test_workbench_scenarios.py` 对比耗时。

## 7. 个人贡献账本

- **AI 已完成**：run 状态核查、唯一一次 `--failed` 重跑、轮询与日志取证、本交接撰写。
- **用户已亲自完成**：无（本卡为执行方补证任务）。
- **计划用户以后完成**：终审/合并决策由 EA 技术负责人与小黄按铁律执行，不在本卡范围。
- 证据链接：https://github.com/anything051/EnterpriseAgent/actions/runs/53291975882 （attempt 2，test job https://github.com/anything051/EnterpriseAgent/actions/runs/53291975882/job/165057492430 ）。
