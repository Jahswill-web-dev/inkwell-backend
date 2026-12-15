"""Optional evidence sources scoped by the Inkwell website ID."""

import asyncio
from uuid import UUID

import httpx

from app.core.config import Settings
from app.modules.seo.crawl.discovery import CrawledPage


async def google_evidence(
    pages: list[CrawledPage], settings: Settings, site_id: UUID, origin: str
) -> None:
    token = settings.seo_gsc_tokens.get(str(site_id))
    if not (token or settings.seo_crux_key or settings.seo_pagespeed_key):
        return
    gate = asyncio.Semaphore(3)
    prop = settings.seo_gsc_properties.get(str(site_id), origin + "/")
    headers = {"Authorization": f"Bearer {token.get_secret_value()}"} if token else {}
    async with httpx.AsyncClient(trust_env=False, timeout=25) as client:

        async def sample(p: CrawledPage) -> None:
            async with gate:
                url = p.final_url or p.requested_url
                if token:
                    try:
                        response = await client.post(
                            "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect",
                            headers=headers,
                            json={"inspectionUrl": url, "siteUrl": prop},
                        )
                        if response.is_success:
                            p.lab["index"] = response.json()["inspectionResult"][
                                "indexStatusResult"
                            ]
                    except (httpx.HTTPError, ValueError, TypeError, KeyError):
                        pass
                if settings.seo_crux_key:
                    try:
                        response = await client.post(
                            "https://chromeuxreport.googleapis.com/v1/records:queryRecord",
                            headers={"X-Goog-Api-Key": settings.seo_crux_key.get_secret_value()},
                            json={
                                "url": url,
                                "metrics": [
                                    "largest_contentful_paint",
                                    "interaction_to_next_paint",
                                    "cumulative_layout_shift",
                                ],
                            },
                        )
                        if response.is_success:
                            p.lab["field"] = {
                                k: float(v["percentiles"]["p75"])
                                for k, v in response.json()["record"]["metrics"].items()
                                if "p75" in v.get("percentiles", {})
                            }
                    except (httpx.HTTPError, ValueError, TypeError, KeyError):
                        pass
                if settings.seo_pagespeed_key and not p.lab.get("field"):
                    try:
                        response = await client.get(
                            "https://www.googleapis.com/pagespeedonline/v5/runPagespeed",
                            headers={
                                "X-Goog-Api-Key": settings.seo_pagespeed_key.get_secret_value()
                            },
                            params={"url": url, "strategy": "mobile"},
                        )
                        if response.is_success:
                            p.lab["lighthouse"] = response.json()["lighthouseResult"]["audits"]
                    except (httpx.HTTPError, ValueError, TypeError, KeyError):
                        pass

        await asyncio.gather(*(sample(p) for p in pages if p.parsed))
