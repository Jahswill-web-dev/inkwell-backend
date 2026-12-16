import json
from typing import Any

import pytest

from app.core.config import Settings
from app.infrastructure.ai.contracts import AIInvalidOutput
from app.infrastructure.ai.service import AIService
from app.modules.growth.agent import analyze
from app.modules.growth.tools.pages import on_page, pages_from, relations
from app.modules.growth.tools.search import queries, trends
from app.modules.seo.crawl.discovery import CrawledPage
from app.modules.seo.crawl.parser import parse_html

ROOT = "https://example.com/"


def sample() -> list[CrawledPage]:
    return [
        CrawledPage(
            ROOT,
            status_code=200,
            parsed=parse_html(
                b'<title>Home</title><p>Marketing automation guide</p><img src="/photo.jpg">'
            ),
        ),
        CrawledPage(
            ROOT + "guide",
            status_code=200,
            parsed=parse_html(
                b"<title>Marketing automation</title>"
                b'<script type="application/ld+json">{bad}</script>'
            ),
        ),
        CrawledPage(
            ROOT + "private",
            status_code=200,
            parsed=parse_html(b'<meta name="robots" content="noindex">'),
        ),
    ]


def test_page_evidence() -> None:
    pages = pages_from(sample())
    assert len(pages) == 2
    assert {s.topic for p in pages.values() for s in on_page(p)} == {
        "on_page",
        "image",
        "structured_data",
    }
    link = relations(pages)[0]
    assert link.pages == [ROOT, ROOT + "guide"]
    pages[ROOT].links.add(ROOT + "guide")
    assert not relations(pages)


def test_truncated_google_rows_are_not_zero() -> None:
    pages = pages_from(sample())
    row = dict(
        page=ROOT, clicks=20, impressions=200, position=10, query="marketing automation pricing"
    )
    before = dict(start="a", end="b", rows=[row])
    after = dict(start="c", end="d", rows=[{**row, "clicks": 10}])
    assert trends(after, before, pages)[0].topic == "decline"
    assert not trends({**after, "rows": []}, before, pages)
    signals = queries({**after, "rows": [row, {**row, "page": ROOT + "guide"}]}, pages)
    assert {s.topic for s in signals} == {"missing_answer", "overlap"}


@pytest.mark.asyncio
async def test_empty_and_unknown_ids(settings: Settings) -> None:
    class Fake:
        model = "mock"

        def __init__(self) -> None:
            self.ids: list[str] = []

        async def generate(self, **kwargs: Any) -> str:
            return json.dumps({"inspect": self.ids})

    fake = Fake()
    settings.ai_enabled_tasks = ["seo_growth"]
    settings.ai_provider_overrides = {"seo_growth": "fake"}
    service = AIService(settings, {"fake": fake})
    assert (await analyze(service, pages_from(sample()), []))["recommendations"] == []
    fake.ids = ["invented"]
    with pytest.raises(AIInvalidOutput):
        await analyze(service, pages_from(sample()), [])


@pytest.mark.asyncio
async def test_growth_search_tools(settings: Settings) -> None:
    from uuid import uuid4

    import httpx
    from pydantic import SecretStr

    from app.modules.growth.schemas import Options
    from app.modules.growth.tools.search import console, market
    from app.modules.websites.models import Website

    site = Website(id=uuid4(), origin=ROOT.rstrip("/"), hostname="example.com")
    settings.seo_gsc_tokens = {str(site.id): SecretStr("mock")}
    settings.dataforseo_login = SecretStr("mock")
    settings.dataforseo_password = SecretStr("mock")
    pages = pages_from(sample())
    periods = []

    def handler(req: httpx.Request) -> httpx.Response:
        data = json.loads(req.content)
        if req.url.host == "www.googleapis.com":
            if data["dimensions"] == ["page"]:
                periods.append(data["startDate"])
                keys = [ROOT]
            else:
                keys = ["marketing automation pricing", ROOT]
            return httpx.Response(
                200,
                json={
                    "rows": [
                        dict(
                            keys=keys,
                            clicks=20 if len(periods) == 2 else 5,
                            impressions=300,
                            position=10,
                            ctr=0.1,
                        )
                    ]
                },
            )
        assert req.url.host == "api.dataforseo.com"
        items: list[dict[str, Any]]
        if "keyword_ideas" in req.url.path:
            items = [
                {
                    "keyword": "automation software comparison",
                    "keyword_info": {"search_volume": 320},
                }
            ]
        else:
            items = [
                {
                    "type": "organic",
                    "rank_group": 1,
                    "title": "Tools",
                    "url": "https://example.org/",
                }
            ]
        return httpx.Response(
            200,
            json={
                "status_code": 20000,
                "tasks": [{"status_code": 20000, "result": [{"items": items}]}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        signals, data, warnings = await console(client, settings, site, None, pages)
        assert data and not warnings
        assert len(set(periods)) == 2
        assert {r.topic for r in signals} == {"missing_answer", "decline"}
        from app.modules.growth.tools.discovery import discover

        seed, _ = discover(pages, data)
        assert seed and seed.keyword == "marketing automation pricing"
        ideas, notes = await market(client, settings, Options(auto_research=True), pages, seed)
        assert not notes
        assert ideas[0].topic == "commercial_page"
        assert "320" in ideas[0].observation and "Tools" in ideas[0].observation


def test_automatic_topics_and_existing_comparisons() -> None:
    from app.modules.growth.tools.discovery import discover

    pages = pages_from(sample())
    data = {
        "start": "2026-01-01",
        "end": "2026-01-28",
        "rows": [
            {"page": ROOT, "query": "marketing automation", "impressions": 500, "clicks": 55},
            {"page": ROOT, "query": "Inkwell vs Surfer SEO", "impressions": 60, "clicks": 3},
            {"page": ROOT, "query": "Inkwell alternatives", "impressions": 10, "clicks": 2},
        ],
    }
    seed, leads = discover(pages, data)
    assert seed and seed.keyword == "Inkwell vs Surfer SEO"
    assert len(leads) == 2 and "60 impressions" in leads[0].observation
    pages[ROOT + "guide"].html.title = "Surfer SEO versus Inkwell"
    seed, leads = discover(pages, data)
    assert seed and seed.keyword == "Inkwell alternatives"
    assert len(leads) == 1


def test_topics_from_content_without_search_console() -> None:
    from app.modules.growth.tools.discovery import discover

    page = CrawledPage(
        ROOT,
        status_code=200,
        parsed=parse_html(
            b"<title>Inkwell</title><h1>SEO automation</h1><h2>Slack integration</h2>"
            b"<h2>SEO for agencies</h2><h2>Technical SEO consulting</h2>"
        ),
    )
    seed, leads = discover(pages_from([page]), None)
    assert seed and seed.keyword == "Slack integration"
    assert len(leads) == 3
    page.parsed = parse_html(b"<title>Home</title><h1>Sign in</h1>")
    assert discover(pages_from([page]), None) == (None, [])


@pytest.mark.asyncio
async def test_auto_research_pipeline(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import AsyncMock, MagicMock
    from uuid import uuid4

    from app.modules.growth import runner
    from app.modules.growth.schemas import Options
    from app.modules.growth.tools import search
    from app.modules.websites.models import Website

    site = Website(id=uuid4(), origin=ROOT.rstrip("/"), hostname="example.com")
    page = sample()[0]

    async def crawl(*args: Any, **kwargs: Any) -> Any:
        yield page

    query = "Inkwell vs Surfer SEO"
    data = dict(start="a", end="b", rows=[dict(page=ROOT, query=query, impressions=90, clicks=5)])
    research = AsyncMock(
        return_value={
            "ideas": [{"keyword": query, "volume": 200}],
            "organic": [{"title": "Comparison guide"}],
        }
    )
    reserve = AsyncMock()
    analyze = AsyncMock(return_value={})
    monkeypatch.setattr(runner, "crawl_website", crawl)
    monkeypatch.setattr(runner, "console", AsyncMock(return_value=([], data, [])))
    monkeypatch.setattr(runner, "reserve_research", reserve)
    monkeypatch.setattr(search, "research", research)
    monkeypatch.setattr(runner, "analyze", analyze)

    async def run(options: Options) -> dict[str, Any]:
        return await runner.investigate(
            MagicMock(), settings, site, options, MagicMock(), MagicMock()
        )

    await run(Options(use_search_console=True))
    assert analyze.call_args.args[2][0].topic == "commercial_page"
    reserve.assert_not_called()
    report = await run(Options(use_search_console=True, auto_research=True))
    reserve.assert_awaited_once()
    research.assert_awaited_once()
    assert research.call_args.args[2] == query == report["research"]["keyword"]
    signals = analyze.call_args.args[2]
    assert len(signals) == 1
    assert all(
        term in signals[0].observation for term in ("90 impressions", "200", "Comparison guide")
    )
    page.parsed = parse_html(b"<title>Home</title>")
    skipped = await run(Options(auto_research=True))
    assert skipped["research"] is None and skipped["notes"]
    reserve.assert_awaited_once()
    research.assert_awaited_once()
