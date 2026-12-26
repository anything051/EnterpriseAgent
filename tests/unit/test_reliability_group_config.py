"""EA-030: grouped execution configuration recorded by the reliability evaluation."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil

import pytest

ARCHIVE = Path("docs/evaluation_runs/enterprise/enterprise-reliability-20261120")
EXPECTED_GROUPS = {
    "E1": {
        "enable_sessions": False,
        "session_retry": True,
        "session_retry_effective": False,
        "method": "POST",
        "route": "/agent/tasks",
    },
    "E2": {
        "enable_sessions": True,
        "session_retry": True,
        "session_retry_effective": True,
        "method": "PUT",
        "route": "/agent/threads/{thread_id}/runs/{run_id}",
    },
    "E2-no-retry": {
        "enable_sessions": True,
        "session_retry": False,
        "session_retry_effective": False,
        "method": "PUT",
        "route": "/agent/threads/{thread_id}/runs/{run_id}",
    },
}
EXPECTED_ORDER = [
    ("E1", "case-a"),
    ("E2", "case-a"),
    ("E2", "case-b"),
    ("E1", "case-b"),
    ("E1", "case-c"),
    ("E2", "case-c"),
    ("E2-no-retry", "fault-a"),
    ("E2", "fault-a"),
    ("E1", "fault-a"),
    ("E1", "fault-b"),
    ("E2", "fault-b"),
    ("E2-no-retry", "fault-b"),
]


def _load():
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent import evaluate_reliability

    return evaluate_reliability


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _synthetic_dataset(root: Path) -> tuple[Path, Path]:
    cases = {
        "snapshot": "synthetic-snapshot",
        "timezone": "Asia/Shanghai",
        "cases": [
            {
                "id": "case-a",
                "role": "analyst",
                "task": {"synthetic_case": "case-a"},
                "expected": {"api": "synthetic"},
            },
            {
                "id": "case-b",
                "role": "analyst",
                "task": {"synthetic_case": "case-b"},
                "expected": {"api": "synthetic"},
            },
            {
                "id": "case-c",
                "role": "analyst",
                "task": {"synthetic_case": "case-c"},
                "expected": {"api": "synthetic"},
            },
        ],
    }
    faults = {
        "version": "synthetic-faults",
        "cases": [
            {
                "parent": "case-a",
                "id": "fault-a",
                "fault": "inventory_timeout_once",
                "task": {"synthetic_case": "fault-a"},
            },
            {
                "parent": "case-b",
                "id": "fault-b",
                "fault": "inventory_invalid_always",
                "task": {"synthetic_case": "fault-b"},
            },
        ],
    }
    cases_path = root / "cases.json"
    faults_path = root / "faults.json"
    _write_json(cases_path, cases)
    _write_json(faults_path, faults)
    return cases_path, faults_path


class _FakeResponse:
    def __init__(self, payload, status_code: int = 200):
        self.payload = payload
        self.status_code = status_code
        self.is_success = 200 <= status_code < 300

    def json(self):
        return self.payload

    def raise_for_status(self):
        if not self.is_success:
            raise AssertionError(f"synthetic HTTP {self.status_code}")


class _FakeSecret:
    def __init__(self, value: str):
        self.value = value

    def get_secret_value(self) -> str:
        return self.value


class _FakeEnterpriseSettings:
    def __init__(self):
        self.analyst_token = _FakeSecret("local-analyst")
        self.viewer_token = _FakeSecret("local-viewer")
        self.rag_database_url = None
        self.inventory_url = "http://synthetic.invalid/inventory"


class _FakeSettings:
    def __init__(self, **kwargs):
        self.app_id = kwargs["app_id"]
        self.chat_provider = "synthetic"
        self.chat_model = "synthetic-chat"
        self.embedding_model = "synthetic-embedding"
        self.embedding_revision = "synthetic-revision"
        self.retrieval_mode = "synthetic"
        self.reranker_dir = None


class _FakeInventory:
    def __init__(self, index: int):
        self.index = index

    def lookup(self, sku: str):
        return {"sku": sku}


class _FakeClient:
    def __init__(self, group: str, calls: list, threads: list):
        self.group = group
        self.calls = calls
        self.threads = threads
        self.thread_sequence = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def _report(self, task: dict) -> dict:
        return {
            "status": "completed",
            "stop_reason": "done",
            "evidence": [],
            "sections": [],
            "audit": [],
            "missing_tools": [],
            "dropped_calls": 0,
            "model_calls": 0,
            "elapsed_ms": 0,
            "input_tokens": 1,
            "output_tokens": 1,
            "retries": 0,
            "synthetic": f"{self.group}:{task['synthetic_case']}",
        }

    def post(self, route, headers=None, json=None):
        self.calls.append((self.group, "POST", route))
        if route == "/agent/demo/policy":
            return _FakeResponse({"seeded": True})
        if route == "/agent/threads":
            self.thread_sequence += 1
            thread_id = f"thread-{self.group}-{self.thread_sequence}"
            self.threads.append((self.group, thread_id))
            return _FakeResponse({"thread_id": thread_id}, 201)
        if route == "/agent/tasks":
            return _FakeResponse(self._report(json))
        raise AssertionError(f"unexpected POST route: {route}")

    def put(self, route, headers=None, json=None):
        self.calls.append((self.group, "PUT", route))
        if re.fullmatch(r"/agent/threads/[^/]+/runs/[^/]+", route):
            return _FakeResponse({"report": self._report(json), "outer_only": True})
        raise AssertionError(f"unexpected PUT route: {route}")

    def get(self, route, headers=None):
        self.calls.append((self.group, "GET", route))
        return _FakeResponse(
            {"source_text": "", "version_id": "", "unit_id": "", "document_id": ""}
        )


def _run_synthetic(tmp_path: Path, monkeypatch) -> dict:
    module = _load()
    dataset_root = tmp_path / "dataset"
    cases_path, faults_path = _synthetic_dataset(dataset_root)
    calls: list[tuple[str, str, str]] = []
    threads: list[tuple[str, str]] = []
    app_calls: list[tuple[str, dict]] = []
    inventory_instances: list[_FakeInventory] = []

    def fake_git(*args):
        return "synthetic-rev" if args and args[0] == "rev-parse" else ""

    def fake_from_url(url):
        instance = _FakeInventory(len(inventory_instances))
        inventory_instances.append(instance)
        return instance

    def fake_create_app(settings, **kwargs):
        delegate = kwargs["inventory_client"].delegate
        group = next(
            name
            for name, item in zip(module.GROUPS, inventory_instances)
            if item is delegate
        )
        app_calls.append(
            (
                group,
                {
                    "enable_sessions": kwargs["enable_sessions"],
                    "session_retry": kwargs["session_retry"],
                },
            )
        )
        return _FakeClient(group, calls, threads)

    def fake_score(row):
        return {
            "passed": True,
            "supported_sources": [],
            "missing_sources": [],
            "status": "completed",
            "stop_reason": "done",
            "input_tokens": 1,
            "output_tokens": 1,
            "model_calls": 0,
        }

    monkeypatch.setattr(module, "ROOT", dataset_root)
    monkeypatch.setattr(module, "FAULTS", faults_path)
    monkeypatch.setattr(module, "FILES", (cases_path,))
    monkeypatch.setattr(module, "_git", fake_git)
    monkeypatch.setattr(module, "_provider_digest", lambda settings: "synthetic-digest")
    monkeypatch.setattr(module, "version", lambda name: "synthetic-version")
    monkeypatch.setattr(module, "EnterpriseSettings", _FakeEnterpriseSettings)
    monkeypatch.setattr(module, "Settings", _FakeSettings)
    monkeypatch.setattr(module, "create_enterprise_app", fake_create_app)
    monkeypatch.setattr(module, "TestClient", lambda app: app)
    monkeypatch.setattr(
        module,
        "InventoryClient",
        type("_InventoryBoundary", (), {"from_url": staticmethod(fake_from_url)}),
    )
    monkeypatch.setattr(module, "_score", fake_score)

    destination = tmp_path / "out"
    module.run("synthetic-run", destination)
    run_dir = destination / "synthetic-run"
    config_text = (run_dir / "config.json").read_text(encoding="utf-8")
    rows = [
        json.loads(line)
        for line in (run_dir / "samples.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    manifest = json.loads((run_dir / "artifacts.json").read_text(encoding="utf-8"))
    return {
        "module": module,
        "config": json.loads(config_text),
        "config_text": config_text,
        "rows": rows,
        "calls": calls,
        "threads": threads,
        "app_calls": app_calls,
        "manifest": manifest,
    }


def test_group_execution_table_matches_specification():
    module = _load()
    assert module.GROUPS == ("E1", "E2", "E2-no-retry")
    assert module.group_configs() == EXPECTED_GROUPS
    expected_table = {
        group: {
            key: value
            for key, value in expected.items()
            if key != "session_retry_effective"
        }
        for group, expected in EXPECTED_GROUPS.items()
    }
    assert module.GROUP_EXECUTION == expected_table


def test_synthetic_run_records_groups_and_matches_clients_routes_and_unwrapping(
    tmp_path, monkeypatch
):
    result = _run_synthetic(tmp_path, monkeypatch)
    config = result["config"]
    assert config["groups"] == EXPECTED_GROUPS

    recorded_app = dict(result["app_calls"])
    assert set(recorded_app) == set(EXPECTED_GROUPS)
    for group, expected in EXPECTED_GROUPS.items():
        assert recorded_app[group] == {
            "enable_sessions": expected["enable_sessions"],
            "session_retry": expected["session_retry"],
        }

    calls = result["calls"]
    for group in EXPECTED_GROUPS:
        group_calls = [call for call in calls if call[0] == group]
        if group == "E1":
            assert group_calls[0] == ("E1", "POST", "/agent/demo/policy")
            assert group_calls[1:] == [("E1", "POST", "/agent/tasks")] * 5
        else:
            posts = [call for call in group_calls if call[1] == "POST"]
            puts = [call for call in group_calls if call[1] == "PUT"]
            assert posts
            assert all(call[2] == "/agent/threads" for call in posts)
            assert len(posts) == len(puts)
            assert all(
                re.fullmatch(r"/agent/threads/[^/]+/runs/[^/]+", call[2])
                for call in puts
            )
            assert all(call[2].startswith("/agent/threads/thread-") for call in puts)

    assert [(row["group"], row["case"]["id"]) for row in result["rows"]] == EXPECTED_ORDER
    assert config["case_ids"]["E2-no-retry"] == ["fault-a", "fault-b"]
    assert config["case_ids"]["E1"] == [
        "case-a",
        "case-b",
        "case-c",
        "fault-a",
        "fault-b",
    ]
    assert config["case_ids"]["E2"] == config["case_ids"]["E1"]

    for row in result["rows"]:
        assert row["report"]["synthetic"] == f"{row['group']}:{row['case']['id']}"
        assert "outer_only" not in row["report"]

    assert "local-analyst" not in result["config_text"]
    assert "local-viewer" not in result["config_text"]
    assert "thread-" not in result["config_text"]
    assert "synthetic_case" not in result["config_text"]
    for item in config["groups"].values():
        assert set(item) == {
            "enable_sessions",
            "session_retry",
            "session_retry_effective",
            "method",
            "route",
        }

    assert result["manifest"]["run_id"] == "synthetic-run"
    assert set(result["manifest"]["files"]) == {
        "config.json",
        "failures.md",
        "metrics.json",
        "report.md",
        "samples.jsonl",
    }


def test_group_execution_table_drives_record_and_client_args(tmp_path, monkeypatch):
    module = _load()
    monkeypatch.setitem(module.GROUP_EXECUTION["E2-no-retry"], "session_retry", True)
    result = _run_synthetic(tmp_path, monkeypatch)
    recorded = result["config"]["groups"]["E2-no-retry"]
    assert recorded["session_retry"] is True
    assert recorded["session_retry_effective"] is True
    assert dict(result["app_calls"])["E2-no-retry"]["session_retry"] is True


def test_legacy_config_without_groups_still_summarizes_without_fabrication(tmp_path):
    module = _load()
    archived_metrics = json.loads((ARCHIVE / "metrics.json").read_text(encoding="utf-8"))
    original_config = json.loads((ARCHIVE / "config.json").read_text(encoding="utf-8"))
    assert "groups" not in original_config

    legacy = tmp_path / "legacy"
    shutil.copytree(ARCHIVE, legacy)
    legacy_config_before = (legacy / "config.json").read_bytes()
    assert module.summarize(legacy) == archived_metrics
    assert (legacy / "config.json").read_bytes() == legacy_config_before
    assert "groups" not in json.loads((legacy / "config.json").read_text(encoding="utf-8"))
    for name in ("metrics.json", "report.md", "failures.md"):
        assert (legacy / name).read_bytes() == (ARCHIVE / name).read_bytes()

    upgraded = tmp_path / "upgraded"
    shutil.copytree(ARCHIVE, upgraded)
    upgraded_config = json.loads((upgraded / "config.json").read_text(encoding="utf-8"))
    upgraded_config["groups"] = module.group_configs()
    (upgraded / "config.json").write_text(
        json.dumps(upgraded_config, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    assert module.summarize(upgraded) == archived_metrics
    for name in ("metrics.json", "report.md", "failures.md"):
        assert (upgraded / name).read_bytes() == (ARCHIVE / name).read_bytes()
    assert (
        json.loads((upgraded / "config.json").read_text(encoding="utf-8"))["groups"]
        == EXPECTED_GROUPS
    )
