import time

from rym_api.app import create_app
from rym_api.share import FilmStore
from tests.test_film import run_film


def make(**cfg):
    base = {"SEED": 4, "RATE_LIMIT": 100, "SECRET": "s", "ADMIN_TOKEN": "adm"}
    base.update(cfg)
    return create_app(config=base).test_client()


def share(c, question="Q"):
    scenes = list(run_film(c, question=question))
    return c.post("/api/films", json={"question": question, "cast": scenes[0]["cast"], "scenes": scenes,
                                      "confirm_publication": True}).get_json()["id"]


def ip(n):
    return {"REMOTE_ADDR": f"10.0.0.{n}"}


def test_one_vote_per_person_views_once_a_day():
    c = make()
    fid = share(c)
    assert c.get(f"/api/films/{fid}").get_json()["shares"] == 1      # sharing counts once
    r1 = c.post(f"/api/films/{fid}/vote", environ_base=ip(1)).get_json()
    r2 = c.post(f"/api/films/{fid}/vote", environ_base=ip(1)).get_json()
    r3 = c.post(f"/api/films/{fid}/vote", environ_base=ip(2)).get_json()
    assert (r1["counted"], r2["counted"], r3["counted"]) == (True, False, True) and r3["votes"] == 2
    c.post(f"/api/films/{fid}/view", environ_base=ip(1))
    c.post(f"/api/films/{fid}/view", environ_base=ip(1))
    film = c.get(f"/api/films/{fid}", environ_base=ip(1)).get_json()
    assert film["views"] == 1 and film["voted"] is True
    assert c.get(f"/api/films/{fid}", environ_base=ip(9)).get_json()["voted"] is False
    assert c.post(f"/api/films/{fid}/hack").status_code == 404
    assert c.post("/api/films/nopenope/vote").status_code == 404


def test_trending_ranks_by_recent_activity_and_skips_reported():
    c = make(TRENDING_MIN_VOTES=1)
    a, b, d = share(c, "A"), share(c, "B"), share(c, "D")
    for n in range(3):
        c.post(f"/api/films/{b}/vote", environ_base=ip(n))
    c.post(f"/api/films/{a}/vote", environ_base=ip(1))
    for n in range(5):
        c.post(f"/api/films/{d}/vote", environ_base=ip(n))
    c.post(f"/api/films/{d}/report")
    ids = [f["id"] for f in c.get("/api/gallery?tab=trending").get_json()]
    assert ids[:2] == [b, a] and d not in ids


def test_hall_of_fame_never_expires(tmp_path):
    store = FilmStore(tmp_path / "f.db", ttl_days=1, hall_of_fame_votes=2)
    old = time.time() - 5 * 86400
    famous = store.save("famous", {"manager": "escalator"}, [], now=old)
    forgotten = store.save("forgotten", {"manager": "escalator"}, [], now=old)
    store.record(famous, "v1", "vote"); store.record(famous, "v2", "vote")
    store.cleanup_expired()
    assert store.get(famous)["hall_of_fame"] is True and store.get(famous)["expires"] is None
    assert store.get(forgotten) is None
    assert [f["id"] for f in store.hall_of_fame()] == [famous]


def test_voter_ids_are_not_ip_addresses(tmp_path):
    c = make(DATA_DIR=str(tmp_path / "d"))
    fid = share(c)
    c.post(f"/api/films/{fid}/vote", environ_base=ip(7))
    import sqlite3
    voters = [r[0] for r in sqlite3.connect(tmp_path / "d" / "films.sqlite3").execute("select voter from events")]
    assert voters and all("10.0.0" not in v and len(v) == 32 for v in voters)


def test_favourite_lines_come_from_featured_or_voted_films(tmp_path):
    from rym_api.share import FilmStore
    c = make(ADMIN_TOKEN="adm", DATA_DIR=str(tmp_path))
    fid = share(c)
    store = FilmStore(tmp_path / "films.sqlite3")
    assert store.favourite_lines() == []                      # no votes, not featured: not an example
    c.post(f"/api/admin/films/{fid}/feature", headers={"Authorization": "Bearer adm"})
    film = c.get(f"/api/films/{fid}").get_json()
    assert film["scenes"][4]["lines"][-1]["text"] in store.favourite_lines()
