"""Small SQLite-backed spending and film-generation state for one deployment."""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class SecurityState:
    def __init__(self, path: Path, daily_calls: int, generation_ttl: int = 7200,
                 lease_seconds: int = 180, cleanup_interval: int = 300,
                 idempotency_ttl: int = 86400, provider_timeout: float = 60):
        if lease_seconds < 2 * provider_timeout + 30 or generation_ttl < lease_seconds + 60 \
                or idempotency_ttl < generation_ttl + 60 or cleanup_interval < 1:
            raise ValueError("inconsistent generation lease, TTL, idempotency window or provider timeout")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.daily_calls = daily_calls
        self.generation_ttl = generation_ttl
        self.lease_seconds = lease_seconds
        self.cleanup_interval = cleanup_interval
        self.idempotency_ttl = idempotency_ttl
        self._cleanup_lock = threading.Lock()
        self._last_cleanup = 0.0
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS resource_days (
                    day TEXT PRIMARY KEY, calls INTEGER NOT NULL DEFAULT 0,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS security_circuit (
                    name TEXT PRIMARY KEY, until REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS generations (
                    id TEXT PRIMARY KEY, question TEXT NOT NULL, cast_json TEXT NOT NULL,
                    expires REAL NOT NULL, owner TEXT NOT NULL DEFAULT '', tombstone_until REAL NOT NULL DEFAULT 0,
                    input_hash TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS generation_scenes (
                    generation_id TEXT NOT NULL, scene INTEGER NOT NULL,
                    status TEXT NOT NULL, previous_sig TEXT, scene_sig TEXT,
                    response_json TEXT, started REAL NOT NULL,
                    PRIMARY KEY (generation_id, scene));
                CREATE INDEX IF NOT EXISTS generation_expiry ON generations (expires);
                CREATE TABLE IF NOT EXISTS paid_requests (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, route TEXT NOT NULL,
                    input_hash TEXT NOT NULL, status TEXT NOT NULL,
                    response_json TEXT, response_code INTEGER,
                    started REAL NOT NULL, expires REAL NOT NULL, tombstone_until REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS paid_expiry ON paid_requests (expires);
            """)
            db.execute("BEGIN IMMEDIATE")
            cols = {r[1] for r in db.execute("PRAGMA table_info(generations)")}
            if "owner" not in cols:
                db.execute("ALTER TABLE generations ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
            if "tombstone_until" not in cols:
                db.execute("ALTER TABLE generations ADD COLUMN tombstone_until REAL NOT NULL DEFAULT 0")
            if "input_hash" not in cols:
                db.execute("ALTER TABLE generations ADD COLUMN input_hash TEXT NOT NULL DEFAULT ''")
            # Pre-session private generations cannot be safely assigned to a browser.
            db.execute("UPDATE generations SET expires = min(expires, ?), tombstone_until = max(tombstone_until, ?) "
                       "WHERE owner = ''", (time.time(), time.time() + idempotency_ttl))

    def _db(self):
        @contextmanager
        def opened():
            db = sqlite3.connect(self.path, timeout=5)
            try:
                with db:
                    yield db
            finally:
                db.close()
        return opened()

    @staticmethod
    def _day():
        return datetime.now(timezone.utc).date().isoformat()

    @contextmanager
    def _write(self):
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def remaining(self):
        with self._db() as db:
            row = db.execute("SELECT calls FROM resource_days WHERE day = ?", (self._day(),)).fetchone()
        return max(0, self.daily_calls - (row[0] if row else 0))

    def take(self):
        with self._write() as db:
            day = self._day()
            db.execute("INSERT OR IGNORE INTO resource_days (day) VALUES (?)", (day,))
            return db.execute("UPDATE resource_days SET calls = calls + 1 WHERE day = ? AND calls < ?",
                              (day, self.daily_calls)).rowcount == 1

    def record_usage(self, usage):
        if not isinstance(usage, dict):
            return
        incoming = usage.get("prompt_tokens", usage.get("input_tokens"))
        outgoing = usage.get("completion_tokens", usage.get("output_tokens"))
        if not all(type(v) is int and 0 <= v <= 10_000_000 for v in (incoming, outgoing)):
            return
        with self._write() as db:
            db.execute("INSERT OR IGNORE INTO resource_days (day) VALUES (?)", (self._day(),))
            db.execute("UPDATE resource_days SET input_tokens = input_tokens + ?, "
                       "output_tokens = output_tokens + ? WHERE day = ?", (incoming, outgoing, self._day()))

    def blocked(self):
        with self._db() as db:
            row = db.execute("SELECT until FROM security_circuit WHERE name = 'budget'").fetchone()
        return bool(row and row[0] > time.time())

    def trip(self, cooldown):
        until = time.time() + max(0, cooldown)
        with self._write() as db:
            db.execute("INSERT INTO security_circuit (name, until) VALUES ('budget', ?) "
                       "ON CONFLICT(name) DO UPDATE SET until = max(until, excluded.until)", (until,))

    def start(self, question, cast, generation_id=None, owner="", input_hash=""):
        generation_id = generation_id or secrets.token_urlsafe(18)
        now = time.time()
        with self._write() as db:
            existing = db.execute("SELECT question, cast_json, expires, owner, input_hash FROM generations WHERE id = ?",
                                  (generation_id,)).fetchone()
            if existing:
                if existing[3] != owner:
                    return generation_id, "invalid", None
                if existing[2] <= now:
                    return generation_id, "expired", None
                # Auto-selected casts can differ in racing identical requests. The
                # first reservation owns the cast; later calls receive its result.
                if existing[0] != question or existing[4] != input_hash:
                    return generation_id, "invalid", None
                status, response, started = db.execute(
                    "SELECT status, response_json, started FROM generation_scenes WHERE generation_id = ? AND scene = 1",
                    (generation_id,)).fetchone()
                if status == "running" and now - started > self.lease_seconds:
                    db.execute("UPDATE generation_scenes SET status = 'failed' WHERE generation_id = ? AND scene = 1 AND status = 'running'",
                               (generation_id,))
                    return generation_id, "failed", None
                return generation_id, status, json.loads(response) if response else None
            db.execute("INSERT INTO generations (id, question, cast_json, expires, owner, tombstone_until, input_hash) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (generation_id, question, json.dumps(cast, sort_keys=True), now + self.generation_ttl,
                        owner, now + self.idempotency_ttl, input_hash))
            db.execute("INSERT INTO generation_scenes VALUES (?, 1, 'running', NULL, NULL, NULL, ?)",
                       (generation_id, now))
        return generation_id, "reserved", None

    def first_status(self, generation_id, question, manager=None, workplace=None, owner="", input_hash=""):
        """Read a scene-one idempotency key before rate limiting or random cast selection."""
        with self._write() as db:
            row = db.execute("SELECT question, cast_json, expires, owner, input_hash FROM generations WHERE id = ?",
                             (generation_id,)).fetchone()
            if not row:
                return "available", None
            if row[3] != owner:
                return "invalid", None
            if row[2] <= time.time():
                return "expired", None
            cast = json.loads(row[1])
            if row[0] != question or row[4] != input_hash or \
                    (manager and manager != cast["manager"]) or (workplace and workplace != cast["domain"]):
                return "invalid", None
            status, response, started = db.execute(
                "SELECT status, response_json, started FROM generation_scenes WHERE generation_id = ? AND scene = 1",
                (generation_id,)).fetchone()
            if status == "running" and time.time() - started > self.lease_seconds:
                db.execute("UPDATE generation_scenes SET status = 'failed' WHERE generation_id = ? AND scene = 1 AND status = 'running'",
                           (generation_id,))
                return "failed", None
            return status, json.loads(response) if response else None

    def claim(self, generation_id, question, cast, scene, previous, reserve=True, owner=""):
        """Return reserved, done, running, failed, expired, or invalid and cached response."""
        now = time.time()
        with self._write() as db:
            row = db.execute("SELECT question, cast_json, expires, owner FROM generations WHERE id = ?",
                             (generation_id,)).fetchone()
            if not row:
                return "expired", None  # also covers unknown IDs without revealing existence
            if row[3] != owner:
                return "forbidden", None
            if row[2] <= now:
                return "expired", None
            first_response = db.execute("SELECT response_json FROM generation_scenes "
                                        "WHERE generation_id = ? AND scene = 1 AND status = 'done'",
                                        (generation_id,)).fetchone()
            expected_question = json.loads(first_response[0])["question"] if first_response else None
            if expected_question != question or json.loads(row[1]) != cast:
                return "invalid", None
            earlier = db.execute("SELECT scene, status, scene_sig FROM generation_scenes "
                                 "WHERE generation_id = ? AND scene < ? ORDER BY scene",
                                 (generation_id, scene)).fetchall()
            if len(earlier) != scene - 1 or any(n != i or status != "done" or sig != previous[i-1].get("sig")
                                                  for i, (n, status, sig) in enumerate(earlier, 1)):
                return "invalid", None
            existing = db.execute("SELECT status, response_json, started FROM generation_scenes "
                                  "WHERE generation_id = ? AND scene = ?", (generation_id, scene)).fetchone()
            if existing:
                status, response, started = existing
                if status == "running" and now - started > self.lease_seconds:
                    db.execute("UPDATE generation_scenes SET status = 'failed' "
                               "WHERE generation_id = ? AND scene = ? AND status = 'running'", (generation_id, scene))
                    return "failed", None
                return status, json.loads(response) if response else None
            if not reserve:
                return "available", None
            db.execute("INSERT INTO generation_scenes VALUES (?, ?, 'running', ?, NULL, NULL, ?)",
                       (generation_id, scene, previous[-1]["sig"], now))
        return "reserved", None

    def finish(self, generation_id, scene, response):
        with self._write() as db:
            changed = db.execute("UPDATE generation_scenes SET status = 'done', scene_sig = ?, response_json = ? "
                       "WHERE generation_id = ? AND scene = ? AND status = 'running'",
                       (response["sig"], json.dumps(response, ensure_ascii=False), generation_id, scene)).rowcount
            if changed != 1:
                raise RuntimeError("scene reservation is no longer active")

    def fail(self, generation_id, scene):
        with self._write() as db:
            return db.execute("UPDATE generation_scenes SET status = 'failed' "
                       "WHERE generation_id = ? AND scene = ? AND status = 'running'", (generation_id, scene)).rowcount == 1

    def release(self, generation_id, scene):
        """No provider slot was acquired; permit a later attempt for this scene."""
        with self._write() as db:
            removed = db.execute("DELETE FROM generation_scenes WHERE generation_id = ? AND scene = ? "
                                 "AND status = 'running'", (generation_id, scene)).rowcount
            if scene == 1 and removed:
                db.execute("DELETE FROM generations WHERE id = ?", (generation_id,))
            return removed == 1

    def paid_claim(self, key, owner, route, input_hash):
        now = time.time()
        with self._write() as db:
            row = db.execute("SELECT owner, route, input_hash, status, response_json, response_code, started, expires "
                             "FROM paid_requests WHERE id = ?", (key,)).fetchone()
            if row:
                if row[:3] != (owner, route, input_hash):
                    return "invalid", None, None
                if row[7] <= now:
                    return "expired", None, None
                if row[3] == "running" and now - row[6] > self.lease_seconds:
                    db.execute("UPDATE paid_requests SET status = 'failed' WHERE id = ? AND status = 'running'", (key,))
                    return "failed", None, None
                return row[3], row[4], row[5]
            db.execute("INSERT INTO paid_requests VALUES (?, ?, ?, ?, 'running', NULL, NULL, ?, ?, ?)",
                       (key, owner, route, input_hash, now, now + self.generation_ttl, now + self.idempotency_ttl))
            return "reserved", None, None

    def paid_finish(self, key, body, code):
        with self._write() as db:
            changed = db.execute("UPDATE paid_requests SET status = 'done', response_json = ?, response_code = ? "
                                 "WHERE id = ? AND status = 'running'", (body, code, key)).rowcount
            if changed != 1:
                raise RuntimeError("paid request reservation is no longer active")

    def paid_fail(self, key):
        with self._write() as db:
            return db.execute("UPDATE paid_requests SET status = 'failed' WHERE id = ? AND status = 'running'",
                              (key,)).rowcount == 1

    def paid_release(self, key):
        with self._write() as db:
            return db.execute("DELETE FROM paid_requests WHERE id = ? AND status = 'running'", (key,)).rowcount == 1

    def cleanup(self, now=None):
        now = time.time() if now is None else now
        with self._write() as db:
            # Terminalize stale work, then erase content; retain identity tombstones.
            db.execute("UPDATE generation_scenes SET status = 'failed' WHERE rowid IN "
                       "(SELECT s.rowid FROM generation_scenes s JOIN generations g ON g.id = s.generation_id "
                       "WHERE s.status = 'running' AND s.started < ? AND g.expires <= ? LIMIT 100)",
                       (now - self.lease_seconds, now))
            expired = [row[0] for row in db.execute(
                "SELECT id FROM generations WHERE expires <= ? AND NOT EXISTS "
                "(SELECT 1 FROM generation_scenes s WHERE s.generation_id = generations.id AND s.status = 'running') LIMIT 100",
                (now,)).fetchall()]
            db.executemany("DELETE FROM generation_scenes WHERE generation_id = ?", [(i,) for i in expired])
            db.executemany("UPDATE generations SET question = '', cast_json = '{}' WHERE id = ?", [(i,) for i in expired])
            db.execute("DELETE FROM generations WHERE id IN (SELECT id FROM generations WHERE tombstone_until <= ? LIMIT 100) "
                       "AND NOT EXISTS (SELECT 1 FROM generation_scenes s WHERE s.generation_id = generations.id AND s.status = 'running')", (now,))
            db.execute("UPDATE paid_requests SET status = 'failed' WHERE id IN (SELECT id FROM paid_requests "
                       "WHERE status = 'running' AND started < ? AND expires <= ? LIMIT 100)",
                       (now - self.lease_seconds, now))
            db.execute("UPDATE paid_requests SET response_json = NULL, response_code = NULL WHERE id IN "
                       "(SELECT id FROM paid_requests WHERE expires <= ? AND status != 'running' LIMIT 100)", (now,))
            db.execute("DELETE FROM paid_requests WHERE id IN (SELECT id FROM paid_requests WHERE tombstone_until <= ? "
                       "AND status != 'running' LIMIT 100)", (now,))
            db.execute("DELETE FROM resource_days WHERE day < date('now', '-90 days')")

    def maybe_cleanup(self, film_store):
        now = time.time()
        if now - self._last_cleanup < self.cleanup_interval:
            return
        if not self._cleanup_lock.acquire(blocking=False):
            return
        try:
            if now - self._last_cleanup >= self.cleanup_interval:
                self.cleanup(now)
                film_store.cleanup_expired(now)
                self._last_cleanup = now
        finally:
            self._cleanup_lock.release()
