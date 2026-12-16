from app.modules.seo.crawl.discovery import CrawledPage
from app.modules.seo.crawl.parser import ParsedPage
from app.modules.seo.essentials import evaluate

ROOT = "https://example.com/"


def test_only_fifteen_essentials_with_real_anchor_paths() -> None:
    pages = [
        CrawledPage(
            ROOT + slug,
            status_code=200,
            parsed=ParsedPage(
                links=[f"/{n + 1}"] if n < 4 else [],
                text="same " * 100,
                viewport="width=device-width",
            ),
        )
        for n, slug in enumerate(["", "1", "2", "3", "4", "orphan"])
    ]
    for page in pages:
        page.sitemap = {
            "files": ["map"],
            "entries": {p.requested_url: None for p in pages},
            "complete": True,
        }
    root = pages[0]
    assert root.parsed
    root.parsed.links.append("/missing")
    root.parsed.resources = [("script", "http://example.com/script")]
    root.parsed.breadcrumbs = True
    root.lab = {
        "field": {"largest_contentful_paint": 3200},
        "desktop": {"text": "", "errors": ["error"]},
        "mobile": {"cover": True, "overflow": 0, "text": ""},
    }
    pages.extend(
        [
            CrawledPage(ROOT + "missing", status_code=404),
            CrawledPage(ROOT + "down", status_code=503),
            CrawledPage(ROOT + "blocked", error="Disallowed by robots.txt"),
            CrawledPage(ROOT + "loop", error="Redirect loop"),
            CrawledPage(
                ROOT + "private",
                status_code=200,
                parsed=ParsedPage(robots_directive="noindex", canonical="/missing"),
                sitemap={"files": ["map"], "entries": {ROOT + "private": None}},
            ),
        ]
    )
    rows = evaluate(pages)
    assert [r["id"] for r in rows] == [f"ESS-{i:03}" for i in range(1, 16)]
    assert [r["name"] for r in rows if r["status"] != "review"] == []
    assert [o["url"] for o in rows[9]["observations"]] == [ROOT + "orphan"]
    assert [o["url"] for o in rows[10]["observations"]] == [ROOT + "4"]
    root.parsed.links.extend(["/4", "/orphan"])
    assert all(r["status"] == "sampled" for r in evaluate(pages)[9:11])


def test_no_evidence_is_not_a_pass() -> None:
    assert all(row["status"] == "unavailable" and row["reason"] for row in evaluate([]))
