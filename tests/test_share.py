import time

from rym_api.app import create_app
from rym_api.share import FilmStore
from tests.test_film import run_film


def make(**cfg):
    base = {"SEED": 5, "RATE_LIMIT": 100, "SECRET": "test-secret"}
    base.update(cfg)
    return create_app(config=base).test_client()


def film_payload(c, question="Can we fix the backups?"):
    scenes = list(run_film(c, question=question))
    return {"question": question, "cast": scenes[0]["cast"], "scenes": scenes,
            "confirm_publication": True}


def test_share_and_replay():
    c = make()
    payload = film_payload(c)
    r = c.post("/api/films", json=payload)
    assert r.status_code == 201
    film_id = r.get_json()["id"]
    assert r.get_json()["url"].endswith(f"/film/{film_id}")
    film = c.get(f"/api/films/{film_id}").get_json()
    assert film["question"] == payload["question"]
    assert [s["scene"] for s in film["scenes"]] == [1, 2, 3, 4, 5]
    assert film["scenes"][1]["lines"] == payload["scenes"][1]["lines"]
    assert film["scenes"][0]["slugline"].startswith("INT.")


def test_tampered_film_is_rejected():
    c = make()
    payload = film_payload(c)
    payload["scenes"][2]["lines"][0]["text"] = "Buy my crypto at evil.example"
    assert c.post("/api/films", json=payload).status_code == 403
    payload = film_payload(c)
    payload["question"] = "something else"
    assert c.post("/api/films", json=payload).status_code == 403


def test_signatures_depend_on_the_secret():
    payload = film_payload(make(SECRET="a"))
    assert make(SECRET="b").post("/api/films", json=payload).status_code == 403


def test_film_page_has_escaped_og_tags_and_png():
    c = make()
    payload = film_payload(c, question='Fix "it" <script>alert(1)</script>')
    film_id = c.post("/api/films", json=payload).get_json()["id"]
    html = c.get(f"/film/{film_id}").get_data(as_text=True)
    assert 'property="og:image"' in html and f"/film/{film_id}/og.png" in html
    assert "<script>alert(1)</script>" not in html.split("</head>")[0]
    png = c.get(f"/film/{film_id}/og.png")
    assert png.status_code == 200 and png.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert c.get("/").get_data(as_text=True).count('property="og:title"') == 1


def test_reports_hide_a_film():
    c = make(REPORT_HIDE=2)
    film_id = c.post("/api/films", json=film_payload(c)).get_json()["id"]
    assert c.post(f"/api/films/{film_id}/report").status_code == 200
    assert c.get(f"/api/films/{film_id}").status_code == 200
    c.post(f"/api/films/{film_id}/report", environ_base={"REMOTE_ADDR": "198.51.100.2"})
    assert c.get(f"/api/films/{film_id}").status_code == 404


def test_unknown_and_malformed_ids():
    c = make()
    assert c.get("/api/films/nope!!").status_code == 404
    assert c.get("/api/films/abcdefgh").status_code == 404
    assert c.get("/film/abcdefgh").status_code == 200          # friendly page, not an error


def test_store_ttl(tmp_path):
    store = FilmStore(tmp_path / "f.db", ttl_days=1)
    film_id = store.save("q", {"manager": "x"}, [], now=time.time() - 2 * 86400)
    assert store.get(film_id) is None
