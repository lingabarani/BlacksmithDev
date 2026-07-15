"""Proxy management and rotation utilities.

Provides a ProxyManager for rotating through a pool of HTTP/HTTPS/SOCKS proxies,
tracking health status, handling network failures/blocks, and formatting proxy
configurations for Playwright browser contexts.
"""
from __future__ import annotations

import logging
import os
import random
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


@dataclass
class ProxyServer:
    """Represents a single proxy server configuration."""
    raw_url: str
    protocol: str       # http, https, socks4, socks5
    host: str
    port: int
    username: Optional[str] = None
    password: Optional[str] = None
    failure_count: int = 0
    is_active: bool = True

    @classmethod
    def from_url(cls, raw_url: str) -> Optional["ProxyServer"]:
        """Parse a proxy URL string into a ProxyServer object."""
        raw_url = raw_url.strip()
        if not raw_url:
            return None
        try:
            # Add scheme if missing
            if "://" not in raw_url:
                raw_url = f"http://{raw_url}"
            parsed = urlparse(raw_url)
            protocol = parsed.scheme.lower()
            if protocol not in ("http", "https", "socks4", "socks5"):
                protocol = "http"
            host = parsed.hostname or ""
            port = parsed.port or (1080 if "socks" in protocol else 8080)
            if not host:
                return None
            return cls(
                raw_url=raw_url,
                protocol=protocol,
                host=host,
                port=port,
                username=parsed.username,
                password=parsed.password,
            )
        except Exception as e:
            logger.warning("Failed to parse proxy URL '%s': %s", raw_url, e)
            return None

    def to_playwright_dict(self) -> dict[str, str]:
        """Format proxy server for Playwright context launch parameter."""
        server = f"{self.protocol}://{self.host}:{self.port}"
        result = {"server": server}
        if self.username:
            result["username"] = self.username
        if self.password:
            result["password"] = self.password
        return result


class ProxyManager:
    """Manages proxy rotation, eviction, and Playwright configuration.

    Parameters
    ----------
    proxies:
        Optional list of proxy URL strings. If empty or None, attempts to load
        from environment variable `PROXIES` (comma-separated).
    max_failures:
        Maximum consecutive failures before marking a proxy inactive.
    """

    def __init__(self, proxies: Optional[list[str]] = None, max_failures: int = 3):
        self._proxies: list[ProxyServer] = []
        self._max_failures = max_failures
        self._current_idx = 0

        raw_list = proxies if proxies is not None else self._load_from_env()
        for raw in raw_list:
            server = ProxyServer.from_url(raw)
            if server:
                self._proxies.append(server)

        if self._proxies:
            logger.info("ProxyManager initialized with %d proxy servers.", len(self._proxies))
        else:
            logger.info("ProxyManager initialized without proxies (direct connection).")

    @staticmethod
    def _load_from_env() -> list[str]:
        """Load proxies from `PROXIES` environment variable."""
        env_val = os.environ.get("PROXIES", "").strip()
        if not env_val:
            return []
        return [p.strip() for p in env_val.split(",") if p.strip()]

    @property
    def has_proxies(self) -> bool:
        """Return True if there is at least one active proxy server."""
        return any(p.is_active for p in self._proxies)

    def get_next_proxy(self) -> Optional[ProxyServer]:
        """Get the next active proxy using round-robin rotation."""
        if not self._proxies:
            return None

        active_proxies = [p for p in self._proxies if p.is_active]
        if not active_proxies:
            # All proxies marked failed: reactivate all (reset circuit breaker)
            logger.warning("All proxies marked inactive. Resetting failure counts and reactivating pool.")
            for p in self._proxies:
                p.is_active = True
                p.failure_count = 0
            active_proxies = self._proxies

        self._current_idx = (self._current_idx + 1) % len(active_proxies)
        return active_proxies[self._current_idx]

    def get_playwright_proxy(self) -> Optional[dict[str, str]]:
        """Get the next active proxy formatted as a Playwright proxy dictionary."""
        proxy = self.get_next_proxy()
        return proxy.to_playwright_dict() if proxy else None

    def mark_failed(self, proxy_dict: Optional[dict[str, str]]) -> None:
        """Record a failure for the proxy matching the given Playwright dict."""
        if not proxy_dict or "server" not in proxy_dict:
            return
        server_str = proxy_dict["server"]
        for p in self._proxies:
            if f"{p.protocol}://{p.host}:{p.port}" == server_str:
                p.failure_count += 1
                logger.warning("Proxy %s failed (%d/%d)", server_str, p.failure_count, self._max_failures)
                if p.failure_count >= self._max_failures:
                    p.is_active = False
                    logger.warning("Proxy %s marked inactive due to consecutive failures.", server_str)
                break
