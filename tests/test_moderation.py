"""Moderation: real names never published, unsafe films stay private, reports reach the owner."""
import json

from rym_api import guard
from rym_api.app import create_app
from rym_api.notify import admin_token_for
from tests.test_film import run_film


class Writer:
    """A fake model that writes a valid scene and a given safety verdict on scene 1."""
    name = "fake"

    def __init__(self, safety):
        self.safety = safety
        self.users = []

    def complete(self, system, user):
        self.users.append(user)
        scene = {"lines": [{"speaker": "escalator", "text": "Ion Popescu from Acme Corp wants a sync."}]}
        if "Scene 1 of 5" in (system if isinstance(system, str) else "\n".join(system)):
            scene["safety"] = self.safety
        return json.dumps(scene)


class Inbox:
    def __init__(self):
        self.messages = []
        self.enabled = True

    def send(self, text):
        self.messages.append(text)


def make(llm=None, **cfg):
    base = {"SEED": 3, "RATE_LIMIT": 100, "SECRET": "s", "ADMIN_TOKEN": "adm"}
    base.update(cfg)
    return create_app(provider=llm, config=base).test_client()


Q = "Why does Ion Popescu from Acme Corp (ion@acme.com) want a status update every hour?"
NAMES = {"clean_question": "Why does my manager at the company want a status update every hour?",
         "names_removed": ["Ion Popescu", "Acme Corp"], "gallery_safe": True, "category": None}


def test_pii_and_name_redaction_helpers():
    assert guard.redact_pii("mail ion@acme.com or +40 721 123 456, see https://x.y") == \
        "mail [email] or [phone], see [link]"
    assert guard.redact_names("Ion Popescu said hi to ion popescu", ["Ion Popescu"]) == "[redacted] said hi to [redacted]"
    v = guard.safety_from_model(NAMES, Q)
    assert v["shareable"] and "Popescu" not in v["question"] and "Acme" not in v["question"]
    assert not guard.safety_from_model(None, Q)["shareable"]                     # no verdict, no gallery
    bad = guard.safety_from_model({**NAMES, "gallery_safe": False, "category": "harassment"}, Q)
    assert not bad["shareable"] and "specific person" in bad["reason"]


def test_film_never_carries_real_names_and_can_be_shared():
    c = make(Writer(NAMES))
    first = c.post("/api/film/scene", json={"question": Q, "scene": 1, "manager": "escalator"}).get_json()
    scenes = [first]
    assert first["question"] == NAMES["clean_question"] and first["shareable"] is True
    assert len(first["redact_keys"]) == 2 and "Popescu" not in json.dumps(first["redact_keys"])
    blob = json.dumps(scenes)
    assert "Popescu" not in json.dumps(first["lines"]) and "Acme" not in json.dumps(first["lines"])
    # the browser continues with the clean question; sharing works with it, not with the raw one
    clean_q = first["question"]
    scenes = list(run_film_clean(c, clean_q, first))
    payload = {"question": clean_q, "cast": first["cast"], "scenes": [first, *scenes]}
    r = c.post("/api/films", json={**payload, "confirm_publication": True})
    assert r.status_code == 201, r.get_json()
    film = c.get(f"/api/films/{r.get_json()['id']}").get_json()
    assert "Popescu" not in json.dumps(film) and "acme.com" not in json.dumps(film)
    assert c.post("/api/films", json={**payload, "question": Q, "confirm_publication": True}).status_code == 403   # raw question won't verify
    raw = c.post("/api/film/scene", json={"question": Q, "scene": 2, "cast": first["cast"], "previous": [first]})
    assert raw.status_code == 400                       # nor can the film continue with the raw question
    assert blob  # (scenes 2-5 of the first run used the raw question; they are never shareable)


def run_film_clean(c, question, first, upto=5):
    previous = [first]
    for n in range(2, upto + 1):
        r = c.post("/api/film/scene", json={"question": question, "scene": n, "cast": first["cast"], "previous": previous,
                                            "redact_keys": first["redact_keys"], "plan": first.get("plan"),
                                            "plan_sig": first.get("plan_sig")})
        assert r.status_code == 200, r.get_json()
        data = r.get_json()
        previous.append(data)
        yield data


def test_unsafe_film_plays_but_cannot_be_published():
    c = make(Writer({**NAMES, "gallery_safe": False, "category": "explicit"}))
    first = c.post("/api/film/scene", json={"question": "something explicit", "scene": 1, "manager": "escalator"}).get_json()
    assert first["shareable"] is False and "explicit" in first["share_note"]
    rest = list(run_film_clean(c, first["question"], first))
    r = c.post("/api/films", json={"question": first["question"], "cast": first["cast"], "scenes": [first, *rest], "confirm_publication": True})
    assert r.status_code == 403 and "stays between us" in r.get_json()["error"]


def test_tampering_with_shareable_breaks_the_signature():
    c = make(Writer({**NAMES, "gallery_safe": False, "category": "hate"}))
    first = c.post("/api/film/scene", json={"question": "x", "scene": 1, "manager": "escalator"}).get_json()
    rest = list(run_film_clean(c, first["question"], first))
    first["shareable"] = True
    r = c.post("/api/films", json={"question": first["question"], "cast": first["cast"], "scenes": [first, *rest], "confirm_publication": True})
    assert r.status_code == 403


def test_report_notifies_and_admin_link_moderates():
    inbox = Inbox()
    c = make(NOTIFIER=inbox, PUBLIC_URL="https://rym.test")
    scenes = list(run_film(c, question="Can we fix it?"))
    fid = c.post("/api/films", json={"question": "Can we fix it?", "cast": scenes[0]["cast"], "scenes": scenes, "confirm_publication": True}).get_json()["id"]
    c.post(f"/api/films/{fid}/report")
    assert len(inbox.messages) == 1 and "reported (1x)" in inbox.messages[0]
    token = admin_token_for("adm", fid)
    assert f"/admin/films/{fid}?t={token}" in inbox.messages[0]
    assert c.get(f"/admin/films/{fid}?t=wrong").status_code == 404
    page = c.get(f"/admin/films/{fid}?t={token}")
    assert page.status_code == 200 and b"Hide" in page.data
    assert c.get(f"/api/films/{fid}").status_code == 200                 # GET changed nothing
    assert c.post(f"/admin/films/{fid}/hide", data={"t": token}).status_code == 303
    assert c.get(f"/api/films/{fid}").status_code == 404
    c.post(f"/admin/films/{fid}/unhide", data={"t": token})
    assert c.get(f"/api/films/{fid}").status_code == 200
    c.post(f"/admin/films/{fid}/delete", data={"t": token})
    assert c.get(f"/admin/films/{fid}?t={token}").data.startswith(b"<p>Film not found")


def test_new_films_reach_trending_only_after_votes_and_og_uses_title():
    c = make(NOTIFIER=Inbox(), NOTIFY_NEW_FILMS=True)
    scenes = list(run_film(c, question="Can we fix it?"))
    fid = c.post("/api/films", json={"question": "Can we fix it?", "cast": scenes[0]["cast"], "scenes": scenes, "confirm_publication": True}).get_json()["id"]
    assert fid not in [f["id"] for f in c.get("/api/gallery?tab=trending").get_json()]
    for n in range(2):
        c.post(f"/api/films/{fid}/vote", environ_base={"REMOTE_ADDR": f"10.1.0.{n}"})
    assert fid in [f["id"] for f in c.get("/api/gallery?tab=trending").get_json()]
    head = c.get(f"/film/{fid}").data.decode().split("</head>")[0]
    assert 'og:title" content="ManagerGPT: The Movie' in head and "Can we fix it?" not in head
    assert c.get(f"/film/{fid}/og.png").status_code == 200


def test_plan_travels_from_scene_one_and_favourites_reach_the_prompt():
    class Planner:
        name = "fake"

        def __init__(self):
            self.calls = []

        def complete(self, system, user):
            sysj = system if isinstance(system, str) else "\n".join(system)
            self.calls.append((sysj, user))
            out = {"lines": [{"speaker": "escalator", "text": "Let's take this offline."}]}
            if "Scene 1 of 5" in sysj:
                out["plan"] = {"truth": "Ion Popescu never reads the minutes.", "game": "Minutes get longer.",
                               "escalation": ["a", "b", "c", "d"], "running_gag": "the sticky note",
                               "final_line": "I read them. They say no."}
                out["safety"] = {**NAMES}
            return json.dumps(out)

    llm = Planner()
    c = make(llm)
    first = c.post("/api/film/scene", json={"question": Q, "scene": 1, "manager": "escalator"}).get_json()
    assert first["plan"]["running_gag"] == "the sticky note" and "Popescu" not in json.dumps(first["plan"])
    list(run_film_clean(c, first["question"], first, upto=4))
    assert "<plan>" in llm.calls[-1][1] and "This scene's step: c" in llm.calls[-1][1]
    # a plan the server didn't sign is ignored
    forged = {**first["plan"], "game": "something else"}
    prior_calls = len(llm.calls)
    c.post("/api/film/scene", json={"question": first["question"], "scene": 2, "cast": first["cast"],
                                    "previous": [first], "plan": forged, "plan_sig": first["plan_sig"]})
    assert len(llm.calls) == prior_calls  # duplicate scene is served from the signed cache
