from __future__ import annotations

import socket

import pytest

from app.core.exceptions import AppError
from app.modules.seo.checks import check_duplicates, check_page
from app.modules.seo.crawl.discovery import CrawledPage, crawl_website
from app.modules.seo.crawl.fetcher import FetchResult, SafeFetcher
from app.modules.seo.crawl.parser import parse_html
from app.modules.seo.crawl.url_policy import normalize_website_url, resolve_public_address
from app.modules.websites.models import Website


def test_website_url_normalization_and_rejection() -> None:
    assert normalize_website_url(" Example.COM/blog ") == ("https://example.com", "example.com")
    for value in (
        "http://localhost",
        "http://127.0.0.1",
        "http://user:pass@example.com",
        "http://example.com:8080",
        "file:///etc/passwd",
        "https://bad host.example",
    ):
        with pytest.raises(AppError):
            normalize_website_url(value)


def test_dns_rejects_mixed_public_and_private_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.215.14", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 443)),
        ],
    )
    with pytest.raises(ValueError, match="non-public"):
        resolve_public_address("example.com", 443)


def test_html_evidence_and_rules() -> None:
    parsed = parse_html(
        b'<html><head><title> Example  title </title><meta name="robots" '
        b'content="follow, noindex"><link rel="canonical" href="/other"></head>'
        b'<body><h1>Heading</h1><a href="/about">About</a></body></html>'
    )
    assert parsed.title == "Example title"
    assert parsed.links == ["/about"]
    page = CrawledPage("https://example.com/", "https://example.com/", 200, parsed=parsed)
    assert {finding.rule_id for finding in check_page(page)} == {
        "missing_description",
        "noindex",
        "canonical_target",
    }
    other = CrawledPage(
        "https://example.com/about", "https://example.com/about", 200, parsed=parsed
    )
    assert {finding.rule_id for finding in check_duplicates([page, other])} == {"duplicate_title"}


class FakeFetcher(SafeFetcher):
    async def get(self, url: str) -> FetchResult:
        if url.endswith("/robots.txt"):
            return FetchResult(url, url, 200, "text/plain", b"User-agent: *\nDisallow: /private", 0)
        if url.endswith("/sitemap.xml"):
            return FetchResult(
                url,
                url,
                200,
                "application/xml",
                b"<sitemapindex><sitemap><loc>https://example.com/pages.xml</loc>"
                b"</sitemap></sitemapindex>",
                0,
            )
        if url.endswith("/pages.xml"):
            return FetchResult(
                url,
                url,
                200,
                "application/xml",
                b"<urlset><url><loc>https://example.com/about</loc></url></urlset>",
                0,
            )
        if url.endswith("/about"):
            return FetchResult(url, url, 404, "text/html", b"", 0)
        return FetchResult(
            url,
            url,
            200,
            "text/html",
            b'<title>Home</title><a href="/private">Private</a><a href="/about">About</a>',
            0,
        )


@pytest.mark.asyncio
async def test_crawl_uses_sitemap_and_respects_robots() -> None:
    website = Website(origin="https://example.com", hostname="example.com")
    results = [
        page async for page in crawl_website(website, FakeFetcher({"example.com"}), max_pages=4)
    ]
    assert [page.requested_url for page in results] == [
        "https://example.com/",
        "https://example.com/about",
        "https://example.com/private",
    ]
    assert results[1].status_code == 404
    assert results[2].error == "Disallowed by robots.txt"


@pytest.mark.asyncio
async def test_count_all_known_urls_without_exceeding_limit() -> None:
    class LargeSite(FakeFetcher):
        async def get(self, url: str) -> FetchResult:
            if url.endswith("/pages.xml"):
                entries = "".join(
                    f"<url><loc>https://example.com/{i}</loc></url>" for i in range(30)
                )
                return FetchResult(
                    url, url, 200, "application/xml", f"<urlset>{entries}</urlset>".encode(), 0
                )
            if url.endswith("/18"):
                html = (
                    '<a href="/0#top">same</a>' * 101
                    + '<a href="/extra">last</a><a href="https://EXAMPLE.com/extra">duplicate</a>'
                    + '<a href="https://other.example/">external</a><a href="/a.jpg">asset</a>'
                )
                return FetchResult(url, url, 200, "text/html", html.encode(), 0)
            if url.endswith((".xml", ".txt")):
                return await super().get(url)
            return FetchResult(url, url, 200, "text/html", b"page", 0)

    site = Website(origin="https://example.com", hostname="example.com")
    known: set[str] = set()
    pages = [
        p
        async for p in crawl_website(
            site, LargeSite({"example.com"}), max_pages=20, known_urls=known
        )
    ]
    assert len(pages) == 20
    assert len(known) == 32
    assert "https://example.com/extra" in known
