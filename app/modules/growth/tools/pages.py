import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.modules.growth.schemas import Signal
from app.modules.seo.crawl.discovery import CrawledPage
from app.modules.seo.crawl.parser import ParsedPage
from app.modules.seo.technical import absolute, noindex


@dataclass
class Page:
    url: str
    html: ParsedPage
    links: set[str]

    def read(self) -> dict[str, object]:
        h = self.html
        return {
            "url": self.url,
            "title": (h.title or "")[:160],
            "description": (h.description or "")[:300],
            "headings": [text[:100] for _, text in h.headings[:10]],
            "excerpt": h.text[:1200],
            "schema": sorted(h.types)[:10],
        }


def pages_from(crawl: list[CrawledPage]) -> dict[str, Page]:
    pages = {}
    aliases = {p.requested_url: p.final_url or p.requested_url for p in crawl}
    for p in crawl:
        h = p.parsed
        if not h or p.status_code != 200 or noindex(p):
            continue
        url = aliases[p.requested_url]
        base = absolute(url, h.base)
        links = {absolute(base, href) for href in h.links}
        pages[url] = Page(url, h, {aliases.get(u, u) for u in links})
    return pages


def on_page(p: Page) -> list[Signal]:
    h = p.html

    def signal(text: str) -> Signal:
        return Signal(topic="on_page", pages=[p.url], source="Page HTML", observation=text)

    missing = [
        name
        for name, value in [
            ("title", h.title),
            ("meta description", h.description),
            ("main heading", h.h1_count),
        ]
        if not value
    ]
    signals = [
        signal("Missing " + ", ".join(missing) + ".")
        if missing
        else signal(
            f"Title: {h.title and h.title[:130]}. Main heading: "
            + next((text[:130] for tag, text in h.headings if tag == "h1"), "unavailable")
        )
    ]
    for img in h.images:
        if "alt" not in img and img.get("src"):
            try:
                src = urlsplit(img["src"])
                if src.scheme not in ("", "http", "https"):
                    continue
                path = src.path[:140]
            except ValueError:
                continue
            if path and not path.startswith("data:"):
                signals.append(
                    Signal(
                        topic="image",
                        pages=[p.url],
                        source="Image HTML",
                        observation=f"Image {path} has no alt attribute.",
                    )
                )
                break
    hint = ""
    if h.schema_errors:
        hint = "Malformed JSON-LD detected."
    elif h.breadcrumbs and "BreadcrumbList" not in h.types:
        hint = "Breadcrumb navigation detected without BreadcrumbList JSON-LD."
    elif (
        "article" in h.tags
        and "time" in h.tags
        and not h.types.intersection({"BlogPosting", "Article", "NewsArticle"})
    ):
        hint = "Dated article elements found without article JSON-LD. Confirm page type."
    if hint:
        signals.append(
            Signal(topic="structured_data", pages=[p.url], source="Page markup", observation=hint)
        )
    return signals


def words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]{4,}", text.lower())) - set(
        "that this from with your have more what when which about into will page home".split()
    )


def relations(pages: dict[str, Page]) -> list[Signal]:
    signals = []
    terms = {url: words(p.html.text[:30000]) for url, p in pages.items()}
    for url, p in pages.items():
        best: tuple[float, str, str] | None = None
        for other, target in pages.items():
            if url == other:
                continue
            a, b = terms[url], terms[other]
            similarity = len(a & b) / max(1, len(a | b))
            if min(len(a), len(b)) >= 30 and similarity >= 0.65:
                if url < other:
                    signals.append(
                        Signal(
                            topic="overlap",
                            pages=[url, other],
                            source="Text comparison",
                            observation=f"Pages share {similarity:.0%} of terms. Verify intent.",
                        )
                    )
                continue
            if other in p.links:
                continue
            title = words(target.html.title or "") - words(p.html.title or "")
            shared = title & a
            if len(shared) >= 2:
                score = len(shared) / len(title)
                if best is None or score > best[0]:
                    best = (score, other, ", ".join(sorted(shared)[:5]))
        if best:
            signals.append(
                Signal(
                    topic="internal_link",
                    pages=[url, best[1]],
                    source="Internal links",
                    observation=f"No link to page two. Shared words: {best[2]}.",
                )
            )
    return signals
