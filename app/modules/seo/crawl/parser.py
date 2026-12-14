from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser


@dataclass
class ParsedPage:
    title: str | None = None
    description: str | None = None
    canonical: str | None = None
    robots_directive: str | None = None
    h1_count: int = 0
    links: list[str] = field(default_factory=list)


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.page = ParsedPage()
        self.in_title = False
        self.title_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value for key, value in attrs}
        if tag == "title":
            self.in_title = True
        elif tag == "h1":
            self.page.h1_count += 1
        elif tag == "meta":
            name = (values.get("name") or "").lower()
            if name == "description" and self.page.description is None:
                self.page.description = (values.get("content") or "").strip()
            elif name in {"robots", "googlebot"} and self.page.robots_directive is None:
                self.page.robots_directive = (values.get("content") or "").strip()
        elif tag == "link" and "canonical" in (values.get("rel") or "").lower().split():
            if self.page.canonical is None:
                self.page.canonical = values.get("href")
        elif tag == "a" and values.get("href"):
            self.page.links.append(values["href"] or "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)


def parse_html(body: bytes) -> ParsedPage:
    parser = _PageParser()
    parser.feed(body.decode("utf-8", errors="replace"))
    parser.page.title = " ".join("".join(parser.title_parts).split()) or None
    return parser.page
