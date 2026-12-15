# CourseRAG 离线演示

从仓库根目录执行 `python scripts/demo_rag.py`。脚本只使用 Python 标准库，校验仓库中 `course-dev-20261120` 归档的字节数和 SHA-256，再回放 D 组 LRU 答案及 `neg-unknown` 拒答。它还核对数据集版本、原文哈希、候选字符范围、引用绑定和来源切片。

这是历史归档回放，不调用 API、模型、数据库或当前 RAG 核心，不能作为当前模型和 V0.4 开发集的实测结果。该历史 A–D 运行自身包含错误且退出码为 1，见[运行报告](evaluation_runs/course-dev-20261120/report.md)与[失败案例](evaluation_runs/course-dev-20261120/failures.md)。

## 实际输出

本次于 2026-12-16 在 macOS arm64 实跑，默认 Python 为 3.13.13：

```text
CourseRAG offline archive replay (no API, model, or database calls)
Run: course-dev-20261120 | verified archived files: 6
Dataset: data/course_rag/evaluation/v0.3.0/ (source SHA-256 verified)

[D / os-lru]
Q: 根据操作系统实验课速查，LRU 选哪一页淘汰？
A: LRU 选择最长时间未被访问的页面作为淘汰对象。
Citation: os / p3 / lines 5–5 (supported)
Source slice: LRU 选择最长时间未被访问的页面作为淘汰对象。
Evidence content SHA-256: 381c68997fbf6608dc99eb07d73cae2374354f7b7cebfcbbe450c169479eaaa7 (verified)
Source document SHA-256: 98c43f899fc132c1fed5698ce0f92b5884bf2e2461e3e5c10e70da9286cfc45a (verified)

[D / neg-unknown]
Q: 这学期操作系统实验课使用的服务器资产编号是什么？
A: 现有资料中没有足够的可引用证据回答这个问题。
Status: insufficient_evidence | refusal reason: no_draft

Replay only: these are archived 2026-11-20 evaluation outputs, not a current live inference.
```

本次任务卡指定的 `uv run pytest -q` 实际执行失败：uv 默认缓存写入被权限拒绝；将缓存改到仓库内后，uv 报项目 `.venv` 不是有效 Python 环境（其中没有 Python 可执行文件）。未收集或运行测试，全量测试状态为**未核实**。演示运行、源码 diff 检查和 README 链接检查独立验证，不能代替 pytest。
