repo: https://github.com/anything051/EnterpriseAgent.git
branch: sol/rag-ablation
base: course-rag/evidence-eval-review
timeout_hours: 2
level: L0
depends: 001-rag-eval-expansion
test: uv run pytest -q

# RAG 消融实验框架：交付审查

实现与离线验证已完成；提交操作被沙箱阻塞。工作分支仍为 `sol/rag-ablation`，基线 `84beacd`。没有推送或合并。

## 改动与证据

- 新入口：`PYTHONPATH=src python -m enterprise_rag.evaluation.ablation run --backend offline`。支持 vector / BM25-only / hybrid RRF / hybrid + rerank × review off / gate，共 8 组。live 后端复用生产 pgvector、BM25S/Jieba、RRF、BGE 和 ModelChat/validate_answer，key 只从环境读取且禁用 `.env`。
- 在固定 `v0.4.0` 的 30 道 development 上实跑 240 条逐题结果：17 可答、13 应拒答；各组错误和审阅故障均为 0。摘要标注 **框架验证，非真实效果**。
- [结果、全部表格及一条命令真实跑法](../../docs/ablation.md)、[紧凑机器摘要](../../docs/ablation_summary.json)、[阶段交接与贡献账本](../../docs/handoff/V0.4.2.md)。原始工件位于忽略目录 `runs/rag-ablation-offline-20261216-final/`，未入库。
- 原始数据指纹：`0a9997909b69bdbf797f01f9093d516f6b3c838c740cd294b9566d236bcc985f`；5 个原始工件与运行源码哈希已独立核对。没有改数据、阈值或提示词来改善阴性结果。

## 实测输出

```text
PYTHONPATH=src python -m unittest discover -s tests/ablation -v
Ran 19 tests in 0.126s
OK
```

`git diff --check` 和新增/修改 Python 文件的 `python -m py_compile` 通过。secret-pattern 扫描无匹配，源文件大小检查通过。

```text
UV_CACHE_DIR=.uv-cache UV_OFFLINE=true uv run pytest -q
× Failed to download pdfminer-six==20260107
Network connectivity is disabled; requested data was not found in the cache.
```

pytest 未开始收集；全量测试、生产 BM25-only pytest 和真实模型 8 组效果均为**未核实**。当前可运行的独立 unittest 与离线实跑不替代这些验收。

## 限制与待办

- 开发集仅 30 题，AI 合成/规则标注、无独立人工双标；mock 指标不可作为论文真实效果。恒定 unsupported 审阅导致全部可答草稿被拒，结果如实保留。
- 数据输入只使用 `v0.4.0`。只读调查初期的一次宽泛搜索输出曾包含 `v0.4.1` 锁定内容，随即停止；未以其运行、调参、修改提示词或选择参数，也未改锁定文件。不能声称整个调查过程从未读取锁定内容。
- `git add` 实测失败：`Unable to create .../.git/worktrees/wt-005-rag-ablation/index.lock: Operation not permitted`。当前 approval_policy=never，不能提升权限或绕过。**commit 尚未完成，待 runner 在自身权限下提交并代推任务分支**。
- 后续须在锁定依赖环境运行 `uv run pytest -q`，并在具备单独评测数据库、BGE 与环境变量凭据后执行 live 命令；不合并 main，合并另等用户明确批准。
