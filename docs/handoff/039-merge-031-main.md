# 039 合并冲突解决记录（031 × main）

## 本阶段实际实现

- 目标：将 `origin/main`（含 033 分级记忆、034 MCP、036 可观测性）合入 `sol/tool-calling-text2sql`，保留双方功能。
- 冲突文件：`src/enterprise_rag/apps/enterprise_agent/api.py`（唯一冲突文件）。
- 结果：main 侧记忆/会话/关闭钩子与 031 侧 `tool_calling` 参数、`/agent/tool-query` 路由均保留。
- 其余 main 变更按原样合入，未修改无关代码。

## 冲突解法

- 以 main 版本为基础，保留 `MemoryService`、`/memories*` 路由、`memory_context` 注入、`SessionService(..., memory_service=memory)` 与 `shutdown_hooks`。
- 合入 031 新增：`ToolCallingAgent/ToolQueryRequest/ToolQueryResponse` 导入、`create_enterprise_app(..., tool_calling=None)` 参数、`POST /agent/tool-query` 路由。
- `AgentWorkflow` / `SessionService` 继续采用 main 的延迟导入方式，避免循环依赖。

## 运行与测试

- 命令：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`
- 结果：`137 passed, 33 skipped, 3 warnings, 10 subtests passed in 1.61s`（跳过项为缺少 langgraph 或未配置外部数据库/实时模型，与本次冲突无关）。

## 问题与风险

- 执行沙盒将 worktree 的 git 元数据目录设为只读，`git merge origin/main` 无法写入 `ORIG_HEAD`；本次通过 `git archive` 将 main 非冲突文件写入工作区并手工合并 `api.py`，由 runner 暂存提交，因此不会生成 merge commit，但文件内容等价于合并结果。

## 个人贡献账本

- AI 已完成：冲突分析、文件合并、测试验证、本记录。
- 用户已亲自完成：无（本卡为 AI 执行的合并冲突解决）。
- 计划用户以后完成：审查 diff 并确认合并结果。
