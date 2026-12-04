"""LiteLLMProvider against a fake OpenAI-compatible response (no sockets)."""
from io import BytesIO
import json
import urllib.error
import urllib.parse
import urllib.request

import pytest

from rym_api.app import create_app
from rym_api.providers import LiteLLMProvider, provider_from_env

ANSWER = json.dumps({
    "reply": "Let's take this offline.",
    "artifact": {"type": "calendar_invite", "title": "Sync", "duration_min": 60, "recurrence": "weekly", "agenda": "TBD"},
})


@pytest.fixture
def fake_litellm(monkeypatch):
    seen = {}
    def urlopen(req, timeout):
        seen["path"] = urllib.parse.urlparse(req.full_url).path
        seen["auth"] = req.get_header("Authorization")
        seen["body"] = json.loads(req.data)
        if seen["body"]["model"] == "broken":
            raise urllib.error.HTTPError(req.full_url, 500, "broken", {}, BytesIO(b'{"error":"boom"}'))
        return BytesIO(json.dumps({"choices": [{"message": {"role": "assistant", "content": ANSWER}}]}).encode())
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    yield "http://127.0.0.1:4000", seen


def test_request_shape(fake_litellm):
    url, seen = fake_litellm
    text = LiteLLMProvider(url + "/", "managergpt", api_key="sk-test").complete("SYS", "USER")
    assert text == ANSWER
    assert seen["path"] == "/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"]["model"] == "managergpt"
    assert [m["role"] for m in seen["body"]["messages"]] == ["system", "user"]


def test_http_error_raises(fake_litellm):
    url, _ = fake_litellm
    with pytest.raises(RuntimeError, match="LiteLLM HTTP 500"):
        LiteLLMProvider(url, "broken").complete("s", "u")


def test_end_to_end_through_api(fake_litellm):
    url, _ = fake_litellm
    client = create_app(provider=LiteLLMProvider(url, "managergpt"), config={"SEED": 1}).test_client()
    body = client.post("/api/escalate", json={"problem": "Need 2 engineers", "agent": "offline-taker"}).get_json()
    assert body["source"] == "llm"
    assert body["reply"] == "Let's take this offline."


def test_provider_from_env(monkeypatch):
    monkeypatch.setenv("RYM_PROVIDER", "litellm")
    monkeypatch.delenv("LITELLM_BASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="LITELLM_BASE_URL"):
        provider_from_env()
    monkeypatch.setenv("LITELLM_BASE_URL", "http://litellm:4000")
    assert provider_from_env().name == "litellm"
    monkeypatch.setenv("RYM_PROVIDER", "anthropic")
    with pytest.raises(RuntimeError, match="unknown RYM_PROVIDER"):
        provider_from_env()
