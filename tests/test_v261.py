"""V2.6.1 closure tests: offline fake providers and temporary SQLite only."""
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from rym_api.app import create_app
from rym_api.guard import publication_risk, prepare_input
from rym_api.security_state import SecurityState
from rym_api.share import FilmStore

RAW_CLIENT = True   # tests the request-ID / session / preview contract itself


class Writer:
    name = "fake"

    def __init__(self, gate=None, error=None):
        self.calls = 0
        self.gate = gate
        self.error = error
        self.lock = threading.Lock()

    def complete(self, system, user):
        with self.lock:
            self.calls += 1
            number = self.calls
        if self.gate:
            entered, release = self.gate
            entered.set()
            assert release.wait(3)
        if self.error:
            raise self.error
        return json.dumps({
            "reply": f"Meeting {number}.",
            "artifact": {"type": "rag_slide", "title": "Meeting", "status": "amber", "bullets": ["Meet"]},
            "lines": [{"speaker": "escalator", "text": f"Meeting {number}."}],
            "scenes": [{"set": "office", "lines": [{"speaker": "escalator", "text": f"Meeting {number}."}]}],
            "safety": {"clean_question": "Can we fix backups?", "names_removed": [],
                       "gallery_safe": True, "category": None},
        })


def make(tmp_path, writer=None, **cfg):
    return create_app(provider=writer, config={"DATA_DIR": str(tmp_path), "SECRET": "synthetic-v261-secret",
                                               "RATE_LIMIT": 100, "SEED": 1, **cfg})


def session_client(application):
    client = application.test_client()
    client.get("/healthz")
    return client


ESCALATE = {"problem": "meeting", "agent": "escalator", "request_id": "synthetic-action-0001"}
SHORT = {"question": "Can we fix backups?", "format": "quick", "manager": "escalator",
         "request_id": "synthetic-action-0001"}
SCENE = {"question": "Can we fix backups?", "scene": 1, "manager": "escalator",
         "request_id": "synthetic-action-0001"}


@pytest.mark.parametrize("path,body", [("/api/escalate", ESCALATE), ("/api/film/short", SHORT)])
def test_paid_duplicate_in_progress_then_cached(tmp_path, path, body):
    entered, release = threading.Event(), threading.Event()
    writer = Writer((entered, release))
    client = session_client(make(tmp_path, writer))
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.post, path, json=body)
        assert entered.wait(3)
        duplicate = client.post(path, json=body)
        assert duplicate.status_code == 409
        release.set()
        result = first.result()
    assert result.status_code == 200
    cached = client.post(path, json=body)
    assert cached.status_code == 200 and cached.get_json() == result.get_json()
    assert writer.calls == 1


@pytest.mark.parametrize("path,body", [("/api/escalate", ESCALATE), ("/api/film/short", SHORT),
                                        ("/api/film/scene", SCENE)])
def test_request_id_required_and_malformed(tmp_path, path, body):
    writer = Writer()
    client = session_client(make(tmp_path, writer))
    for value in (None, "short", "bad spaces", 123):
        candidate = {k: v for k, v in body.items() if k != "request_id"}
        if value is not None:
            candidate["request_id"] = value
        assert client.post(path, json=candidate).status_code == 400
    assert writer.calls == 0


@pytest.mark.parametrize("path,body,field,value", [
    ("/api/escalate", ESCALATE, "problem", "another problem"),
    ("/api/film/short", SHORT, "question", "another question"),
    ("/api/film/scene", SCENE, "question", "another question"),
])
def test_same_id_changed_input_rejected(tmp_path, path, body, field, value):
    writer = Writer()
    client = session_client(make(tmp_path, writer))
    assert client.post(path, json=body).status_code == 200
    assert client.post(path, json={**body, field: value}).status_code == 400
    assert writer.calls == 1


def test_same_id_is_scoped_by_route_and_session(tmp_path):
    writer = Writer()
    application = make(tmp_path, writer)
    one, two = session_client(application), session_client(application)
    assert one.post("/api/escalate", json=ESCALATE).status_code == 200
    assert one.post("/api/film/short", json=SHORT).status_code == 200
    assert two.post("/api/escalate", json=ESCALATE).status_code == 200
    assert writer.calls == 3


@pytest.mark.parametrize("path,body", [("/api/escalate", ESCALATE), ("/api/film/short", SHORT),
                                        ("/api/film/scene", SCENE)])
@pytest.mark.parametrize("error", [RuntimeError("synthetic provider failure"), TimeoutError("synthetic timeout")])
def test_failure_is_terminal_for_paid_request(tmp_path, path, body, error):
    writer = Writer(error=error)
    client = session_client(make(tmp_path, writer))
    first = client.post(path, json=body)
    second = client.post(path, json=body)
    assert first.status_code == second.status_code == 503
    assert writer.calls == 1


def test_cleanup_keeps_active_then_tombstones_content(tmp_path):
    state = SecurityState(tmp_path / "state.sqlite3", 10)
    gid, status, _ = state.start("private question", {"manager": "escalator"}, "generation-one", "owner-one")
    assert status == "reserved"
    with sqlite3.connect(state.path) as db:
        db.execute("UPDATE generations SET expires = ? WHERE id = ?", (time.time() - 1, gid))
    state.cleanup()
    with sqlite3.connect(state.path) as db:
        assert db.execute("SELECT status FROM generation_scenes WHERE generation_id = ?", (gid,)).fetchone()[0] == "running"
    state.finish(gid, 1, {"sig": "synthetic", "question": "private question"})
    state.cleanup()
    with sqlite3.connect(state.path) as db:
        assert db.execute("SELECT question FROM generations WHERE id = ?", (gid,)).fetchone()[0] == ""
        assert db.execute("SELECT count(*) FROM generation_scenes WHERE generation_id = ?", (gid,)).fetchone()[0] == 0
    assert state.first_status(gid, "private question", owner="owner-one")[0] == "expired"


def test_late_completion_cannot_overwrite_terminal_state(tmp_path):
    state = SecurityState(tmp_path / "state.sqlite3", 10)
    assert state.paid_claim("key-one", "owner", "short", "digest")[0] == "reserved"
    with sqlite3.connect(state.path) as db:
        db.execute("UPDATE paid_requests SET started = ? WHERE id = ?", (time.time() - 200, "key-one"))
    assert state.paid_claim("key-one", "owner", "short", "digest")[0] == "failed"
    with pytest.raises(RuntimeError, match="no longer active"):
        state.paid_finish("key-one", "{}", 200)
    assert state.paid_claim("key-one", "owner", "short", "digest")[0] == "failed"


def test_tombstone_window_then_expiry(tmp_path):
    state = SecurityState(tmp_path / "state.sqlite3", 10)
    assert state.paid_claim("key-one", "owner", "short", "digest")[0] == "reserved"
    state.paid_finish("key-one", '{"secret":"synthetic"}', 200)
    with sqlite3.connect(state.path) as db:
        db.execute("UPDATE paid_requests SET expires = ? WHERE id = ?", (time.time() - 1, "key-one"))
    state.cleanup()
    with sqlite3.connect(state.path) as db:
        assert db.execute("SELECT response_json FROM paid_requests WHERE id = ?", ("key-one",)).fetchone()[0] is None
    assert state.paid_claim("key-one", "owner", "short", "digest")[0] == "expired"
    state.cleanup(now=time.time() + 90000)
    assert state.paid_claim("key-one", "owner", "short", "digest")[0] == "reserved"


@pytest.mark.parametrize("cfg", [{"lease_seconds": 100}, {"generation_ttl": 200},
                                 {"idempotency_ttl": 7000}, {"cleanup_interval": 0}])
def test_invalid_timing_rejected(tmp_path, cfg):
    with pytest.raises(ValueError, match="inconsistent"):
        SecurityState(tmp_path / "state.sqlite3", 10, **cfg)


def test_cookie_flags_and_cross_origin_rejection(tmp_path):
    client = make(tmp_path, Writer(), SESSION_COOKIE_SECURE=True).test_client()
    cookie = client.get("/").headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Secure" in cookie
    assert client.post("/api/escalate", json=ESCALATE,
                       headers={"Origin": "https://attacker.example"}).status_code == 403
    assert client.post("/api/escalate", json=ESCALATE,
                       headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_first_paid_post_establishes_session_without_spend(tmp_path):
    writer = Writer()
    client = make(tmp_path, writer).test_client()
    first = client.post("/api/escalate", json=ESCALATE)
    assert first.status_code == 428 and first.get_json()["code"] == "session_required"
    assert "HttpOnly" in first.headers["Set-Cookie"]
    assert writer.calls == 0
    second = client.post("/api/escalate", json=ESCALATE)
    assert second.status_code == 200 and writer.calls == 1


def test_invalid_cookie_cannot_recover_private_generation(tmp_path):
    writer = Writer()
    application = make(tmp_path, writer)
    owner, attacker = session_client(application), application.test_client()
    first = owner.post("/api/film/scene", json=SCENE).get_json()
    assert first["generation_id"]
    attacker.set_cookie("rym_session", "forged." + "0" * 64)
    body = {"question": first["question"], "scene": 2, "cast": first["cast"], "previous": [first]}
    response = attacker.post("/api/film/scene", json=body)
    assert response.status_code == 403
    assert "HttpOnly" in response.headers["Set-Cookie"]
    assert writer.calls == 1


def test_rolling_report_score_and_manual_hide(tmp_path):
    store = FilmStore(tmp_path / "films.sqlite3", hide_after_reports=2)
    fid = store.save("synthetic", {"manager": "escalator"}, [])
    assert store.report_once(fid, "key-one")[0] == 1
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE film_reporters SET created = ? WHERE film_id = ?", (time.time() - 91 * 86400, fid))
    assert store.get(fid) is not None
    assert store.report_once(fid, "key-one") == (1, True)
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT reports FROM films WHERE id = ?", (fid,)).fetchone()[0] == 1
    assert store.report_once(fid, "key-two")[0] == 2
    assert store.get(fid) is None
    store.set_hidden(fid, True)
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE film_reporters SET created = ? WHERE film_id = ?", (time.time() - 91 * 86400, fid))
    store.cleanup_expired()
    assert store.admin_view(fid)["moderation_state"] == "removed_by_admin"
    assert store.get(fid) is None


def test_legacy_report_counter_migrates_without_unhiding(tmp_path):
    path = tmp_path / "films.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE films (id TEXT PRIMARY KEY, created REAL NOT NULL, question TEXT NOT NULL, "
                   "cast_json TEXT NOT NULL, scenes_json TEXT NOT NULL, reports INTEGER NOT NULL DEFAULT 0, "
                   "hidden INTEGER NOT NULL DEFAULT 0)")
        db.execute("INSERT INTO films VALUES (?, ?, ?, ?, ?, ?, ?)",
                   ("legacy01", time.time(), "synthetic", '{}', '[]', 7, 0))
    store = FilmStore(path)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT reports, hidden FROM films WHERE id = 'legacy01'").fetchone() == (0, 1)
    assert store.admin_view("legacy01")["moderation_state"] == "removed_by_admin"


def test_concurrent_legacy_migration_is_serialized(tmp_path):
    path = tmp_path / "films.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE films (id TEXT PRIMARY KEY, created REAL NOT NULL, question TEXT NOT NULL, "
                   "cast_json TEXT NOT NULL, scenes_json TEXT NOT NULL, reports INTEGER NOT NULL DEFAULT 0)")
    ready = threading.Barrier(2)

    def open_store():
        ready.wait(3)
        return FilmStore(path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(open_store), pool.submit(open_store)
        assert first.result().path == second.result().path == path
    with sqlite3.connect(path) as db:
        cols = {r[1] for r in db.execute("PRAGMA table_info(films)")}
    assert {"featured", "votes", "views", "shares", "hidden"} <= cols


def test_privacy_fixtures_balance_detection():
    for text in ("Can Alice help?", "Acme wants a meeting", "Иван Петров", "Ștefan Popescu"):
        assert publication_risk(text, []), text
    for text in ("Project Update", "Status Report", "Quarterly Review", "Predictive Ticket Fusion"):
        assert not publication_risk(text, []), text
    assert "Иван" not in prepare_input("Иван Петров asked for a meeting")
    assert "Ștefan" not in prepare_input("Ștefan Popescu asked for a meeting")
    assert "Project Update" in prepare_input("Project Update is ready")


def test_model_written_titles_do_not_block_sharing():
    question = "My manager wants MCP servers everywhere with admin rights. Is he serious?"
    scenes = [{"lines": [{"who": "ops", "text": "It's in the Access box. Senior Engineer agrees."}],
               "visual": {"kind": "Promotion Announcement", "title": "Recognising Proactive Risk Ownership",
                          "from": "Office of Operational Clarity"},
               "slide": {"title": "Service Delivery Manager Update", "bullets": ["Who Can Reduce Either"]}}]
    assert not publication_risk(question, scenes)
    for leak in ("Ask Acme Corp about it", "mail jane@example.com", "call +40 721 000 000",
                 "see https://example.com", "Contoso Ltd. approved it"):
        assert publication_risk(question, [{"lines": [{"who": "ops", "text": leak}]}]), leak
    assert publication_risk("Can Alice approve the MCP rollout?", scenes)


def test_preview_confirmation_binds_exact_public_content_and_session(tmp_path):
    application = make(tmp_path)
    one, two = session_client(application), session_client(application)
    question = "Can we fix backups?"
    scenes = []
    for n in range(1, 6):
        body = {"scene": n, "question": question, "previous": scenes}
        body.update({"manager": "escalator"} if n == 1 else {"cast": scenes[0]["cast"]})
        scene = one.post("/api/film/scene", json=body)
        assert scene.status_code == 200
        scenes.append(scene.get_json())
    payload = {"question": question, "cast": scenes[0]["cast"], "scenes": scenes}
    preview = one.post("/api/films/preview", json=payload)
    assert preview.status_code == 200
    data = preview.get_json()
    assert data["publication"]["question"] == question
    assert data["publication"]["scenes"][0]["lines"] == scenes[0]["lines"]
    assert one.post("/api/films", json={**payload, "confirm_publication": True}).status_code == 400
    assert two.post("/api/films", json={**payload, "confirm_publication": True,
                                         "preview_token": data["preview_token"]}).status_code == 400
    altered = {**payload, "question": "another question", "confirm_publication": True,
               "preview_token": data["preview_token"]}
    assert one.post("/api/films", json=altered).status_code == 403
    saved = one.post("/api/films", json={**payload, "confirm_publication": True,
                                         "preview_token": data["preview_token"]})
    assert saved.status_code == 201
    assert two.get("/api/films/" + saved.get_json()["id"]).status_code == 200
