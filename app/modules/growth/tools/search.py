"""Measured Google performance and explicitly requested market research."""

import asyncio
from collections import defaultdict
from typing import Any

import httpx

from app.core.config import Settings
from app.modules.growth.schemas import Options, Signal
from app.modules.growth.tools.discovery import Seed, clean, covered, intent, terms
from app.modules.growth.tools.pages import Page, words
from app.modules.seo.models import SearchConnection
from app.modules.seo.search_providers import analytics, research, search_access
from app.modules.websites.models import Website

type Data = dict[str, Any]


def trends(current: Data, previous: Data, pages: dict[str, Page]) -> list[Signal]:
    before = {r["page"]: r for r in previous["rows"]}
    signals = []
    for r in current["rows"]:
        url = r["page"]
        old = before.get(url)
        # Top results are truncated. An absent row does not establish zero clicks.
        if url not in pages or not old or old["clicks"] < 5 or r["clicks"] > old["clicks"] * 0.8:
            continue
        signals.append(
            Signal(
                topic="decline",
                pages=[url],
                source="Search Console",
                observation=(
                    f"Clicks fell from {old['clicks']} to {r['clicks']}. "
                    f"Impressions went from {old['impressions']} to {r['impressions']}. "
                    f"Compare {previous['start']} to {previous['end']} "
                    f"with {current['start']} to {current['end']}."
                ),
            )
        )
    return signals


def queries(data: Data, pages: dict[str, Page]) -> list[Signal]:
    grouped: dict[str, list[str]] = defaultdict(list)
    signals = []
    for r in sorted(data["rows"], key=lambda x: x["impressions"], reverse=True):
        url = r["page"]
        if url not in pages:
            continue
        q = r["query"][:150]
        grouped[q].append(url)
        h = pages[url].html
        missing = words(q) - words(h.text)
        metrics = (
            f"Query '{q}' had {r['impressions']} impressions, "
            f"{r['clicks']} clicks and average position {r['position']:.1f} "
            f"({data['start']} to {data['end']})."
        )
        if missing:
            signals.append(
                Signal(
                    topic="missing_answer",
                    pages=[url],
                    source="Search Console and HTML",
                    observation=metrics
                    + " Terms absent from extracted text: "
                    + ", ".join(sorted(missing)[:5])
                    + ". Verify whether the intent is answered.",
                )
            )
        elif words(q) - words(h.title or ""):
            signals.append(
                Signal(
                    topic="on_page",
                    pages=[url],
                    source="Search Console and HTML",
                    observation=metrics + " Some query terms are absent from the title.",
                )
            )
    for q, urls in grouped.items():
        if len(set(urls)) > 1:
            signals.append(
                Signal(
                    topic="overlap",
                    pages=list(dict.fromkeys(urls))[:2],
                    source="Search Console",
                    observation=(
                        f"Both pages appeared for '{q}' "
                        f"from {data['start']} to {data['end']}. Verify intent."
                    ),
                )
            )
    return signals


async def console(
    client: httpx.AsyncClient,
    s: Settings,
    site: Website,
    conn: SearchConnection | None,
    pages: dict[str, Page],
) -> tuple[list[Signal], Data | None, list[str]]:
    prop, access = await search_access(client, s, site, conn)
    data, current, previous = await asyncio.gather(
        analytics(client, site, prop, access),
        analytics(client, site, prop, access, pages_only=True),
        analytics(client, site, prop, access, pages_only=True, previous=True),
        return_exceptions=True,
    )
    signals = []
    notes = []
    if isinstance(current, dict) and isinstance(previous, dict):
        signals.extend(trends(current, previous, pages))
    else:
        notes.append("Search Console page trends were unavailable.")
    if isinstance(data, dict):
        signals.extend(queries(data, pages))
        return signals, data, notes
    notes.append("Search Console queries were unavailable.")
    return signals, None, notes


async def market(
    client: httpx.AsyncClient, s: Settings, options: Options, pages: dict[str, Page], seed: Seed
) -> tuple[list[Signal], list[str]]:
    data = await research(client, s, seed.keyword, options.location, options.language)
    notes = []
    if data["ideas"] is None:
        notes.append("Keyword ideas were unavailable.")
    if data["organic"] is None:
        notes.append("Organic results were unavailable.")
    results = [r["title"][:90] for r in (data["organic"] or [])[:3]]
    ideas = sorted(data["ideas"] or [], key=lambda i: i["volume"] or 0, reverse=True)
    signals = []
    # Attach the seed SERP to the existing lead even if no related ideas were returned.
    if seed.lead and results:
        seed.lead.observation += " Top organic results for this query: " + ", ".join(results)
        seed.lead.source += " and DataForSEO"
    seen = set()
    for item in ideas:
        phrase = clean(item["keyword"])
        if not phrase or covered(phrase, pages):
            continue
        kind = intent(phrase)
        key = (kind, frozenset(terms(phrase)))
        if key in seen:
            continue
        if not terms(phrase) & terms(seed.keyword):
            continue
        seen.add(key)
        volume = item["volume"] if item["volume"] is not None else "unknown"
        if seed.lead and kind == intent(seed.keyword) and terms(phrase) == terms(seed.keyword):
            seed.lead.observation += (
                f" Estimated monthly searches for '{phrase}': {volume} "
                f"(market {options.location}, {options.language})."
            )
            if "DataForSEO" not in seed.lead.source:
                seed.lead.source += " and DataForSEO"
            continue
        signals.append(
            Signal(
                topic="commercial_page",
                pages=[seed.page],
                source="DataForSEO and website crawl",
                observation=(
                    f"Possible {kind or 'commercial'} page for '{phrase}'. "
                    f"Estimated monthly searches: {volume} (market {options.location}, "
                    f"{options.language}). No matching dedicated page in the sample. "
                    f"Top results for '{seed.keyword}': "
                    + (", ".join(results) or "unavailable")
                    + "."
                ),
            )
        )
    signals.sort(key=lambda s: s.observation.startswith("Possible commercial"))
    return signals, notes
