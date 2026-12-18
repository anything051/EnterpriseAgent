# 036 可观测性与并发压测

## 1. 本阶段实现

- 在 `RAGService.ask` 主链路记录结构化 `QueryTrace`：检索阶段命中 ID、混合检索/重排状态、生成是否执行、拒答原因、检索/嵌入/向量/词法/融合/重排/生成/审阅各段耗时、Provider 返回的 token 与启发式 token 估算。
- 默认将每次问答 trace 写入 `runs/traces/<trace_id>.json`（可用 `RAG_TRACE_DIR` 覆盖），使用临时文件 + 原子重命名，文件权限 `0600`；目录不可写时只记录脱敏告警，不影响问答结果。
- `QuestionResponse` 新增 `trace_id`，响应头同时返回 `X-Trace-ID`。通用 API 提供 `GET /traces/{trace_id}`，CourseRAG 提供同名路由，均复用现有鉴权；查询结果只返回同 `app_id`/授权集合的记录。
- 日志只记录 `trace_id`、请求 ID、状态、拒答原因、命中数和耗时，不记录问题、答案、证据正文、令牌或异常文本。Trace 文件只保存问题 SHA-256 与字符数，不保存原始问题、答案或证据正文。
- token 估算口径固定为 `cjk_char_plus_ceil_non_cjk_chars_div_4_v1`：CJK 字符按 1 token、非 CJK 字符按 4 字符 1 token 向上取整；它不包含系统提示词和 JSON Schema 开销，不能当作账单或上下文窗口保证。

## 2. 入口与查询

问答入口：

- 通用 API：`POST /questions`
- CourseRAG：`POST /courses/{course_id}/questions`

Trace 查询：

```text
GET /traces/{trace_id}
Authorization: Bearer <与问答相同的应用令牌>
```

响应中的 `trace_id`、`X-Trace-ID`、`X-Request-ID` 在当前 HTTP 入口保持一致。Trace 字段结构见 `src/enterprise_rag/core/observability.py`；检索分段计时见 `src/enterprise_rag/core/retrieval.py`。

## 3. 压测口径

测试日期：2026-12-18（北京时间 21:04–21:07）。环境为单机本地 PostgreSQL 17.12、Ollama 与本仓库进程内 ASGI；每个并发档位发送 20 个独立 `/questions` 请求，先做 1 次预热（不计入档位统计）。

真实模式（`--mode real`）：

- Chat：`qwen3.5:9b`，真实 Ollama 调用。
- Embedding：`nomic-embed-text:latest`，真实 Ollama 调用，维度 768。
- 检索：`hybrid`（向量 + BM25 + RRF）。
- 重排：未配置 BGE ONNX 产物，`reranker_dir=None`，因此 `rerank_status=disabled`、`rerank_ms=0`，本轮不宣称重排性能。
- 证据审阅：`validation_mode=off`，本轮不压审阅阶段。
- 结果文件：`docs/enterprise/036-observability-loadtest-results/real-20261218.json`。

合成模式（`--mode synthetic`）：

- 仅替换 Embedding/Chat 为确定性测试替身，仍使用真实 PostgreSQL、混合检索、FastAPI 路由和文件 Trace。
- 目的仅是隔离非推理路径开销，**不是模型能力或真实生成性能结果**。
- 结果文件：`docs/enterprise/036-observability-loadtest-results/synthetic-20261218.json`。

## 4. 实测结果

### 4.1 真实模型路径（qwen3.5:9b + nomic-embed-text）

来源：`docs/enterprise/036-observability-loadtest-results/real-20261218.json`。每档 20 次，错误率按 HTTP 非 200/异常计算。

| 并发 | 吞吐 (req/s) | 成功吞吐 (req/s) | P50 (ms) | P95 (ms) | 错误率 | 拒答率 | trace 落盘/查询 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.583 | 0.583 | 1511.26 | 3124.40 | 0.0% | 0.0% | 20/20，查询 200 |
| 5 | 0.634 | 0.634 | 7796.97 | 7994.06 | 0.0% | 0.0% | 20/20，查询 200 |
| 10 | 0.625 | 0.625 | 15715.44 | 16057.18 | 0.0% | 0.0% | 20/20，查询 200 |
| 20 | 0.515 | 0.515 | 20956.15 | 36477.50 | 0.0% | 0.0% | 20/20，查询 200 |

各阶段 P50（ms，来自同一份原始结果）：

| 并发 | 检索总耗时 | 嵌入 | 向量查询 | 词法检索 | 融合 | 生成 | 审阅 | 链路总耗时 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 61.06 | 31.05 | 5.46 | 1.55 | 1.90 | 1452.69 | 0.00 | 1506.71 |
| 5 | 65.84 | 45.26 | 3.91 | 1.34 | 1.42 | 7727.37 | 0.00 | 7792.93 |
| 10 | 100.21 | 53.91 | 4.96 | 1.22 | 1.69 | 15628.49 | 0.00 | 15711.53 |
| 20 | 316.23 | 278.97 | 3.78 | 1.01 | 1.17 | 20618.51 | 0.00 | 20937.71 |

### 4.2 合成非推理路径（仅用于隔离非推理开销）

来源：`docs/enterprise/036-observability-loadtest-results/synthetic-20261218.json`。

| 并发 | 吞吐 (req/s) | P50 (ms) | P95 (ms) | 错误率 | 检索 P50 (ms) | 生成 P50 (ms) |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 78.471 | 12.05 | 16.31 | 0.0% | 10.18 | 0.01 |
| 5 | 275.625 | 17.44 | 20.14 | 0.0% | 12.41 | 0.01 |
| 10 | 215.269 | 45.91 | 53.12 | 0.0% | 33.95 | 0.01 |
| 20 | 190.296 | 100.44 | 103.01 | 0.0% | 77.12 | 0.01 |

## 5. 瓶颈定位与水平扩展方案

1. **真实路径首要瓶颈是生成阶段，不是检索。** 并发 1–20 时，生成 P50 占链路总耗时约 96%–99.5%；并发 20 时生成 P50 为 20.6s，而检索总 P50 为 316ms。单机 Ollama 端点吞吐在并发 5 达到约 0.63 req/s，之后并发继续升高但吞吐下降、P95 升到 36.5s，说明继续堆 API 并发只会增加排队，不会提高生成吞吐。
2. **扩展顺序应先是模型推理层，再是 API 层。** 对应方案是给 Chat 模型增加独立推理 worker（多进程/多实例、GPU 或更高内存机器），前置有界队列与背压；将 Embedding 与 Chat 端点拆开，避免并发 20 时两者争用同一 Ollama 服务（本轮嵌入 P50 从 31ms 升到 279ms）。API 副本可按无状态方式水平扩展，但只有在模型吞吐提升后才有收益。
3. **非推理路径的吞吐拐点出现在并发 5 左右。** 合成路径在并发 5 达到约 276 req/s，并发 10/20 回落到 215/190 req/s，检索 P50 同时从 12ms 升到 77ms，指向单进程 Python 线程池/共享数据库连接与 ASGI 调度开销。扩展 API 时需同步配置每实例线程池、数据库连接池上限和按实例分摊的 trace 写入；若 trace 文件目录位于共享磁盘，多实例下应改为集中式日志/对象存储，避免共享文件锁竞争。
4. **Trace 持久化当前不是已证实的瓶颈。** 所有 160 个测量请求都产生可查询 trace（`trace_count` 与请求数一致，抽查 `GET /traces/{trace_id}` 返回 200）；但本轮没有单独隔离 trace 写入耗时，因此不能把它宣称为零开销或已测瓶颈，标为「未核实」。

## 6. 复现命令

真实模型路径（需要本机 PostgreSQL、Ollama 与上述模型）：

```bash
export RAG_TEST_DATABASE_URL=postgresql://CURRENT_USER@127.0.0.1:5432/course_rag
UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/load_test_observability.py \
  --mode real --concurrency 1,5,10,20 --requests 20 \
  --output docs/enterprise/036-observability-loadtest-results/real-repro.json
```

非推理对照路径：

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/load_test_observability.py \
  --mode synthetic --concurrency 1,5,10,20 --requests 20 \
  --output docs/enterprise/036-observability-loadtest-results/synthetic-repro.json
```

自动化测试：

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q
```

## 7. 风险与未核实项

- 未配置 BGE reranker 产物，重排耗时与重排效果未实测；`rerank_ms=0` 只表示本轮未启用。
- 本轮真实压测关闭了证据审阅（`validation_mode=off`），审阅模型的延迟、重试和失败率未纳入吞吐数字。
- 压测是单机进程内 ASGI + 本地 Ollama，不是多实例、反向代理或跨机部署；水平扩展方案是依据本轮瓶颈提出的工程方案，扩展后的吞吐尚未实测。
- Trace 文件存储适合单实例和本地调试；多实例生产部署需要集中式 trace 存储、保留策略和访问审计，当前未实现。
- token 为 Provider 返回值与启发式估算的组合；估算不含系统提示词/Schema，不能用于精确计费。
