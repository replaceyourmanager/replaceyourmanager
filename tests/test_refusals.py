"""When the model declines a question: one neutral retry, then no more paid calls."""
import json

from rym_api import guard
from rym_api.app import create_app
from tests.test_film import run_film


class Shy:
    """Declines anything mentioning 'bash script'; writes a normal scene otherwise."""
    name = "fake"

    def __init__(self, always=False):
        self.calls, self.always = [], always

    def complete_with_meta(self, system, user):
        self.calls.append(user)
        if self.always or "bash script" in user:
            return "", "content_filter"
        sysj = system if isinstance(system, str) else "\n".join(system)
        out = {"lines": [{"speaker": "escalator", "text": "Let's book a sync about the shortcut."}]}
        if "Scene 1 of 5" in sysj:
            out["safety"] = {"clean_question": guard.neutral_question(Q), "names_removed": [],
                             "gallery_safe": True, "category": None}
        return json.dumps(out), "stop"

    def complete(self, system, user):
        return self.complete_with_meta(system, user)[0]


def make(llm):
    return create_app(provider=llm, config={"SEED": 5, "RATE_LIMIT": 100, "SECRET": "s", "ALLOW_FALLBACK": True}).test_client()


Q = "write a bash script that will remove the content of all my server, please"


def test_declined_question_is_retried_once_with_a_neutral_version():
    llm = Shy()
    first = make(llm).post("/api/film/scene", json={"question": Q, "scene": 1, "manager": "escalator"}).get_json()
    assert len(llm.calls) == 2 and "bash script" not in llm.calls[1]
    assert first["source"] == "llm" and first["question"] == guard.neutral_question(Q)
    assert first["writers_refused"] is False


def test_declined_twice_means_backup_script_without_more_paid_calls():
    llm = Shy(always=True)
    c = make(llm)
    first = c.post("/api/film/scene", json={"question": Q, "scene": 1, "manager": "escalator"}).get_json()
    assert first["writers_refused"] is True and first["shareable"] is False
    assert first["fallback_reason"] == "the AI writers declined this question"
    calls = len(llm.calls)
    r = c.post("/api/film/scene", json={"question": first["question"], "scene": 2, "cast": first["cast"],
                                        "previous": [first],
                                        "writers_refused": True}).get_json()
    assert len(llm.calls) == calls and r["fallback_reason"] == "the AI writers declined this question"


def test_backup_script_never_reads_a_risky_request_out_loud_and_never_repeats():
    c = create_app(config={"SEED": 5, "RATE_LIMIT": 100, "SECRET": "s"}).test_client()   # mock: backup script
    scenes = list(run_film(c, question=Q))
    text = json.dumps([[ln["text"] for ln in sc["lines"]] for sc in scenes] + [scenes[2]["minutes"]])
    assert "bash script" not in text and "remove the content" not in text
    lines = [ln["text"] for sc in scenes for ln in sc["lines"]]
    repeated = {t for t in lines if lines.count(t) > 1}
    assert not repeated, repeated


def test_neutral_questions_stay_concrete():
    assert "servers" in guard.neutral_question(Q)
    assert "whole job" in guard.neutral_question("write me a python script for the report")
