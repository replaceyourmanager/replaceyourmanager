import json

from rym_api.app import create_app


class Writer:
    name = "fake"

    def __init__(self, fn):
        self.fn, self.systems = fn, []

    def complete(self, system, user):
        self.systems.append(system)
        return self.fn(system)


def client(provider=None):
    return create_app(provider=provider, config={"SEED": 11, "RATE_LIMIT": 100, "SECRET": "s",
                                                 "WORKPLACES": "it,corporate,public,healthcare,education,retail"}).test_client()


def film(c, workplace, question="How do we cut waiting times?"):
    scenes, cast = [], None
    for n in range(1, 6):
        body = {"question": question, "scene": n, "previous": scenes}
        body.update({"workplace": workplace, **({"manager": "escalator"} if workplace in ("it", "corporate", "healthcare") else {})}
                    if n == 1 else {"cast": cast})
        r = c.post("/api/film/scene", json=body)
        assert r.status_code == 200, r.get_json()
        d = r.get_json()
        cast = d["cast"]
        scenes.append(d)
        yield d


def test_healthcare_film_uses_healthcare_people_and_sets():
    films = list(film(client(), "healthcare"))
    cast = films[0]["cast"]
    assert cast["domain"] == "healthcare"
    people = films[0]["people"]
    everyone = [cast["manager"], *cast["meeting"], *cast["technicians"]]
    assert not {"product-owner", "scrum-master", "l1-oracle", "contractor"} & set(everyone)
    assert all("healthcare" in people[s]["domains"] for s in everyone)
    assert films[3]["set"] not in ("helpdesk", "server_room")


def test_prompt_names_the_workplace_and_filters_sets_and_advisors():
    w = Writer(lambda s: json.dumps({"set": "server_room", "advisors": ["l1-oracle", "head-nurse"],
                                     "lines": [{"speaker": "escalator", "text": "x"}]}))
    films = list(film(client(w), "healthcare"))
    s1 = w.systems[0]
    assert "Workplace: a hospital" in s1 and "never on patients" in s1
    assert "l1-oracle" not in s1
    assert "server_room" not in s1.split("Possible locations")[1].split("\n")[0]
    assert "l1-oracle" not in films[0]["cast"]["technicians"]       # IT advisor cannot be injected
    assert films[3]["set"] != "server_room"                         # model's IT set refused


def test_unknown_workplace_rejected_and_default_is_it():
    c = client()
    assert c.post("/api/film/scene", json={"question": "q", "scene": 1, "workplace": "mars"}).status_code == 400
    d = c.post("/api/film/scene", json={"question": "q", "scene": 1}).get_json()
    assert d["cast"]["domain"] == "it" and len(d["cast"]["technicians"]) == 2


def test_every_workplace_can_cast_a_full_film():
    for wp in ("it", "corporate", "public", "healthcare", "education", "retail"):
        films = list(film(client(), wp))
        cast = films[0]["cast"]
        assert len(cast["meeting"]) == 1 and len(cast["technicians"]) == 2, wp


PUBLIC_OFFICIALS = {"mayor", "town-clerk", "department-head", "councillor", "deputy-mayor"}
CORPORATE_WORDS = ("vendor", "pilot", "sprint", "kpi", "slide", "all-hands", "synergy", "dashboard")


def public_film(c, manager=None):
    scenes, cast = [], None
    for n in range(1, 6):
        body = {"question": "Why do I need a certificate for the address on my ID card?", "scene": n, "previous": scenes}
        body.update({"workplace": "public", **({"manager": manager} if manager else {})} if n == 1 else {"cast": cast})
        d = c.post("/api/film/scene", json=body).get_json()
        cast = d["cast"]
        scenes.append(d)
        yield d


def test_town_hall_film_has_its_own_cast_sets_and_story():
    films = list(public_film(client()))
    cast = films[0]["cast"]
    assert {cast["manager"], *cast["meeting"]} <= PUBLIC_OFFICIALS
    assert not {"vendor-rep", "thought-leader", "big-four-consultant", "l1-oracle"} & set(cast["technicians"])
    assert films[0]["set"] == "service_counter" and films[0]["you_action"].startswith("takes ticket")
    assert films[1]["set"] in ("mayors_office", "council_chamber")
    assert films[2]["set"] == "notice_board" and films[2]["doc_label"] == "Official decision"
    assert films[2]["minutes"]["title"].startswith("Decision No.")
    assert films[4]["set"] in ("town_hall_entrance", "council_session")
    assert films[4]["ending"]["type"] in ("new_form", "office_moved", "opening_hours", "after_elections",
                                          "committee", "digital_paper")
    text = " ".join(l["text"] for f in films for l in f["lines"] if l["speaker"] in PUBLIC_OFFICIALS).lower()
    assert not [w for w in CORPORATE_WORDS if w in text], text


def test_town_hall_prompt_bans_corporate_vocabulary():
    w = Writer(lambda s: json.dumps({"lines": [{"speaker": "mayor", "text": "x"}]}))
    list(public_film(client(w), manager="mayor"))
    s5 = w.systems[4]
    assert "This is a TOWN HALL" in s5 and "Banned words" in s5
    assert "public-office procedures" in s5 and "all_hands" not in s5.split("Possible locations")[1].split("\n")[0]


def test_corporate_film_never_gets_town_hall_sets():
    from rym_api import film as fm
    for scene in range(1, 6):
        assert not set(fm.allowed_sets(scene, "corporate")) & fm.PROFILE_ONLY_SETS



def test_site_is_about_managers_by_default():
    c = create_app(config={"SEED": 1, "SECRET": "s"}).test_client()
    slugs = {a["slug"] for a in c.get("/api/agents").get_json()}
    assert "escalator" in slugs and "product-owner" in slugs
    assert not {"mayor", "town-clerk", "head-nurse", "school-secretary", "stockroom-veteran"} & slugs
    assert c.post("/api/film/scene", json={"question": "q", "scene": 1, "workplace": "public"}).status_code == 400
    assert c.post("/api/film/scene", json={"question": "q", "scene": 1, "workplace": "corporate"}).status_code == 200
    assert 'name="rym-workplaces" content="it,corporate"' in c.get("/").get_data(as_text=True)
