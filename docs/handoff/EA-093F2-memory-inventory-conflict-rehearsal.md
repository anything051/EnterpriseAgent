# EA-093F2 实际任务字段回读断言退修交接（离线合成）

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-093f2-memory-inventory-conflict-rehearsal`
基线链已核对一致：`dfc5f90e42580634cd5c21511ae985ca86c32258` → `ecb0ab0db742088a9f36ff31d41c1acac42a9d47` → `b8d8860749ac578be0c7856ef2301f01f9b8320a`。
退修依据：`coordination/ea/messages/20261231T054034Z-EA-093F-RETURN-codex-to-muse.md`（唯一缺口：实际任务字段回读断言）。
范围：仅补齐专项测试的唯一退修缺口并新增本交接；未改产品代码、依赖、锁文件、runner、EA-036、公开集或 holdout。

## 1. 退修项逐项落实

| 退修项 | 状态 | 落实方式 |
| --- | --- | --- |
| 在 `_run_group` 两组均直接回读实际任务字段 | 已完成 | 在 `runs = _runs(harness, target_thread)` 与 `assert len(runs) == 1` 后，直接断言 `runs[0]["task"]["region"] == REGION`、`runs[0]["task"]["sku"] == SKU`、`runs[0]["task"]["day"] == "2026-06-02"`。成功组与故障组共用该路径，均执行三条断言；已有全部断言保留。没有以提问文本或 `report` 内容替代实际任务字段核对。 |

## 2. 改动清单

- 修改 `tests/unit/test_memory_conflict_rehearsal.py`：仅新增上述三条任务字段断言。
- 新增 `docs/handoff/EA-093F2-memory-inventory-conflict-rehearsal.md`：本交接文件。
- 未覆盖 `EA-093` / `EA-093F` 交接，未修改其他文件。

## 3. 本地环境与验证

- 本地工作树没有现成 `.venv`；按任务卡硬约束，未新建或同步环境、未执行依赖安装、未运行 `uv run`，也未运行 pytest。
- 因此本地专项、相关与非 live 全量均未执行，不声明任何本地通过结果；统一由同版 CI 实跑，初审侧核对双 job 日志，skip 不计通过。
- 基线链核对：退出码 0。
- 累计 diff 格式检查：`git diff --check dfc5f90e42580634cd5c21511ae985ca86c32258 --` 退出码 0。
- 新增行敏感模式扫描：命中数 0（回执只报命中数）。

## 4. 风险与未核实项

- 本地无现成环境，测试结果、同版 CI 双 job、推送后候选完整 SHA、初审与固定 SHA 终审均未核实。
- 本卡仅离线合成演练；不宣称真实模型采纳、真实库存服务、真实浏览器、区域库存维度或线上效果已验证。
- 未触碰 holdout、公开集与 live 用例；未改 EA-036。
- 贡献归属：AI 按任务卡实施断言修改并完成静态自查；未记录用户亲自编写代码或运行测试。
