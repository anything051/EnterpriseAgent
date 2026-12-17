# real-model-abcd 卡片执行记录

- 分支：`sol/real-model-abcd`
- 基线：`course-rag/evidence-eval-review`
- 结果：真实模型实验未能启动；见 [`docs/real_model_abcd.md`](../../docs/real_model_abcd.md)。四组结果均标记未核实。
- 交接：更新 [`docs/handoff/V0.4.1.md`](../../docs/handoff/V0.4.1.md)。未改动评测核心逻辑或评测数据。
- 验收命令：`UV_CACHE_DIR=/private/tmp/codex-uv-cache UV_OFFLINE=true uv run pytest -q` 在 pytest 启动前失败，uv 离线缓存缺少 `urllib3==2.8.0`（退出码 1）。
- 数据边界：未运行模型、离线替身或评测 CLI。两次范围过宽的搜索意外显示少量锁定题目行，未用于评分或调参；该隔离事件已记入主报告。
- Git：`git add docs/real_model_abcd.md docs/handoff/V0.4.1.md` 因无法在 worktree Git 元数据中创建 `index.lock`（`Operation not permitted`）失败，因此未能创建 commit。没有推送或合并。
