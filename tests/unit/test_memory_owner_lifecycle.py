"""EA-023: memory owner configuration switch lifecycle A -> B -> A with reopen."""

from pathlib import Path

from fastapi.testclient import TestClient

from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.config import Settings


ANALYST_A_TOKEN = "memlife-analyst-alpha-0001"
ANALYST_B_TOKEN = "memlife-analyst-beta-0002"
VIEWER_TOKEN = "memlife-viewer-shared-0003"

OCCURRED_AT = "2026-06-01T09:00:00+00:00"

KEEP_THREAD = "memlife-thread-keep"
KEEP_RUN = "memlife-run-keep"
KEEP_KEY = "fact:memlife_keep"
KEEP_CONTENT = "memlife-alpha-keep-content"

DROP_THREAD = "memlife-thread-drop"
DROP_RUN = "memlife-run-drop"
DROP_KEY = "fact:memlife_drop"
DROP_CONTENT = "memlife-alpha-drop-content"

VIEW_THREAD = "memlife-thread-view"
VIEW_RUN = "memlife-run-view"
VIEW_KEY = "fact:memlife_view"
VIEW_CONTENT = "memlife-viewer-content"


def _settings(analyst_token: str) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql://unused",
        app_id="memory-owner-lifecycle-test",
        collection_tokens={"operator": analyst_token},
        chat_provider="ollama",
        chat_model="unused",
        embedding_provider="ollama",
        embedding_model="unused",
        embedding_revision="a" * 64,
        embedding_dimension=3,
    )


def _app(db_path: Path, analyst_token: str):
    return create_enterprise_app(
        _settings(analyst_token),
        object(),
        tools=object(),
        planner=lambda *_: None,
        analyst_token=analyst_token,
        viewer_token=VIEWER_TOKEN,
        enable_sessions=False,
        include_policy=False,
        memory_db_path=db_path,
    )


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _payload(
    *, thread_id: str, run_id: str, fact_key: str, content: str,
) -> dict:
    return {
        "thread_id": thread_id,
        "run_id": run_id,
        "occurred_at": OCCURRED_AT,
        "messages": [{"role": "user", "content": "memlife session note"}],
        "facts": [{
            "kind": "fact",
            "fact_key": fact_key,
            "content": content,
            "confidence": 0.9,
        }],
    }


def _record(client: TestClient, token: str, payload: dict) -> dict:
    response = client.post("/agent/memories/sessions", headers=_headers(token), json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _get(client: TestClient, token: str, memory_id: str) -> dict:
    response = client.get(f"/agent/memories/{memory_id}", headers=_headers(token))
    assert response.status_code == 200, response.text
    return response.json()


def _ids(body: dict) -> tuple[list[str], list[str]]:
    return (
        [item["memory_id"] for item in body["episodic"]],
        [item["memory_id"] for item in body["semantic"]],
    )


def _assert_replay_deleted(client: TestClient, token: str, payload: dict) -> None:
    replay = client.post("/agent/memories/sessions", headers=_headers(token), json=payload)
    assert replay.status_code == 409, replay.text
    assert replay.json()["error"]["code"] == "memory_source_deleted"


def _assert_old_credential_rejected(client: TestClient, token: str, memory_id: str) -> None:
    headers = _headers(token)
    assert client.get("/agent/memories", headers=headers).status_code == 401
    assert client.get(
        "/agent/memories/context", headers=headers, params={"query": KEEP_CONTENT},
    ).status_code == 401
    assert client.get(f"/agent/memories/{memory_id}", headers=headers).status_code == 401
    assert client.delete(f"/agent/memories/{memory_id}", headers=headers).status_code == 401
    assert client.post(
        "/agent/memories/sessions",
        headers=headers,
        json=_payload(
            thread_id=KEEP_THREAD, run_id=KEEP_RUN, fact_key=KEEP_KEY, content="memlife-stale",
        ),
    ).status_code == 401


def test_owner_config_switch_a_b_a_preserves_isolation_and_delete_markers(tmp_path):
    db_path = tmp_path / "memory-owner-lifecycle.sqlite3"
    analyst_a = _headers(ANALYST_A_TOKEN)
    analyst_b = _headers(ANALYST_B_TOKEN)
    viewer = _headers(VIEWER_TOKEN)

    keep_payload = _payload(
        thread_id=KEEP_THREAD, run_id=KEEP_RUN, fact_key=KEEP_KEY, content=KEEP_CONTENT,
    )
    drop_payload = _payload(
        thread_id=DROP_THREAD, run_id=DROP_RUN, fact_key=DROP_KEY, content=DROP_CONTENT,
    )
    view_payload = _payload(
        thread_id=VIEW_THREAD, run_id=VIEW_RUN, fact_key=VIEW_KEY, content=VIEW_CONTENT,
    )

    with TestClient(_app(db_path, ANALYST_A_TOKEN)) as client:
        keep = _record(client, ANALYST_A_TOKEN, keep_payload)
        drop = _record(client, ANALYST_A_TOKEN, drop_payload)
        view = _record(client, VIEWER_TOKEN, view_payload)

        keep_episodic_id = keep["episodic"]["memory_id"]
        keep_semantic_id = keep["semantic"][0]["memory_id"]
        drop_episodic_id = drop["episodic"]["memory_id"]
        drop_semantic_id = drop["semantic"][0]["memory_id"]
        view_episodic_id = view["episodic"]["memory_id"]
        view_semantic_id = view["semantic"][0]["memory_id"]

        keep_episodic_snapshot = _get(client, ANALYST_A_TOKEN, keep_episodic_id)
        keep_semantic_snapshot = _get(client, ANALYST_A_TOKEN, keep_semantic_id)
        view_episodic_snapshot = _get(client, VIEWER_TOKEN, view_episodic_id)
        view_semantic_snapshot = _get(client, VIEWER_TOKEN, view_semantic_id)

        assert keep_semantic_snapshot["content"] == KEEP_CONTENT
        assert drop_semantic_id != keep_semantic_id
        assert client.get(f"/agent/memories/{drop_semantic_id}", headers=viewer).status_code == 404
        assert client.delete(f"/agent/memories/{drop_semantic_id}", headers=viewer).status_code == 404
        assert _get(client, ANALYST_A_TOKEN, drop_semantic_id)["content"] == DROP_CONTENT

        assert client.delete(f"/agent/memories/{drop_semantic_id}", headers=analyst_a).status_code == 204
        assert client.delete(f"/agent/memories/{drop_episodic_id}", headers=analyst_a).status_code == 204
        assert client.get(f"/agent/memories/{drop_semantic_id}", headers=analyst_a).status_code == 404
        assert client.get(f"/agent/memories/{drop_episodic_id}", headers=analyst_a).status_code == 404
        _assert_replay_deleted(client, ANALYST_A_TOKEN, drop_payload)

        listed_a = client.get("/agent/memories", headers=analyst_a)
        assert listed_a.status_code == 200, listed_a.text
        assert _ids(listed_a.json()) == ([keep_episodic_id], [keep_semantic_id])

        viewer_listed = client.get("/agent/memories", headers=viewer)
        assert viewer_listed.status_code == 200, viewer_listed.text
        assert _ids(viewer_listed.json()) == ([view_episodic_id], [view_semantic_id])

    with TestClient(_app(db_path, ANALYST_B_TOKEN)) as client:
        _assert_old_credential_rejected(client, ANALYST_A_TOKEN, keep_semantic_id)

        listed_b = client.get("/agent/memories", headers=analyst_b)
        assert listed_b.status_code == 200, listed_b.text
        assert listed_b.json() == {"working": [], "episodic": [], "semantic": []}

        context_b = client.get(
            "/agent/memories/context", headers=analyst_b, params={"query": KEEP_CONTENT},
        )
        assert context_b.status_code == 200, context_b.text
        assert context_b.json()["items"] == []
        assert KEEP_CONTENT not in context_b.json()["rendered"]

        assert client.get(f"/agent/memories/{keep_semantic_id}", headers=analyst_b).status_code == 404
        assert client.get(f"/agent/memories/{keep_episodic_id}", headers=analyst_b).status_code == 404
        assert client.delete(f"/agent/memories/{keep_semantic_id}", headers=analyst_b).status_code == 404
        assert client.delete(f"/agent/memories/{keep_episodic_id}", headers=analyst_b).status_code == 404
        assert client.delete(f"/agent/memories/{view_semantic_id}", headers=analyst_b).status_code == 404

        b_drop = _record(
            client,
            ANALYST_B_TOKEN,
            _payload(
                thread_id=DROP_THREAD,
                run_id=DROP_RUN,
                fact_key=DROP_KEY,
                content="memlife-beta-drop-content",
            ),
        )
        b_keep = _record(
            client,
            ANALYST_B_TOKEN,
            _payload(
                thread_id=KEEP_THREAD,
                run_id=KEEP_RUN,
                fact_key=KEEP_KEY,
                content="memlife-beta-keep-content",
            ),
        )
        b_drop_semantic_id = b_drop["semantic"][0]["memory_id"]
        b_keep_semantic_id = b_keep["semantic"][0]["memory_id"]
        assert b_drop_semantic_id != drop_semantic_id
        assert b_keep_semantic_id != keep_semantic_id

        listed_b = client.get("/agent/memories", headers=analyst_b)
        assert listed_b.status_code == 200, listed_b.text
        b_episodic_ids, b_semantic_ids = _ids(listed_b.json())
        assert set(b_episodic_ids) == {
            b_drop["episodic"]["memory_id"], b_keep["episodic"]["memory_id"],
        }
        assert set(b_semantic_ids) == {b_drop_semantic_id, b_keep_semantic_id}
        assert all(
            KEEP_CONTENT not in item["content"] and DROP_CONTENT not in item["content"]
            for tier in ("episodic", "semantic")
            for item in listed_b.json()[tier]
        )

        context_b = client.get(
            "/agent/memories/context",
            headers=analyst_b,
            params={"query": "memlife-beta-drop-content memlife-beta-keep-content"},
        )
        assert context_b.status_code == 200, context_b.text
        assert {item["memory_id"] for item in context_b.json()["items"]} == {
            b_drop_semantic_id, b_keep_semantic_id,
        }
        assert KEEP_CONTENT not in context_b.json()["rendered"]
        assert DROP_CONTENT not in context_b.json()["rendered"]

        viewer_listed = client.get("/agent/memories", headers=viewer)
        assert viewer_listed.status_code == 200, viewer_listed.text
        assert _ids(viewer_listed.json()) == ([view_episodic_id], [view_semantic_id])
        assert _get(client, VIEWER_TOKEN, view_episodic_id) == view_episodic_snapshot
        assert _get(client, VIEWER_TOKEN, view_semantic_id) == view_semantic_snapshot

        viewer_context = client.get(
            "/agent/memories/context", headers=viewer, params={"query": VIEW_CONTENT},
        )
        assert viewer_context.status_code == 200, viewer_context.text
        assert {item["memory_id"] for item in viewer_context.json()["items"]} == {view_semantic_id}

        b_drop_snapshot = _get(client, ANALYST_B_TOKEN, b_drop_semantic_id)
        b_keep_snapshot = _get(client, ANALYST_B_TOKEN, b_keep_semantic_id)
        assert b_drop_snapshot["content"] == "memlife-beta-drop-content"
        assert b_keep_snapshot["content"] == "memlife-beta-keep-content"

    with TestClient(_app(db_path, ANALYST_A_TOKEN)) as client:
        assert client.get(f"/agent/memories/{keep_semantic_id}", headers=analyst_a).json() == (
            keep_semantic_snapshot
        )
        assert client.get(f"/agent/memories/{keep_episodic_id}", headers=analyst_a).json() == (
            keep_episodic_snapshot
        )
        assert client.get(f"/agent/memories/{drop_semantic_id}", headers=analyst_a).status_code == 404
        assert client.get(f"/agent/memories/{drop_episodic_id}", headers=analyst_a).status_code == 404
        _assert_replay_deleted(client, ANALYST_A_TOKEN, drop_payload)

        listed_a = client.get("/agent/memories", headers=analyst_a)
        assert listed_a.status_code == 200, listed_a.text
        assert _ids(listed_a.json()) == ([keep_episodic_id], [keep_semantic_id])

        context_a = client.get(
            "/agent/memories/context", headers=analyst_a, params={"query": KEEP_CONTENT},
        )
        assert context_a.status_code == 200, context_a.text
        assert "memlife-beta" not in context_a.json()["rendered"]
        assert {item["memory_id"] for item in context_a.json()["items"]} == {keep_semantic_id}

        assert client.get(f"/agent/memories/{b_drop_semantic_id}", headers=analyst_a).status_code == 404
        assert client.get(f"/agent/memories/{b_keep_semantic_id}", headers=analyst_a).status_code == 404
        assert client.delete(f"/agent/memories/{b_drop_semantic_id}", headers=analyst_a).status_code == 404
        assert client.delete(f"/agent/memories/{b_keep_semantic_id}", headers=analyst_a).status_code == 404

        viewer_listed = client.get("/agent/memories", headers=viewer)
        assert viewer_listed.status_code == 200, viewer_listed.text
        assert _ids(viewer_listed.json()) == ([view_episodic_id], [view_semantic_id])
        assert _get(client, VIEWER_TOKEN, view_episodic_id) == view_episodic_snapshot
        assert _get(client, VIEWER_TOKEN, view_semantic_id) == view_semantic_snapshot

    with TestClient(_app(db_path, ANALYST_B_TOKEN)) as client:
        assert _get(client, ANALYST_B_TOKEN, b_drop_semantic_id) == b_drop_snapshot
        assert _get(client, ANALYST_B_TOKEN, b_keep_semantic_id) == b_keep_snapshot
        assert client.get(f"/agent/memories/{keep_semantic_id}", headers=analyst_b).status_code == 404
        assert client.get(f"/agent/memories/{drop_semantic_id}", headers=analyst_b).status_code == 404
