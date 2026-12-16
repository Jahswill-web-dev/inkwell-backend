# SEO Growth Agent

Open a website in Inkwell and select **Analyze website**. The report shows a prioritized list of changes. Expand **Why this matters and how to verify** for the measured evidence and verification step. Results persist across refreshes. The overview shows the latest run. Older results stay in PostgreSQL.

## Runtime

1. The website overview sends a POST to `/api/websites/{websiteId}/growth`. The Next.js proxy passes it to `/api/v1/seo/websites/{website_id}/growth`. GET on the same path returns configuration flags and the latest run. The server checks workspace access. Each site can have one queued or running analysis.
2. The worker claims a run using PostgreSQL row locking. It reuses the technical crawler, its URL policies, robots.txt handling and maximum of 20 page attempts. It reads initial HTML, skips noindex and failed pages and deduplicates final URLs. It runs independently of the technical audit.
3. Tools build evidence from the crawl and any selected sources. The planner receives at most 60 observations across topics. It selects up to eight IDs to inspect. The page reader can only read pages already in memory for those IDs. A second model request receives titles, descriptions, up to ten headings, schema types and the first 1,200 characters of extracted text for those pages. With an empty plan the second call is skipped.
4. The reviewer proposes one action per selected ID. The backend attaches the original observation, source and page links, discards unselected and duplicate IDs, and orders results by priority. A response containing only invalid references fails. An empty list is a valid result. Citation checks cannot verify every claim in generated prose. Review changes before applying them.
5. The UI polls every four seconds while active. Run time is limited to 15 minutes. Interrupted work is marked failed after 16 minutes to avoid automatically repeating paid calls. The worker handles one job at a time, so long runs can delay technical audits.

## Code map

| Location | Responsibility |
| --- | --- |
| app/modules/growth/routes.py | Workspace access, start and status |
| app/modules/growth/models.py | GrowthRun table and uniqueness of active jobs |
| app/modules/growth/schemas.py | Request settings, signals, plan and review schemas |
| app/modules/growth/runner.py | Worker orchestration, limits, source availability and persistence |
| app/modules/growth/tools/pages.py | Page reader, metadata, headings, links, term overlap, images and JSON-LD |
| app/modules/growth/tools/discovery.py | Commercial intent, existing page checks and automatic keyword choice |
| app/modules/growth/tools/search.py | Search Console trends and queries, keyword ideas and organic results |
| app/modules/seo/search_providers.py | Provider credentials, Search Analytics client and shared paid quota |
| app/modules/growth/agent.py | Candidate selection, model requests and evidence validation |
| app/prompts/seo/growth/ | Versioned planning and review instructions registered in app/prompts/registry.py |
| app/infrastructure/ai/ | Existing provider adapters and task routing |
| Frontend src/components/seo/growth/ | Agent controls, polling, recommendations, styles and tests |
| Frontend src/lib/seo/growth.ts | Client and response validation |

## Evidence and limits

- Page copy and headings are assessed against the supplied excerpt. Missing image alt attributes trigger review. The model cannot see the image. Structured data checks include broken JSON-LD and possible breadcrumb or article markup.
- Internal link candidates require at least two relevant title words in the source text and no matching HTML link. A text overlap of 65% or more across distinct terms on two pages with at least 30 terms each triggers an intent check. Templates can cause false positives.
- Select Search Console to include query evidence. The UI preselects it when connected. The agent compares two consecutive 28-day periods ending four days ago, using up to 100 page rows per window. It flags at least a 20% click drop from five or more prior clicks. Both rows must exist. It also checks up to 100 current query/page pairs for missing terms and shared queries. A decline establishes no cause.
- Commercial opportunities are discovered on every run. The discovery tool looks for comparison, alternative, integration, service and use-case intent in the site's titles, headings, copy and selected Search Console queries. It checks sampled titles, main headings and URL paths for an existing page. This is a wording heuristic. Confirm intent and coverage before creating a page.
- Paid research is off by default. With DataForSEO selected, the agent picks a single short topic automatically. Commercial gaps take priority. Within the same priority, matching Search Console queries come first, sorted by impressions, followed by website text. If nothing qualifies the agent skips paid requests. The report shows the chosen keyword, source and reason. A lookup sends this phrase to DataForSEO for one keyword ideas call and one organic results call, sharing the daily allowance with manual research. Estimated monthly searches belong to the idea. Result titles belong to the seed. Unmatched topics are leads for comparison, service, use-case and integration pages. Check sitewide coverage before creating a page.
- Recommendations are read-only. No publishing or editing tools are exposed. A run can send URLs, excerpts, search terms and metrics to the AI provider. Stored records include requested settings, the selected research keyword if used, recommendations, cited observations, URLs and model and prompt versions. Raw page bodies and OAuth secrets are excluded from the report.

## Example with illustrative data

A pricing guide had 40 clicks in the earlier window and 24 in the recent window. The trends tool records both values and date ranges. If the planner selects that lead, the reviewer can suggest checking which queries lost clicks and comparing their positions before changing the guide. The report cites Search Console. With a missing recent row, the agent cannot infer a loss of 40 clicks.

## Configuration

Run `uv sync --frozen` and `uv run alembic upgrade head`. Add `seo_growth` to AI_ENABLED_TASKS and map it to an existing provider in AI_PROVIDER_OVERRIDES. Preserve other enabled tasks. For example, with OpenAI configured:

```dotenv
AI_ENABLED_TASKS=["seo_fix_recommendations","seo_growth"]
AI_PROVIDER_OVERRIDES={"seo_fix_recommendations":"openai","seo_growth":"openai"}
```

Restart the API and `python -m app.workers.main`. For optional Google and DataForSEO credentials see [Search research](search-integrations.md).
