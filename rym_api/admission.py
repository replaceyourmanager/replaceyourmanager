"""Bounded provider admission for the current one-worker deployment."""
from __future__ import annotations

import threading


class CapacityBusy(Exception):
    pass


class SpendPaused(Exception):
    pass


class ProviderAdmission:
    def __init__(self, max_global: int = 3):
        if not 1 <= max_global <= 32:
            raise ValueError("max_global must be between 1 and 32")
        self._slots = threading.BoundedSemaphore(max_global)
        self._lock = threading.Lock()
        self._clients = set()

    def call(self, client: str, ledger, fn):
        with self._lock:
            if client in self._clients:
                raise CapacityBusy("client already generating")
            self._clients.add(client)
        acquired = self._slots.acquire(blocking=False)
        if not acquired:
            with self._lock:
                self._clients.remove(client)
            raise CapacityBusy("provider at capacity")
        try:
            if ledger.blocked() or not ledger.take():
                raise SpendPaused("daily allowance or budget circuit exhausted")
            return fn()
        finally:
            self._slots.release()
            with self._lock:
                self._clients.remove(client)
