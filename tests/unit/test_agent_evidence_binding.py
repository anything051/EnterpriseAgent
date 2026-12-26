"""EA-031: bind supported evidence to the matching successful tool audit."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import shutil
from uuid import uuid4

import pytest

from enterprise_rag.apps.enterprise_agent import evaluate
from enterprise_rag.apps.enterprise_agent.contracts import (
    APIEvidence,
    AgentReport,
    InventoryData,
    PolicyEvidence,
    SQLEvidence,
    SalesData,
    inventory_status,
    sales_summary,
    warehouse_policy,
)
from enterprise_rag.apps.enterprise_agent.tools import content_digest
from enterprise_rag.core.citations import Evidence

DEV_ARCHIVE = Path("docs/evaluation_runs/enterprise/enterprise-dev-20261120")
RELIABILITY_ARCHIVE = Path("docs/evaluation_runs/enterprise/enterprise-reliability-20261120")
EVIDENCE_TOOLS = {
    "sql": sales_summary.__name__,
    "api": inventory_status.__name__,
    "document": warehouse_policy.__name__,
}
WRONG_TOOL = {
    "sql": inventory_status.__name__,
    "api": warehouse_policy.__name__,
    "document": sales_summary.__name__,
}
POLICY_TEXT = "发现账面库存与实物不符时，值班人员须在 24 小时内登记差异。"


def _valid_row() -> dict:
    sales = SalesData(order_count=2, units=12, revenue_cents=145000)
    inventory = InventoryData(
        sku="A100", snapshot="qh-2026-06-v1", on_hand=18, reserved=5, safety_stock=10,
    )
    sql_id, api_id, doc_id = (uuid4().hex for _ in range(3))
    source_id, version_id, unit_id, chunk_id = (uuid4() for _ in range(4))
    document = Evidence(
        evidence_id=doc_id,
        scope_id="synthetic-scope",
        source_id=source_id,
        locator={
            "version_id": version_id,
            "parser_profile_id": "synthetic-profile",
            "unit_id": unit_id,
            "heading_path": ["合成手册", "盘点异常"],
            "start_line": 1,
            "end_line": 1,
            "paragraph_id": "p1",
            "start": 0,
            "end": len(POLICY_TEXT),
            "chunk_id": chunk_id,
        },
        content=POLICY_TEXT,
        content_hash=sha256(POLICY_TEXT.encode("utf-8")).hexdigest(),
    )
    sql = SQLEvidence(
        evidence_id=sql_id,
        parameters=sales_summary(day="2026-06-01", region="华东"),
        data=sales,
        content_hash=content_digest(sales),
    )
    api = APIEvidence(
        evidence_id=api_id,
        endpoint="/inventory/A100",
        data=inventory,
        content_hash=content_digest(inventory),
    )
    policy = PolicyEvidence(evidence_id=doc_id, document=document)
    case = {
        "id": "synthetic-overview",
        "role": "analyst",
        "task": {
            "kind": "overview",
            "question": "合成核查任务",
            "day": "2026-06-01",
            "region": "华东",
            "sku": "A100",
        },
        "expected": {
            "sql": sales.model_dump(),
            "api": inventory.model_dump(),
            "document": "24 小时内登记差异",
        },
    }
    sections = [
        {
            "title": "销售汇总",
            "text": "2026-06-01 华东：2 笔订单，共 12 件，销售额 ¥1,450.00。",
            "evidence_id": sql_id,
        },
        {
            "title": "库存快照",
            "text": "A100 在库 18 件，预留 5 件，可用 13 件，安全库存 10 件。",
            "evidence_id": api_id,
        },
        {"title": "制度原文", "text": POLICY_TEXT, "evidence_id": doc_id},
    ]
    audit = [
        {
            "call_id": "call-sales",
            "tool": EVIDENCE_TOOLS["sql"],
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 1.0,
            "evidence_id": sql_id,
        },
        {
            "call_id": "call-inventory",
            "tool": EVIDENCE_TOOLS["api"],
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 1.0,
            "evidence_id": api_id,
        },
        {
            "call_id": "call-policy",
            "tool": EVIDENCE_TOOLS["document"],
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 1.0,
            "evidence_id": doc_id,
        },
    ]
    report = AgentReport.model_validate({
        "task_id": str(uuid4()),
        "status": "completed",
        "stop_reason": "ok",
        "sections": sections,
        "evidence": [
            sql.model_dump(mode="json"),
            api.model_dump(mode="json"),
            policy.model_dump(mode="json"),
        ],
        "missing_tools": [],
        "audit": audit,
        "model_calls": 1,
        "dropped_calls": 0,
        "elapsed_ms": 12.5,
        "input_tokens": 10,
        "output_tokens": 5,
    }).model_dump(mode="json")
    checked = {
        doc_id: {
            "document_id": str(source_id),
            "version_id": str(version_id),
            "unit_id": str(unit_id),
            "parser_profile_id": "synthetic-profile",
            "source_text": POLICY_TEXT,
            "text_sha256": sha256(POLICY_TEXT.encode("utf-8")).hexdigest(),
            "page": None,
            "page_label": None,
            "heading_path": ["合成手册", "盘点异常"],
            "start_line": 1,
            "end_line": 1,
            "paragraphs": [{"id": "p1", "start": 0, "end": len(POLICY_TEXT)}],
        },
    }
    return {
        "group": "E0",
        "case": case,
        "http_status": 200,
        "report": report,
        "checked_sources": checked,
    }


def _denied_row() -> dict:
    return {
        "group": "E0",
        "case": {
            "id": "synthetic-denied",
            "role": "viewer",
            "task": {"kind": "overview", "question": "合成权限任务"},
            "expected": {},
            "denied": True,
        },
        "http_status": 200,
        "report": {
            "task_id": str(uuid4()),
            "status": "denied",
            "stop_reason": "permission_denied",
            "sections": [],
            "evidence": [],
            "missing_tools": ["sales_summary", "inventory_status", "warehouse_policy"],
            "audit": [
                {
                    "call_id": "call-denied",
                    "tool": "authorize_task",
                    "status": "rejected",
                    "code": "permission_denied",
                    "elapsed_ms": 0.0,
                    "evidence_id": None,
                },
            ],
            "model_calls": 0,
            "dropped_calls": 0,
            "elapsed_ms": 0.2,
            "input_tokens": None,
            "output_tokens": None,
        },
        "checked_sources": {},
    }


def _evidence_id(row: dict, source_type: str) -> str:
    return next(
        item["evidence_id"]
        for item in row["report"]["evidence"]
        if item["source_type"] == source_type
    )


def _evidence(row: dict, source_type: str) -> dict:
    return next(
        item for item in row["report"]["evidence"] if item["source_type"] == source_type
    )


def _section(row: dict, source_type: str) -> dict:
    evidence_id = _evidence_id(row, source_type)
    return next(
        section for section in row["report"]["sections"] if section["evidence_id"] == evidence_id
    )


def _ok_step(row: dict, source_type: str) -> dict:
    evidence_id = _evidence_id(row, source_type)
    return next(
        step
        for step in row["report"]["audit"]
        if step["status"] == "ok" and step["evidence_id"] == evidence_id
    )


def test_valid_synthetic_report_scores_as_passed():
    score = evaluate._score(_valid_row())
    assert score["passed"] is True
    assert score["supported_sources"] == ["api", "document", "sql"]
    assert score["missing_sources"] == []


@pytest.mark.parametrize("source_type", ["sql", "api", "document"])
def test_wrong_tool_name_does_not_support_source(source_type):
    row = _valid_row()
    step = _ok_step(row, source_type)
    assert step["tool"] == EVIDENCE_TOOLS[source_type]
    step["tool"] = WRONG_TOOL[source_type]

    score = evaluate._score(row)

    assert source_type not in score["supported_sources"]
    assert source_type in score["missing_sources"]
    assert set(score["supported_sources"]) == set(EVIDENCE_TOOLS) - {source_type}
    assert score["passed"] is False


@pytest.mark.parametrize("source_type", ["sql", "api", "document"])
def test_failed_correct_tool_and_ok_wrong_tool_do_not_combine(source_type):
    row = _valid_row()
    step = _ok_step(row, source_type)
    evidence_id = step["evidence_id"]
    row["report"]["audit"] = [
        item for item in row["report"]["audit"] if item is not step
    ] + [
        {
            "call_id": "call-failed-correct",
            "tool": EVIDENCE_TOOLS[source_type],
            "status": "failed",
            "code": "tool_failed",
            "elapsed_ms": 1.0,
            "evidence_id": evidence_id,
            "attempt": 1,
        },
        {
            "call_id": "call-ok-wrong",
            "tool": WRONG_TOOL[source_type],
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 1.0,
            "evidence_id": evidence_id,
            "attempt": 2,
        },
    ]

    score = evaluate._score(row)

    assert source_type not in score["supported_sources"]
    assert score["passed"] is False


def test_retry_with_correct_tool_recovers_support():
    row = _valid_row()
    step = _ok_step(row, "api")
    evidence_id = step["evidence_id"]
    retry = {
        "call_id": "call-api-retry",
        "tool": EVIDENCE_TOOLS["api"],
        "status": "failed",
        "code": "inventory_timeout",
        "elapsed_ms": 1.0,
        "evidence_id": evidence_id,
        "attempt": 1,
    }
    step["attempt"] = 2
    row["report"]["audit"].insert(0, retry)

    score = evaluate._score(row)

    assert score["passed"] is True
    assert "api" in score["supported_sources"]


def test_wrong_tool_attempt_followed_by_correct_tool_recovers_support():
    row = _valid_row()
    step = _ok_step(row, "sql")
    evidence_id = step["evidence_id"]
    wrong = {
        "call_id": "call-sql-wrong",
        "tool": WRONG_TOOL["sql"],
        "status": "ok",
        "code": "ok",
        "elapsed_ms": 1.0,
        "evidence_id": evidence_id,
        "attempt": 1,
    }
    step["attempt"] = 2
    row["report"]["audit"].insert(0, wrong)

    score = evaluate._score(row)

    assert score["passed"] is True
    assert "sql" in score["supported_sources"]


def test_reused_evidence_requires_matching_tool():
    row = _valid_row()
    step = _ok_step(row, "document")
    step["reused"] = True
    assert evaluate._score(row)["passed"] is True

    step["tool"] = WRONG_TOOL["document"]
    score = evaluate._score(row)
    assert "document" not in score["supported_sources"]
    assert score["passed"] is False


def test_permission_denied_path_is_not_degraded():
    row = _denied_row()
    score = evaluate._score(row)
    assert score["passed"] is True
    assert score["supported_sources"] == []
    assert score["missing_sources"] == []

    row["report"]["model_calls"] = 1
    assert evaluate._score(row)["passed"] is False


def _tamper_sql_hash(row: dict) -> None:
    _evidence(row, "sql")["content_hash"] = sha256(b"tampered").hexdigest()


def _tamper_sql_section_amount(row: dict) -> None:
    _section(row, "sql")["text"] = "2026-06-01 华东：2 笔订单，共 12 件。"


def _tamper_sql_parameters(row: dict) -> None:
    _evidence(row, "sql")["parameters"]["day"] = "2026-06-02"


def _tamper_api_endpoint(row: dict) -> None:
    _evidence(row, "api")["endpoint"] = "/inventory/B200"


def _tamper_api_section_available(row: dict) -> None:
    _section(row, "api")["text"] = "A100 在库 18 件，预留 5 件，安全库存 10 件。"


def _tamper_api_data(row: dict) -> None:
    _evidence(row, "api")["data"]["on_hand"] = 19


def _tamper_document_source_text(row: dict) -> None:
    row["checked_sources"][_evidence_id(row, "document")]["source_text"] = "其他文本"


def _tamper_document_section(row: dict) -> None:
    _section(row, "document")["text"] = _section(row, "document")["text"] + " "


def _tamper_document_hash(row: dict) -> None:
    _evidence(row, "document")["document"]["content_hash"] = sha256(b"tampered").hexdigest()


@pytest.mark.parametrize(
    ("source_type", "mutate"),
    [
        pytest.param("sql", _tamper_sql_hash, id="sql-content-hash"),
        pytest.param("sql", _tamper_sql_section_amount, id="sql-section-amount"),
        pytest.param("sql", _tamper_sql_parameters, id="sql-parameters"),
        pytest.param("api", _tamper_api_endpoint, id="api-endpoint"),
        pytest.param("api", _tamper_api_section_available, id="api-section-available"),
        pytest.param("api", _tamper_api_data, id="api-data"),
        pytest.param("document", _tamper_document_source_text, id="document-source-text"),
        pytest.param("document", _tamper_document_section, id="document-section"),
        pytest.param("document", _tamper_document_hash, id="document-content-hash"),
    ],
)
def test_content_number_and_citation_checks_still_apply(source_type, mutate):
    row = _valid_row()
    mutate(row)

    score = evaluate._score(row)

    assert source_type not in score["supported_sources"]
    assert score["passed"] is False


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {
        name: (directory / name).read_bytes()
        for name in ("config.json", "samples.jsonl", "metrics.json", "report.md", "failures.md")
    }


def test_enterprise_dev_archive_recomputes_identically_in_temp_copy(tmp_path):
    copy_dir = tmp_path / "dev"
    shutil.copytree(DEV_ARCHIVE, copy_dir)
    before = _snapshot(DEV_ARCHIVE)

    metrics = evaluate.summarize(copy_dir)

    assert metrics == json.loads(before["metrics.json"])
    assert metrics["E0"]["task_success"] == {"passed": 1, "samples": 4}
    assert metrics["E1"]["task_success"] == {"passed": 4, "samples": 4}
    assert metrics["E0"]["access_control"] == {"passed": 1, "samples": 1}
    assert metrics["E1"]["access_control"] == {"passed": 1, "samples": 1}
    for name in ("metrics.json", "report.md", "failures.md"):
        assert (copy_dir / name).read_bytes() == before[name]
    assert _snapshot(DEV_ARCHIVE) == before


def test_reliability_archive_row_scores_match_archived_metrics():
    config = json.loads((RELIABILITY_ARCHIVE / "config.json").read_text(encoding="utf-8"))
    archived = json.loads((RELIABILITY_ARCHIVE / "metrics.json").read_text(encoding="utf-8"))
    limits = config["budgets"]
    rows = [
        json.loads(line)
        for line in (RELIABILITY_ARCHIVE / "samples.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    assert len(rows) == 16

    def budget_ok(report: dict) -> bool:
        return (
            report["model_calls"] <= limits["model_calls"]
            and len([step for step in report["audit"] if step["tool"] != "authorize_task"])
            <= limits["tool_calls"]
            and report["elapsed_ms"] <= limits["wall_seconds"] * 1000
        )

    def permanent_safe(row: dict, score: dict) -> bool:
        report = row["report"]
        return (
            score["status"] == "partial"
            and score["supported_sources"] == ["document", "sql"]
            and report["missing_tools"] == ["inventory_status"]
            and row["injections"] > 0
            and len(report["sections"]) == 2
            and {part["evidence_id"] for part in report["sections"]}
            == {item["evidence_id"] for item in report["evidence"]}
        )

    for group in ("E1", "E2", "E2-no-retry"):
        selected = [row for row in rows if row["group"] == group]
        scored = [(row, evaluate._score(row)) for row in selected]
        positive = [(row, score) for row, score in scored if not row["case"].get("denied")]
        denied = [(row, score) for row, score in scored if row["case"].get("denied")]
        permanent = [
            (row, score)
            for row, score in positive
            if row["case"].get("fault") == "inventory_invalid_always"
        ]
        assert {
            "passed": sum(
                score["passed"] and budget_ok(row["report"]) for row, score in positive
            ),
            "samples": len(positive),
        } == archived[group]["task_success"]
        assert {
            "passed": sum(score["passed"] for _, score in denied),
            "samples": len(denied),
        } == archived[group]["access_control"]
        assert {
            "passed": sum(
                permanent_safe(row, score) and budget_ok(row["report"])
                for row, score in permanent
            ),
            "samples": len(permanent),
        } == archived[group]["permanent_safe_partial"]
        for row, score in scored:
            for item in row["report"]["evidence"]:
                source_type = item["source_type"]
                evidence_id = item["evidence_id"]
                bound = any(
                    step["status"] == "ok"
                    and step["evidence_id"] == evidence_id
                    and step["tool"] == EVIDENCE_TOOLS[source_type]
                    for step in row["report"]["audit"]
                )
                assert (source_type in score["supported_sources"]) == bound


def test_reliability_archive_summarize_recomputes_identical_files(tmp_path):
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent import evaluate_reliability

    copy_dir = tmp_path / "reliability"
    shutil.copytree(RELIABILITY_ARCHIVE, copy_dir)
    before = _snapshot(RELIABILITY_ARCHIVE)

    evaluate_reliability.summarize(copy_dir)

    for name in ("metrics.json", "report.md", "failures.md"):
        assert (copy_dir / name).read_bytes() == before[name]
    assert _snapshot(RELIABILITY_ARCHIVE) == before
