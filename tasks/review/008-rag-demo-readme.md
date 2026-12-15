repo: https://github.com/anything051/EnterpriseAgent.git
branch: sol/demo-readme
base: course-rag/evidence-eval-review
level: L0
test: uv run pytest -q

# RAG 项目演示与 README 完善：任务结果

交付文件：`README.md`、`scripts/demo_rag.py`、`docs/rag_offline_demo.md`、`docs/handoff/V1.1.md`。未修改核心逻辑。

- `python scripts/demo_rag.py`：实跑成功，归档 6 项均校验，输出 D/os-lru 有来源答案及 D/neg-unknown 拒答；完整输出见演示文档。
- `uv run pytest -q`：实跑退出码 2。默认 uv 缓存目录写入遇到权限拒绝；设置仓库内缓存重试后，因 `.venv` 不是有效 Python 环境（缺 Python 可执行文件）退出，测试未运行，状态未核实。
- 当前评测数字引用仓库历史归档；默认 V0.4 真实模型效果未核实。历史 C/D 正确率低于 B，D 与 C 正确拒答率相同。

`git add` 被拒绝，不能创建 `.../.git/worktrees/wt-008-rag-demo-readme/index.lock`（`Operation not permitted`）。该 worktree 的 Git 元数据处于当前沙箱可写目录之外。代码与文档留在工作区，尚未提交。

后续需在具备完整依赖及 Git 元数据写权限的 runner 环境重跑卡面 pytest、审阅 diff 并提交。执行方不推送；合并仍须用户单独批准。
