"""Tell the owner when something needs a look (a report, an auto-hidden film, optionally new films).

Two channels, both optional: Telegram (bot token + chat id) and a generic webhook that
Slack, Discord, Mattermost and most chat tools accept. Sending never blocks or breaks a request.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import urllib.request

log = logging.getLogger("rym.notify")


def admin_token_for(admin_token: str, film_id: str) -> str:
    """A per-film token for the one-click admin page, so the real admin token never goes in a link."""
    return hmac.new(admin_token.encode(), f"film:{film_id}".encode(), hashlib.sha256).hexdigest()[:32]


class Notifier:
    def __init__(self, telegram_token: str = "", telegram_chat: str = "", webhook: str = "", sender=None):
        self.telegram_token, self.telegram_chat, self.webhook = telegram_token, telegram_chat, webhook
        self._send = sender or self._post            # tests inject a fake sender

    @property
    def enabled(self) -> bool:
        return bool((self.telegram_token and self.telegram_chat) or self.webhook)

    def send(self, text: str) -> None:
        if not self.enabled:
            return
        jobs = []
        if self.telegram_token and self.telegram_chat:
            jobs.append((f"https://api.telegram.org/bot{self.telegram_token}/sendMessage",
                         {"chat_id": self.telegram_chat, "text": text, "disable_web_page_preview": True}))
        if self.webhook:
            jobs.append((self.webhook, {"text": text, "content": text}))   # Slack uses text, Discord content
        for url, payload in jobs:
            threading.Thread(target=self._safe, args=(url, payload), daemon=True).start()

    def _safe(self, url, payload):
        try:
            self._send(url, payload)
        except Exception:  # noqa: BLE001
            log.warning("notification failed")

    @staticmethod
    def _post(url, payload):
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=6).close()
