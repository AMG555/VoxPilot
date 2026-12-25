from __future__ import annotations

import httpx
import pytest

from app.services.search import SSRFBlockedError, WebSearchService, validate_public_http_url


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1:8000/secret",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://192.168.1.10/router",
        "http://[::1]/",
        "file:///etc/passwd",
        "ftp://example.com/data",
    ],
)
def test_ssrf_blocks_private_loopback_and_non_http_urls(blocked_url: str) -> None:
    with pytest.raises(SSRFBlockedError):
        validate_public_http_url(blocked_url, resolve_dns=False)


def test_ssrf_allows_public_https_url() -> None:
    parsed = validate_public_http_url("https://example.com/news", resolve_dns=False)
    assert parsed.hostname == "example.com"


@pytest.mark.asyncio
async def test_search_uses_searxng_when_configured() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith("https://search.internal.test/search")
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Rust 1.85 Release",
                        "url": "https://blog.rust-lang.org/2025/02/20/Rust-1.85.0.html",
                        "content": "Edition 2024 stabilized.",
                    }
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    service = WebSearchService(searxng_url="https://search.internal.test", transport=transport)
    results = await service.search("Rust 1.85 release")
    assert len(results) == 1
    assert results[0].title == "Rust 1.85 Release"
    assert results[0].domain == "blog.rust-lang.org"
    assert "Edition 2024" in results[0].snippet


@pytest.mark.asyncio
async def test_search_falls_back_to_html_when_searxng_unset() -> None:
    html = """
    <html><body>
      <div class="result">
        <a class="result__a" href="https://example.org/post">Open Audio Guide</a>
        <a class="result__snippet">Low latency voice synthesis tutorial.</a>
      </div>
    </body></html>
    """
    transport = httpx.MockTransport(lambda req: httpx.Response(200, text=html))
    service = WebSearchService(searxng_url="", transport=transport)
    results = await service.search("open audio guide")
    assert len(results) == 1
    assert results[0].title == "Open Audio Guide"
    assert results[0].url == "https://example.org/post"
    assert results[0].domain == "example.org"


@pytest.mark.asyncio
async def test_fetch_page_extracts_clean_text_and_blocks_ssrf() -> None:
    html = """
    <html>
      <head><title>Test</title><style>.x{color:red}</style></head>
      <body>
        <nav>Menu</nav>
        <main><h1>Release Notes</h1><p>Latency dropped by 40 percent.</p></main>
        <script>console.log("ignore");</script>
      </body>
    </html>
    """
    transport = httpx.MockTransport(lambda req: httpx.Response(200, text=html))
    service = WebSearchService(transport=transport)

    with pytest.raises(SSRFBlockedError):
        await service.fetch_page("http://127.0.0.1:9000/secret", resolve_dns=False)

    text = await service.fetch_page("https://example.org/notes", resolve_dns=False)
    assert "Release Notes" in text
    assert "Latency dropped by 40 percent." in text
    assert "console.log" not in text
