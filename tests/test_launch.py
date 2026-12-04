"""Launch hardening: prompt caching, out-of-office, Turnstile, gallery."""
import json

from rym_api.app import create_app
from rym_api.providers import LiteLLMProvider, _cache_setting
from tests.test_film import run_film


class CachingLLM:
    name = "fake"
    supports_cache = True

    def __init__(self):
        self.systems = []

    def complete(self, system, user):
        self.systems.append(system)
        return json.dumps({"lines": [{"speaker": "escalator", "text": "x"}]})


def make(provider=None, **cfg):
    base = {"SEED": 2, "RATE_LIMIT": 100, "SECRET": "s", "ALLOW_FALLBACK": True}
    base.update(cfg)
    return create_app(provider=provider, config=base).test_client()


def test_static_prompt_is_identical_across_scenes_and_films():
    llm = CachingLLM()
    c = make(llm)
    list(run_film(c, question="one"))
    list(run_film(c, question="two", manager="kpi-alchemist"))
    statics = {s[0] for s in llm.systems}
    assert all(isinstance(s, list) and len(s) == 3 for s in llm.systems)
    assert len(statics) == 1                                  # one cacheable prefix for everything
    assert "Character bible" not in statics.pop()
    film_one = llm.systems[:5]
    assert len({s[1] for s in film_one[1:]}) == 1             # same bible for scenes 2-5 of a film
    assert "Character bible (the people in this film)" in film_one[1][1]
    assert "kpi-alchemist" not in film_one[1][1] or "kpi-alchemist" in str(film_one)   # only this film's cast
    assert "Scene 3 of 5" in llm.systems[2][2]


def test_provider_marks_static_block_cacheable():
    p = LiteLLMProvider("http://x", "m", cache_prompts=True)
    blocks = p._system_content(["STATIC", "DYNAMIC"])
    assert blocks[0]["cache_control"] == {"type": "ephemeral"} and "cache_control" not in blocks[1]
    assert LiteLLMProvider("http://x", "m")._system_content(["A", "B"]) == "A\nB"
    assert _cache_setting("auto", "managergpt-claude") and not _cache_setting("auto", "gpt-4.1")
    assert _cache_setting("1", "gpt-4.1")


def test_out_of_office_when_daily_budget_cannot_cover_a_film():
    c = make(CachingLLM(), DAILY_LLM_CALLS=7)
    assert len(list(run_film(c))) == 5                        # 5 calls used, 2 left
    r = c.post("/api/film/scene", json={"question": "q", "scene": 1})
    assert r.status_code == 503 and r.get_json()["code"] == "out_of_office"


def test_litellm_budget_error_on_scene_one_is_out_of_office():
    class Broke:
        name = "fake"
        def complete(self, s, u):
            raise RuntimeError('LiteLLM HTTP 400: {"error": "Budget has been exceeded! Current cost: 10.01"}')
    r = make(Broke()).post("/api/film/scene", json={"question": "q", "scene": 1})
    assert r.status_code == 503 and r.get_json()["code"] == "out_of_office"


def test_turnstile_required_when_configured():
    calls = []
    def verify(secret, token, ip):
        calls.append(token)
        return token == "ok"
    c = make(CachingLLM(), TURNSTILE_SECRET="sec", TURNSTILE_SITEKEY="site", VERIFY_TURNSTILE=verify)
    assert c.post("/api/film/scene", json={"question": "q", "scene": 1}).status_code == 403
    assert c.post("/api/film/scene", json={"question": "q", "scene": 1, "turnstile": "ok"}).status_code == 200
    assert 'name="rym-turnstile" content="site"' in c.get("/").get_data(as_text=True)


def test_gallery_curated_by_admin_and_featured_films_never_expire():
    c = make(ADMIN_TOKEN="admintoken")
    scenes = list(run_film(c, question="MCP servers with admin rights"))
    film_id = c.post("/api/films", json={"question": "MCP servers with admin rights",
                                          "cast": scenes[0]["cast"], "scenes": scenes,
                                          "confirm_publication": True}).get_json()["id"]
    assert c.get("/api/gallery").get_json() == []
    assert c.post(f"/api/admin/films/{film_id}/feature").status_code == 403
    assert c.post(f"/api/admin/films/{film_id}/feature", headers={"Authorization": "Bearer nope"}).status_code == 403
    assert c.post(f"/api/admin/films/{film_id}/feature", headers={"Authorization": "Bearer admintoken"}).status_code == 200
    g = c.get("/api/gallery").get_json()
    assert g[0]["id"] == film_id and g[0]["manager"] == "The Escalator" and g[0]["ending"]
    assert c.get(f"/api/films/{film_id}").get_json()["expires"] is None
    assert c.delete(f"/api/admin/films/{film_id}/feature", headers={"Authorization": "Bearer admintoken"}).status_code == 200
    assert c.get("/api/gallery").get_json() == []


def test_admin_disabled_without_token():
    assert make().post("/api/admin/films/abcdefgh/feature", headers={"Authorization": "Bearer "}).status_code == 403
