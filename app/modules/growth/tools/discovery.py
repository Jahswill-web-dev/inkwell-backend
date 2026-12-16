"""Choose one market research topic and surface commercial intent without paid calls."""

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlsplit

from app.modules.growth.schemas import Signal
from app.modules.growth.tools.pages import Page

INTENTS = {
    "comparison": r"\b(vs|versus|comparisons?|compare|vergleich|gegenüber)\b",
    "alternative": r"\b(alternatives?|alternativen|replacements?)\b",
    "integration": r"\b(integrations?|integrates? with|connectors?|integrationen|anbindung)\b",
    "service": r"\b(services?|consulting|agency|consultants?|beratung|agentur|dienstleistungen?)\b",
    "use case": r"\b(use cases?|for|für|anwendungsfälle)\b",
}
GENERIC = set(
    (
        "home welcome login contact about blog news sign up get started free trial pricing page "
        "features terms policy privacy cookies read more learn "
        "us our your we and the a an of in with to "
        "start here now how what best for für und der die das mit von über sie ein eine "
        "vs versus comparison comparisons compare alternatives alternative "
        "integration integrations "
        "service services use case cases"
    ).split()
)


@dataclass(frozen=True)
class Seed:
    keyword: str
    reason: str
    page: str
    lead: Signal | None = None


def intent(phrase: str) -> str | None:
    return next(
        (kind for kind, pattern in INTENTS.items() if re.search(pattern, phrase, re.I)), None
    )


def terms(phrase: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", phrase.casefold())) - GENERIC


def clean(value: str) -> str | None:
    value = " ".join(value.split()).strip(" -:|")
    # Send only short public topic phrases to paid research, never raw page text or URLs.
    if not 3 <= len(value) <= 80 or not 1 <= len(value.split()) <= 9:
        return None
    if not re.fullmatch(r"[\w &+'\u2019.,-]+", value) or re.search(
        r"\d{6}|www\.|https?", value, re.I
    ):
        return None
    if re.search(
        r"\b(login|password|sign in|contact us|privacy|cookie|reset|unsubscribe)\b", value, re.I
    ):
        return None
    if not any(len(t) >= 2 and t.isalpha() for t in terms(value)):
        return None
    return value


def covered(phrase: str, pages: dict[str, Page]) -> bool:
    """Check individual page titles, H1s and paths; a passing mention is not a landing page."""
    target = terms(phrase)
    kind = intent(phrase)
    if not target:
        return True
    for p in pages.values():
        labels = [
            p.html.title or "",
            unquote(urlsplit(p.url).path).replace("-", " ").replace("/", " "),
        ]
        labels.extend(text for tag, text in p.html.headings if tag == "h1")
        for label in labels:
            if target <= terms(label) and (not kind or intent(label) == kind):
                return True
    return False


def discover(
    pages: dict[str, Page], data: dict[str, Any] | None
) -> tuple[Seed | None, list[Signal]]:
    choices: list[tuple[int, float, Seed]] = []
    leads: dict[tuple[str, frozenset[str]], Signal] = {}

    def consider(
        value: str, url: str, source: str, reason: str, weight: int, count: float = 0
    ) -> None:
        phrase = clean(value)
        if not phrase:
            return
        kind = intent(phrase)
        gap = bool(kind and not covered(phrase, pages))
        lead = None
        if gap and kind:
            key = (kind, frozenset(terms(phrase)))
            lead = leads.setdefault(
                key,
                Signal(
                    topic="commercial_page",
                    pages=[url],
                    source=source,
                    observation=(
                        f"Possible {kind} page for '{phrase}'. {reason} "
                        "Check for an existing page outside the sample."
                    ),
                ),
            )
        choices.append((weight + (5 if gap else 0), count, Seed(phrase, reason, url, lead)))

    if data:
        for r in sorted(data["rows"], key=lambda x: x["impressions"], reverse=True):
            if r["page"] not in pages or r["impressions"] <= 0:
                continue
            consider(
                r["query"],
                r["page"],
                "Search Console and website crawl",
                f"Search Console recorded {r['impressions']} impressions and {r['clicks']} clicks "
                f"from {data['start']} to {data['end']}.",
                4,
                r["impressions"],
            )
    for url, p in pages.items():
        h = p.html
        for tag, text in [("title", h.title or ""), *h.headings[:20]]:
            for part in re.split(r"\s+[|\u2013\u2014-]\s+|[:|]", text)[:3]:
                if tag not in ("h1", "title") and not intent(part):
                    continue
                label = "page title" if tag == "title" else tag.upper() + " heading"
                consider(
                    part,
                    url,
                    "Website crawl",
                    f"Found in the {label} on the site.",
                    3 if tag == "h1" else 2 if tag == "title" else 1,
                )
        for sentence in re.split(r"[.!?;\n]", (h.description or "") + ". " + h.text[:5000])[:50]:
            if intent(sentence) and len(sentence.split()) <= 6:
                consider(sentence, url, "Website crawl", "Mentioned in the page copy.", 0)
    seed = max(choices, key=lambda item: item[:2])[2] if choices else None
    return seed, list(leads.values())[:12]
