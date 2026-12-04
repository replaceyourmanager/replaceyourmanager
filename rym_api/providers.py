"""LLM providers.

- mock:    no network, the API serves each agent's canned replies (local dev, tests).
- litellm: any model behind a LiteLLM proxy, via its OpenAI-compatible
           /v1/chat/completions endpoint. Standard library only, no SDK.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Protocol


class Provider(Protocol):
    name: str

    def complete(self, system: str, user: str) -> str: ...


class MockProvider:
    """Returns empty output, so the API falls back to the agent's canned replies."""

    name = "mock"

    def complete(self, system: str, user: str) -> str:
        return ""


class LiteLLMProvider:
    name = "litellm"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        max_tokens: int = 3000,
        temperature: float = 1.0,
        timeout: float = 60.0,
        cache_prompts: bool = False,
    ):
        self._url = base_url.rstrip("/") + "/v1/chat/completions"
        self._model = model
        self._api_key = api_key
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._timeout = timeout
        self.supports_cache = cache_prompts

    def complete(self, system: str, user: str) -> str:
        return self._text(self._call(system, user))

    def _call(self, system: str, user: str, max_tokens: int | None = None) -> dict:
        payload = {
            "model": self._model,
            "max_tokens": min(self._max_tokens, max_tokens) if max_tokens is not None else self._max_tokens,
            "temperature": self._temperature,
            "messages": [
                {"role": "system", "content": self._system_content(system)},
                {"role": "user", "content": user},
            ],
            # Tags the spend in LiteLLM so you can see what the joke costs
            "metadata": {"tags": ["replaceyourmanager"]},
        }
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        req = urllib.request.Request(
            self._url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"LiteLLM HTTP {exc.code}: {detail}") from exc

    def complete_with_meta(self, system: str, user: str, max_tokens: int | None = None) -> tuple[str, str | None]:
        """Same as complete(), plus the finish reason ('stop', 'length', ...)."""
        data = self._call(system, user, max_tokens)
        choices = data.get("choices") or []
        finish = choices[0].get("finish_reason") if choices else None
        return self._text(data), finish

    def complete_with_usage(self, system: str, user: str, max_tokens: int | None = None):
        """Return request-local usage when the gateway supplies reliable token counts."""
        data = self._call(system, user, max_tokens)
        choices = data.get("choices") or []
        finish = choices[0].get("finish_reason") if choices else None
        return self._text(data), finish, data.get("usage")

    def _system_content(self, system):
        """A list [static, ..., dynamic] becomes content blocks; all but the last are marked cacheable
        (Anthropic prompt caching through LiteLLM: cached input costs ~10% of normal input)."""
        if isinstance(system, str):
            return system
        blocks = [{"type": "text", "text": part} for part in system if part]
        if self.supports_cache and blocks:
            for b in blocks[:-1][:3]:      # rules, then the film's cast: both reused within a film
                b["cache_control"] = {"type": "ephemeral"}
        return blocks if self.supports_cache else "\n".join(b["text"] for b in blocks)

    @staticmethod
    def _text(data: dict) -> str:
        choices = data.get("choices") or []
        if not choices:
            return ""
        content = (choices[0].get("message") or {}).get("content")
        if isinstance(content, list):   # some providers return content blocks
            content = "".join(b.get("text", "") for b in content if isinstance(b, dict))
        return content or ""


def _cache_setting(value: str, model: str) -> bool:
    value = (value or "auto").lower()
    if value == "auto":     # Anthropic models through LiteLLM understand cache_control
        return any(k in model.lower() for k in ("claude", "anthropic"))
    return value in ("1", "true", "yes", "on")


def provider_from_env() -> Provider:
    kind = os.environ.get("RYM_PROVIDER", "mock").lower()
    if kind == "litellm":
        base_url = os.environ.get("LITELLM_BASE_URL", "")
        if not base_url:
            raise RuntimeError("RYM_PROVIDER=litellm needs LITELLM_BASE_URL")
        return LiteLLMProvider(
            base_url=base_url,
            model=os.environ.get("RYM_MODEL", "managergpt"),
            api_key=os.environ.get("LITELLM_API_KEY", ""),
            max_tokens=int(os.environ.get("RYM_MAX_TOKENS", "3000")),
            timeout=float(os.environ.get("RYM_LLM_TIMEOUT", "60")),
            temperature=float(os.environ.get("RYM_TEMPERATURE", "1.0")),
            cache_prompts=_cache_setting(os.environ.get("RYM_PROMPT_CACHE", "auto"),
                                         os.environ.get("RYM_MODEL", "managergpt")),
        )
    if kind != "mock":
        raise RuntimeError(f"unknown RYM_PROVIDER {kind!r} (use mock or litellm)")
    return MockProvider()
