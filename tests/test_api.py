import json
import random

import pytest

from rym_api import guard
from rym_api.app import create_app
from rym_api.artifacts import parse_model_output
from rym_api.limits import DailyBudget, RateLimiter


class FakeLLM:
    name = "fake"

    def __init__(self, output="", fail=False):
        self.output, self.fail, self.calls = output, fail, []

    def complete(self, system, user):
        self.calls.append((system, user))
        if self.fail:
            raise RuntimeError("provider down")
        return self.output


GOOD = json.dumps({
    "reply": "Escalated. Amber.",
    "artifact": {"type": "rag_slide", "title": "Prod down", "status": "amber", "bullets": ["Risk", "Synergy"]},
})


def make(provider=None, **cfg):
    base = {"SEED": 1, "RATE_LIMIT": 100, "ALLOW_FALLBACK": True}
    base.update(cfg)
    return create_app(provider=provider, config=base).test_client()


def test_agents_listed():
    data = make().get("/api/agents").get_json()
    slugs = {a["slug"] for a in data}
    assert {"escalator", "offline-taker", "status-requester"} <= slugs
    assert len(slugs) == 24   # IT + corporate characters (other workplaces are off by default)


def test_mock_provider_uses_fallback():
    r = make().post("/api/escalate", json={"problem": "Prod is down", "agent": "escalator"})
    body = r.get_json()
    assert r.status_code == 200
    assert body["source"] == "fallback"
    assert body["artifact"]["type"] == "rag_slide"


def test_llm_happy_path_and_prompt_wrapping():
    llm = FakeLLM(GOOD)
    body = make(llm).post("/api/escalate", json={"problem": "Prod is down", "agent": "escalator"}).get_json()
    assert body["source"] == "llm"
    assert body["reply"] == "Escalated. Amber."
    system, user = llm.calls[0]
    assert "The Escalator" in system and "<problem>" in user


def test_bad_llm_output_and_errors_fall_back():
    for llm in (FakeLLM("not json at all"), FakeLLM(fail=True)):
        body = make(llm).post("/api/escalate", json={"problem": "x", "agent": "kpi-alchemist"}).get_json()
        assert body["source"] == "fallback"
        assert body["artifact"]["type"] == "kpi"


def test_budget_exhausted_goes_out_of_office():
    llm = FakeLLM(GOOD)
    client = make(llm, DAILY_LLM_CALLS=1)
    assert client.post("/api/escalate", json={"problem": "a"}).get_json()["source"] == "llm"
    body = client.post("/api/escalate", json={"problem": "b"}).get_json()
    assert body["code"] == "out_of_office" and "budget" in body["detail"].lower()
    assert len(llm.calls) == 1


@pytest.mark.parametrize("payload,status", [
    ({}, 400),
    ({"problem": "   "}, 400),
    ({"problem": "x" * 501}, 413),
    ({"problem": "x", "agent": "ceo"}, 404),
])
def test_validation(payload, status):
    assert make().post("/api/escalate", json=payload).status_code == status


def test_rate_limit_returns_429():
    client = make(RATE_LIMIT=2)
    for _ in range(2):
        assert client.post("/api/escalate", json={"problem": "x"}).status_code == 200
    r = client.post("/api/escalate", json={"problem": "x"})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


def test_rate_limiter_window():
    t = [0.0]
    rl = RateLimiter(1, 10, clock=lambda: t[0])
    assert rl.allow("a")[0] and not rl.allow("a")[0]
    t[0] = 10.0
    assert rl.allow("a")[0]


def test_budget_resets_daily():
    day = ["d1"]
    b = DailyBudget(1, today=lambda: day[0])
    assert b.take() and not b.take()
    day[0] = "d2"
    assert b.take()


def test_parse_sanitises_artifact():
    raw = json.dumps({"reply": "ok", "artifact": {"type": "calendar_invite", "duration_min": 99999, "recurrence": "hourly"}})
    out = parse_model_output("```json\n" + raw + "\n```", "kpi", "p", random.Random(0))
    assert out["artifact"]["duration_min"] == 480
    assert out["artifact"]["recurrence"] == "weekly"
    assert parse_model_output('{"artifact": {}}', "kpi", "p", random.Random(0)) is None


def test_site_served_at_root():
    r = make().get("/")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "ManagerGPT: The Movie" in html and "/api/film/scene" in html
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_house_rules_ask_for_varied_durations():
    from pathlib import Path
    rules = (Path(__file__).resolve().parent.parent / "agents" / "_house_rules.md").read_text()
    assert "avoid 60 by default" in rules


def test_schema_v2_cards_load_and_validate(tmp_path):
    import shutil
    import pytest
    from pathlib import Path
    from rym_api.agents import load_agents
    src = Path(__file__).resolve().parent.parent / "agents"
    for f in src.iterdir():
        shutil.copy(f, tmp_path / f.name)
    agents, _ = load_agents(tmp_path)
    kpi = agents["kpi-alchemist"]
    assert kpi.schema_version == 2 and "mistaking the evidence of success for success itself" in kpi.sheet()
    assert "escalator" in kpi.sheet({"escalator"}) and "offline-taker" not in kpi.sheet({"escalator"})
    # a relationship with a character who doesn't exist is an error
    card = (tmp_path / "kpi-alchemist.yaml").read_text().replace("offline-taker:", "ghost-manager:")
    (tmp_path / "kpi-alchemist.yaml").write_text(card)
    with pytest.raises(ValueError, match="unknown characters"):
        load_agents(tmp_path)
    # schema 2 requires the character's core
    card = card.replace("ghost-manager:", "offline-taker:").replace("blind_spot:", "blindspot:")
    (tmp_path / "kpi-alchemist.yaml").write_text(card)
    with pytest.raises(ValueError, match="blind_spot"):
        load_agents(tmp_path)
