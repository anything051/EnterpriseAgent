# 022 RAG schema 与 A–D 开发集实跑

## 范围和运行环境

本记录归档任务 022 的两次真实模型运行：本地 Qwen 的 A–D 四组，以及强模型 D。两轮均由 `load_development_export()` 读取 v0.4.1 的 development 导出，120 道题、72 道可回答题、48 道不可回答题；配置记录的数据集指纹为 `50344c91d903234501b4c9a8ed90bc63f5ad9a32f33baeb496d731f03dd341d5`。运行产物中的 600 条结果均标记为 `development`。未读取 holdout 文件。

代码提交 `637ac9c0b0d143ae834715443687598716b06406`，锁文件 SHA-256 `c7236549079f8e7759b006bd02481dfd9f79b8dcf82073e207f87c9acf8fea91`；macOS 27.2.1 arm64，Python 3.11.15，PostgreSQL 17.12、pgvector 0.8.1。embedding 使用本机 `bge-m3:latest`，1024 维；重排器为固定 Xenova BGE INT8 导出，文件哈希见配置和归档清单。

| 运行 / 组 | Chat 模型 | 答案正确率（可回答题） | 正确拒答（不可回答题） | 拒答原因正确 | 误拒答（可回答题） | Recall@5 / @10 | 引用支持 | 错误 / 超时 | P50 / P95 延迟（ms） |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 本地 A | Ollama `qwen3.5:9b` | 63/72（87.5%） | 28/48（58.3%） | 18/48（37.5%） | 2/72（2.8%） | 98.6% / 100% | 69/69（100%） | 0 / 0 | 4,506 / 8,391 |
| 本地 B | Ollama `qwen3.5:9b` | 61/72（84.7%） | 23/48（47.9%） | 17/48（35.4%） | 1/72（1.4%） | 98.6% / 100% | 68/68（100%） | 0 / 0 | 5,080 / 8,287 |
| 本地 C | Ollama `qwen3.5:9b` | 61/72（84.7%） | 23/48（47.9%） | 17/48（35.4%） | 1/72（1.4%） | 98.6% / 100% | 68/68（100%） | 0 / 0 | 21,587 / 48,323 |
| 本地 D | Ollama `qwen3.5:9b` | 60/72（83.3%） | 43/48（89.6%） | 29/48（60.4%） | 4/72（5.6%） | 98.6% / 100% | 66/66（100%） | 0 / 0 | 21,587 / 48,322 |
| 强模型 D | OpenAI-compatible `deepseek-chat` | 57/72（79.2%） | 47/48（97.9%） | 45/48（93.8%） | 2/72（2.8%） | 98.6% / 100% | 62/62（100%） | 0 / 0 | 1,866 / 3,156 |

Recall@5/@10 是先计算每道可回答题的必要事实召回，再对 72 道题宏平均；表中按百分比列出，避免将小数分子误读为命中题数。引用支持率按规则可判定的已引用陈述计算，并非全部生成陈述。P50/P95 采用每组 120 条记录的实际端到端阶段延迟。指标由保存的逐题记录重新聚合得到。

本地 D 相比本地 C，多正确拒答 20/48 题，同时可回答题正确数少 1/72，误拒答多 3/72。强模型 D 的拒答率更高，但模型提供方和模型版本不同；这些小样本结果只作开发集描述，不作为泛化或因果结论。

## Token、成本与已观察到的限制

运行器返回的 token 用量按组保存在 `metrics.json`。例如本地 D 记录 generation 为 37,325 input / 4,083 output tokens，semantic review 为 91,826 / 14,158，coverage check 为 18,265 / 5,029；强模型 D 分别为 57,794 / 3,323、140,629 / 7,829 和 25,288 / 2,551。B/C/D 共用部分阶段，不能把各组阶段用量相加当作独立调用总量。Embedding token 数不可得，货币成本没有测量。强模型运行记录到 `deepseek-chat`，服务端具体版本不可核实（artifact digest 为空）。

运行期间 macOS 输出了 ONNX telemetry 持久化提示和 `NetworkStorageDB` 无法访问用户缓存 SQLite 文件的警告；两次运行都完整写出预期记录、无样本错误或超时且退出码为 0。警告来源及其对运行时延的影响未核实。

## 可复核产物

- [本地 A–D 报告](local/report.md)、[指标](local/metrics.json)、[失败清单](local/failures.md)、[配置](local/config.json)、[逐题评分摘要](local/scored-summary.jsonl)、[重聚合核验](local/verification.json)、[文件哈希清单](local/artifacts.json)。
- [强模型 D 报告](strong/report.md)、[指标](strong/metrics.json)、[失败清单](strong/failures.md)、[配置](strong/config.json)、[逐题评分摘要](strong/scored-summary.jsonl)、[重聚合核验](strong/verification.json)、[文件哈希清单](strong/artifacts.json)。
- 评分摘要保留题目 ID、组别、状态、延迟、用量与评分字段，不含题目、答案或来源正文。完整运行器 `samples.jsonl` 留在本机忽略目录 `runs/`，未纳入 Git；原始样本字节数与 SHA-256 保存在 `verification.json` 和 `artifacts.json`。
- 可用 `UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python scripts/summarize_abcd_records.py runs/<run-id> runs/<new-summary-id>` 重新评分和聚合。脚本只读指定运行目录，校验 120 道 development 题及组别，重新计算的 `metrics.json` 必须与原文件逐字节相同。

本地 A–D 运行 ID：`rag-abcd-schema-local-20261216`。强模型 D 运行 ID：`rag-abcd-schema-strong-20261217`。两次运行命令和验收记录见 [022 handoff](../../handoff/022-rag-abcd-schema.md)。
