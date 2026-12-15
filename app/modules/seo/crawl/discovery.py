from __future__ import annotations

import logging
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from app.core.exceptions import AppError
from app.modules.seo.crawl.fetcher import FetchResult, SafeFetcher
from app.modules.seo.crawl.parser import ParsedPage, parse_html
from app.modules.seo.crawl.url_policy import allowed_hosts, validate_target
from app.modules.websites.models import Website

logger = logging.getLogger(__name__)


@dataclass
class CrawledPage:
    requested_url: str
    final_url: str | None = None
    status_code: int | None = None
    error: str | None = None
    parsed: ParsedPage | None = None
    redirect_count: int = 0
    discovered_from: str | None = None
    response: FetchResult | None = None
    robots: RobotFileParser | None = None
    sitemap: dict[str, Any] = field(default_factory=dict)
    lab: dict[str, Any] = field(default_factory=dict)
    checks: dict[str, str] = field(default_factory=dict)
    evaluated: set[int] = field(default_factory=set)


def _internal_url(base: str, href: str, hosts: set[str]) -> str | None:
    try:
        resolved = urljoin(base, href)
        parsed = urlsplit(resolved)
        without_fragment = urlunsplit(
            (parsed.scheme, parsed.netloc.lower(), parsed.path, parsed.query, "")
        )
        return validate_target(without_fragment, hosts) if len(without_fragment) <= 2048 else None
    except (AppError, ValueError) as exc:
        logger.debug("Skipping invalid discovered URL: %s", exc)
        return None


def _sitemap_urls(
    body: bytes, base: str, hosts: set[str], info: dict[str, Any]
) -> tuple[bool, list[str]]:
    if b"<!DOCTYPE" in body.upper() or b"<!ENTITY" in body.upper():
        raise ValueError("Invalid sitemap")
    root = ElementTree.fromstring(body)
    name = root.tag.rsplit("}", 1)[-1]
    if name not in ("urlset", "sitemapindex"):
        raise ValueError("Invalid sitemap")
    urls = []
    for entry in root:
        loc = entry.findtext("{*}loc")
        if not loc:
            continue
        url = _internal_url(base, loc.strip(), hosts)
        if url:
            urls.append(url)
            if name == "urlset":
                info["entries"][url] = (entry.findtext("{*}lastmod") or "")[:64]
                if any(c.tag.endswith(("}image", "}video")) for c in entry):
                    info["media"].add(url)
    return name == "sitemapindex", urls


# Links to static resources are not additional pages in the audit.
_ASSET_SUFFIXES = (
    ".css",
    ".js",
    ".mjs",
    ".json",
    ".xml",
    ".txt",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".avif",
    ".ico",
    ".mp3",
    ".mp4",
    ".webm",
    ".wav",
    ".woff",
    ".woff2",
    ".ttf",
    ".zip",
    ".gz",
    ".pdf",
    ".doc",
    ".docx",
    ".xlsx",
    ".csv",
)


async def crawl_website(
    website: Website,
    fetcher: SafeFetcher,
    *,
    max_pages: int,
    known_urls: set[str] | None = None,
) -> AsyncIterator[CrawledPage]:
    hosts = allowed_hosts(website.hostname)
    known = known_urls if known_urls is not None else set()
    queue: deque[tuple[str, str | None]] = deque()

    def discover(url: str, source: str | None) -> None:
        if url in known or urlsplit(url).path.lower().endswith(_ASSET_SUFFIXES):
            return
        known.add(url)
        # Keep counting after the queue fills, including links on the last page.
        if len(known) <= max_pages:
            queue.append((url, source))

    discover(website.origin + "/", None)
    seen: set[str] = set()
    robots_cache: dict[str, RobotFileParser | None] = {}
    sitemap_added = False
    info: dict[str, Any] = {
        "entries": {},
        "media": set(),
        "files": [],
        "complete": True,
        "advertised": False,
    }
    while queue and len(seen) < max_pages:
        url, source = queue.popleft()
        if url in seen:
            continue
        seen.add(url)
        host_origin = f"{urlsplit(url).scheme}://{urlsplit(url).hostname}"
        if host_origin not in robots_cache:
            try:
                robots_response = await fetcher.get(host_origin + "/robots.txt")
                if robots_response.status_code == 404:
                    robots_cache[host_origin] = None
                elif robots_response.status_code == 200:
                    parser = RobotFileParser()
                    parser.parse(
                        robots_response.body.decode("utf-8", errors="replace").splitlines()
                    )
                    robots_cache[host_origin] = parser
                else:
                    yield CrawledPage(
                        url, error="robots.txt could not be checked", discovered_from=source
                    )
                    continue
            except (AppError, OSError, ValueError) as exc:
                logger.info("Robots fetch failed for %s: %s", host_origin, exc)
                yield CrawledPage(
                    url, error="robots.txt could not be checked", discovered_from=source
                )
                continue
        robots = robots_cache[host_origin]
        if robots is not None and not robots.can_fetch("InkwellAudit", url):
            yield CrawledPage(url, error="Disallowed by robots.txt", discovered_from=source)
            continue
        try:
            response = await fetcher.get(url)
            parsed = (
                parse_html(response.body)
                if response.status_code == 200 and "text/html" in response.content_type.lower()
                else None
            )
            yield CrawledPage(
                requested_url=url,
                response=response,
                robots=robots,
                sitemap=info,
                final_url=response.final_url,
                status_code=response.status_code,
                parsed=parsed,
                redirect_count=response.redirect_count,
                discovered_from=source,
            )
            if not sitemap_added:
                sitemap_added = True
                sitemap_locations = [host_origin + "/sitemap.xml"]
                if robots is not None:
                    sitemap_locations.extend(robots.site_maps() or [])
                info["advertised"] = bool(robots and robots.site_maps())
                if len(sitemap_locations) > 3:
                    info["complete"] = False
                pending_sitemaps = deque(sitemap_locations[:3])
                checked_sitemaps: set[str] = set()
                while pending_sitemaps and len(checked_sitemaps) < 3:
                    try:
                        checked_sitemap_url = validate_target(pending_sitemaps.popleft(), hosts)
                        if checked_sitemap_url in checked_sitemaps:
                            continue
                        checked_sitemaps.add(checked_sitemap_url)
                        if robots is not None and not robots.can_fetch(
                            "InkwellAudit", checked_sitemap_url
                        ):
                            info["complete"] = False
                            continue
                        sitemap = await fetcher.get(checked_sitemap_url)
                        if sitemap.status_code == 200:
                            is_index, discovered_urls = _sitemap_urls(
                                sitemap.body, checked_sitemap_url, hosts, info
                            )
                            info["files"].append(checked_sitemap_url)
                            if is_index:
                                if len(discovered_urls) > 3:
                                    info["complete"] = False
                                pending_sitemaps.extend(discovered_urls[:3])
                            else:
                                for discovered in discovered_urls:
                                    discover(discovered, checked_sitemap_url)
                        elif (
                            sitemap.status_code != 404
                            or checked_sitemap_url != host_origin + "/sitemap.xml"
                        ):
                            info["complete"] = False
                    except (AppError, OSError, ValueError, ElementTree.ParseError):
                        info["complete"] = False
                        logger.info("Sitemap unavailable for %s", host_origin)
                if pending_sitemaps:
                    info["complete"] = False
            if parsed is not None:
                base = (
                    _internal_url(response.final_url, parsed.base, hosts)
                    if parsed.base
                    else response.final_url
                )
                if base:
                    for href in parsed.links:
                        link_url = _internal_url(base, href, hosts)
                        if link_url:
                            discover(link_url, url)
        except (AppError, OSError, ValueError) as exc:
            logger.info("Audit fetch failed for %s: %s", url, exc)
            yield CrawledPage(url, error=str(exc)[:300], discovered_from=source)
