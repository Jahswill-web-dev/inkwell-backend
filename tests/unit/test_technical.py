from __future__ import annotations

import json
from urllib.robotparser import RobotFileParser

from app.modules.seo.ai_review import audit_prompt, build_audit_input
from app.modules.seo.crawl.discovery import CrawledPage
from app.modules.seo.crawl.fetcher import FetchResult
from app.modules.seo.crawl.parser import parse_html
from app.modules.seo.essentials import evaluate as essentials
from app.modules.seo.technical import Data, evaluate


def page(html: str, path: str = "/") -> CrawledPage:
    url = "https://example.com" + path
    response = FetchResult(
        url,
        url,
        200,
        "text/html",
        html.encode(),
        0,
        headers={"x-robots-tag": "index"},
        ttfb_ms=1200,
    )
    return CrawledPage(url, url, 200, parsed=parse_html(response.body), response=response)


def test_evidence_and_unavailable() -> None:
    p = page("""<html lang="en"><title>Home</title><meta name="robots" content="noindex">
    <article><h2>Headline</h2>Keep this body private</article>
    <a href="/old">Old</a><script type="application/ld+json">[</script>
    <link rel="alternate" hreflang="en-UK" href="https://example.com/old">
    <img alt="Example" src="http://example.com/banner.jpg"><script src="/js/app.js"></script>""")
    p.robots = RobotFileParser()
    p.robots.parse(["User-agent: Googlebot", "Disallow: /js/"])
    old = page("Redirect", "/old")
    old.final_url = "https://example.com/new"
    old.redirect_count = 1
    assert p.parsed and p.parsed.anchors == [("/old", "Old")]
    assert p.parsed.headings == [("h2", "Headline")]
    assert p.parsed.images[0]["alt"] == "Example"
    report = evaluate([p, old], [], None)
    assert len(report["checks"]) == 80
    assert "TEC-054" not in p.checks  # Homepage article cards are not necessarily articles.
    assert {2, 7, 14, 62, 65, 71, 72, 77} <= {int(c[-3:]) for c in p.checks}
    assert not p.evaluated.intersection({16, 24, 26, 35, 75, 79})
    prompt = audit_prompt()
    data, _, _ = build_audit_input(essentials([p, old]), prompt, 10)
    assert "Keep this body private" not in data
    assert "ESS-015" in {c["check_id"] for c in json.loads(data)["candidates"]}


def test_history_and_regions() -> None:
    p = page("same body")
    records: list[Data] = []
    for region in ("eu", "eu", "us", "us"):
        report = evaluate([p], records, region)
        records.insert(0, report["snapshots"])
    assert {"TEC-026", "TEC-035", "TEC-079"} <= p.checks.keys()
    assert "TEC-075" not in p.checks
    records[0][p.requested_url]["final"] = "https://example.com/de/"
    evaluate([p], records, "eu")
    assert "TEC-075" in p.checks


def test_missing_browser_assets_are_inconclusive() -> None:
    p = page("plain")
    p.lab = {"desktop": {"blocked": ["script"]}, "mobile": {"blocked": []}}
    rows = evaluate([p], [], None)["checks"]
    assert rows[42]["status"] == "unavailable"


def test_sitemap_and_duplicate_content() -> None:
    html = "<h1>Title</h1>" + ("same text " * 30)
    a = page(html)
    b = page(html, "/?view=all")
    a.sitemap = {"entries": {a.requested_url: "invalid"}, "files": ["sitemap.xml"]}
    evaluate([a, b], [], None)
    assert "TEC-017" not in a.checks
    assert {"TEC-003", "TEC-008", "TEC-012", "TEC-019"} <= a.checks.keys()


def test_google_measurements_and_schema() -> None:
    p = page("""<article>Article</article>
    <script type="application/ld+json">{"@graph":[{"@type":"Article","headline":"Other"}]}
    </script>""")
    p.lab.update(
        index={"verdict": "NEUTRAL"},
        field={"interaction_to_next_paint": 340},
        lighthouse={"font-display-insight": {"score": 0, "title": "Font display"}},
    )
    evaluate([p], [], None)
    assert {"TEC-016", "TEC-024", "TEC-033", "TEC-060"} <= p.checks.keys()
    assert "TEC-054" not in p.checks
