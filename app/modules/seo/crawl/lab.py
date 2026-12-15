"""Bounded same-origin replay. Browser traffic never bypasses SafeFetcher."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

from playwright.async_api import Browser, Route, WebSocketRoute, async_playwright

from app.core.config import Settings
from app.core.exceptions import AppError
from app.modules.seo.crawl.discovery import CrawledPage
from app.modules.seo.crawl.fetcher import FetchResult, SafeFetcher

logger = logging.getLogger(__name__)

OBSERVE = """()=>{
window.__audit={};
try{
 const observer=new PerformanceObserver(list=>{
   for(const e of list.getEntries()){
     if(!e.hadRecentInput)window.__audit.cls+=e.value;
   }
 });
 observer.observe({type:'layout-shift',buffered:true});
 window.__audit.cls=0;
}catch{}
}"""
SNAPSHOT = """()=>{
const all=s=>Array.from(document.querySelectorAll(s)).slice(0,200);
const cover=all('dialog[open],[aria-modal=true],[role=dialog]').some(el=>{
 const r=el.getBoundingClientRect();
 return r.top<innerHeight/2&&r.width*r.height>innerWidth*innerHeight*.6});
return {text:(document.body?.innerText||'').replace(/\\s+/g,' ').slice(0,50000),
cover,overflow:document.documentElement.scrollWidth-innerWidth,timing:window.__audit};
}"""


async def snapshot(
    browser: Browser, p: CrawledPage, assets: dict[str, FetchResult], mobile: bool
) -> dict[str, Any]:
    assert p.response and p.final_url
    context = await browser.new_context(
        viewport={"width": 390 if mobile else 1366, "height": 844 if mobile else 768},
        is_mobile=mobile,
        service_workers="block",
        accept_downloads=False,
        offline=True,
    )
    blocked: set[str] = set()
    errors: list[str] = []

    async def route(r: Route) -> None:
        req = r.request
        url = urldefrag(req.url)[0]
        resource = (
            p.response
            if url == p.final_url and req.resource_type == "document"
            else assets.get(url)
        )
        if req.method != "GET" or resource is None or resource.status_code != 200:
            blocked.add(req.resource_type)
            await r.abort()
            return
        headers = {"content-type": resource.content_type}
        if resource.headers.get("content-security-policy"):
            headers["content-security-policy"] = resource.headers["content-security-policy"]
        await r.fulfill(body=resource.body, headers=headers)

    async def reject(ws: WebSocketRoute) -> None:
        await ws.close()

    try:
        await context.route("**/*", route)
        await context.route_web_socket("**/*", reject)
        page = await context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        await page.add_init_script("(" + OBSERVE + ")()")
        await page.goto(p.final_url, wait_until="domcontentloaded", timeout=5500)
        await page.wait_for_timeout(450)
        snap: dict[str, Any] = await page.evaluate(SNAPSHOT)
        snap.update(errors=errors[:10], blocked=sorted(blocked))
        return snap
    finally:
        await context.close()


async def replay(pages: list[CrawledPage], assets: dict[str, FetchResult]) -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            chromium_sandbox=True,
            args=["--host-resolver-rules=MAP * ~NOTFOUND", "--disable-background-networking"],
        )
        try:
            for p in pages:
                for kind in ("desktop", "mobile"):
                    try:
                        async with asyncio.timeout(10):
                            p.lab[kind] = await snapshot(browser, p, assets, kind == "mobile")
                    except Exception as exc:
                        logger.warning("Browser sample unavailable: %s", type(exc).__name__)
        finally:
            await browser.close()


async def measure(pages: list[CrawledPage], fetcher: SafeFetcher, settings: Settings) -> None:
    if not settings.seo_browser_enabled or settings.app_env == "test":
        return
    html = [p for p in pages if p.response and p.parsed and p.final_url]
    assets: dict[str, FetchResult] = {}
    attempted: set[str] = set()
    for p in html:
        assert p.parsed and p.final_url
        for kind, src in sorted(p.parsed.resources[:150], key=lambda item: item[0] == "img"):
            if kind not in {"script", "style", "img"}:
                continue
            try:
                url = urldefrag(urljoin(urljoin(p.final_url, p.parsed.base), src))[0]
                if urlsplit(url)[:2] != urlsplit(p.final_url)[:2] or len(url) > 2048:
                    continue
                if p.robots and not p.robots.can_fetch("InkwellAudit", url):
                    continue
                if url not in attempted and len(attempted) < settings.seo_asset_limit:
                    attempted.add(url)
                    a = await fetcher.get(url)
                    if a.status_code == 200 and "html" not in a.content_type.lower():
                        assets[url] = a
            except (ValueError, OSError, AppError):
                continue
    if html:
        try:
            await asyncio.to_thread(lambda: asyncio.run(replay(html, assets)))
        except Exception as exc:
            logger.warning("Chromium unavailable: %s", type(exc).__name__)
