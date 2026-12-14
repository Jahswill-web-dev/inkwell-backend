from __future__ import annotations

import logging
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from app.core.exceptions import AppError
from app.modules.seo.crawl.fetcher import SafeFetcher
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


def _internal_url(base: str, href: str, hosts: set[str]) -> str | None:
    try:
        resolved = urljoin(base, href)
        parsed = urlsplit(resolved)
        without_query = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        return validate_target(without_query, hosts)
    except (AppError, ValueError) as exc:
        logger.debug("Skipping invalid discovered URL: %s", exc)
        return None


def _sitemap_urls(body: bytes, base: str, hosts: set[str]) -> tuple[bool, list[str]]:
    if b"<!DOCTYPE" in body.upper() or b"<!ENTITY" in body.upper():
        return False, []
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        return False, []
    is_index = root.tag.rsplit("}", 1)[-1] == "sitemapindex"
    urls: list[str] = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] != "loc" or not element.text:
            continue
        url = _internal_url(base, element.text.strip(), hosts)
        if url is not None:
            urls.append(url)
    return is_index, urls


async def crawl_website(
    website: Website,
    fetcher: SafeFetcher,
    *,
    max_pages: int,
) -> AsyncIterator[CrawledPage]:
    hosts = allowed_hosts(website.hostname)
    queue: deque[tuple[str, str | None]] = deque([(website.origin + "/", None)])
    seen: set[str] = set()
    robots_cache: dict[str, RobotFileParser | None] = {}
    sitemap_added = False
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
                            continue
                        sitemap = await fetcher.get(checked_sitemap_url)
                        if sitemap.status_code == 200:
                            is_index, discovered_urls = _sitemap_urls(
                                sitemap.body, checked_sitemap_url, hosts
                            )
                            if is_index:
                                pending_sitemaps.extend(discovered_urls[:3])
                            else:
                                for discovered in discovered_urls[:max_pages]:
                                    queue.append((discovered, checked_sitemap_url))
                    except (AppError, OSError, ValueError):
                        logger.info("Sitemap unavailable for %s", host_origin)
            if parsed is not None:
                for href in parsed.links[: max_pages * 5]:
                    link_url = _internal_url(response.final_url, href, hosts)
                    if link_url is not None:
                        queue.append((link_url, url))
        except (AppError, OSError, ValueError) as exc:
            logger.info("Audit fetch failed for %s: %s", url, exc)
            yield CrawledPage(url, error=str(exc)[:300], discovered_from=source)
