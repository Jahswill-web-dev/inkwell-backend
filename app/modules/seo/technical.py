"""Evaluate observable conditions. A missing measurement is never a clean result."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

import pycountry

from app.modules.seo.crawl.discovery import CrawledPage
from app.prompts.loader import catalogue

type Data = dict[str, Any]
type Page = CrawledPage


def absolute(base: str, href: str) -> str:
    try:
        return urldefrag(urljoin(base, href))[0]
    except ValueError:
        return ""


def check(p: Page, n: int, problem: bool = False, message: str = "") -> None:
    p.evaluated.add(n)
    if problem and message:
        p.checks.setdefault(f"TEC-{n:03}", message.replace("\x00", "")[:350])


def digest(text: str) -> str:
    return sha256(text.encode("utf8", errors="replace")).hexdigest()


def canonical(p: Page) -> str:
    return (
        absolute(p.final_url or p.requested_url, p.parsed.canonical)
        if p.parsed and p.parsed.canonical
        else ""
    )


def noindex(p: Page) -> bool:
    meta = (p.parsed.robots_directive or "") if p.parsed else ""
    header = p.response.headers.get("x-robots-tag", "") if p.response else ""
    return bool(re.search(r"\b(noindex|none)\b", f"{meta} {header}", re.I))


def valid_language(code: str) -> bool:
    if code == "x-default":
        return True
    parts = code.split("-")
    if len(parts[0]) != 2 or not pycountry.languages.get(alpha_2=parts.pop(0)):
        return False
    if parts and len(parts[0]) == 4:
        if not pycountry.scripts.get(alpha_4=parts.pop(0).title()):
            return False
    return not parts or (
        len(parts) == 1
        and len(parts[0]) == 2
        and bool(pycountry.countries.get(alpha_2=parts[0].upper()))
    )


def markup(p: Page, entities: dict[str, str]) -> None:
    x = p.parsed
    assert x
    path = urlsplit(p.final_url or p.requested_url).path.lower()
    text = x.text.lower()
    types = x.types
    hints = [
        (51, "Organization", path == "/" and "contact" in text and "about" in text),
        (52, "WebSite", path == "/" and bool(x.title)),
        (53, "BreadcrumbList", x.breadcrumbs),
        (
            54,
            "Article",
            "og:article" in x.tags or ("article" in x.tags and path != "/" and "time" in x.tags),
        ),
        (55, "Product", "og:product" in x.tags or ("add to cart" in text and "/product" in path)),
        (
            56,
            "SoftwareApplication",
            bool(re.search(r"\b(download|install) (the |our )?(app|software)\b", text)),
        ),
        (
            57,
            "LocalBusiness",
            "address" in x.tags and ("opening hours" in text or "business hours" in text),
        ),
        (58, "VideoObject", x.video_count > 0 and ("/watch" in path or "/video" in path)),
    ]
    for n, kind, applicable in hints:
        if applicable:
            present = (
                kind in types
                or (n == 54 and bool(types & {"BlogPosting", "NewsArticle"}))
                or (n == 51 and "LocalBusiness" in types)
            )
            check(
                p,
                n,
                not present,
                f"Initial HTML suggests {kind} may apply. No matching "
                f"type detected. Verify visible details and rendered markup.",
            )
    check(
        p,
        62,
        x.schema_errors > 0,
        f"{x.schema_errors} malformed JSON-LD blocks or type declarations.",
    )
    for node in x.schema:
        kind = str(node.get("@type", ""))
        required = {
            "Product": "name",
            "Article": "headline",
            "NewsArticle": "headline",
            "BlogPosting": "headline",
            "VideoObject": "thumbnailUrl",
            "Organization": "name",
            "BreadcrumbList": "itemListElement",
            "SoftwareApplication": "name",
            "LocalBusiness": "address",
            "WebSite": "name",
        }
        if kind in required:
            check(
                p,
                59,
                not node.get(required[kind]),
                f"Review missing {required[kind]} on {kind} markup.",
            )
        if (
            kind in ("Article", "NewsArticle", "BlogPosting", "Product", "SoftwareApplication")
            and text
        ):
            label = node.get("headline") or node.get("name")
            if isinstance(label, str) and label:
                check(
                    p,
                    60,
                    " ".join(label.lower().split()) not in text,
                    f"{kind} name or headline does not appear "
                    f"verbatim in extracted text. Verify parity.",
                )
        identity = node.get("@id")
        name = node.get("name")
        if isinstance(identity, str) and identity and isinstance(name, str):
            key = (
                absolute(p.final_url or p.requested_url, identity)
                + "#"
                + identity.partition("#")[2]
            )
            check(
                p,
                61,
                entities.setdefault(key, name) != name,
                "The same structured entity identifier has "
                "different names. Verify locale and identity.",
            )
        if "url" in node and not isinstance(node["url"], (str, dict, list)):
            check(p, 62, True, "Unexpected JSON-LD URL value type.")


def languages(p: Page, by: dict[str, Page]) -> None:
    x = p.parsed
    assert x
    url = p.final_url or p.requested_url
    localized = [
        u
        for u, q in by.items()
        if q.parsed
        and q.parsed.lang
        and x.lang
        and q.parsed.lang != x.lang
        and re.sub(r"^/[a-z]{2}(-[a-z]{2})?/", "/", urlsplit(u).path)
        == re.sub(r"^/[a-z]{2}(-[a-z]{2})?/", "/", urlsplit(url).path)
    ]
    if localized or x.alternates:
        check(
            p,
            69,
            not x.alternates,
            "Similar localized paths detected. Verify equivalence "
            "and whether alternate annotations exist elsewhere.",
        )
        check(
            p,
            74,
            canonical(p) in localized,
            "Canonical points to another observed language version.",
        )
    if x.locale_selector:
        check(
            p,
            73,
            bool(x.alternates) and "x-default" not in dict(x.alternates),
            "Language selector with alternates but no "
            "x-default. Consider a fallback if appropriate.",
        )
    for code, href in x.alternates:
        check(p, 72, not valid_language(code), f"Review unsupported hreflang value {code}.")
        target = absolute(url, href)
        if not href or not href.lower().startswith(("http://", "https://")):
            check(p, 71, True, "Alternate URL is empty or relative.")
        q = by.get(target)
        if q and not q.error:
            check(
                p,
                71,
                bool(
                    q.redirect_count
                    or q.status_code != 200
                    or noindex(q)
                    or (canonical(q) and canonical(q) != target)
                ),
                f"Review nonpreferred or unavailable alternate {target}",
            )
            if q.parsed and q is not p:
                check(
                    p,
                    70,
                    not any(absolute(target, h) == url for _, h in q.parsed.alternates),
                    f"No reciprocal HTML alternate from "
                    f"{target}. Verify sitemap/header equivalents.",
                )


def rendering(p: Page) -> None:
    x = p.parsed
    assert x
    d = p.lab.get("desktop")
    m = p.lab.get("mobile")
    if not d or not m:
        return
    complete = not (
        {"script", "stylesheet", "xhr", "fetch", "document"} & set(d["blocked"] + m["blocked"])
    )
    if not complete:
        # Keep independent observations without claiming a complete rendering comparison.
        if d.get("nav"):
            check(p, 6, True, "Non-link click handlers detected in partially replayed navigation.")
        if d.get("links"):
            check(
                p,
                48,
                any("#/" in u or "#!" in u for u in d["links"]),
                "Observed fragment navigation in the partial replay. Verify crawlable URLs.",
            )
        if d.get("unused_js", 0) > 0:
            check(
                p,
                28,
                d["unused_js"] > 100000,
                f"Partial replay left {d['unused_js']} script characters unused. Verify live.",
            )
        if d.get("unused_css", 0) > 0:
            check(
                p,
                29,
                d["unused_css"] > 20000,
                f"Partial replay left {d['unused_css']} CSS characters unused. Verify live.",
            )
        if d.get("meta") and m.get("meta"):
            check(p, 64, m["meta"] != d["meta"], "Metadata differs in partial replay. Verify live.")
        return
    t = d["text"]
    check(
        p,
        6,
        d["nav"] > 0,
        "Rendered navigation contains click handlers without href. Verify crawlable destinations.",
    )
    check(
        p,
        43,
        len(t) > 400 and len(x.text) < 100,
        "Substantial body text appears only after JavaScript runs in replay.",
    )
    check(
        p,
        44,
        len(x.text) > 400 and len(t) < len(x.text) * 0.4,
        "Much less visible text after rendering. Verify critical content.",
    )
    check(
        p,
        45,
        d["meta"][0] != canonical(p)
        or (d["meta"][1] or d["meta"][2]) != (x.robots_directive or ""),
        "Rendered canonical or robots metadata differs from initial HTML.",
    )
    check(
        p,
        46,
        d["after_length"] > len(t) + 400,
        "Substantial additional text appeared after scrolling. "
        "Verify availability without interaction.",
    )
    check(
        p,
        47,
        len(d["after_links"]) > len(d["links"]) + 4 and not x.has_pagination,
        "Additional links appeared after scrolling without a detected next-page link.",
    )
    check(
        p,
        48,
        any("#/" in u or "#!" in u for u in d["links"]),
        "Navigation includes hash routes. Verify distinct page URLs.",
    )
    check(
        p,
        49,
        bool(d["errors"]) and len(t) < 100,
        "Replay encountered script errors with very little visible text.",
    )
    check(
        p,
        50,
        any("hydrat" in e.lower() for e in d["errors"]),
        "Hydration exception during replay. Confirm on the live page.",
    )
    check(
        p,
        42,
        d["after_media"] > d["media"],
        "Media elements appeared only after scrolling in replay.",
    )
    check(
        p,
        63,
        len(t) > 400 and len(m["text"]) < len(t) * 0.65,
        "Mobile replay shows substantially less text than desktop.",
    )
    check(
        p,
        64,
        m["meta"] != d["meta"],
        "Canonical, indexing or JSON-LD differs between mobile and desktop replay.",
    )
    check(p, 67, m["cover"], "A large dialog covers the first mobile viewport.")
    check(
        p,
        68,
        m["overflow"] > 5,
        f"Mobile replay has {m['overflow']} pixels of horizontal overflow.",
    )
    check(
        p,
        28,
        d["unused_js"] > 100000,
        f"About {d['unused_js']} JavaScript characters were unused during initial replay.",
    )
    check(
        p,
        29,
        d["unused_css"] > 20000,
        f"About {d['unused_css']} CSS characters were unused during initial replay.",
    )
    if d["interaction"] > 0:
        check(
            p,
            24,
            d["interaction"] > 200,
            "Slow keyboard interaction in replay. Verify using field INP.",
        )
    if "image" not in m["blocked"]:
        check(
            p,
            25,
            m["timing"]["cls"] > 0.1,
            "Layout movement above 0.1 in mobile replay. Verify with field data.",
        )
    for img in m["images"]:
        if not img["loaded"] or img["width"] <= 0:
            continue
        large = img["natural"] > img["width"] * 2
        check(
            p,
            37,
            large and not img["responsive"],
            f"Large mobile image without responsive candidates: {img['url']}",
        )
        check(
            p,
            38,
            not img["reserved"] and "IMG" in m["timing"]["shifts"],
            "Unreserved image dimensions and image movement "
            "detected. Confirm the shifting element.",
        )
        check(
            p,
            39,
            img["top"] > 2 * m["height"] and not img["lazy"],
            f"Offscreen image loaded eagerly: {img['url']}",
        )
        check(
            p,
            40,
            img["lazy"] and img["url"] == m["timing"]["lcpUrl"],
            "The replay LCP image is lazy loaded.",
        )
        asset = p.lab["assets"].get(img["url"])
        if asset:
            check(
                p,
                41,
                large and asset.transfer_bytes > 100000,
                f"Image over twice its display width transfers "
                f"{asset.transfer_bytes} bytes: {img['url']}",
            )
            check(
                p,
                66,
                large and asset.transfer_bytes > 250000,
                "Oversized mobile image transfers more than 250 KB.",
            )


def performance(p: Page, history: list[Data], snapshot: Data) -> None:
    response = p.response
    if not response:
        return
    url = p.final_url or p.requested_url
    assets = p.lab.get("assets", {})
    for resource, a in [(url, response), *assets.items()]:
        if "text/" in a.content_type or "javascript" in a.content_type:
            check(
                p,
                31,
                len(a.body) > 10240
                and a.headers.get("content-encoding", "identity") in ("identity", ""),
                f"Over 10 KB served uncompressed when gzip was offered: {resource}",
            )
        if resource != url:
            cache = a.headers.get("cache-control", "").lower()
            match = re.search(r"max-age=(\d+)", cache)
            if (
                re.search(r"[.-][a-f0-9]{8,}[.-]", resource)
                and "private" not in cache
                and "no-store" not in cache
            ):
                check(
                    p,
                    30,
                    not match or int(match[1]) < 86400,
                    f"Review the short or absent explicit "
                    f"cache lifetime for fingerprinted asset {resource}",
                )
        if a.content_type.startswith("image/"):
            check(
                p,
                36,
                a.transfer_bytes > 100000
                and a.content_type.startswith(("image/jpeg", "image/png")),
                f"Compare modern formats for {a.transfer_bytes} "
                f"byte {a.content_type} image: {resource}",
            )
    if history:
        check(
            p,
            79,
            history[0].get("hash") == snapshot["hash"]
            and not response.headers.get("etag")
            and not response.headers.get("last-modified")
            and "no-store" not in response.headers.get("cache-control", ""),
            "Same response body as a prior crawl without ETag "
            "or Last-Modified. Review conditional requests.",
        )
        if snapshot["ttfb"] and history[0].get("ttfb"):
            check(
                p,
                26,
                min(history[0]["ttfb"], snapshot["ttfb"]) > 800,
                "Two consecutive sampled requests took over 800 "
                "ms to return headers, including connection setup.",
            )
        regions: dict[str, list[int]] = defaultdict(list)
        for previous in [snapshot, *history]:
            if previous.get("region") and previous.get("ttfb"):
                regions[previous["region"]].append(previous["ttfb"])
        if len(regions) > 1:
            if all(len(v) >= 2 for v in regions.values()):
                check(
                    p,
                    35,
                    any(min(v) > 800 for v in regions.values()),
                    "Repeated slow header responses in regional samples. Evaluate edge delivery.",
                )
            check(
                p,
                75,
                any(
                    old.get("region")
                    and old["region"] != snapshot["region"]
                    and old.get("final") != url
                    for old in history
                ),
                "Final destination differs across regional samples. "
                "Verify geographic redirects against deployment changes.",
            )
    for key, n, limit in [
        ("largest_contentful_paint", 23, 2500),
        ("interaction_to_next_paint", 24, 200),
        ("cumulative_layout_shift", 25, 0.1),
    ]:
        value = p.lab.get("field", {}).get(key)
        if value is not None:
            check(p, n, value > limit, f"CrUX URL-level {key} p75 is {value} (time values in ms).")
    audits = p.lab.get("lighthouse", {})
    for n, ids in {
        23: ["lcp-breakdown-insight", "largest-contentful-paint"],
        25: ["layout-shifts", "cls-culprits-insight"],
        27: ["render-blocking-insight", "render-blocking-resources"],
        28: ["unused-javascript"],
        29: ["unused-css-rules"],
        30: ["cache-insight", "uses-long-cache-ttl"],
        31: ["uses-text-compression"],
        32: ["third-party-summary", "third-parties-insight"],
        33: ["font-display-insight", "font-display"],
        34: ["lcp-discovery-insight", "prioritize-lcp-image"],
        36: ["modern-image-formats"],
        38: ["unsized-images"],
        39: ["offscreen-images"],
        41: ["image-delivery-insight", "uses-responsive-images"],
        66: ["total-byte-weight"],
    }.items():
        for key in ids:
            audit = audits.get(key, {})
            score = audit.get("score")
            if isinstance(score, (float, int)):
                check(
                    p,
                    n,
                    score < 0.9,
                    f"PageSpeed mobile {key}: "
                    f"{audit.get('displayValue') or audit.get('title')} (score {score}).",
                )


def evaluate(pages: list[Page], previous: list[Data], region: str | None) -> Data:
    by = {p.requested_url: p for p in pages if not p.error}
    groups: dict[str, list[Page]] = defaultdict(list)
    snapshots: Data = {}
    entities: dict[str, str] = {}
    for p in by.values():
        if p.parsed and len(p.parsed.text) > 100:
            groups[digest(p.parsed.text)].append(p)
    for url, p in by.items():
        final = p.final_url or url
        r = p.response
        x = p.parsed
        sm = p.sitemap
        entries = sm.get("entries", {})
        history = [old[url] for old in previous if url in old]
        snapshot = snapshots[url] = {
            "ttfb": r.ttfb_ms if r else None,
            "hash": sha256(r.body).hexdigest() if r else None,
            "content": digest(x.text) if x else None,
            "lastmod": entries.get(url),
            "region": region,
            "final": final,
        }
        if p.status_code:
            check(p, 80, p.status_code >= 400, f"HTTP {p.status_code} returned by {final}")
            check(
                p,
                1,
                p.redirect_count > 1 and p.status_code == 200,
                f"{p.redirect_count} redirect hops to {final}",
            )
        if r and r.redirect_path:
            check(
                p,
                78,
                p.redirect_count > 1 and urlsplit(url).scheme != urlsplit(final).scheme,
                f"{p.redirect_count} redirects with a protocol change.",
            )
        if sm.get("files") and sm.get("complete") and x and canonical(p) == url and not noindex(p):
            check(p, 18)
        if sm.get("files"):
            if url in entries:
                check(
                    p,
                    17,
                    bool(p.redirect_count or noindex(p) or p.status_code != 200),
                    "Sitemap lists a redirect, HTTP error or noindex URL.",
                )
                check(
                    p,
                    9,
                    bool(canonical(p) and canonical(p) != final),
                    "Sitemap URL declares a different canonical.",
                )
                date = entries[url]
                if date:
                    try:
                        dt = datetime.fromisoformat(date)
                        invalid = dt.date() > datetime.now(UTC).date() or (
                            len(date) > 10 and dt.tzinfo is None
                        )
                    except ValueError:
                        invalid = True
                    check(
                        p,
                        19,
                        invalid
                        or bool(
                            history
                            and history[0].get("lastmod") == date
                            and history[0].get("content") != snapshot["content"]
                        ),
                        "Review invalid, future or unchanged "
                        "lastmod against actual significant page changes.",
                    )
            elif (
                sm.get("complete")
                and x
                and not p.redirect_count
                and not noindex(p)
                and canonical(p) == url
            ):
                check(
                    p,
                    18,
                    True,
                    "Self-canonical page missing from the "
                    "discovered sitemap set. Verify intended coverage.",
                )
            check(
                p,
                20,
                len(sm["files"]) == 1 and len(entries) > 10000,
                "Consider segmenting the large sitemap to monitor separate collections.",
            )
            if sm.get("advertised") or "submitted" in sm:
                check(
                    p,
                    21,
                    not sm.get("advertised")
                    and not set(sm["files"]).intersection(sm.get("submitted", [])),
                    "No robots sitemap advertisement or matching Search Console submission found.",
                )
        if not x:
            continue
        if x.non_link_nav:
            check(
                p,
                6,
                True,
                "Initial navigation has click handlers without an href. Verify rendering.",
            )
        target = by.get(canonical(p))
        if target is p:
            check(p, 10)
            check(p, 11)
        if target and target is not p:
            check(
                p,
                10,
                bool(canonical(target) and canonical(target) != target.requested_url),
                "Canonical points to a page declaring another canonical.",
            )
            check(
                p,
                11,
                bool(target.redirect_count or noindex(target) or target.status_code != 200),
                f"Canonical target {canonical(p)}: "
                + (
                    "HTTP error"
                    if target.status_code and target.status_code >= 400
                    else "redirect or noindex. Verify intent."
                ),
            )
        same = [
            q
            for q in groups.get(snapshot["content"], [])
            if q is not p and not q.redirect_count and not p.redirect_count
        ]
        if len(x.text) > 100 and not p.redirect_count and len(groups) > 0:
            if urlsplit(url).query:
                check(p, 3)
            if any(
                other != url
                and urlsplit(other).path.lower().rstrip("/")
                == urlsplit(url).path.lower().rstrip("/")
                for other in by
            ):
                check(p, 4)
        if len(x.text) > 100 and not p.redirect_count:
            check(
                p,
                12,
                bool(same and not canonical(p)),
                "Another observed URL has identical extracted "
                "text. Verify equivalence before consolidation.",
            )
            if same:
                check(
                    p,
                    8,
                    not canonical(p),
                    "Matching text on URL variants with no "
                    "declared canonical. Verify which version to prefer.",
                )
                for other in same:
                    a, b = urlsplit(url), urlsplit(other.requested_url)
                    check(
                        p,
                        3,
                        a.path == b.path and a.query != b.query,
                        f"Query variants have matching text: {other.requested_url}",
                    )
                    check(
                        p,
                        4,
                        a.path != b.path
                        and a.path.lower().rstrip("/") == b.path.lower().rstrip("/"),
                        f"Case or slash variants share text: {other.requested_url}",
                    )
        paths: dict[str, set[str]] = defaultdict(set)
        base = absolute(final, x.base)
        for href in x.links[:500]:
            dest = absolute(base, href)
            if not dest:
                continue
            u = urlsplit(dest)
            if u.hostname != urlsplit(url).hostname:
                continue
            if u.query:
                paths[u.path].add(u.query)
            q = by.get(dest)
            if q:
                check(
                    p,
                    2,
                    bool(q.redirect_count and q.status_code == 200),
                    f"Internal href {dest} redirects to {q.final_url}.",
                )
            if u.scheme == "http":
                secure = by.get("https:" + dest[5:])
                if (secure and secure.status_code == 200) or (
                    q
                    and q.final_url
                    and q.final_url.startswith("https://")
                    and q.status_code == 200
                ):
                    check(p, 76, True, f"HTTP link with observed HTTPS equivalent: {dest}")
        check(
            p,
            5,
            any(len(v) > 20 for v in paths.values()),
            "Over 20 different query variants linked for one path. Review potential crawl traps.",
        )
        if re.search(r"/(search|account|cart|checkout|filter)(/|$)", urlsplit(url).path):
            check(
                p,
                13,
                not noindex(p),
                "Utility URL without detected noindex. "
                "Review whether it has independent search value.",
            )
        header = r.headers.get("x-robots-tag", "") if r else ""
        tokens = set(
            re.findall(
                r"\b(?:noindex|index|follow|nofollow)\b",
                (header + " " + (x.robots_directive or "")).lower(),
            )
        )
        check(
            p,
            14,
            {"index", "noindex"} <= tokens or {"follow", "nofollow"} <= tokens,
            "Conflicting robots tokens detected. Verify applicable user agents.",
        )
        check(
            p,
            15,
            len(x.text) < 500
            and bool(
                re.search(
                    r"\b(404|page not found|page does not exist)\b",
                    ((x.title or "") + " " + x.text).lower(),
                )
            ),
            "HTTP 200 with a short error-like page. Confirm possible soft 404.",
        )
        index = p.lab.get("index")
        if index and not noindex(p) and canonical(p) in ("", url):
            check(
                p,
                16,
                index.get("verdict") in ("FAIL", "NEUTRAL")
                or index.get("googleCanonical", url) != url,
                f"Google inspection: {index.get('coverageState')}, selected "
                f"canonical: {index.get('googleCanonical')}. Verify intended indexing.",
            )
        if (x.video_count or len(x.images) > 10) and sm.get("files"):
            check(
                p,
                22,
                url not in sm.get("media", set())
                and any("data-src" in img and not img.get("src") for img in x.images),
                "Deferred media without detected media sitemap entries. Verify discoverability.",
            )
        check(
            p,
            65,
            "width=device-width" not in x.viewport.replace(" ", "").lower(),
            "Missing or nonstandard mobile viewport. Verify responsive sizing.",
        )
        for kind, src in x.resources[:500]:
            resource = absolute(base, src)
            if final.startswith("https://"):
                check(
                    p,
                    77,
                    resource.startswith("http://"),
                    f"HTTP {kind} reference on HTTPS page: {resource}",
                )
            if (
                p.robots
                and kind in ("script", "style")
                and urlsplit(resource)[:2] == urlsplit(final)[:2]
            ):
                check(
                    p,
                    7,
                    not p.robots.can_fetch("Googlebot", resource),
                    f"Robots parser suggests Googlebot restriction on "
                    f"{kind}: {resource}. Verify against Google's parser.",
                )
        markup(p, entities)
        languages(p, by)
        performance(p, history, snapshot)
        rendering(p)
    blocked = sorted(
        {
            kind
            for p in pages
            for device in ("mobile", "desktop")
            for kind in p.lab.get(device, {}).get("blocked", [])
        }
    )
    rows = []
    for c in catalogue("seo.technical_audit"):
        n = int(c.id[-3:])
        sample = sum(n in p.evaluated for p in pages)
        issues = [
            {"url": p.requested_url, "detail": p.checks[c.id]} for p in pages if c.id in p.checks
        ]
        rows.append(
            dict(
                id=c.id,
                name=c.name,
                category=c.category,
                sampled=sample,
                status="review" if issues else "sampled" if sample else "unavailable",
                reason=""
                if sample
                else (
                    "Incomplete browser replay. Missing resource types: " + ", ".join(blocked)
                    if blocked and n in BROWSER_CHECKS
                    else REASONS.get(
                        n,
                        "No applicable sample or missing evidence: "
                        + ", ".join(c.required_capabilities).replace("_", " "),
                    )
                ),
                observations=issues,
            )
        )
    return {"checks": rows, "snapshots": snapshots}


BROWSER_CHECKS = {6, 25, 28, 29, *range(37, 51), 63, 64, 66, 67, 68}
REASONS = {
    16: "Requires Search Console access and URL inspection data for this website.",
    21: "Requires sitemap discovery or a successful Search Console submission lookup.",
    23: "Requires CrUX URL data or a PageSpeed mobile run.",
    24: "Requires a measured interaction or CrUX INP data.",
    26: "Requires multiple successful timed audits of this URL.",
    35: "Requires repeated measurements from workers in at least two regions.",
    75: "Requires separate regional crawl samples of the same URL.",
    79: "Requires an earlier successful response for comparison.",
    **{n: "Requires a PageSpeed run with this diagnostic." for n in (27, 32, 33, 34)},
    **{n: "Requires a usable browser replay and applicable resources." for n in BROWSER_CHECKS},
}
