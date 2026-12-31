"""Downloading a paper the way its host asks: robots.txt obeyed, no as an answer, limits on size and time.

A refusal is final. If robots.txt disallows a page, or the site answers 401, 402, 403, 429 or 451, `Refused` is
raised, that host isn't asked again for an hour, and the caller stops trying for that paper. There are no retries,
no disguised User-Agent, no logins and no cookies carried between requests.

The links come from other people's records, so every hop (redirects too) must be https, on the normal port, at a
public address: a bad record can't make Scholar fetch something on this computer or the home network.
"""

from __future__ import annotations

import ipaddress
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from .net import USER_AGENT, Fetcher, FetchError

AGENT = "scholar"            # our name in robots.txt
MAX_BYTES = 8_000_000        # one paper, after decompression
MAX_ROBOTS = 512_000         # RFC 9309 asks crawlers to read at least 500 KiB
MAX_SECONDS = 60.0
MAX_HOPS = 5
MIN_GAP = 1.0                # seconds between downloads from one host when robots.txt doesn't say
MAX_DELAY = 30.0             # a site asking for longer gaps than this is left alone
ROBOTS_SECONDS = 86400.0
REFUSED_SECONDS = 3600.0
REFUSALS = (401, 402, 403, 429, 451)


class Refused(FetchError):
    """The site said no. Nothing else is tried for that paper."""


# -- robots.txt (RFC 9309) ---------------------------------------------------------------------------

@dataclass
class Robots:
    rules: list[tuple[bool, str]] = field(default_factory=list)  # (allowed, path pattern)
    delay: float = 0.0

    def allows(self, path: str) -> bool:
        """The longest matching rule wins; allow wins a tie; no match means allowed."""
        best, allowed = -1, True
        for ok, pattern in self.rules:
            if _matches(pattern, path) and (len(pattern) > best or (len(pattern) == best and ok)):
                best, allowed = len(pattern), ok
        return allowed


NOTHING = Robots([(False, "/")])


def _matches(pattern: str, path: str) -> bool:
    end = pattern.endswith("$")
    parts = [re.escape(p) for p in re.sub(r"\*+", "*", pattern.removesuffix("$")).split("*")]
    return re.match(".*?".join(parts) + ("$" if end else ""), path) is not None


def parse_robots(text: str) -> Robots:
    """The rules for us: every group naming "scholar", or else every group for "*"."""
    groups: dict[str, Robots] = {}
    agents: list[str] = []
    in_rules = False
    for line in text.splitlines():
        key, sep, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if not sep:
            continue
        if key == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(value.lower().split("/")[0].strip())
            groups.setdefault(agents[-1], Robots())
        elif key in ("allow", "disallow", "crawl-delay"):
            in_rules = True
            for a in agents:
                if key == "crawl-delay":
                    try:
                        groups[a].delay = max(groups[a].delay, float(value))
                    except ValueError:
                        pass
                elif value:  # an empty Disallow allows everything
                    groups[a].rules.append((key == "allow", value))
    return groups.get(AGENT) or groups.get("*") or Robots()


# -- fetching ----------------------------------------------------------------------------------------

def _check(f: Fetcher, url: httpx.URL) -> None:
    if url.scheme != "https" or url.port not in (None, 443) or not url.host or url.userinfo:
        raise FetchError("the link isn't a plain https address")
    try:
        addresses = f.resolve(url.host)
    except OSError as e:
        raise FetchError("couldn't find the site") from e
    if not addresses or not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        raise FetchError("the link doesn't point to a public site")


@dataclass
class Page:
    status: int
    body: bytes
    content_type: str
    url: str
    location: str = ""


def _one(f: Fetcher, url: httpx.URL, limit: int) -> Page:
    """One request, no redirects followed, stopping at `limit` bytes or MAX_SECONDS."""
    started = time.monotonic()
    f.client.cookies.clear()
    try:
        with f.client.stream("GET", url, headers={"User-Agent": USER_AGENT}, follow_redirects=False) as r:
            body = bytearray()
            if r.status_code < 300:
                if int(r.headers.get("content-length") or 0) > limit:
                    raise FetchError("the file is too big")
                for chunk in r.iter_bytes(65536):
                    body += chunk
                    if len(body) > limit:
                        raise FetchError("the file is too big")
                    if time.monotonic() - started > MAX_SECONDS:
                        raise FetchError("the download took too long")
            return Page(r.status_code, bytes(body), r.headers.get("content-type", "").lower(), str(url),
                        r.headers.get("location", "") if r.is_redirect else "")
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
        raise FetchError(f"couldn't download it ({e.__class__.__name__})") from e


def _follow(page: Page) -> httpx.URL:
    try:
        return httpx.URL(page.url).join(page.location)
    except httpx.InvalidURL as e:
        raise FetchError("the link is broken") from e


def robots(f: Fetcher, url: httpx.URL) -> Robots:
    """The host's rules, kept for a day. No robots.txt means no rules; one we can't read, or aren't allowed to,
    means stay away."""
    kept = f.robots.get(url.host)
    if kept and time.monotonic() - kept[0] < ROBOTS_SECONDS:
        return kept[1]
    at = url.copy_with(raw_path=b"/robots.txt", fragment=None)
    rules = NOTHING
    try:
        for _ in range(MAX_HOPS):
            _check(f, at)
            page = _one(f, at, MAX_ROBOTS)
            if page.location:
                at = _follow(page)
                continue
            if page.status < 300:
                rules = parse_robots(page.body.decode("utf-8", errors="replace"))
            elif 400 <= page.status < 500 and page.status not in REFUSALS:
                rules = Robots()
            break
    except FetchError:
        return NOTHING  # not kept: it may only be down for a moment
    f.robots[url.host] = (time.monotonic(), rules)
    return rules


def download(f: Fetcher, url: str, *, limit: int = MAX_BYTES, cancelled: Callable[[], bool] = lambda: False) -> Page:
    """The page at `url`, following redirects, with every host's rules checked before it's asked."""
    try:
        at = httpx.URL(url)
    except httpx.InvalidURL as e:
        raise FetchError("the link is broken") from e
    for _ in range(MAX_HOPS):
        _check(f, at)
        host = at.host
        if time.monotonic() - f.refused.get(host, -REFUSED_SECONDS) < REFUSED_SECONDS:
            raise Refused(f"{host} refused an earlier request")
        rules = robots(f, at)
        if not rules.allows(at.raw_path.decode("ascii", errors="replace")):
            raise Refused(f"{host} asks programs not to download it")
        if rules.delay > MAX_DELAY:
            raise Refused(f"{host} asks for long waits between downloads")
        f.pace(host, max(rules.delay, MIN_GAP), cancelled)
        if cancelled():
            raise FetchError("stopped")
        page = _one(f, at, limit)
        if page.status in REFUSALS:
            f.refused[host] = time.monotonic()
            raise Refused(f"{host} refused (HTTP {page.status})", page.status)
        if page.location:
            at = _follow(page)
            continue
        if page.status >= 300:
            raise FetchError(f"HTTP {page.status}", page.status)
        return page
    raise FetchError("too many redirects")
