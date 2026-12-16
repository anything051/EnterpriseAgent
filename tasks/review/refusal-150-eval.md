# refusal-150-eval 执行记录

- branch: `sol/refusal-150-eval`
- base: `81b2f48` (`course-rag/evidence-eval-review`)
- status: **blocked / 未完成真实评测**
- date: 2026-12-16

## 交付与未完成

- [评测状态与口径](../../docs/refusal_eval_150.md)：核实 development 120 题（可答 72、应拒答 48），按过期 16、冲突 12、无证据 20（含 partial 2）列出计划分母。准确率、混淆结果和 5+5 错误案例均标为未测。
- [交接](../../docs/handoff/V0.4.3.md)：调用链、决策、环境阻塞、贡献归属与后续复测要求。
- 拒答逻辑、数据和标签均未修改。旧集 D 组为 1/4=25%，与新 120 题样本不同，禁止直接比较。

## 测试与证据

- `uv run pytest -q`：退出码 2，默认 uv cache 写权限被拒，pytest 未启动。
- `UV_CACHE_DIR=.bridge-uv-cache UV_OFFLINE=1 uv run pytest -q`：退出码 1；锁定的 Pillow 13.0.0 wheel 缺失，网络关闭；pytest 未启动。当前也无模型/数据库配置和 BGE 文件。
- 只读 Python 标签盘点与断言通过：120 个唯一 development ID、72 可答、48 应拒答；development 导出 SHA-256 为 `decebbf80f492fbf690b83640552bbd91d32014fedaa59d382803e90ef220d74`。
- 一次宽泛 `rg` 搜索误回显了锁定文件的部分内容，违反 holdout 红线；没有用于统计、评测或修改。后续只盘点 development，未调用会加载全部数据的官方入口。审查时应保留此偏差记录。
- 真实模型未运行，没有用 mock 输出替代效果。未联网、未推送、未合并。

## 后续

需要在锁定依赖和授权本地服务齐全后，以只读取 development 与对应语料的入口复测，才能验收本卡的实测要求。不能将本次状态记录认定为评测完成。

## 提交状态

未提交。`git add docs/refusal_eval_150.md docs/handoff/V0.4.3.md tasks/review/refusal-150-eval.md` 失败：无法在 worktree 的 `.git` 元数据中创建 `index.lock`（`Operation not permitted`）。未绕过、未推送、未合并。
