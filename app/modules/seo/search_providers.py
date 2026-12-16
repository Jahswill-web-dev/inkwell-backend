"""Read-only search tools. No scheduled requests or automatic paid retries."""

import asyncio
import base64
import hashlib
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
from app.modules.seo.models import ResearchUsage, SearchConnection
from app.modules.websites.models import Website

type Data = dict[str, Any]
GOOGLE = "https://www.googleapis.com/webmasters/v3/sites"
SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
DFS = "https://api.dataforseo.com/v3/"


def problem(message: str, status: int = 502) -> AppError:
    return AppError(status_code=status, code="search_integration", message=message)


def oauth_ready(s: Settings) -> bool:
    return bool(
        s.google_client_id and s.google_client_secret and s.seo_token_key and s.google_redirect_uri
    )


def research_ready(s: Settings) -> bool:
    return bool(s.dataforseo_login and s.dataforseo_password and s.dataforseo_daily_limit)


def cipher(s: Settings) -> Fernet:
    if not oauth_ready(s) or not s.seo_token_key:
        raise problem("Google sign-in is not configured.", 503)
    try:
        return Fernet(s.seo_token_key.get_secret_value())
    except ValueError as exc:
        raise problem("The Google encryption key needs configuration.", 503) from exc


def authorize(s: Settings, owner: str) -> str:
    verifier = secrets.token_urlsafe(48)
    state = cipher(s).encrypt(json.dumps([owner, verifier]).encode()).decode()
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
        {
            "client_id": s.google_client_id,
            "redirect_uri": s.google_redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "state": state,
            "access_type": "offline",
            "prompt": "consent",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )


async def google(client: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> Data:
    response = await client.request(method, url, **kwargs)
    if response.status_code in {400, 401, 403}:
        raise problem("Check Search Console access and reconnect Google.", 409)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise problem("Google returned an unexpected response.")
    return data


async def token(client: httpx.AsyncClient, s: Settings, **fields: str) -> Data:
    if not s.google_client_secret:
        raise problem("Google sign-in is not configured.", 503)
    return await google(
        client,
        "POST",
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": s.google_client_id,
            "client_secret": s.google_client_secret.get_secret_value(),
            **fields,
        },
    )


async def connect(
    client: httpx.AsyncClient, s: Settings, site: Website, owner: str, state: str, code: str
) -> SearchConnection:
    box = cipher(s)
    try:
        expected, verifier = json.loads(box.decrypt(state.encode(), ttl=600))
        if expected != owner:
            raise InvalidToken
    except (InvalidToken, ValueError, TypeError) as exc:
        raise problem(
            "Google sign-in expired or did not match this site. Start again.", 400
        ) from exc
    tokens = await token(
        client,
        s,
        grant_type="authorization_code",
        code=code,
        code_verifier=verifier,
        redirect_uri=s.google_redirect_uri,
    )
    if not tokens.get("refresh_token"):
        raise problem("Google did not grant offline access. Reconnect Google.", 409)
    data = await google(
        client, "GET", GOOGLE, headers={"Authorization": "Bearer " + tokens["access_token"]}
    )
    available = {
        e["siteUrl"]
        for e in data.get("siteEntry", [])
        if e.get("permissionLevel") in {"siteOwner", "siteFullUser", "siteRestrictedUser"}
    }
    # Prefer the exact prefix. Broader properties are always filtered to this site's origin.
    labels = site.hostname.split(".")
    choices = [
        site.origin + "/",
        *["sc-domain:" + ".".join(labels[i:]) for i in range(len(labels) - 1)],
    ]
    prop = next((x for x in choices if x in available), None)
    if not prop:
        raise problem(
            "No matching Search Console property. Verify this website with Google first.", 409
        )
    return SearchConnection(
        website_id=site.id,
        property_url=prop,
        encrypted_token=box.encrypt(tokens["refresh_token"].encode()).decode(),
    )


async def search_access(
    client: httpx.AsyncClient,
    s: Settings,
    site: Website,
    connection: SearchConnection | None,
) -> tuple[str, str]:
    if connection:
        try:
            refresh = cipher(s).decrypt(connection.encrypted_token.encode()).decode()
        except InvalidToken as exc:
            raise problem("Reconnect Google for this website.", 409) from exc
        access = (await token(client, s, grant_type="refresh_token", refresh_token=refresh))[
            "access_token"
        ]
        prop = connection.property_url
    else:
        manual = s.seo_gsc_tokens.get(str(site.id))
        if not manual:
            raise problem("Connect Google Search Console first.", 409)
        access = manual.get_secret_value()
        prop = s.seo_gsc_properties.get(str(site.id), site.origin + "/")
    return prop, access


async def performance(
    client: httpx.AsyncClient, s: Settings, site: Website, connection: SearchConnection | None
) -> Data:
    prop, access = await search_access(client, s, site, connection)
    return await analytics(client, site, prop, access)


async def analytics(
    client: httpx.AsyncClient,
    site: Website,
    prop: str,
    access: str,
    *,
    pages_only: bool = False,
    previous: bool = False,
) -> Data:
    end = datetime.now(UTC).date() - timedelta(days=32 if previous else 4)
    start = end - timedelta(days=27)
    result = await google(
        client,
        "POST",
        GOOGLE + "/" + quote(prop, safe="") + "/searchAnalytics/query",
        headers={"Authorization": "Bearer " + access},
        json={
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "dimensions": ["page"] if pages_only else ["query", "page"],
            "dimensionFilterGroups": [
                {
                    "filters": [
                        {
                            "dimension": "page",
                            "operator": "includingRegex",
                            "expression": "^" + re.escape(site.origin + "/"),
                        }
                    ]
                }
            ],
            "rowLimit": 100,
            "type": "web",
            "dataState": "final",
        },
    )
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "property": prop,
        "rows": [
            {
                "query": "" if pages_only else r["keys"][0],
                "page": r["keys"][-1],
                "clicks": r["clicks"],
                "impressions": r["impressions"],
                "ctr": r["ctr"],
                "position": r["position"],
            }
            for r in result.get("rows", [])
            if r["keys"][-1].startswith(site.origin + "/")
        ],
    }


async def research(
    client: httpx.AsyncClient, s: Settings, keyword: str, location: int, language: str
) -> Data:
    if not research_ready(s) or not s.dataforseo_login or not s.dataforseo_password:
        raise problem("DataForSEO is not configured.", 503)
    auth = (s.dataforseo_login.get_secret_value(), s.dataforseo_password.get_secret_value())

    async def items(endpoint: str, params: Data) -> list[Data]:
        response = await client.post(
            DFS + endpoint,
            auth=auth,
            json=[{"language_code": language, "location_code": location, **params}],
        )
        response.raise_for_status()
        data = response.json()
        if data.get("status_code") != 20000 or not data.get("tasks"):
            raise problem("DataForSEO rejected the lookup. Check API access and balance.")
        task = data["tasks"][0]
        if task["status_code"] == 40102:
            return []
        if task["status_code"] != 20000:
            raise problem("DataForSEO could not complete the lookup. Check the market and balance.")
        return [i for result in task.get("result") or [] for i in result.get("items") or []]

    ideas, results = await asyncio.gather(
        items("dataforseo_labs/google/keyword_ideas/live", {"keywords": [keyword], "limit": 20}),
        items("serp/google/organic/live/regular", {"keyword": keyword, "depth": 10}),
        return_exceptions=True,
    )
    if isinstance(ideas, BaseException) and isinstance(results, BaseException):
        raise problem("DataForSEO lookup failed. Check API credentials, balance and market.")
    return {
        "ideas": None
        if isinstance(ideas, BaseException)
        else [
            {"keyword": i["keyword"], "volume": (i.get("keyword_info") or {}).get("search_volume")}
            for i in ideas[:20]
        ],
        "organic": None
        if isinstance(results, BaseException)
        else [
            {"rank": i["rank_group"], "title": i.get("title") or i["url"], "url": i["url"]}
            for i in results
            if i.get("type") == "organic" and i.get("url", "").startswith(("https://", "http://"))
        ][:10],
    }


async def reserve_research(session: AsyncSession, s: Settings) -> None:
    if not research_ready(s):
        raise problem("DataForSEO is not configured.", 503)
    # Reserve before dispatch, including timeouts where the vendor may still bill.
    stmt = insert(ResearchUsage).values(day=datetime.now(UTC).date().isoformat(), requests=1)
    reservation = await session.scalar(
        stmt.on_conflict_do_update(
            index_elements=[ResearchUsage.day],
            set_={"requests": ResearchUsage.requests + 1},
            where=ResearchUsage.requests < s.dataforseo_daily_limit,
        ).returning(ResearchUsage.requests)
    )
    if not reservation:
        raise problem("The daily keyword research limit has been reached.", 429)
    await session.commit()
