from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from app.modules.seo.crawl.discovery import CrawledPage


@dataclass(frozen=True)
class FindingDraft:
    rule_id: str
    severity: str
    url: str
    message: str
    evidence: dict[str, str | int | None]


def check_page(page: CrawledPage) -> list[FindingDraft]:
    url = page.final_url or page.requested_url
    if page.error:
        return [
            FindingDraft(
                "page_unchecked", "info", url, "Page could not be checked", {"reason": page.error}
            )
        ]
    if page.status_code is None:
        return []
    findings: list[FindingDraft] = []
    if page.status_code >= 400:
        findings.append(
            FindingDraft(
                "http_error",
                "high",
                url,
                "Page returns an HTTP error",
                {"status_code": page.status_code, "linked_from": page.discovered_from},
            )
        )
        return findings
    if page.redirect_count:
        findings.append(
            FindingDraft(
                "redirect",
                "info",
                page.requested_url,
                "URL redirects",
                {"final_url": page.final_url, "hops": page.redirect_count},
            )
        )
    if page.parsed is None:
        return findings
    parsed = page.parsed
    if not parsed.title:
        findings.append(
            FindingDraft("missing_title", "medium", url, "Page has no title", {"observed": None})
        )
    if not parsed.description:
        findings.append(
            FindingDraft(
                "missing_description",
                "low",
                url,
                "Page has no meta description",
                {"observed": None},
            )
        )
    if parsed.h1_count == 0:
        findings.append(
            FindingDraft("missing_h1", "low", url, "Page has no H1 heading", {"count": 0})
        )
    if parsed.robots_directive and "noindex" in [
        item.strip().lower() for item in parsed.robots_directive.split(",")
    ]:
        findings.append(
            FindingDraft(
                "noindex",
                "info",
                url,
                "Page declares noindex; confirm this is intentional",
                {"directive": parsed.robots_directive},
            )
        )
    if parsed.canonical:
        target = urljoin(url, parsed.canonical)
        if target != url:
            severity = "medium" if urlsplit(target).hostname != urlsplit(url).hostname else "info"
            findings.append(
                FindingDraft(
                    "canonical_target",
                    severity,
                    url,
                    "Page declares a different canonical URL; confirm this is intended",
                    {"canonical": target},
                )
            )
    if page.discovered_from and page.discovered_from.endswith(".xml") and page.redirect_count:
        findings.append(
            FindingDraft(
                "sitemap_redirect",
                "medium",
                page.requested_url,
                "Sitemap URL redirects",
                {"final_url": page.final_url},
            )
        )
    return findings


def check_duplicates(pages: list[CrawledPage]) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    for field in ("title", "description"):
        seen: dict[str, str] = {}
        for page in pages:
            if page.parsed is None:
                continue
            value = getattr(page.parsed, field)
            if not value:
                continue
            first = seen.get(value)
            if first is None:
                seen[value] = page.final_url or page.requested_url
            elif first != (page.final_url or page.requested_url):
                findings.append(
                    FindingDraft(
                        f"duplicate_{field}",
                        "low",
                        page.final_url or page.requested_url,
                        f"Page shares its {field} with another page",
                        {"value": value, "other_url": first},
                    )
                )
    return findings
