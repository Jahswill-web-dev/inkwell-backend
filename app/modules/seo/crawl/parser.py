from __future__ import annotations

import json
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any


@dataclass
class ParsedPage:
    title: str | None = None
    description: str | None = None
    canonical: str | None = None
    robots_directive: str | None = None
    h1_count: int = 0
    links: list[str] = field(default_factory=list)
    anchors: list[tuple[str, str]] = field(default_factory=list)
    headings: list[tuple[str, str]] = field(default_factory=list)
    text: str = ""
    images: list[dict[str, str]] = field(default_factory=list)
    resources: list[tuple[str, str]] = field(default_factory=list)
    alternates: list[tuple[str, str]] = field(default_factory=list)
    schema: list[dict[str, Any]] = field(default_factory=list)
    schema_errors: int = 0
    robots: list[str] = field(default_factory=list)
    types: set[str] = field(default_factory=set)
    tags: set[str] = field(default_factory=set)
    viewport: str = ""
    lang: str = ""
    base: str = ""
    video_count: int = 0
    breadcrumbs: bool = False
    locale_selector: bool = False
    has_pagination: bool = False
    non_link_nav: int = 0


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.page = ParsedPage()
        self.parts: list[str] = []
        self.capture: dict[str, list[str]] = {}
        self.skip = ""
        self.ld: list[str] | None = None
        self.href = ""
        self.nav = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.skip:
            return
        a = {k: (v or "").strip() for k, v in attrs}
        p = self.page
        p.tags.add(tag)
        href = a.get("href", "")
        rel = a.get("rel", "").lower().split()
        src = a.get("src", "")
        if tag == "html":
            p.lang = a.get("lang", "")
        if tag == "base" and not p.base:
            p.base = href
        if tag == "nav":
            self.nav = True
            p.breadcrumbs |= "breadcrumb" in (a.get("aria-label", "") + a.get("class", "")).lower()
        if tag == "select" and any(w in str(a).lower() for w in ("locale", "language", "country")):
            p.locale_selector = True
        if self.nav and tag in ("a", "button") and not href and "onclick" in a:
            p.non_link_nav += 1
        if tag in ("a", "link") and "next" in rel and href:
            p.has_pagination = True
        if tag == "a" and href:
            p.links.append(href)
            self.href = href
            self.capture[tag] = []
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "title"):
            self.capture[tag] = []
            if tag == "h1":
                p.h1_count += 1
        if tag == "meta":
            name = a.get("name", "").lower()
            value = a.get("content", "")
            if name == "description" and p.description is None:
                p.description = value
            if name in ("robots", "googlebot"):
                p.robots.append(value)
                p.robots_directive = ", ".join(p.robots)[:500]
            if name == "viewport":
                p.viewport = value
            if a.get("property") == "og:type":
                p.tags.add("og:" + value.lower())
        if tag == "link":
            if "canonical" in rel and p.canonical is None:
                p.canonical = href[:2048]
            if "alternate" in rel and "hreflang" in a:
                p.alternates.append((a["hreflang"].lower(), href))
            if "stylesheet" in rel and href:
                p.resources.append(("style", href))
        if tag == "img":
            p.images.append(
                {
                    k: a[k]
                    for k in (
                        "src",
                        "srcset",
                        "sizes",
                        "data-src",
                        "loading",
                        "alt",
                        "width",
                        "height",
                        "fetchpriority",
                    )
                    if k in a
                }
            )
        if tag == "video":
            p.video_count += 1
        if tag in ("img", "script", "video", "audio", "source", "iframe") and src:
            p.resources.append((tag, src))
        for kind in (a.get("itemtype", "") + " " + a.get("typeof", "")).split():
            p.types.add(kind.rsplit("/", 1)[-1])
        if tag in ("script", "style", "template", "noscript"):
            self.skip = tag
            if tag == "script" and a.get("type", "").lower().split(";")[0] == "application/ld+json":
                self.ld = []

    def handle_data(self, data: str) -> None:
        if self.ld is not None:
            self.ld.append(data)
        if self.skip:
            return
        for parts in self.capture.values():
            parts.append(data)
        if "title" not in self.capture:
            self.parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self.skip:
            if tag == self.skip:
                self.skip = ""
                if self.ld is not None:
                    try:
                        obj = json.loads("".join(self.ld))
                        if not isinstance(obj, (dict, list)):
                            raise ValueError
                        self.nodes(obj)
                    except (ValueError, RecursionError):
                        self.page.schema_errors += 1
                    self.ld = None
            return
        if tag == "nav":
            self.nav = False
        if tag not in self.capture:
            return
        value = " ".join(" ".join(self.capture.pop(tag)).split())
        if tag == "a":
            self.page.anchors.append((self.href, value))
        elif tag == "title":
            self.page.title = value or None
        else:
            self.page.headings.append((tag, value))

    def nodes(self, node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                self.nodes(child)
        if isinstance(node, dict):
            if "@type" in node:
                self.page.schema.append(node)
                types = node["@type"]
                for kind in types if isinstance(types, list) else [types]:
                    if isinstance(kind, str):
                        self.page.types.add(kind.rsplit("/", 1)[-1])
                    else:
                        self.page.schema_errors += 1
            for child in node.values():
                self.nodes(child)


def parse_html(body: bytes) -> ParsedPage:
    parser = _PageParser()
    parser.feed(body.decode("utf-8", errors="replace").replace("\x00", ""))
    parser.close()
    parser.page.text = " ".join(" ".join(parser.parts).split())
    return parser.page
