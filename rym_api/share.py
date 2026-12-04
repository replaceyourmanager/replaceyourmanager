"""Shareable films: signed scenes, a tiny SQLite store, and an Open Graph preview image.

Only scenes this server generated can be published: every scene response carries an
HMAC signature over its content, and POST /api/films verifies all five. Nobody can put
hand-written text on a film page under your domain.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

SIGNED_FIELDS = ("lines", "minutes", "postmortem", "slide", "visual", "set", "ending", "shareable")


def _canonical(question: str, cast: dict, scene: int, data: dict) -> bytes:
    payload = {"q": question, "cast": cast, "scene": scene, **{k: data.get(k) for k in SIGNED_FIELDS}}
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_scene(secret: bytes, question: str, cast: dict, scene: int, data: dict) -> str:
    return hmac.new(secret, _canonical(question, cast, scene, data), hashlib.sha256).hexdigest()


def verify_scene(secret: bytes, question: str, cast: dict, scene: int, data: dict, sig) -> bool:
    if not isinstance(sig, str):
        return False
    return hmac.compare_digest(sign_scene(secret, question, cast, scene, data), sig)


def sign_blob(secret: bytes, kind: str, parts: list) -> str:
    raw = json.dumps([kind, *parts], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hmac.new(secret, raw, hashlib.sha256).hexdigest()


def verify_blob(secret: bytes, kind: str, parts: list, sig) -> bool:
    return isinstance(sig, str) and hmac.compare_digest(sign_blob(secret, kind, parts), sig)


class FilmStore:
    def __init__(self, path: Path, ttl_days: int = 30, hide_after_reports: int = 3, hall_of_fame_votes: int = 25,
                 trending_min_votes: int = 2):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.ttl = ttl_days * 86400
        self.hide_after = hide_after_reports
        self.hof = hall_of_fame_votes
        self.trending_min = trending_min_votes
        self.reporter_ttl = 90 * 86400  # keyed deduplication identities, including featured films
        self._lock = threading.Lock()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS films ("
                " id TEXT PRIMARY KEY, created REAL NOT NULL, question TEXT NOT NULL,"
                " cast_json TEXT NOT NULL, scenes_json TEXT NOT NULL,"
                " reports INTEGER NOT NULL DEFAULT 0)"
            )
            cols = {r[1] for r in db.execute("PRAGMA table_info(films)")}
            for col in ("featured", "votes", "views", "shares", "hidden"):   # added over time
                if col not in cols:
                    db.execute(f"ALTER TABLE films ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
            db.execute(
                "CREATE TABLE IF NOT EXISTS events ("
                " film_id TEXT NOT NULL, voter TEXT NOT NULL, kind TEXT NOT NULL, day TEXT NOT NULL,"
                " created REAL NOT NULL, UNIQUE (film_id, voter, kind, day))"
            )
            db.execute("CREATE INDEX IF NOT EXISTS events_recent ON events (created)")
            db.execute("CREATE TABLE IF NOT EXISTS report_details (film_id TEXT NOT NULL, reason TEXT NOT NULL, details TEXT NOT NULL, created REAL NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS film_reporters (film_id TEXT NOT NULL, reporter TEXT NOT NULL, "
                       "created REAL NOT NULL, PRIMARY KEY (film_id, reporter))")
            db.execute("CREATE INDEX IF NOT EXISTS film_reporters_created ON film_reporters (created)")
            # Legacy counters had no reporter identities. Preserve previously
            # quarantined films for admin review before rebuilding the score.
            db.execute("UPDATE films SET hidden = 1 WHERE reports >= ? AND NOT EXISTS "
                       "(SELECT 1 FROM film_reporters r WHERE r.film_id = films.id)", (self.hide_after,))
            db.execute("UPDATE films SET reports = (SELECT count(*) FROM film_reporters r "
                       "WHERE r.film_id = films.id AND r.created >= ?)", (time.time() - self.reporter_ttl,))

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

    def save(self, question: str, cast: dict, scenes: list[dict], now: float | None = None) -> str:
        now = now or time.time()
        with self._lock, self._db() as db:
            for _ in range(5):
                film_id = secrets.token_urlsafe(6)
                try:
                    db.execute(
                        "INSERT INTO films (id, created, question, cast_json, scenes_json) VALUES (?, ?, ?, ?, ?)",
                        (film_id, now, question, json.dumps(cast), json.dumps(scenes, ensure_ascii=False)),
                    )
                    return film_id
                except sqlite3.IntegrityError:
                    continue
        raise RuntimeError("could not allocate a film id")

    def cleanup_expired(self, now: float | None = None, batch: int = 100) -> int:
        """Bounded live-record deletion; featured and Hall of Fame films are retained."""
        now = time.time() if now is None else now
        with self._lock, self._db() as db:
            reporter_rows = [r[0] for r in db.execute(
                "SELECT rowid FROM film_reporters WHERE created < ? LIMIT ?",
                (now - self.reporter_ttl, batch)).fetchall()]
            db.executemany("DELETE FROM film_reporters WHERE rowid = ?", [(i,) for i in reporter_rows])
            db.execute("UPDATE films SET reports = (SELECT count(*) FROM film_reporters r "
                       "WHERE r.film_id = films.id AND r.created >= ?)", (now - self.reporter_ttl,))
            ids = [r[0] for r in db.execute(
                "SELECT id FROM films WHERE created < ? AND featured = 0 AND votes < ? LIMIT ?",
                (now - self.ttl, self.hof, batch)).fetchall()]
            for table in ("events", "report_details", "film_reporters", "films"):
                db.executemany(f"DELETE FROM {table} WHERE {'id' if table == 'films' else 'film_id'} = ?",
                               [(i,) for i in ids])
        return len(ids)

    def get(self, film_id: str, now: float | None = None) -> dict | None:
        now = now or time.time()
        with self._db() as db:
            row = db.execute(
                "SELECT created, question, cast_json, scenes_json, reports, featured, votes, views, shares"
                " FROM films WHERE id = ?",
                (film_id,),
            ).fetchone()
        if not row:
            return None
        created, question, cast_json, scenes_json, reports, featured, votes, views, shares = row
        keep = featured or votes >= self.hof
        with self._db() as db:
            reports = db.execute("SELECT count(*) FROM film_reporters WHERE film_id = ? AND created >= ?",
                                 (film_id, now - self.reporter_ttl)).fetchone()[0]
        if (created < now - self.ttl and not keep) or reports >= self.hide_after or self.is_hidden(film_id):
            return None
        return {
            "id": film_id,
            "created": created,
            "featured": bool(featured),
            "hall_of_fame": votes >= self.hof,
            "votes": votes, "views": views, "shares": shares,
            "expires": None if keep else created + self.ttl,
            "question": question,
            "cast": json.loads(cast_json),
            "scenes": json.loads(scenes_json),
        }

    def is_hidden(self, film_id: str) -> bool:
        with self._db() as db:
            row = db.execute("SELECT hidden FROM films WHERE id = ?", (film_id,)).fetchone()
        return bool(row and row[0])

    def set_hidden(self, film_id: str, hidden: bool) -> bool:
        """Hide a film, or bring it back (which also clears its reports)."""
        with self._lock, self._db() as db:
            sql = "UPDATE films SET hidden = 1 WHERE id = ?" if hidden else \
                  "UPDATE films SET hidden = 0, reports = 0 WHERE id = ?"
            changed = db.execute(sql, (film_id,)).rowcount > 0
            if changed and not hidden:
                db.execute("DELETE FROM film_reporters WHERE film_id = ?", (film_id,))
            return changed

    def delete(self, film_id: str) -> bool:
        with self._lock, self._db() as db:
            db.execute("DELETE FROM events WHERE film_id = ?", (film_id,))
            db.execute("DELETE FROM report_details WHERE film_id = ?", (film_id,))
            db.execute("DELETE FROM film_reporters WHERE film_id = ?", (film_id,))
            return db.execute("DELETE FROM films WHERE id = ?", (film_id,)).rowcount > 0

    def admin_view(self, film_id: str) -> dict | None:
        """Everything about a film, hidden or not (for the admin page)."""
        with self._db() as db:
            row = db.execute("SELECT question, (SELECT count(*) FROM film_reporters r WHERE r.film_id = films.id "
                             "AND r.created >= ?), featured, votes, hidden, created FROM films WHERE id = ?",
                             (time.time() - self.reporter_ttl, film_id)).fetchone()
        if not row:
            return None
        q, reports, featured, votes, hidden, created = row
        return {"id": film_id, "question": q, "reports": reports, "featured": bool(featured), "votes": votes,
                "hidden": bool(hidden) or reports >= self.hide_after,
                "moderation_state": "removed_by_admin" if hidden else "quarantined" if reports >= self.hide_after else "visible",
                "created": created}

    def set_featured(self, film_id: str, featured: bool) -> bool:
        with self._lock, self._db() as db:
            cur = db.execute("UPDATE films SET featured = ? WHERE id = ?", (1 if featured else 0, film_id))
            return cur.rowcount > 0

    # ---- votes, views, shares -------------------------------------------------------
    WEIGHTS = {"vote": 5.0, "share": 3.0, "view": 0.2}
    COUNTER = {"vote": "votes", "view": "views", "share": "shares"}

    def record(self, film_id: str, voter: str, kind: str, now: float | None = None) -> dict | None:
        """Count one vote per voter per film (ever), one view / share per voter per film per day."""
        if kind not in self.COUNTER:
            raise ValueError(kind)
        now = now or time.time()
        day = "" if kind == "vote" else time.strftime("%Y-%m-%d", time.gmtime(now))
        with self._lock, self._db() as db:
            if not db.execute("SELECT 1 FROM films WHERE id = ?", (film_id,)).fetchone():
                return None
            cur = db.execute(
                "INSERT OR IGNORE INTO events (film_id, voter, kind, day, created) VALUES (?, ?, ?, ?, ?)",
                (film_id, voter, kind, day, now))
            counted = cur.rowcount > 0
            if counted:
                col = self.COUNTER[kind]
                db.execute(f"UPDATE films SET {col} = {col} + 1 WHERE id = ?", (film_id,))
            votes, views, shares = db.execute(
                "SELECT votes, views, shares FROM films WHERE id = ?", (film_id,)).fetchone()
            voted = bool(db.execute("SELECT 1 FROM events WHERE film_id = ? AND voter = ? AND kind = 'vote'",
                                    (film_id, voter)).fetchone())
        return {"counted": counted, "votes": votes, "views": views, "shares": shares, "voted": voted}

    def has_voted(self, film_id: str, voter: str) -> bool:
        with self._db() as db:
            return bool(db.execute("SELECT 1 FROM events WHERE film_id = ? AND voter = ? AND kind = 'vote'",
                                   (film_id, voter)).fetchone())

    def _cards(self, rows) -> list[dict]:
        out = []
        for film_id, created, question, cast_json, scenes_json, votes, views in rows:
            scenes = json.loads(scenes_json)
            ending = (scenes[-1].get("ending") or {}) if scenes else {}
            out.append({"id": film_id, "created": created, "question": question, "cast": json.loads(cast_json),
                        "ending": ending.get("banner"), "votes": votes, "views": views})
        return out

    _CARD = "f.id, f.created, f.question, f.cast_json, f.scenes_json, f.votes, f.views"
    _ACTIVE = "(SELECT count(*) FROM film_reporters r WHERE r.film_id = f.id AND r.created >= ?)"

    def featured(self, limit: int = 24) -> list[dict]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT {self._CARD} FROM films f WHERE featured = 1 AND hidden = 0 AND {self._ACTIVE} < ? ORDER BY created DESC LIMIT ?",
                (time.time() - self.reporter_ttl, self.hide_after, limit)).fetchall()
        return self._cards(rows)

    def favourite_lines(self, films: int = 3, min_votes: int = 3) -> list[str]:
        """The buttons (last lines of scenes 2, 4 and 5) of the audience's favourite films, used as
        examples of the level to hit. Featured films first, then the most voted."""
        with self._db() as db:
            rows = db.execute(
                "SELECT scenes_json FROM films f WHERE hidden = 0 AND " + self._ACTIVE + " = 0 AND (featured = 1 OR votes >= ?)"
                " ORDER BY featured DESC, votes DESC LIMIT ?", (time.time() - self.reporter_ttl, min_votes, films)).fetchall()
        out = []
        for (raw,) in rows:
            try:
                scenes = json.loads(raw)
            except ValueError:
                continue
            for idx in (1, 3, 4):
                if idx < len(scenes) and scenes[idx].get("lines"):
                    text = str(scenes[idx]["lines"][-1].get("text", "")).strip()
                    if text and len(text) <= 200 and text not in out:
                        out.append(text)
        return out[:8]

    def hall_of_fame(self, limit: int = 24) -> list[dict]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT {self._CARD} FROM films f WHERE votes >= ? AND hidden = 0 AND {self._ACTIVE} < ? ORDER BY votes DESC LIMIT ?",
                (self.hof, time.time() - self.reporter_ttl, self.hide_after, limit)).fetchall()
        return self._cards(rows)

    def trending(self, limit: int = 24, days: int = 7, now: float | None = None) -> list[dict]:
        """Score from the last `days` of activity. Films with any report, and films with fewer than
        `trending_min_votes` votes, stay out: a brand-new film is only reachable by its link."""
        now = now or time.time()
        w = self.WEIGHTS
        with self._db() as db:
            rows = db.execute(
                f"SELECT {self._CARD} FROM films f JOIN ("
                "  SELECT film_id, SUM(CASE kind WHEN 'vote' THEN ? WHEN 'share' THEN ? ELSE ? END) AS score"
                "  FROM events WHERE created >= ? GROUP BY film_id) e ON e.film_id = f.id"
                " WHERE " + self._ACTIVE + " = 0 AND f.hidden = 0 AND (f.votes >= ? OR f.featured = 1)"
                " AND (f.created >= ? OR f.featured = 1 OR f.votes >= ?)"
                " ORDER BY e.score DESC, f.created DESC LIMIT ?",
                (w["vote"], w["share"], w["view"], now - days * 86400, now - self.reporter_ttl,
                 self.trending_min, now - self.ttl, self.hof,
                 limit)).fetchall()
        return self._cards(rows)

    def report(self, film_id: str, reason="other", details="") -> int | None:
        """Add a report; returns the new report count (None if the film doesn't exist)."""
        with self._lock, self._db() as db:
            cur = db.execute("UPDATE films SET reports = reports + 1 WHERE id = ?", (film_id,))
            if cur.rowcount == 0:
                return None
            db.execute("INSERT INTO report_details VALUES (?, ?, ?, ?)", (film_id, reason, details, time.time()))
            return db.execute("SELECT reports FROM films WHERE id = ?", (film_id,)).fetchone()[0]

    def report_once(self, film_id: str, reporter: str, reason="other", details="") -> tuple[int, bool] | None:
        """Count one report per keyed client and film; retain the key only with that film."""
        with self._lock, self._db() as db:
            now = time.time()
            row = db.execute("SELECT id FROM films WHERE id = ?", (film_id,)).fetchone()
            if not row:
                return None
            db.execute("DELETE FROM film_reporters WHERE film_id = ? AND created < ?",
                       (film_id, now - self.reporter_ttl))
            count = db.execute("SELECT count(*) FROM film_reporters WHERE film_id = ?", (film_id,)).fetchone()[0]
            inserted = db.execute("INSERT OR IGNORE INTO film_reporters VALUES (?, ?, ?)",
                                  (film_id, reporter, now)).rowcount == 1
            if not inserted:
                db.execute("UPDATE films SET reports = ? WHERE id = ?", (count, film_id))
                return count, False
            db.execute("UPDATE films SET reports = ? WHERE id = ?", (count + 1, film_id))
            db.execute("INSERT INTO report_details VALUES (?, ?, ?, ?)", (film_id, reason, details, now))
            return count + 1, True

    def report_details(self, film_id):
        with self._db() as db:
            return db.execute("SELECT reason, details FROM report_details WHERE film_id = ? ORDER BY created DESC LIMIT 100", (film_id,)).fetchall()


# ---- Open Graph preview (PNG, 1200x630) --------------------------------------------

def film_title(scenes: list[dict]) -> str:
    """The film's title, written by the AI (and scrubbed): never the raw question."""
    for idx, path in [(len(scenes)-1, ("postmortem", "title"))] + [(i, ("minutes", "title")) for i in range(len(scenes))]:
        if len(scenes) > idx:
            v = scenes[idx]
            for k in path:
                v = v.get(k) if isinstance(v, dict) else None
            if isinstance(v, str) and v.strip() and v.strip().lower() not in ("post-mortem", "leadership alignment meeting"):
                return v.strip()
    if scenes and isinstance(scenes[-1].get("slide"), str) and scenes[-1]["slide"].strip():
        return scenes[-1]["slide"].strip()
    return "A question was asked"


def og_image(title: str, starring: list[str], kicker: str = "Today's episode:") -> bytes:
    """Social networks don't render SVG previews, so this draws a PNG with Pillow."""
    from io import BytesIO
    from textwrap import wrap

    from PIL import Image, ImageDraw, ImageFont

    def font(size):
        try:
            return ImageFont.load_default(size=size)
        except TypeError:  # very old Pillow
            return ImageFont.load_default()

    img = Image.new("RGB", (1200, 630), "#07090F")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1200, 10], fill="#F59E0B")
    d.text((70, 60), "NOW SHOWING", font=font(26), fill="#FCD34D")
    d.text((70, 100), "ManagerGPT: The Movie", font=font(68), fill="#F8FAFC")
    d.text((70, 210), kicker, font=font(30), fill="#94A3B8")
    question = title
    lines = wrap(f"“{question}”", width=46)[:4]
    if len(wrap(question, width=46)) > 4:
        lines[-1] = lines[-1][:42].rstrip() + "…”"
    for i, line in enumerate(lines):
        d.text((70, 255 + i * 52), line, font=font(42), fill="#FFFFFF")
    star = "Starring: " + ", ".join(starring)
    d.text((70, 500), star if len(star) < 90 else star[:87] + "…", font=font(26), fill="#CBD5E1")
    d.text((70, 550), "Leadership meets. The helpdesk is consulted. Chaos. Reorg.", font=font(26), fill="#94A3B8")
    # a tiny character, because why not
    d.ellipse([1010, 380, 1090, 460], fill="#F6D2B8")
    d.rounded_rectangle([995, 465, 1105, 590], radius=30, fill="#1E3A8A")
    d.polygon([(1050, 470), (1040, 490), (1050, 540), (1060, 490)], fill="#DC2626")
    d.ellipse([1028, 410, 1036, 418], fill="#111111")
    d.ellipse([1064, 410, 1072, 418], fill="#111111")
    d.rectangle([1040, 435, 1060, 440], fill="#7F1D1D")
    out = BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()
