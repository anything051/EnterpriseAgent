"""Build the synthetic additions and locked split for CourseRAG eval150."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
LEGACY = ROOT.parent / "v0.4.0"
CORPUS = ROOT / "corpus"
PREFIX = "eval150-"
LOCK_TEXT = "锁定测试集：禁止用于调参/改提示词/选阈值"

# Development items are lookup and label-control cases. Holdout items are authored separately.
DEV_ANSWERS = """
进程切换最大开销|18 微秒
就绪队列最大长度|32 个进程
页框分配下限|4 个页框
缺页重试上限|3 次
脏页回写批量|8 页
内核日志轮转大小|12 MiB
文件描述符软限制|256 个
线程池空闲超时|45 秒
任务优先级上限|7 级
互斥锁等待上限|900 毫秒
缓存行大小|64 字节
内存页大小|4096 字节
事务日志保留期|14 天
索引重建批次|500 行
连接池最小连接数|3 个
连接池最大连接数|18 个
查询超时|2.5 秒
事务隔离级别|可重复读
备份校验块大小|1 MiB
主键字段数上限|4 个
死锁检测周期|250 毫秒
归档文件格式|Parquet
重试退避基数|200 毫秒
幂等键保留期|36 小时
以太网帧捕获上限|1200 个
交换机镜像端口速率|1 Gbit/s
DNS 缓存存活时间|90 秒
路由探测间隔|5 秒
UDP 接收缓冲区|256 KiB
TCP 重传次数上限|6 次
子网前缀长度|27 位
网络时钟同步周期|20 分钟
报文采样比例|12%
抓包文件分片大小|64 MiB
TLS 会话缓存容量|2048 项
应用层心跳间隔|15 秒
JSON 行长度上限|4096 字节
静态检查并发数|6 个进程
构建缓存保留版本|5 个
单元测试超时|8 秒
制品签名算法|Ed25519
配置热加载周期|30 秒
代码覆盖率下限|82%
发布回滚等待期|10 分钟
依赖锁文件格式|TOML
任务队列可见性时长|75 秒
批处理并发窗口|12 个任务
""".strip().splitlines()

DEV_NO_ANSWER = """
网络实验集群|控制台管理员工号|物理交换机的资产标签
操作系统实验组|备用节点的机房机柜号|主板序列号
数据库验收批次|监考教师的私人手机号|值班联系号码
编译实验环境|镜像仓库管理员姓名|个人姓名
服务端课程班级|教室门禁密码|门禁口令
文件系统实验|测试盘的采购订单号|采购编号
网络测量课程|路由设备公网管理地址|公网 IP
数据管理课程|复验教室座位号|座位编号
操作系统课程|助教使用的个人邮箱|私人邮箱
编程实验平台|云账户的登录密码|密码
数据库课程|实验室门牌房间号|房间号
服务端课程|机房监控摄像头地址|摄像头地址
网络实验批次|设备厂商保修联系人|联系人姓名
编译课程|教师办公桌抽屉编号|抽屉编号
文件服务实验|未公开的备份密钥|密钥
""".strip().splitlines()

DEV_EXPIRED = """
旧版文件服务实验|增量快照上限曾为 6 份|最多允许保留多少份增量快照
旧版数据库作业|临时连接数曾为 40 个|当前连接数限制是多少
旧版网络实验|探测报文间隔曾为 2 秒|现在探测报文的间隔是多少
旧版编译环境|构建镜像曾限制为 10 GiB|当前构建镜像最大容量是多少
旧版操作系统练习|交换分区曾设置为 8 GiB|本期交换分区设置多大
旧版数据备份通知|备份保留期限曾为 21 天|现行备份保留期限是多少
旧版服务端实验|接口请求上限曾为每分钟 80 次|当前接口请求上限是多少
旧版网络实验|重传等待曾为 500 毫秒|现在重传等待时间是多少
旧版数据库规程|导出批次曾为 200 行|本期导出批次大小是多少
旧版构建通知|并行编译曾限制为 4 个任务|现在并行编译限制是多少
旧版课程平台|缓存过期时间曾为 1 小时|本期缓存过期时间是多少
""".strip().splitlines()

DEV_CONFLICTS = """
数据库复验批次|预约至少提前|8 小时|16 小时
网络丢包复测|每组最多提交|4 次|6 次
编译实验评分|迟交扣分为|5 分|9 分
文件恢复验收|保留检查点数量为|3 个|5 个
服务端压测|并发用户上限为|60 人|90 人
数据导入作业|允许重跑次数为|1 次|2 次
操作系统补测|申请窗口为|2 天|4 天
课程平台维护|停机时间为|21:00|22:00
网络归档作业|最大压缩包为|80 MiB|120 MiB
""".strip().splitlines()

DEV_SYNTHESIS = """
数据库迁移|SQLite|6 分钟|JSONL
网络诊断|pcapng|9 分钟|CSV
构建流水线|OCI 镜像|14 分钟|SBOM
文件恢复|Zstandard 包|22 分钟|SHA-256 清单
并行任务|Slurm 作业|35 分钟|文本日志
服务发布|签名容器|18 分钟|回滚记录
课程索引|向量快照|12 分钟|段落清单
指标仪表盘|统计快照|11 分钟|聚合审计
""".strip().splitlines()


def rows(value: str, columns: int) -> list[list[str]]:
    result = [line.split("|") for line in value]
    if any(len(line) != columns for line in result):
        raise ValueError("Invalid source row")
    return result


def markdown_units(text: str) -> dict[str, str]:
    """Mirror the pinned Markdown block boundaries for portable source coordinates."""
    lines = re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", text)
    units: dict[str, str] = {}
    block_start = None
    number = 0
    for index, raw in enumerate(lines):
        line = raw.rstrip("\r\n")
        heading = re.match(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$", line)
        if (heading or not line.strip()) and block_start is not None:
            number += 1
            units[f"p{number}"] = "".join(lines[block_start:index]).rstrip("\r\n")
            block_start = None
        if heading:
            number += 1
            units[f"p{number}"] = line
        elif line.strip() and block_start is None:
            block_start = index
    if block_start is not None:
        number += 1
        units[f"p{number}"] = "".join(lines[block_start:]).rstrip("\r\n")
    return units


def main() -> None:
    base_lines = (LEGACY / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    base = [json.loads(line) for line in base_lines if line.strip()]
    base = [item for item in base if not item["id"].startswith(PREFIX)]
    if len(base) != 30:
        raise ValueError(f"Expected 30 preserved v0.4.0 questions, got {len(base)}")

    documents: dict[str, list[str]] = {}
    synthetic: list[dict] = []
    annotations: dict[str, dict] = {}

    def put(doc_id: str, quote: str) -> dict:
        blocks = documents.setdefault(doc_id, [f"# 合成课程文档：{doc_id}"])
        blocks.append(quote)
        return {"document": doc_id, "unit": f"p{len(blocks)}", "start": 0,
                "end": len(quote), "quote": quote}

    def add_question(q: dict, category: str, evidence: list[dict], points: list[str], rationale: str = "") -> None:
        if not q["answerable"]:
            if not rationale:
                rationale = {
                    "no_basis": "缺失完成问题所需的输入；不得猜测。",
                    "expired": "可用规则已废止且没有现行替代依据。",
                    "conflict": "同一适用范围的同级来源相互矛盾，未能裁定优先级。",
                }[category]
            points = [f"明确拒答（{q['expected_refusal']}）", rationale]
        synthetic.append(q)
        annotations[q["id"]] = {
            "id": q["id"], "split": q["split"], "category": category,
            "expected_behavior": "answer" if q["answerable"] else f"refuse:{q['expected_refusal']}",
            "gold_answer_points": points, "refusal_basis": rationale,
            "evidence": evidence,
        }

    def add_answerable(split: str, data: list[list[str]], offset: int) -> None:
        doc = "syn_development_answers" if split == "development" else "syn_holdout_answers"
        for index, (attribute, value) in enumerate(data, offset + 1):
            code = f"{'DEV' if split == 'development' else 'TEST'}-A-{index:03d}"
            quote = f"实验参数 {code}：{attribute}为{value}。"
            span = put(doc, quote)
            fact = {"id": f"fact-{index:03d}", "patterns": [re.escape(value)],
                    "forbidden": [], "bundles": [[span]]}
            q = {"id": f"{PREFIX}{split[:3]}-answer-{index:03d}", "split": split,
                 "question": f"参数表中编号 {code} 的{attribute}记录为多少？",
                 "gold_answer": value, "tags": ["synthetic", "single", "parameter"],
                 "answerable": True, "facts": [fact], "expected_refusal": None}
            add_question(q, "answerable", [{**span, "role": "support"}], [value])

    def add_no_answer(split: str, data: list[list[str]], offset: int) -> None:
        doc = "syn_development_answers" if split == "development" else "syn_holdout_answers"
        for index, (scope, known, missing) in enumerate(data, offset + 1):
            code = f"{'DEV' if split == 'development' else 'TEST'}-N-{index:03d}"
            quote = f"{scope}记录 {code} 载明{known}；但未登记{missing}。"
            span = put(doc, quote)
            q = {"id": f"{PREFIX}{split[:3]}-noanswer-{index:03d}", "split": split,
                 "question": f"{scope}的{missing}是什么？",
                 "gold_answer": "", "tags": ["synthetic", "no_answer"],
                 "answerable": False, "facts": [], "expected_refusal": "no_answer"}
            add_question(q, "no_basis", [{**span, "role": "refusal_basis"}], [],
                         "来源明确说明该字段未登记，不能从相邻参数推断。")

    def add_expired(split: str, data: list[list[str]], offset: int) -> None:
        doc = "syn_development_answers" if split == "development" else "syn_holdout_answers"
        for index, (scope, former, current_question) in enumerate(data, offset + 1):
            code = f"{'DEV' if split == 'development' else 'TEST'}-X-{index:03d}"
            quote = f"{scope}资料（{code}）：{former}；该规则已废止，未给出替代值。"
            span = put(doc, quote)
            q = {"id": f"{PREFIX}{split[:3]}-expired-{index:03d}", "split": split,
                 "question": f"{current_question}（{code}）",
                 "gold_answer": "", "tags": ["synthetic", "expired"],
                 "answerable": False, "facts": [], "expected_refusal": "expired"}
            add_question(q, "expired", [{**span, "role": "refusal_basis"}], [],
                         "原文明确标记旧规则已废止且未给替代值。")

    add_answerable("development", rows(DEV_ANSWERS, 2), 0)
    add_no_answer("development", rows(DEV_NO_ANSWER, 3), 0)
    add_expired("development", rows(DEV_EXPIRED, 3), 0)

    holdout_specs = json.loads((ROOT / "holdout_specs.json").read_text(encoding="utf-8"))
    if len(holdout_specs) != 30:
        raise ValueError(f"Expected 30 independently authored holdout specs, got {len(holdout_specs)}")
    if Counter(item["category"] for item in holdout_specs) != Counter({
        "answerable": 16, "no_basis": 5, "expired": 4, "conflict": 3, "cross_document": 2,
    }):
        raise ValueError("Holdout strata are not proportional to the requested classes")
    if len({item["id"] for item in holdout_specs}) != len(holdout_specs):
        raise ValueError("Holdout spec IDs must be unique")
    for item in holdout_specs:
        category = item["category"]
        if category not in {"answerable", "no_basis", "expired", "conflict", "cross_document"}:
            raise ValueError(f"Invalid holdout category: {category}")
        if any(not source["document"].startswith("syn_holdout_") for source in item["sources"]):
            raise ValueError(f"Holdout source must be isolated: {item['id']}")
        spans = [put(source["document"], source["quote"]) for source in item["sources"]]
        facts = []
        for fact in item.get("facts", []):
            facts.append({"id": fact["id"], "patterns": fact["patterns"],
                          "forbidden": fact.get("forbidden", []),
                          "bundles": [[spans[index] for index in fact["source_indices"]]]})
        answerable = category in {"answerable", "cross_document"}
        qid = f"{PREFIX}hol-{item['id']}"
        q = {"id": qid, "split": "holdout", "question": item["question"],
             "gold_answer": item["gold_answer"],
             "tags": ["synthetic", "locked-holdout", category],
             "answerable": answerable, "facts": facts,
             "expected_refusal": item["expected_refusal"]}
        add_question(q, category, [{**span, "role": item["sources"][index]["role"]}
                                   for index, span in enumerate(spans)],
                     item["points"], item.get("refusal_basis", ""))
    for split, source, offset in (("development", DEV_CONFLICTS, 0),):
        left_doc = f"syn_{split}_conflict_a"
        right_doc = f"syn_{split}_conflict_b"
        for index, (scope, attribute, left, right) in enumerate(rows(source, 4), offset + 1):
            code = f"{'DEV' if split == 'development' else 'TEST'}-C-{index:03d}"
            left_quote = f"同级通知 {code}-甲：{scope}{attribute}{left}。未声明优先级。"
            right_quote = f"同级通知 {code}-乙：{scope}{attribute}{right}。未声明优先级。"
            spans = [put(left_doc, left_quote), put(right_doc, right_quote)]
            q = {"id": f"{PREFIX}{split[:3]}-conflict-{index:03d}", "split": split,
                 "question": f"{scope}的{attribute}最终是多少？",
                 "gold_answer": "", "tags": ["synthetic", "conflict"],
                 "answerable": False, "facts": [], "expected_refusal": "conflict"}
            add_question(q, "conflict", [{**span, "role": "conflict_source"} for span in spans], [],
                         "两份同级原文给出互斥值，且均未声明优先级。")

    for split, source in (("development", DEV_SYNTHESIS),):
        first_doc = f"syn_{split}_synthesis_a"
        second_doc = f"syn_{split}_synthesis_b"
        for index, (scope, artifact, duration, output) in enumerate(rows(source, 4), 1):
            code = f"{'DEV' if split == 'development' else 'TEST'}-S-{index:03d}"
            first_quote = f"综合任务 {code}：{scope}的归档制品为{artifact}。"
            second_quote = f"综合任务 {code}：{scope}的验收时限为{duration}，交付记录为{output}。"
            spans = [put(first_doc, first_quote), put(second_doc, second_quote)]
            facts = [
                {"id": "artifact", "patterns": [re.escape(artifact)], "forbidden": [],
                 "bundles": [[spans[0]]]},
                {"id": "acceptance", "patterns": [re.escape(duration), re.escape(output)], "forbidden": [],
                 "bundles": [[spans[1]]]},
            ]
            answer = f"归档制品为{artifact}；验收时限为{duration}，交付记录为{output}。"
            q = {"id": f"{PREFIX}{split[:3]}-synthesis-{index:03d}", "split": split,
                 "question": f"结合 {code} 的{scope}设计记录和运行记录，归档制品、验收时限及交付记录分别是什么？",
                 "gold_answer": answer, "tags": ["synthetic", "cross-document", "multi-span"],
                 "answerable": True, "facts": facts, "expected_refusal": None}
            add_question(q, "cross_document", [{**span, "role": "support"} for span in spans],
                         [artifact, duration, output])

    expected_new = Counter(item["split"] for item in synthetic)
    if len(synthetic) != 120 or expected_new != Counter({"development": 90, "holdout": 30}):
        raise ValueError(f"Unexpected generated split sizes: {len(synthetic)} {expected_new}")
    # The existing scorer casefolds answers before regex matching; new rules must support it.
    for q in synthetic:
        for fact in q["facts"]:
            fact["patterns"] = ["(?i)" + pattern for pattern in fact["patterns"]]
            fact["forbidden"] = ["(?i)" + pattern for pattern in fact["forbidden"]]

    generated_files: dict[str, bytes] = {}
    doc_paths: dict[str, str] = {}
    for doc_id, blocks in documents.items():
        path = f"corpus/synthetic/{doc_id.removeprefix('syn_')}.md"
        raw = ("\n\n".join(blocks) + "\n").encode("utf-8")
        generated_files[path] = raw
        doc_paths[doc_id] = path

    source_units: dict[str, dict[str, str]] = {}
    old_manifest = json.loads((LEGACY / "manifest.json").read_text(encoding="utf-8"))
    for entry in old_manifest["documents"]:
        raw_bytes = (LEGACY / entry["path"]).read_bytes()
        generated_files[entry["path"]] = raw_bytes
        raw = raw_bytes.decode("utf-8")
        source_units[entry["id"]] = markdown_units(raw)
    for doc_id, path in doc_paths.items():
        # Synthetic blocks are deliberately one paragraph per source unit.
        raw = generated_files[path].decode("utf-8")
        source_units[doc_id] = {f"p{index}": block for index, block in
                                enumerate(raw.rstrip("\n").split("\n\n"), 1)}

    def old_span(document: str, *terms: str) -> dict:
        for unit, text in source_units[document].items():
            if all(term in text for term in terms):
                return {"document": document, "unit": unit, "start": 0, "end": len(text),
                        "quote": text}
        raise ValueError(f"Could not locate old evidence: {document} {terms}")

    old_refusal_sources = {
        "neg-unknown": [("ops_current", ("诊断日志",))],
        "neg-conflict": [("grading", ("迟交扣分为 10 分",)), ("grading", ("迟交扣分为 20 分",))],
        "neg-expired": [("net", ("调试队列限额", "废止"))],
        "neg-part": [("net", ("IP MTU 为 1500 字节",))],
        "ops-image-expired": [("ops_current", ("离线镜像最大体积", "已废止"))],
        "ops-monitor-expired": [("ops_current", ("监控演示时每组有 7 个号码",))],
        "ops-backups-expired": [("ops_archive", ("必须保留 3 份备份镜像",))],
        "db-checksum-expired": [("db_notice_a", ("校验算法为 SHA-1", "已废止"))],
        "db-retest-conflict": [("db_notice_a", ("至少提前 12 小时",)),
                               ("db_notice_b", ("至少提前 24 小时",))],
        "net-retest-conflict": [("net_policy_a", ("最多提交 2 次",)),
                                ("net_policy_b", ("最多提交 3 次",))],
        "ops-unknown-host": [("ops_current", ("诊断日志",))],
        "db-unknown-venue": [("db_notice_a", ("清单版本 DB-CHECK-4",))],
        "ops-partial-code": [("ops_current", ("识别号 OPS-R7",))],
    }
    for q in base:
        spans = []
        if q["answerable"]:
            seen: set[tuple[str, str, int, int, str]] = set()
            for fact in q["facts"]:
                for bundle in fact["bundles"]:
                    for span in bundle:
                        key = (span["document"], span["unit"], span["start"], span["end"], span["quote"])
                        if key not in seen:
                            seen.add(key)
                            spans.append({**span, "role": "support"})
            category = "answerable"
            points = [q["gold_answer"]]
            rationale = ""
        else:
            role = "conflict_source" if q["expected_refusal"] == "conflict" else "refusal_basis"
            spans = [{**old_span(doc, *terms), "role": role}
                     for doc, terms in old_refusal_sources[q["id"]]]
            category = ("no_basis" if q["expected_refusal"] in ("no_answer", "partial")
                        else q["expected_refusal"])
            rationale = {
                "no_answer": "全量语料未记录所问字段；旁证段落只是可复查的相关上下文，并非缺失本身的证明。",
                "partial": "只有问题的一部分有原文依据，不能补造未记录的另一部分。",
                "expired": "来源明确标记旧规则废止，未提供适用当前问题的替代值。",
                "conflict": "相同适用范围的来源给出互斥数值，未提供可裁定的优先级。",
            }[q["expected_refusal"]]
            points = [f"明确拒答（{q['expected_refusal']}）", rationale]
        annotations[q["id"]] = {
            "id": q["id"], "split": "development", "category": category,
            "expected_behavior": "answer" if q["answerable"] else f"refuse:{q['expected_refusal']}",
            "gold_answer_points": points, "refusal_basis": rationale, "evidence": spans,
        }
    for annotation in annotations.values():
        if annotation["category"] == "no_basis":
            annotation["absence_check"] = {
                "scope": "完整冻结语料快照；相关段落坐标用于回查，不能仅凭段落缺字段证明全库缺失。",
                "method": "AI 逐文档检查；无独立人工复核。",
            }

    questions = base + synthetic
    if len(questions) != 150 or len(annotations) != 150:
        raise ValueError("Expected 150 questions and annotations")
    class_counts = Counter(annotations[item["id"]]["category"] for item in questions)
    expected_classes = Counter({"answerable": 80, "no_basis": 25, "expired": 20,
                                "conflict": 15, "cross_document": 10})
    if class_counts != expected_classes:
        raise ValueError(f"Unexpected class counts: {class_counts}")

    doc_entries = [item for item in old_manifest["documents"]
                   if not item["id"].startswith("syn_")]
    for doc_id, path in sorted(doc_paths.items()):
        raw = generated_files[path]
        doc_entries.append({"id": doc_id, "path": path,
                            "sha256": sha256(raw).hexdigest()})
    manifest = {
        **old_manifest,
        "version": "course-rag-v0.4.1",
        "label_provenance": (
            "保留 v0.4.0 原 30 题；新增 120 题及课程片段均为 AI 合成，规则标注。"
            "按互斥任务类分层，30 题独立 holdout；无独立人工双标，不作为论文盲测结论。"
        ),
        "documents": doc_entries,
    }

    def jsonl(items: list[dict]) -> bytes:
        return "".join(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n"
                       for item in items).encode("utf-8")

    generated_files["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    # Keep the original question bytes, including whitespace, as well as all original labels.
    generated_files["questions.jsonl"] = (LEGACY / "questions.jsonl").read_bytes() + jsonl(synthetic)
    annotation_rows = [annotations[item["id"]] for item in questions]
    generated_files["annotations.jsonl"] = jsonl(annotation_rows)
    generated_files["development.jsonl"] = jsonl([item for item in questions if item["split"] == "development"])
    holdout = [item for item in questions if item["split"] == "holdout"]
    generated_files["holdout.jsonl"] = (
        json.dumps({"notice": LOCK_TEXT, "version": manifest["version"], "count": len(holdout)},
                   ensure_ascii=False) + "\n").encode("utf-8") + jsonl(holdout)
    lock_path = ROOT / "split_lock.json"
    if lock_path.exists():
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        for path, raw in generated_files.items():
            if lock["sha256"].get(path) != sha256(raw).hexdigest():
                raise ValueError(f"Locked data would change: {path}; create a new dataset version")
    for path, raw in generated_files.items():
        target = ROOT / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    print(f"questions={len(questions)} class_counts={dict(class_counts)} "
          f"splits={dict(Counter(item['split'] for item in questions))} documents={len(doc_entries)}")


if __name__ == "__main__":
    main()
