"""HTTP for the source searches: one client, a generic User-Agent, timeouts, and a 7-day disk cache.

No personal details go to any service: the User-Agent names the app only, and no e-mail address is
sent (OpenAlex and Crossref's "polite pool" asks for one; we don't need it). API keys are never part
of a cache key or a log line.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

USER_AGENT = "Scholar/0.1 (personal learning tool)"
CACHE_DAYS = 7
SECRET_PARAMS = ("api_key",)


class FetchError(Exception):
    """A provider failed (network, HTTP status, bad body). The message is shown as the provider's status."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def public_addresses(host: str) -> list[str]:
    return [str(x[4][0]) for x in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)]


def _redact(url: str) -> str:
    return re.sub(r"(api_key=)[^&]+", r"\1***", url)


class Fetcher:
    """GET with a disk cache. `client` is injectable (tests pass an httpx.MockTransport client)."""

    def __init__(self, cache_dir: Path | None, client: httpx.Client | None = None, *, cache_days: float = CACHE_DAYS):
        self.cache_dir = cache_dir
        if cache_dir:
            cache_dir.mkdir(parents=True, exist_ok=True)
        self.client = client or httpx.Client(timeout=httpx.Timeout(20.0, connect=10.0), follow_redirects=True,
                                             headers={"User-Agent": USER_AGENT})
        self.cache_seconds = cache_days * 86400
        self.read_cache = True
        self._locks: dict[str, threading.Lock] = {}
        self._last: dict[str, float] = {}
        self._guard = threading.Lock()
        # For downloading papers (polite.py): each host's robots.txt, the hosts that refused, and the address lookup.
        self.robots: dict[str, Any] = {}
        self.refused: dict[str, float] = {}
        self.resolve: Callable[[str], list[str]] = public_addresses

    def fresh(self) -> Fetcher:
        """The same client and pacing, but asking the services again instead of reading the cache (still writes it)."""
        f = copy.copy(self)
        f.read_cache = False
        return f

    def _cached(self, path: Path | None) -> str | None:
        if self.read_cache and path and path.is_file() and time.time() - path.stat().st_mtime < self.cache_seconds:
            return path.read_text(encoding="utf-8")
        return None

    def _cache_path(self, url: str) -> Path | None:
        if not self.cache_dir:
            return None
        return self.cache_dir / (hashlib.sha256(_redact(url).encode()).hexdigest()[:32] + ".cache")

    def pace(self, host: str, seconds: float, cancelled: Callable[[], bool] = lambda: False) -> None:
        """At most one request per `seconds` to `host` (arXiv asks for 3 s; Semantic Scholar 1 s)."""
        with self._guard:
            lock = self._locks.setdefault(host, threading.Lock())
        with lock:
            until = self._last.get(host, 0) + seconds
            while (wait := until - time.monotonic()) > 0:
                if cancelled():
                    return
                time.sleep(min(wait, 0.5))
            self._last[host] = time.monotonic()

    def get(self, base: str, params: dict[str, Any] | None = None, *, headers: dict[str, str] | None = None,
            kind: str = "json", pace: float = 0.0) -> Any:
        """The response as parsed JSON (kind="json") or text (kind="text"), cached for a week."""
        params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        url = base + ("?" + urlencode(params) if params else "")
        path = self._cache_path(url)
        if (raw := self._cached(path)) is not None:
            return json.loads(raw) if kind == "json" else raw
        if pace:
            self.pace(httpx.URL(base).host, pace)
        try:
            r = self.client.get(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
        except httpx.HTTPError as e:
            raise FetchError(f"couldn't connect ({e.__class__.__name__})") from e
        if r.status_code == 429:
            raise FetchError("rate limited (try again later, or add a free API key in Settings)", 429)
        if r.status_code in (401, 403):
            raise FetchError("the API key was refused (check it in Settings)", r.status_code)
        if r.status_code == 404:
            raise FetchError("not found", 404)
        if r.status_code >= 400:
            raise FetchError(f"HTTP {r.status_code}", r.status_code)
        text = r.text
        if kind == "json":
            try:
                value = json.loads(text)
            except json.JSONDecodeError as e:
                raise FetchError("returned something that isn't JSON") from e
        else:
            value = text
        if path:
            try:
                path.write_text(text, encoding="utf-8")
            except OSError:
                pass
        return value

    def keep(self, name: str, make: Callable[[], dict[str, Any] | None]) -> dict[str, Any] | None:
        """A result of `make` cached for a week under `name`; None isn't kept, so it's tried again next time."""
        path = self._cache_path(name)
        if (raw := self._cached(path)) is not None:
            return json.loads(raw)
        value = make()
        if path and value is not None:
            try:
                path.write_text(json.dumps(value), encoding="utf-8")
            except OSError:
                pass
        return value

    def post(self, url: str, body: dict[str, Any], *, headers: dict[str, str] | None = None) -> Any:
        """POST JSON, parsed JSON back, cached for a week by URL and body. Secrets go in `headers`
        (never in the body), so they're never part of the cache key."""
        path = self._cache_path(url + "#" + json.dumps(body, sort_keys=True))
        if (raw := self._cached(path)) is not None:
            return json.loads(raw)
        try:
            r = self.client.post(url, json=body, headers={"User-Agent": USER_AGENT, **(headers or {})})
        except httpx.HTTPError as e:
            raise FetchError(f"couldn't connect ({e.__class__.__name__})") from e
        if r.status_code in (401, 403):
            raise FetchError("the API key was refused (check it in Settings)", r.status_code)
        if r.status_code in (429, 432, 433):
            raise FetchError("out of credits or rate limited (check your plan)", r.status_code)
        if r.status_code >= 400:
            raise FetchError(f"HTTP {r.status_code}", r.status_code)
        try:
            value = r.json()
        except ValueError as e:
            raise FetchError("returned something that isn't JSON") from e
        if path:
            try:
                path.write_text(r.text, encoding="utf-8")
            except OSError:
                pass
        return value
