# Search research

The website overview has two independent, on-demand tools. Neither runs during a technical audit. The separate [Growth Agent](growth-agent.md) can include selected search evidence in its AI requests. The technical crawler's existing SEO_GSC_TOKENS setting is separate and can supply a manually configured Search Analytics connection.

## Setup

Run `uv sync --frozen` and `uv run alembic upgrade head` in the backend. Set these values only in the backend environment. Restart the API after changing settings.

1. Enable the Google Search Console API in Google Cloud, configure the OAuth consent screen and add test users if the app is in testing. Create a Web application OAuth client. Register exactly `http://localhost:3000/integrations/google/callback` for local development. Use the actual HTTPS frontend origin in production. Start sign-in on the same origin.
2. Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and GOOGLE_REDIRECT_URI. Generate SEO_TOKEN_KEY once with `uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Store it privately and persist it across restarts. Losing the key requires reconnecting sites.
3. In the website overview select Connect Google. A matching URL-prefix or verified domain property is required. Google sign-in requests webmasters.readonly. Inkwell stores the encrypted refresh token per site. Disconnect deletes the local authorization. To revoke the Google grant, use Google Account permissions.
4. For paid research set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD from DataForSEO API Access. These are API credentials. DATAFORSEO_DAILY_LIMIT defaults to 10 research submissions across all workspaces per UTC day. Set 0 to disable. Each submitted search or opted-in Growth Agent lookup with a qualifying topic reserves one slot and sends two separately billed requests. Timeouts and provider errors still use the slot. This is a request limit, not a currency cap. Set a provider spending limit before opening access to a wider audience.

## Data

POST /api/v1/seo/websites/{website_id}/search requires the website's workspace. The action field accepts status, authorize, connect, disconnect, performance and research. The frontend proxy uses /api/websites/{websiteId}/search.

- performance returns up to 100 query and page pairs for 28 days ending four UTC calendar days ago. Search Console can omit anonymized queries. Clicks and impressions describe the connected website.
- research takes keyword, location (Google location code, default 2840) and language (default en). It returns up to 20 keyword ideas with estimated monthly searches and the first page of organic results. Null means the provider call failed or a metric was unavailable. Empty lists mean no matches.
- Search results are returned on demand. The backend stores the property, encrypted refresh token and daily request counter. Avoid logging OAuth callback query strings, auth headers and request bodies.

See [Google OAuth](https://developers.google.com/identity/protocols/oauth2/web-server), [Search Analytics](https://developers.google.com/webmaster-tools/v1/searchanalytics/query), [Keyword Ideas](https://docs.dataforseo.com/v3/dataforseo_labs/google/keyword_ideas/live/) and [Google organic results](https://docs.dataforseo.com/v3/serp/google/organic/live/regular/).
