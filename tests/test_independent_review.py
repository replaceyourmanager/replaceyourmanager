"""Independent, offline probes for V2.6 review. All state is temporary."""
import json
import sqlite3
import time

from rym_api.app import create_app
from rym_api.security_state import SecurityState


class FakeWriter:
    name = "fake"

    def __init__(self):
        self.calls = 0

    def complete(self, system, user):
        self.calls += 1
        return json.dumps({
            "reply": "A meeting.",
            "artifact": {"type": "rag_slide", "title": "Meeting", "status": "amber", "bullets": ["Meet"]},
            "lines": [{"speaker": "escalator", "text": f"Meeting {self.calls}."}],
            "scenes": [{"set": "office", "lines": [{"speaker": "escalator", "text": "A meeting."}]}],
            "safety": {"clean_question": "Can we fix backups?", "names_removed": [],
                       "gallery_safe": True, "category": None},
        })


def app(tmp_path, writer):
    return create_app(provider=writer, config={"DATA_DIR": str(tmp_path),
        "SECRET": "synthetic-independent-review", "RATE_LIMIT": 100, "SEED": 1})


def test_paid_routes_retransmit_to_cache(tmp_path):
    writer = FakeWriter()
    client = app(tmp_path, writer).test_client()
    client.get("/healthz")
    body = {"problem": "meeting", "agent": "escalator", "request_id": "synthetic-escalate-0001"}
    assert client.post("/api/escalate", json=body).status_code == 200
    assert client.post("/api/escalate", json=body).status_code == 200
    assert writer.calls == 1
    short = {"question": "Can we fix backups?", "format": "quick", "manager": "escalator",
             "request_id": "synthetic-short-0001"}
    assert client.post("/api/film/short", json=short).status_code == 200
    assert client.post("/api/film/short", json=short).status_code == 200
    assert writer.calls == 2


def test_signed_continuation_requires_owner(tmp_path):
    writer = FakeWriter()
    application = app(tmp_path, writer)
    client_a = application.test_client()
    client_b = application.test_client()
    client_a.get("/healthz")
    client_b.get("/healthz")
    q = "Can we fix backups?"
    first = client_a.post("/api/film/scene", json={"scene": 1, "question": q,
        "manager": "escalator", "request_id": "synthetic-owner-0001"},
        environ_base={"REMOTE_ADDR": "198.51.100.1"}).get_json()
    body = {"scene": 2, "question": q, "cast": first["cast"], "previous": [first]}
    response_a = client_a.post("/api/film/scene", json=body,
        environ_base={"REMOTE_ADDR": "198.51.100.1"})
    response_b = client_b.post("/api/film/scene", json=body,
        environ_base={"REMOTE_ADDR": "198.51.100.2"})
    assert response_a.status_code == 200
    assert response_b.status_code == 403
    assert writer.calls == 2


def test_expired_running_generation_is_retained_and_key_not_reusable(tmp_path):
    path = tmp_path / "running.sqlite3"
    state = SecurityState(path, 100)
    gid, status, _ = state.start("synthetic question", {"manager": "escalator"}, "synthetic-running-id")
    assert status == "reserved"
    with sqlite3.connect(path) as db:
        db.execute("UPDATE generations SET expires = ? WHERE id = ?", (time.time() - 1, gid))
    state.cleanup()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM generation_scenes WHERE generation_id = ?", (gid,)).fetchone()[0] == 1
    state.finish(gid, 1, {"sig": "synthetic", "question": "synthetic question"})

    writer = FakeWriter()
    application = app(tmp_path, writer)
    client = application.test_client()
    client.get("/healthz")
    body = {"scene": 1, "question": "Can we fix backups?",
            "manager": "escalator", "request_id": "synthetic-cleanup-0001"}
    first = client.post("/api/film/scene", json=body)
    assert first.status_code == 200
    gid = first.get_json()["generation_id"]
    path = tmp_path / "films.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("UPDATE generations SET expires = ? WHERE id = ?", (time.time() - 1, gid))
    SecurityState(path, 100).cleanup()
    retry = client.post("/api/film/scene", json=body)
    assert retry.status_code == 410
    assert writer.calls == 1
