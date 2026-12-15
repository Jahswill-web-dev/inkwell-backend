"""The active audit. Each row represents one owner-facing check."""

from collections import defaultdict, deque
from typing import Any

from app.modules.seo.crawl.discovery import CrawledPage
from app.modules.seo.technical import absolute, canonical, noindex
from app.prompts.loader import catalogue

PROMPT_ID = "seo.technical_essentials"
CHECKS = catalogue(PROMPT_ID)
IDS = {c.id for c in CHECKS}
type Row = dict[str, Any]

REASONS = {
    3: "Could not read the site's crawling rules.",
    4: "No canonical destination could be verified.",
    6: "A complete browser replay was unavailable.",
    7: "Need multiple comparable pages.",
    9: "No usable sitemap was available.",
    10: "Need sitemap pages and internal links to compare.",
    11: "No linked pages were reachable from the homepage in this sample.",
    12: "No visitor data or usable performance measurements were available.",
    13: "Mobile rendering could not be verified.",
}


def link_graph(pages: list[CrawledPage]) -> tuple[dict[str, set[str]], dict[str, int]]:
    aliases = {p.requested_url: p.final_url or p.requested_url for p in pages}
    inbound: dict[str, set[str]] = defaultdict(set)
    edges: dict[str, set[str]] = defaultdict(set)
    for p in pages:
        if not p.parsed:
            continue
        url = aliases[p.requested_url]
        base = absolute(url, p.parsed.base)
        for href in p.parsed.links:
            target = absolute(base, href)
            dest = aliases.get(target, target)
            if dest and dest != url:
                inbound[dest].add(url)
                edges[url].add(dest)
    depths: dict[str, int] = {}
    if pages and pages[0].parsed:
        root = aliases[pages[0].requested_url]
        depths[root] = 0
        queue = deque([root])
        while queue:
            source = queue.popleft()
            for dest in edges[source]:
                if dest not in depths:
                    depths[dest] = depths[source] + 1
                    queue.append(dest)
    return inbound, depths


def vitals(p: CrawledPage) -> dict[str, tuple[float, str, float]]:
    metrics = {}
    mobile = p.lab.get("mobile", {})
    for key, label, limit in [
        ("largest_contentful_paint", "LCP", 2500),
        ("interaction_to_next_paint", "INP", 200),
        ("cumulative_layout_shift", "CLS", 0.1),
    ]:
        value = p.lab.get("field", {}).get(key)
        source = "visitor data"
        if value is None:
            value = p.lab.get("lighthouse", {}).get(key.replace("_", "-"), {}).get("numericValue")
            source = "mobile lab estimate"
        if value is None and label == "CLS" and not mobile.get("blocked"):
            value = mobile.get("timing", {}).get("cls")
            source = "browser replay estimate"
        if isinstance(value, (int, float)):
            metrics[label] = (value, source, limit)
    return metrics


def evaluate(pages: list[CrawledPage]) -> list[Row]:
    samples: dict[int, set[str]] = defaultdict(set)
    observations: dict[int, list[dict[str, str]]] = defaultdict(list)
    by = {p.requested_url: p for p in pages}
    inbound, depths = link_graph(pages)
    duplicates: dict[str, set[str]] = defaultdict(set)
    for p in pages:
        if (
            p.parsed
            and len(p.parsed.text) > 300
            and not noindex(p)
            and not p.redirect_count
            and canonical(p) in ("", p.requested_url)
        ):
            duplicates[p.parsed.text].add(p.final_url or p.requested_url)
    measured: set[str] = set()
    for p in pages:
        url = p.requested_url
        final = p.final_url or url

        def record(n: int, issue: str = "", address: str = url) -> None:
            samples[n].add(address)
            if issue:
                observations[n].append({"url": address, "detail": issue.replace("\x00", "")[:500]})

        status = p.status_code
        x = p.parsed
        if status:
            source = next(iter(sorted(inbound.get(final, ()))), None)
            origin = f" Linked from {source}." if source else ""
            record(1, f"HTTP {status} at {final}.{origin}" if 400 <= status < 500 else "")
            record(5, f"HTTP {status} at {final}." if status >= 500 else "")
            record(
                8,
                f"{p.redirect_count} redirects before reaching {final}."
                if p.redirect_count > 1
                else "",
            )
            record(3)
            record(14, "This URL loads over HTTP." if final.startswith("http://") else "")
        elif p.error == "Disallowed by robots.txt":
            record(
                3,
                "Robots.txt blocks Inkwell. Check intended search engine access.",
            )
        elif p.error in {"Redirect loop", "Too many redirects"}:
            record(8, p.error)
        elif p.error and "robots.txt" not in p.error:
            record(
                5,
                "The crawler could not fetch this page. Verify availability before making changes.",
            )
        if x or (p.response and p.response.headers.get("x-robots-tag")):
            record(
                2,
                "A noindex directive was found. Confirm this page should stay out of search."
                if noindex(p)
                else "",
            )
        target = canonical(p)
        dest = by.get(target)
        if dest and dest.status_code:
            issue = ""
            if dest.status_code != 200 or dest.redirect_count or noindex(dest):
                issue = (
                    f"The preferred URL {target} redirects, returns an error or is marked noindex."
                )
            elif canonical(dest) and canonical(dest) != target:
                issue = f"The preferred URL {target} points to another canonical URL."
            record(4, issue)
        index = p.lab.get("index", {})
        if index.get("googleCanonical") and target and index["googleCanonical"] != target:
            record(4, "Google selected a different canonical URL: " + index["googleCanonical"])
        listed = url in p.sitemap.get("entries", {})
        eligible = bool(
            x and status == 200 and not noindex(p) and not p.redirect_count and target in ("", url)
        )
        if p.sitemap.get("files"):
            if listed and status:
                record(
                    9,
                    "Sitemap lists a redirect, HTTP error, noindex or non-preferred URL."
                    if not eligible and (x or status >= 400 or p.redirect_count)
                    else "",
                )
            elif eligible and p.sitemap.get("complete"):
                record(
                    9,
                    "Page missing from sampled sitemaps. Check whether it belongs there.",
                )
        elif p.sitemap.get("complete") is False and p.sitemap.get("advertised"):
            record(9, "An advertised sitemap could not be fully read. Verify it directly.")
        if not x:
            continue
        if eligible and listed and p is not pages[0] and pages[0].parsed:
            record(
                10,
                "No incoming internal links were found in this sample. Verify across the site."
                if not inbound.get(final)
                else "",
            )
        if eligible and depths.get(final, 0) > 0:
            depth = depths[final]
            record(
                11,
                f"Shortest path found from the homepage took {depth} clicks." if depth > 3 else "",
            )
        if eligible and len(x.text) > 300 and sum(map(len, duplicates.values())) > 1:
            same = sorted(duplicates[x.text] - {final})
            record(
                7,
                f"Same page text as {same[0]}, with no shared preferred URL."
                if same and final < same[0]
                else "",
            )
        if final.startswith("https://"):
            for kind, src in x.resources:
                resource = absolute(absolute(final, x.base), src)
                if resource.startswith("http://"):
                    record(14, f"An HTTPS page references an insecure {kind}: {resource}")
                    break
        issue = ""
        if x.schema_errors:
            issue = "Structured data contains invalid JSON or a malformed type."
        elif x.breadcrumbs and "BreadcrumbList" not in x.types:
            issue = "Breadcrumbs found. Check for existing BreadcrumbList markup."
        elif (
            "article" in x.tags
            and "time" in x.tags
            and not x.types.intersection({"Article", "BlogPosting", "NewsArticle"})
            and len(x.text) > 500
            and final != pages[0].final_url
        ):
            issue = "Possible dated article without article JSON-LD. Verify page type."
        record(15, issue)
        desktop = p.lab.get("desktop")
        mobile = p.lab.get("mobile")
        if desktop and not desktop.get("blocked"):
            length = len(desktop["text"])
            failure = (desktop["errors"] and length < 100) or (
                len(x.text) > 400 and length < len(x.text) * 0.4
            )
            record(
                6,
                "Little content after scripts ran in replay. Verify on the live page."
                if failure
                else "",
            )
        if "width=device-width" not in x.viewport.replace(" ", "").lower():
            record(
                13,
                "Mobile viewport sizing is missing or nonstandard. Verify the layout on a phone.",
            )
        elif mobile and not mobile.get("blocked"):
            issue = ""
            if mobile["cover"] or mobile["overflow"] > 5:
                issue = "Mobile replay showed covered content or horizontal scrolling."
            elif (
                desktop
                and not desktop.get("blocked")
                and len(desktop["text"]) > 400
                and len(mobile["text"]) < len(desktop["text"]) * 0.65
            ):
                issue = "The mobile view showed substantially less text than desktop."
            record(13, issue)
        for label, (value, source, limit) in vitals(p).items():
            measured.add(label)
            unit = "" if label == "CLS" else " ms"
            record(
                12,
                f"{label} was {value:.3g}{unit} ({source}), above {limit}{unit}."
                if value > limit
                else "",
            )
    rows = []
    for c in CHECKS:
        n = int(c.id[-3:])
        size = len(samples[n])
        issues = observations[n]
        reason = "" if size else REASONS.get(n, "No applicable page could be checked.")
        if n == 12 and size:
            reason = (
                "Measured in the sample: "
                + ", ".join(sorted(measured))
                + ". Lab results are estimates."
            )
        rows.append(
            dict(
                id=c.id,
                name=c.name,
                category=c.category,
                sampled=size,
                observations=issues,
                status="review" if issues else "sampled" if size else "unavailable",
                reason=reason,
            )
        )
    return rows
