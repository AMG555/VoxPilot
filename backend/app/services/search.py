from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from dataclasses import dataclass
from typing import Any
from urllib.parse import ParseResult, parse_qs, unquote, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

MAX_PAGE_CHARS = 8000
_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "metadata.google.internal"}


class SSRFBlockedError(ValueError):
    """Raised when a target URL resolves to a restricted or unsafe address."""


class SearchProviderError(RuntimeError):
    """Raised when an upstream search provider returns an error."""


@dataclass(slots=True)
class SearchResult:
    title: str
    url: str
    domain: str
    snippet: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "title": self.title,
            "url": self.url,
            "domain": self.domain,
            "snippet": self.snippet,
        }


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )


def validate_public_http_url(url: str, *, resolve_dns: bool = True) -> ParseResult:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise SSRFBlockedError(f"Unsupported URL scheme: {parsed.scheme or 'none'}")
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise SSRFBlockedError("URL missing hostname")
    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith((".local", ".internal")):
        raise SSRFBlockedError(f"Blocked internal hostname: {hostname}")

    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if _is_forbidden_ip(ip_obj):
            raise SSRFBlockedError(f"Blocked non-public IP address: {hostname}")
        return parsed

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(hostname, None)
        except socket.gaierror as exc:
            raise SSRFBlockedError(f"Could not resolve hostname '{hostname}'") from exc
        _check_dns_infos(hostname, infos)

    return parsed


def _check_dns_infos(hostname: str, infos: list[Any]) -> None:
    for info in infos:
        addr = str(info[4][0]).split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if _is_forbidden_ip(resolved_ip):
            raise SSRFBlockedError(f"Hostname '{hostname}' resolved to blocked IP {addr}")


async def validate_public_http_url_async(url: str, *, resolve_dns: bool = True) -> ParseResult:
    """Async variant running DNS resolution off the event loop."""
    parsed = validate_public_http_url(url, resolve_dns=False)
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        ip_obj = None
    if resolve_dns and ip_obj is None:
        try:
            infos = await asyncio.to_thread(socket.getaddrinfo, hostname, None)
        except socket.gaierror as exc:
            raise SSRFBlockedError(f"Could not resolve hostname '{hostname}'") from exc
        _check_dns_infos(hostname, infos)
    return parsed


def _unwrap_ddg_url(href: str) -> str:
    if "duckduckgo.com/l/?" in href:
        qs = parse_qs(urlparse(href).query)
        uddg = qs.get("uddg")
        if uddg:
            return unquote(uddg[0])
    if href.startswith("//"):
        return f"https:{href}"
    return href


class WebSearchService:
    """Self-hosted SearXNG / Brave / Tavily / DuckDuckGo search + SSRF-safe reader."""

    def __init__(
        self,
        *,
        searxng_url: str = "",
        brave_api_key: str = "",
        tavily_api_key: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._searxng_url = searxng_url.strip().rstrip("/")
        self._brave_api_key = brave_api_key.strip()
        self._tavily_api_key = tavily_api_key.strip()
        self._transport = transport

    def _client(self, timeout: float = 12.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=timeout,
            transport=self._transport,
            headers={"User-Agent": "VoxPilot/0.2 (+self-hosted-voice-agent)"},
        )

    async def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        cleaned = query.strip()
        if not cleaned:
            return []
        limit = max(1, min(max_results, 10))

        if self._searxng_url:
            return await self._search_searxng(cleaned, limit)
        if self._tavily_api_key:
            return await self._search_tavily(cleaned, limit)
        if self._brave_api_key:
            return await self._search_brave(cleaned, limit)
        return await self._search_duckduckgo_html(cleaned, limit)

    async def _search_searxng(self, query: str, limit: int) -> list[SearchResult]:
        url = f"{self._searxng_url}/search"
        async with self._client() as client:
            resp = await client.get(url, params={"q": query, "format": "json"})
            if resp.status_code != 200:
                raise SearchProviderError(f"SearXNG returned HTTP {resp.status_code}")
            payload = resp.json()
        return self._normalize_items(payload.get("results", []), limit)

    async def _search_tavily(self, query: str, limit: int) -> list[SearchResult]:
        async with self._client() as client:
            resp = await client.post(
                "https://api.tavily.com/search",
                json={"api_key": self._tavily_api_key, "query": query, "max_results": limit},
            )
            if resp.status_code != 200:
                raise SearchProviderError(f"Tavily returned HTTP {resp.status_code}")
            payload = resp.json()
        return self._normalize_items(payload.get("results", []), limit)

    async def _search_brave(self, query: str, limit: int) -> list[SearchResult]:
        async with self._client() as client:
            resp = await client.get(
                "https://api.search.brave.com/res/v1/web/search",
                headers={"X-Subscription-Token": self._brave_api_key},
                params={"q": query, "count": limit},
            )
            if resp.status_code != 200:
                raise SearchProviderError(f"Brave Search returned HTTP {resp.status_code}")
            payload = resp.json()
        web_items = (payload.get("web") or {}).get("results", [])
        return self._normalize_items(web_items, limit)

    async def _search_duckduckgo_html(self, query: str, limit: int) -> list[SearchResult]:
        async with self._client() as client:
            resp = await client.post(
                "https://html.duckduckgo.com/html/",
                data={"q": query},
            )
            if resp.status_code != 200:
                raise SearchProviderError(f"Search fallback returned HTTP {resp.status_code}")

        soup = BeautifulSoup(resp.text, "html.parser")
        results: list[SearchResult] = []
        for card in soup.select(".result"):
            link = card.select_one("a.result__a")
            if link is None:
                continue
            href = _unwrap_ddg_url(str(link.get("href") or ""))
            parsed = urlparse(href)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                continue
            title = link.get_text(" ", strip=True)
            snippet_el = card.select_one(".result__snippet")
            snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""
            results.append(
                SearchResult(
                    title=title or parsed.hostname,
                    url=href,
                    domain=parsed.hostname.lower(),
                    snippet=snippet[:320],
                )
            )
            if len(results) >= limit:
                break
        return results

    @staticmethod
    def _normalize_items(items: list[dict[str, object]], limit: int) -> list[SearchResult]:
        out: list[SearchResult] = []
        for item in items:
            raw_url = str(item.get("url") or "").strip()
            parsed = urlparse(raw_url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                continue
            title = str(item.get("title") or parsed.hostname).strip()
            snippet = str(item.get("content") or item.get("description") or "").strip()
            out.append(
                SearchResult(
                    title=title[:180],
                    url=raw_url,
                    domain=parsed.hostname.lower(),
                    snippet=snippet[:320],
                )
            )
            if len(out) >= limit:
                break
        return out

    async def fetch_page(self, url: str, *, resolve_dns: bool = True) -> str:
        """Fetch public HTTP(S) page safely (SSRF-guarded redirects) and extract readable text."""
        current_url = url
        async with self._client(timeout=10.0) as client:
            for _ in range(4):
                await validate_public_http_url_async(current_url, resolve_dns=resolve_dns)
                resp = await client.get(current_url, follow_redirects=False)
                if resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("location", "")
                    if not location:
                        break
                    current_url = urljoin(current_url, location)
                    continue
                if resp.status_code != 200:
                    raise SearchProviderError(f"Page fetch returned HTTP {resp.status_code}")

                soup = BeautifulSoup(resp.text, "html.parser")
                for tag in soup(["script", "style", "nav", "footer", "noscript", "svg"]):
                    tag.decompose()
                text = " ".join(soup.get_text(" ", strip=True).split())
                return text[:MAX_PAGE_CHARS]

        raise SearchProviderError("Too many redirects while fetching page")
