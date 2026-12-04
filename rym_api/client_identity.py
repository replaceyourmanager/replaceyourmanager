"""Client IP resolution with an explicit, validated reverse-proxy chain."""
from __future__ import annotations

import ipaddress


class ClientIdentity:
    def __init__(self, trusted_proxies: str = "", proxy_hops: int = 0):
        self.networks = tuple(ipaddress.ip_network(item.strip(), strict=False)
                              for item in trusted_proxies.split(",") if item.strip())
        self.proxy_hops = int(proxy_hops)
        if self.proxy_hops < 0 or self.proxy_hops > 8:
            raise ValueError("proxy_hops must be between 0 and 8")
        if self.proxy_hops and not self.networks:
            raise ValueError("proxy_hops requires trusted_proxies")

    @staticmethod
    def _address(value):
        try:
            if not value or value != value.strip():
                return None
            return ipaddress.ip_address(value)
        except ValueError:
            return None

    def resolve(self, peer: str | None, forwarded: str | None) -> str:
        peer_ip = self._address(peer)
        fallback = str(peer_ip) if peer_ip else (peer or "unknown")
        if not self.proxy_hops or not peer_ip or not any(peer_ip in net for net in self.networks):
            return fallback
        parts = (forwarded or "").split(",")
        # XFF has one entry per proxy hop: client, then any intermediate proxies.
        if len(parts) != self.proxy_hops:
            return fallback
        chain = [self._address(part.strip()) for part in parts]
        if any(part is None for part in chain):
            return fallback
        if any(not any(part in net for net in self.networks) for part in chain[1:]):
            return fallback
        return str(chain[0])
