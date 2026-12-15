# CourseRAG 检索与证据审阅消融

## 实验状态

本次已完成 **框架验证，非真实效果**。在固定的 `course-rag-v0.4.0` 30 题开发集上，各配置各运行 1 次，共 240 条逐题样本（8 组 × 30 题）。数据指纹为 `0a9997909b69bdbf797f01f9093d516f6b3c838c740cd294b9566d236bcc985f`。其中可答 17 题，应拒答 13 题（no_answer 3、conflict 3、expired 5、partial 2）。该版本全部是 development split；本次运行器只固定读取此版本，不接受 holdout 或其他数据路径。

| 检索 / 审阅 | 可答准确率 | 正确拒答率 | 拒答原因准确率 | P50 / P95 ms | 错误 / 审阅故障 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Vector / 关闭 | 0/17 (0.00%) | 0/13 (0.00%) | 0/13 (0.00%) | 0.018 / 0.023 | 0 / 0 |
| Vector / 开启 | 0/17 (0.00%) | 13/13 (100.00%) | 3/13 (23.08%) | 0.020 / 0.027 | 0 / 0 |
| BM25 / 关闭 | 14/17 (82.35%) | 0/13 (0.00%) | 0/13 (0.00%) | 0.153 / 0.215 | 0 / 0 |
| BM25 / 开启 | 0/17 (0.00%) | 13/13 (100.00%) | 3/13 (23.08%) | 0.157 / 0.218 | 0 / 0 |
| 混合 RRF / 关闭 | 5/17 (29.41%) | 0/13 (0.00%) | 0/13 (0.00%) | 0.178 / 0.249 | 0 / 0 |
| 混合 RRF / 开启 | 0/17 (0.00%) | 13/13 (100.00%) | 3/13 (23.08%) | 0.181 / 0.252 | 0 / 0 |
| 混合 RRF + 重排 / 关闭 | 12/17 (70.59%) | 0/13 (0.00%) | 0/13 (0.00%) | 0.195 / 0.265 | 0 / 0 |
| 混合 RRF + 重排 / 开启 | 0/17 (0.00%) | 13/13 (100.00%) | 3/13 (23.08%) | 0.198 / 0.267 | 0 / 0 |

这些数字只证明框架会逐题执行开关组合、复用同一草稿、聚合指标并测量耗时。离线替身明确采用 `tests/conftest.py::TestEmbedding` 的三维固定规则、字符级参考 BM25、token overlap 重排、首候选回答，以及 `CountingChat` 式恒定 unsupported 审阅；这些替身无法代表 BM25S/Jieba、BGE、生成模型或审阅层的效果。审阅替身对所有可答草稿都拒绝，因此表中“审阅开启”的答题率和正确拒答率是替身行为，不能用来声称真实审阅层收益。

延迟单位为毫秒，包含检索、生成替身及审阅替身；backend 构造和入库不计入。离线首次运行使用 Python 3.13.13、macOS arm64、pypdf 6.11.0；数据清单要求 pypdf 7.1.1，但本语料为 Markdown，实测 gold span 校验通过。参考 BM25 / 固定向量与生产 BM25S、真实 Embedding 的速度不可比较。表格的细小差异会随机器负载变化。

## 复现

离线框架验证（需本机可导入 pydantic/pypdf；不需数据库、模型服务或 API Key）：

```sh
PYTHONPATH=src python -m enterprise_rag.evaluation.ablation run --backend offline
```

真实开发集运行使用生产 `Retriever`、Postgres/pgvector、BM25S + Jieba、RRF、固定哈希 BGE ONNX 重排器，以及配置的真实 Chat/Embedding。需先配置并迁移一个可写的独立评测数据库；安装项目锁定依赖并设置以下环境变量。API Key 只从环境变量读取，程序禁用 `.env`，运行配置和逐题产物不会写入 Key：

```sh
RAG_CHAT_PROVIDER=openai RAG_CHAT_MODEL="${RAG_CHAT_MODEL:?}" RAG_CHAT_API_KEY="${RAG_CHAT_API_KEY:?}" RAG_EMBEDDING_PROVIDER=openai RAG_EMBEDDING_MODEL="${RAG_EMBEDDING_MODEL:?}" RAG_EMBEDDING_REVISION="${RAG_EMBEDDING_REVISION:?}" RAG_EMBEDDING_DIMENSION="${RAG_EMBEDDING_DIMENSION:?}" RAG_EMBEDDING_API_KEY="${RAG_EMBEDDING_API_KEY:?}" RAG_DATABASE_URL="${RAG_DATABASE_URL:?}" RAG_RERANKER_DIR="${RAG_RERANKER_DIR:?}" uv run --locked --extra rerank python -m enterprise_rag.evaluation.ablation run --backend live
```

真实模型命令未在本次执行：本次未提供 API 凭据、数据库或 BGE 文件，且默认断网。正式运行会将 backend 构造与语料入库排除在问答延迟外；冷启动首个检索会包含 Jieba/BGE 懒加载延迟。模型推理费用、GPU/能耗和供应商随机性未测量。真实命令不会读取旧 `.env`；输出记录模型标识、数据/提示词/代码哈希、依赖、Postgres 版本和 pgvector 版本。

复算或检验运行目录完整性：

```sh
PYTHONPATH=src python -m enterprise_rag.evaluation.ablation summarize runs/<run-id>
```

默认产物写入 git 忽略的 `runs/<run-id>/`：`config.json`、`samples.jsonl`、`metrics.json`、`summary.csv`、`report.md` 和哈希清单。提交文档摘要与复现脚本，不提交这些逐题结果、数据副本或模型产物。

本次实跑的机器可读摘要在 [ablation_summary.json](ablation_summary.json)，记录原始配置、源代码、逐题工件的 SHA-256 及实测指标；原始逐题工件约 1.65 MB，保留在本地忽略目录。交付前已验证 5 个工件哈希和运行记录中的全部源代码哈希。复跑可重现替身预测，时间分位数会随负载变化。

实际执行的独立测试：`PYTHONPATH=src python -m unittest discover -s tests/ablation -v`，19 项通过（0.126 秒）。覆盖开关配对、评分、错误/审阅故障、复算、输入哈希和 holdout 拒绝。任务卡 `UV_CACHE_DIR=.uv-cache UV_OFFLINE=true uv run pytest -q` 因未缓存的 `pdfminer-six==20260107` 且断网，在 pytest 收集前失败；全量 pytest 和生产 BM25-only 新增 pytest 用例状态为**未核实**。

## 评分口径与局限

- 可答准确率分母是 17 道可答题；必须满足全部已标注事实规则，拒答、错误和无答案均算错。
- 正确拒答率与拒答原因准确率分母都是 13 道不可答题。错误、作答、`review_unavailable` 不算正确拒答；拒答原因须与预标原因一致。
- P50/P95 使用与现有评测器相同的线性插值；错误仍计入延迟。逐题按种子打乱问题和检索配置。关闭/开启审阅共享同一检索结果和草稿，审阅组计入审阅耗时。
- 开发集仅 30 题，材料和新增标签为 AI 合成规则数据，没有独立人工双标。这些结果不能作为论文最终效果或盲测结论。
- 离线后端是测试替身，不执行生产 BM25S、BGE 或真实 Chat。真实后端需要外部服务，目前未核实。
- v0.4.1 另含 120 道 development 和 30 道锁定 holdout；本任务不读取它们运行、调参或选模型。后续如需扩展，须单独登记开发集版本与样本数，保持 holdout 锁定。
