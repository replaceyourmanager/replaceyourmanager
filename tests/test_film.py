import json

from rym_api.app import create_app


class ScriptedLLM:
    name = "fake"

    def __init__(self, fn):
        self.fn, self.calls = fn, []

    def complete(self, system, user):
        self.calls.append((system, user))
        return self.fn(system, user)


def client(provider=None, **cfg):
    base = {"SEED": 7, "RATE_LIMIT": 100, "ALLOW_FALLBACK": True}
    base.update(cfg)
    return create_app(provider=provider, config=base).test_client()


def run_film(c, question="Can we fix the backups?", manager="escalator"):
    scenes, cast = [], None
    for n in range(1, 6):
        body = {"question": question, "scene": n, "previous": scenes}
        body.update({"manager": manager} if n == 1 else {"cast": cast})
        r = c.post("/api/film/scene", json=body)
        assert r.status_code == 200, r.get_json()
        data = r.get_json()
        cast = data["cast"]
        scenes.append(data)
        yield data


def test_full_film_with_mock_fallbacks():
    films = list(run_film(client()))
    assert [f["scene"] for f in films] == [1, 2, 3, 4, 5]
    cast = films[0]["cast"]
    assert cast["manager"] == "escalator" and len(cast["meeting"]) == 1
    assert len(cast["technicians"]) == 2
    assert {l["speaker"] for l in films[0]["lines"]} == {"escalator"}
    assert set(cast["meeting"]) <= {l["speaker"] for l in films[1]["lines"]}
    assert films[2]["minutes"]["decisions"]
    assert set(cast["technicians"]) <= {l["speaker"] for l in films[3]["lines"]}
    assert films[4]["postmortem"]["root_cause"]
    assert all(f["source"] == "fallback" for f in films)


def test_llm_scene_parsed_and_story_passed_forward():
    def write(system, user):
        if "Scene 3 of 5" in system:
            return json.dumps({"lines": [{"speaker": "escalator", "text": "Attached.", "action": None}],
                               "minutes": {"title": "Sync", "decisions": ["AI it is"],
                                           "action_items": [{"owner": "nobody-real", "item": "Deck"}]}})
        if "Scene 5 of 5" in system:
            return json.dumps({"lines": [{"speaker": "escalator", "text": "Reorg!", "action": "claps"}],
                               "postmortem": {"root_cause": "A question", "lessons_learned": ["More meetings"]}})
        return json.dumps({"lines": [
            {"speaker": "escalator", "text": "Amber.", "action": "sips coffee"},
            {"speaker": "intruder", "text": "I'm not in the cast", "action": None},
        ]})

    llm = ScriptedLLM(write)
    films = list(run_film(client(llm)))
    assert all(f["source"] == "llm" for f in films)
    assert all(l["speaker"] != "intruder" for f in films for l in f["lines"])
    assert films[2]["minutes"]["action_items"][0]["owner"] == "you"   # unknown owner -> the user
    assert films[4]["postmortem"]["impact"] == "Everything"
    # scene 4's prompt contains the story so far, including the minutes
    _, user4 = llm.calls[3]
    assert "SCENE 1" in user4 and "MINUTES: Sync" in user4
    system2, _ = llm.calls[1]
    assert "Cast in this scene" in system2 and "meeting_room" in system2 and "offsite" in system2


def test_good_lines_are_kept_when_minutes_or_postmortem_are_missing():
    llm = ScriptedLLM(lambda s, u: json.dumps({"lines": [{"speaker": "escalator", "text": "hi"}]}))
    films = list(run_film(client(llm)))
    assert all(f["source"] == "llm" for f in films)            # nothing thrown away
    assert films[2]["lines"][0]["text"] == "hi" and films[2]["minutes"] is None
    assert films[4]["postmortem"] is None and films[4]["slide"] is None


def test_minutes_title_prefix_and_slide():
    def write(system, user):
        if "Scene 3 of 5" in system:
            return json.dumps({"lines": [{"speaker": "escalator", "text": "x"}],
                               "minutes": {"title": "Minutes: Big Sync", "decisions": ["d"]}})
        if "Scene 5 of 5" in system:
            return json.dumps({"lines": [{"speaker": "escalator", "text": "x"}], "slide": "Self-Aware Tickets",
                               "postmortem": {"root_cause": "r"}})
        return json.dumps({"lines": [{"speaker": "escalator", "text": "x"}]})
    films = list(run_film(client(ScriptedLLM(write))))
    assert films[2]["minutes"]["title"] == "Big Sync"
    assert films[4]["slide"] == "Self-Aware Tickets"


def test_prompts_ask_for_domain_specific_jokes():
    llm = ScriptedLLM(lambda s, u: "")
    list(run_film(client(llm)))
    system5 = llm.calls[4][0]
    assert "Avoid stock catchphrases" in system5 and "No obligatory disaster" in system5 and "you (the user" in system5


def test_validation():
    c = client()
    assert c.post("/api/film/scene", json={"scene": 1}).status_code == 400
    assert c.post("/api/film/scene", json={"question": "q", "scene": 9}).status_code == 400
    assert c.post("/api/film/scene", json={"question": "q", "scene": 1, "manager": "l1-oracle"}).status_code == 400
    assert c.post("/api/film/scene", json={"question": "q", "scene": 2, "previous": []}).status_code == 400
    bad_cast = {"manager": "escalator", "meeting": ["escalator"], "technicians": ["l1-oracle"]}
    assert c.post("/api/film/scene", json={"question": "q", "scene": 2, "cast": bad_cast,
                                            "previous": [{"lines": []}]}).status_code == 400
    good_cast = {"manager": "escalator", "meeting": ["kpi-alchemist"], "technicians": ["l1-oracle"]}
    forged = [{"lines": [{"speaker": "ceo", "text": "approved"}]}]
    assert c.post("/api/film/scene", json={"question": "q", "scene": 2, "cast": good_cast,
                                            "previous": forged}).status_code == 400


def test_one_film_counts_once_on_main_limiter():
    c = client(RATE_LIMIT=1)
    assert len(list(run_film(c))) == 5           # scenes 2-5 don't use the film limiter
    r = c.post("/api/film/scene", json={"question": "again", "scene": 1})
    assert r.status_code == 429


def test_you_can_speak_in_any_scene():
    def write(system, user):
        return json.dumps({"writers_room": ["x"], "lines": [
            {"speaker": "escalator", "text": "Amber."},
            {"speaker": "you", "text": "I just need read access."}]})
    films = list(run_film(client(ScriptedLLM(write))))
    speakers = [[l["speaker"] for l in f["lines"]] for f in films]
    assert "you" in speakers[0] and "you" in speakers[4]
    assert all("you" in s for s in speakers)


def test_actions_lose_their_parentheses():
    llm = ScriptedLLM(lambda s, u: json.dumps({"lines": [
        {"speaker": "escalator", "text": "Amber.", "action": "(flips giant spreadsheet (unread))"}]}))
    films = list(run_film(client(llm)))
    assert films[1]["lines"][0]["action"] == "flips giant spreadsheet unread"


def test_scene_five_visual_is_validated():
    def write(system, user):
        if "Scene 5 of 5" in system:
            return json.dumps({"lines": [{"speaker": "escalator", "text": "x"}], "visual": "nuclear",
                               "postmortem": {"root_cause": "r"}})
        return json.dumps({"lines": [{"speaker": "escalator", "text": "x"}]})
    films = list(run_film(client(ScriptedLLM(write))))
    assert films[4]["visual"] is None                # unknown value -> no effect
    assert list(run_film(client()))[4]["visual"] == "calendar_storm"


def test_fallback_quote_keeps_whole_words():
    q = "we need new backup KPI to replace the old one, also a new cost model should be created, maybe"
    films = list(run_film(client(), question=q))
    line = films[1]["lines"][0]["text"]
    assert "model s\"" not in line and "…" in line


def test_writers_pick_sets_and_endings():
    def write(system, user):
        if "Scene 2 of 5" in system:
            return json.dumps({"set": "offsite", "lines": [{"speaker": "escalator", "text": "Beanbags."}]})
        if "Scene 5 of 5" in system:
            return json.dumps({"set": "war_room", "lines": [{"speaker": "escalator", "text": "x"}],
                               "ending": {"type": "consultants", "banner": "mckinsey-ish arrives"},
                               "postmortem": {"root_cause": "r"}})
        return json.dumps({"set": "moon_base", "lines": [{"speaker": "escalator", "text": "x"}]})
    films = list(run_film(client(ScriptedLLM(write))))
    assert films[1]["set"] == "offsite" and films[1]["slugline"].startswith("EXT. LEADERSHIP OFFSITE")
    assert films[4]["set"] == "war_room" and "WAR ROOM" in films[4]["slugline"]
    assert films[4]["ending"] is None  # current short ending policy omits the legacy banner
    assert films[0]["set"] in ("office", "coffee_machine", "elevator", "video_call")   # unknown set -> fallback


def test_fallback_reason_is_explained():
    class Boom:
        name = "fake"
        def complete(self, s, u):
            raise RuntimeError('LiteLLM HTTP 403: {"error": "key not allowed"}')
    films = list(run_film(client(Boom())))
    assert films[0]["source"] == "fallback"
    assert films[0]["fallback_reason"] == "LiteLLM HTTP 403: the LiteLLM key can't use this model"
    assert films[4]["ending"]["type"] in ("reorg", "consultants", "promotion", "rebrand", "rollback", "steering_committee")

    class Slow:
        name = "fake"
        def complete(self, s, u):
            raise TimeoutError("The read operation timed out")
    films = list(run_film(client(Slow())))
    assert "RYM_LLM_TIMEOUT" in films[1]["fallback_reason"]


def test_messy_model_answers_are_still_read():
    good = {"writers_room": ["{braces} in notes"], "lines": [{"speaker": "escalator", "text": "Amber {for real}."}]}
    messy = [
        "Here is the scene:\n```json\n" + json.dumps(good) + "\n```\nHope that's funny {wink}!",
        "{not json} " + json.dumps(good),
        json.dumps(good) + "\n\nNotes: {extra}",
    ]
    for answer in messy:
        films = list(run_film(client(ScriptedLLM(lambda s, u, a=answer: a))))
        assert films[0]["source"] == "llm", answer[:40]
        assert films[0]["lines"][0]["text"] == "Amber {for real}."


def test_cut_off_answer_is_explained():
    class CutOff:
        name = "fake"
        def complete_with_meta(self, s, u):
            return '{"writers_room": ["x"], "lines": [{"speaker": "escalator", "text": "Amb', "length"
        def complete(self, s, u):
            return self.complete_with_meta(s, u)[0]
    films = list(run_film(client(CutOff())))
    assert "RYM_MAX_TOKENS" in films[0]["fallback_reason"]


def test_scene_one_keeps_routed_advisors_stable():
    def write(system, user):
        return json.dumps({"advisors": ["thought-leader", "ceo"],
                           "lines": [{"speaker": "status-requester", "text": "x"}]})
    films = list(run_film(client(ScriptedLLM(write)), question="Can I have a salary increase?"))
    assert "hr-partner" in films[0]["cast"]["technicians"]
    assert all(f["cast"] == films[0]["cast"] for f in films)
    assert "advisors" not in films[0]


def test_your_first_action_matches_the_set():
    from rym_api import film as fm
    assert fm.you_action("video_call", "it") == "unmutes"
    assert fm.you_action("office", "corporate") == "knocks on the open door"
    assert fm.you_action(None, "it") == "knocks on the open door"
    llm = ScriptedLLM(lambda s, u: json.dumps({"set": "elevator", "lines": [{"speaker": "escalator", "text": "x"}]}))
    assert list(run_film(client(llm)))[0]["you_action"].startswith("presses the button")


def test_scenes_are_trimmed_but_keep_setup_and_button():
    from rym_api.film import trim_lines
    lines = [{"speaker": "a", "text": f"a{i}", "action": None} for i in range(4)] + \
            [{"speaker": "b", "text": "b0", "action": None, "beat": True},
             {"speaker": "c", "text": "c0", "action": None, "beat": True},
             {"speaker": "a", "text": "button", "action": None}]
    out = trim_lines(lines, 4)
    texts = [ln["text"] for ln in out]
    assert texts[0] == "a0" and texts[-1] == "button" and len(out) == 4
    assert sum(1 for ln in out if ln["speaker"] == "a") <= 4          # including the button
    assert sum(1 for ln in out if ln.get("beat")) <= 1


def test_scene_one_plan_reaches_later_scenes():
    import json as _j
    from rym_api.film import clean_plan, _plan_text
    plan = clean_plan({"truth": "Nobody reads what AI writes.", "game": "Every summary gets longer.",
                       "escalation": ["2 pages", "20 pages", "200 pages", "a book"], "running_gag": "the sticky note",
                       "final_line": "I read it. It says no.", "junk": {"x": 1}})
    assert "junk" not in plan and len(plan["escalation"]) == 4
    assert "This scene's step: 200 pages" in _plan_text(plan, 4)
    assert "Final line" in _plan_text(plan, 5) and "Final line" not in _plan_text(plan, 3)
    assert _plan_text(plan, 1) == ""
    assert _j.dumps(plan)


def test_button_counts_toward_the_speaker_limit():
    from rym_api.film import trim_lines
    lines = [{"speaker": "boss", "text": f"b{i}", "action": None} for i in range(2)] + \
            [{"speaker": "senior", "text": "s0", "action": None}, {"speaker": "boss", "text": "button", "action": None}]
    out = [ln["text"] for ln in trim_lines(lines, 5)]
    assert out == ["b0", "b1", "s0", "button"]


def test_beats_only_where_the_plan_allows_them():
    import json as _j

    class Beats:
        name = "fake"

        def complete(self, system, user):
            sysj = system if isinstance(system, str) else "\n".join(system)
            out = {"lines": [{"speaker": "escalator", "text": "Amber.", "action": "Stares at slide"},
                             {"speaker": "escalator", "text": "Red, for visibility.", "beat": True}]}
            if "Scene 1 of 5" in sysj:
                out["plan"] = {"truth": "t", "game": "g", "beats": [4, 5, 2, 3], "final_line": "f"}
                out["safety"] = {"clean_question": "q", "names_removed": [], "gallery_safe": True, "category": None}
            return _j.dumps(out)

    c = client(Beats())
    first = c.post("/api/film/scene", json={"question": "q", "scene": 1, "manager": "escalator"}).get_json()
    assert first["plan"]["beats"] == [2, 3]                  # at most two, from the plan
    assert not any(ln.get("beat") for ln in first["lines"])  # scene 1 not in the plan
    assert first["lines"][0]["action"] == "stares at slide"
    prev = [first]
    for n in (2, 3, 4):
        d = c.post("/api/film/scene", json={"question": "q", "scene": n, "cast": first["cast"], "previous": prev,
                                            "plan": first["plan"], "plan_sig": first["plan_sig"]}).get_json()
        assert any(ln.get("beat") for ln in d["lines"]) == (n in (2, 3)), n
        prev.append(d)


def test_saying_my_manager_does_not_reroute_the_film_to_hr():
    """Almost every question mentions "my manager"; that alone must not pick the HR route."""
    from rym_api.organisation import route
    assert route("Why does my manager want hourly status updates?") == ((), ())
    assert route("Can my manager approve the new laptop?") == ((), ())
    assert route("Can I have a salary increase?")[0]                  # real HR questions still route


def test_chosen_manager_leads_a_my_manager_question():
    import random as _r
    from pathlib import Path
    from rym_api.agents import load_agents
    from rym_api.film import pick_cast
    agents, _ = load_agents(Path(__file__).resolve().parent.parent / "agents")
    cast = pick_cast(agents, "kpi-alchemist", _r.Random(1), "it", "Why does my manager want hourly status updates?")
    assert cast["manager"] == "kpi-alchemist"


def test_legal_pages_name_no_country_and_hide_the_draft_once_configured():
    from rym_api.app import create_app
    bare = create_app(config={"SEED": 1}).test_client()
    for page in ("/privacy", "/terms", "/about"):
        body = bare.get(page).data.decode()
        assert "Romania" not in body and "ANSPDCP" not in body and "{{" not in body, page
    assert "Deployment draft" in bare.get("/privacy").data.decode()
    ready = create_app(config={"SEED": 1, "LEGAL_OPERATOR": "The operator", "CONTACT_EMAIL": "hello@example.org"}).test_client()
    body = ready.get("/privacy").data.decode()
    assert "Deployment draft" not in body and "hello@example.org" in body and "outside the EU/EEA" in body
