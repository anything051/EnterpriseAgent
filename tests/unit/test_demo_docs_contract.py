"""Documentation contracts for the EnterpriseAgent demo entry."""

from __future__ import annotations

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
DEMO = ROOT / "docs" / "enterprise_agent_demo.md"
UI = ROOT / "src" / "enterprise_rag" / "apps" / "enterprise_agent" / "ui.py"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _strip_fenced_code(text: str) -> str:
    return re.sub(r"```.*?```|~~~.*?~~~", "", text, flags=re.DOTALL)


def _slug(heading: str) -> str:
    text = re.sub(r"`([^`]*)`", r"\1", heading)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = text.strip().lower()
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE)
    text = re.sub(r"\s+", "-", text)
    return re.sub(r"-+", "-", text).strip("-")


def _anchors(path: Path) -> set[str]:
    headings = re.findall(r"^#{1,6}\s+(.+?)\s*#*\s*$", _read(path), flags=re.MULTILINE)
    return {_slug(heading) for heading in headings}


def _relative_links(path: Path) -> list[str]:
    body = _strip_fenced_code(_read(path))
    links = re.findall(r"\[[^\]]+\]\(([^)]+)\)", body)
    return [
        link.strip().strip("<>")
        for link in links
        if not link.strip().startswith(("http://", "https://", "mailto:"))
    ]


def test_readme_enterprise_entry_links_resolve_to_demo_anchors():
    readme = _read(README)
    assert "[EnterpriseAgent 三分钟演示](docs/enterprise_agent_demo.md#三分钟演示)" in readme
    assert "[断网合成验证](docs/enterprise_agent_demo.md#断网合成验证)" in readme
    demo_anchors = _anchors(DEMO)
    assert "三分钟演示" in demo_anchors
    assert "断网合成验证" in demo_anchors


def test_readme_and_demo_relative_links_exist():
    for source in (README, DEMO):
        for link in _relative_links(source):
            target_path, _, fragment = link.partition("#")
            target = (source.parent / target_path).resolve() if target_path else source.resolve()
            assert target.exists(), f"missing link target in {source.name}: {link}"
            if fragment and target.suffix == ".md":
                assert fragment in _anchors(target), f"missing anchor in {target.name}: {link}"


def test_demo_uses_real_workbench_button_labels():
    ui = _read(UI)
    demo = _read(DEMO)
    ui_buttons = set(re.findall(r'\.(?:button|form_submit_button)\(\s*"([^"]+)"', ui))
    required = {
        "载入演示制度",
        "生成报告",
        "继续任务",
        "刷新核对",
        "放弃本次提交",
        "新建会话",
        "定位对应调用",
        "定位对应章节",
        "读取完整原文单元",
        "加载记忆",
        "定位来源运行",
    }
    assert required <= ui_buttons
    for label in required:
        assert f"“{label}”" in demo
    assert "查看单次调用依据" in ui
    assert "查看单次调用依据" in demo


def test_demo_matches_idempotency_reconcile_and_manual_resume_contract():
    demo = _read(DEMO)
    ui = _read(UI)
    assert "同一线程 + 同一 `run_id` + 同一载荷" in demo
    assert "不是“相同任务文本”" in demo
    assert "相同任务重复提交时返回同一报告" not in demo
    assert "409 thread_conflict" in demo
    assert "不同 `run_id`" in demo
    assert "不自动重新提交或恢复" in demo
    assert "手动点击“继续任务”" in demo
    assert "POST /agent/threads/{thread_id}/runs/{run_id}/resume" in demo
    assert "放弃本次提交" in demo
    assert "可能产生重复任务" in demo
    assert "仅只读核对，不自动重新提交或恢复。" in ui
    assert "如需继续，请手动点击“继续任务”。" in ui
    assert "放弃本次提交仅停止本地核对，不能取消服务端可能已开始的执行；" in ui


def test_demo_numbers_include_denominator_source_level_and_unverified_boundary():
    demo = _read(DEMO)
    for phrase in (
        "分母",
        "来源",
        "等级",
        "未验证边界",
        "合成固定样例",
        "未核实",
        "A–D",
        "2/2 条匹配订单",
        "1/1 条匹配订单",
        "¥1,450.00",
        "¥480.00",
        "13 = 18 - 5",
        "24 小时",
        "migrations/enterprise_agent/005_business_snapshot.sql",
        "data/enterprise_agent/demo/inventory.json",
        "data/samples/enterprise_inventory.md",
    ):
        assert phrase in demo


def test_offline_synthetic_verification_command_is_documented():
    readme = _read(README)
    demo = _read(DEMO)
    command = "UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra agent pytest -q"
    assert command in readme
    assert command in demo
    for path in (
        "tests/unit/test_demo_docs_contract.py",
        "tests/unit/test_workbench_reconcile.py",
        "tests/unit/test_workbench_resume.py",
        "tests/unit/test_workbench_scenarios.py",
    ):
        assert (ROOT / path).exists()
        assert path in readme
        assert path in demo
    assert "RAG_RUN_LIVE=1" not in demo
    assert "skip 不计为通过" in demo
