# Technical SEO coverage · landingboost.app

15 December 2026 · 20 HTML pages · first local sample · 20 desktop and mobile replays.

30 checks had some applicable evidence. 29 had no signal in that sample and one flagged a 419,816-byte PNG for review (logo-home-transparent.png). Compare encoded WebP or AVIF alternatives at equivalent quality. The other 50 did not have usable or applicable evidence. This was an independent crawler verification run, not a saved dashboard audit. No Google credentials or regional history were used.

The replay could not load some stylesheets, scripts, documents and images. A sampled result is limited to the evidence below. No row certifies a site-wide pass. A missing page type is not a defect.

| ID | Check | Sample | Evidence and remaining requirements |
|---|---|---|---|
| TEC-001 | Redirect chain reduction | Sampled (20) | Compare multi-hop responses ending in HTTP 200. Only same-host destinations within the redirect budget are followed. |
| TEC-002 | Direct internal URL references | Sampled (20) | Match observed hrefs to visited redirects. More pages are needed for unvisited targets. |
| TEC-003 | URL parameters | No sample | Needs at least two comparable URL variants with matching extracted text and different queries. |
| TEC-004 | URL consistency | No sample | Needs observed equivalent case or trailing-slash variants with comparable content. |
| TEC-005 | Crawl traps | Sampled (20) | Flag many query variants per path. Finding calendar traps and proving infinite expansion needs a larger crawl graph. |
| TEC-006 | Crawlable navigation | No sample | Needs usable rendered navigation or a detected non-link click handler. Verify destinations behind interactions. |
| TEC-007 | Resource accessibility | Sampled (18) | Compares declared scripts/styles with the robots parser for Googlebot. Confirm real Google rendering separately. |
| TEC-008 | Self-referencing canonicals | No sample | Needs equivalent pages with matching extracted text. Establish the preferred version before changing canonicals. |
| TEC-009 | Canonical signal alignment | Sampled (20) | Compare declared canonicals and observed sitemap membership. Other signals such as HTTP Link headers remain outside this check. |
| TEC-010 | Canonical chains | Sampled (20) | Follow canonical edges within visited pages. Unvisited and cross-domain targets require additional evidence. |
| TEC-011 | Canonical destinations | Sampled (20) | Check known target status, redirects and noindex. No conclusions about targets outside the crawl. |
| TEC-012 | Duplicate URLs | Sampled (20) | Exact normalized text matches only. Near duplicates require similarity analysis and review. |
| TEC-013 | Utility pages | No sample | Needs utility paths such as /cart or /search and the owner's intended indexing policy. |
| TEC-014 | Robots consistency | Sampled (20) | Detect explicit opposing tokens. User-agent precedence needs verification. |
| TEC-015 | Soft 404s | Sampled (20) | Short error-like 200 responses are leads. Google soft-404 classification needs URL Inspection. |
| TEC-016 | Indexing discrepancies | No sample | Needs a verified Search Console property, URL Inspection permission and a current read-only OAuth access token for this website. |
| TEC-017 | Sitemap URL quality | Sampled (20) | Compare visited sitemap entries against HTTP responses, redirects and indexing directives. |
| TEC-018 | Sitemap completeness | Sampled (20) | Checks sampled self-canonical pages only. Full completeness requires the entire preferred URL inventory and all sitemap files. |
| TEC-019 | Modification dates | Sampled (20) | Checks date syntax/future dates and historical text changes. A reliable publication history is needed for definitive accuracy. |
| TEC-020 | Sitemap segmentation | Sampled (20) | Large single-file inventory heuristic. Segmentation is optional and depends on reporting needs. |
| TEC-021 | Sitemap discovery | Sampled (20) | Check robots sitemap advertisement or submitted sitemap list. Search Console submission confirmation requires a token. |
| TEC-022 | Media sitemaps | Sampled (19) | Check deferred media and sitemap extensions. Video discovery needs a separate media inventory for full coverage. |
| TEC-023 | Largest Contentful Paint | No sample | Needs CrUX URL-level LCP or PageSpeed mobile diagnostics. Attribution requires a resource trace. |
| TEC-024 | Interaction to Next Paint | No sample | Needs CrUX p75 INP or a measured lab interaction. Tab alone is a limited test. Real task traces are needed for attribution. |
| TEC-025 | Layout shift | No sample | Needs a usable mobile render including images, PageSpeed or CrUX. A short replay does not measure lifetime field CLS. |
| TEC-026 | Server response | No sample | Needs at least two successful timed crawls of the same URL. Includes connection setup. |
| TEC-027 | Render blocking | No sample | Needs PageSpeed mobile render-blocking diagnostic. |
| TEC-028 | Unused JavaScript | Sampled (18) | CDP unused ranges at initial load only. Repeat with user journeys before removing code. |
| TEC-029 | Unused CSS | No sample | Needs a usable stylesheet replay and coverage data or PageSpeed unused CSS diagnostic. |
| TEC-030 | Browser caching | No sample | Needs a fetched fingerprinted resource with inspectable cache policy. Private responses excluded. |
| TEC-031 | Compression | Sampled (20) | Compares eligible text responses over 10 KB against gzip negotiation. Brotli support is not tested. |
| TEC-032 | Third-party scripts | No sample | Needs PageSpeed third-party diagnostic. Local replay does not load off-site scripts. |
| TEC-033 | Font loading | No sample | Needs PageSpeed font-display diagnostic. Full font timing requires a network trace. |
| TEC-034 | Critical resource priority | No sample | Needs PageSpeed LCP request discovery or priority diagnostic. |
| TEC-035 | Regional delivery | No sample | Needs at least two samples from each of two real regions for the same website and shared history. |
| TEC-036 | Modern image formats | Review (1) | Large JPEG/PNG candidates above 100 KB. Compare encoded bytes and visual quality before converting. |
| TEC-037 | Responsive images | No sample | Needs a loaded mobile image, layout and intrinsic dimensions. |
| TEC-038 | Image dimensions | No sample | Needs image dimensions and observed layout shifts. Confirm the responsible element. |
| TEC-039 | Lazy loading | No sample | Needs visible geometry and loading state for offscreen images. |
| TEC-040 | Above-fold images | No sample | Needs a matched LCP image and loading attribute in mobile replay. |
| TEC-041 | Image size | No sample | Needs rendered dimensions and measured transfer size of a fetched image. |
| TEC-042 | Media discovery | No sample | Needs usable before/after scrolling measurements. Click-only media requires manual interaction. |
| TEC-043 | Server rendering | No sample | Needs usable rendered text and initial HTML. JavaScript-dependent sites may require their application APIs. |
| TEC-044 | Rendering consistency | No sample | Needs a complete enough browser replay for initial versus rendered text. |
| TEC-045 | Generated metadata | No sample | Needs rendered canonical and robots values. Verify agent-specific directives separately. |
| TEC-046 | Interaction dependency | No sample | Needs a usable page before and after scrolling. Other interactions require scripted journeys. |
| TEC-047 | Infinite scroll | No sample | Needs link discovery after scrolling. Check deeper pagination manually. |
| TEC-048 | JavaScript routing | Sampled (20) | Detects hash routes among observed rendered links, even on partial replay. Other router patterns need manual testing. |
| TEC-049 | Rendering failures | No sample | Requires JavaScript execution with dependencies present. Only errors correlated with little rendered content are flagged. |
| TEC-050 | Hydration consistency | No sample | Needs a usable replay with hydration diagnostics. Production error codes may need framework-specific interpretation. |
| TEC-051 | Organization | No sample | Needs verified business identity. Homepage contact/about signals alone only establish a possible opportunity. |
| TEC-052 | WebSite | Sampled (1) | Homepage identity and type signals only. Validate final structured data separately. |
| TEC-053 | BreadcrumbList | No sample | Needs a detected breadcrumb navigation hierarchy. |
| TEC-054 | Article | No sample | Needs article metadata or a dated article page. Homepage article cards alone do not qualify. |
| TEC-055 | Product | No sample | Needs product metadata or a product page with shopping signals. |
| TEC-056 | SoftwareApplication | No sample | Needs app or software download signals and verified application details. |
| TEC-057 | LocalBusiness | No sample | Needs local address and hours signals. Verify location eligibility. |
| TEC-058 | VideoObject | No sample | Needs a video-focused page and a detected video element. |
| TEC-059 | Schema completeness | Sampled (4) | Reviews selected properties of supported JSON-LD types. Full eligibility needs a rich-result validator. |
| TEC-060 | Schema consistency | Sampled (2) | Compares selected names/headlines with extracted text. Offers, prices and ratings need separate reconciliation. |
| TEC-061 | Entity identity | Sampled (1) | Checks differing names on shared entity IDs. Verify translations and legitimate aliases. |
| TEC-062 | Schema validation | Sampled (20) | Checks JSON-LD parse errors, type values and basic property shapes. Full vocabulary and rich-result validation are separate. |
| TEC-063 | Mobile content parity | No sample | Needs desktop and mobile content with dependencies available. Compares text length, not semantic equivalence. |
| TEC-064 | Mobile metadata parity | Sampled (20) | Compares observed canonical, robots and JSON-LD across viewport replays. Server device variants need separate requests. |
| TEC-065 | Viewport | Sampled (20) | Checks initial viewport declaration. Actual responsive sizing requires mobile rendering. |
| TEC-066 | Mobile delivery | No sample | Needs usable mobile image size data or PageSpeed byte-weight diagnostic. |
| TEC-067 | Interstitials | No sample | Needs usable mobile layout with a visible large dialog. Consent and region-dependent overlays can vary. |
| TEC-068 | Mobile stability | No sample | Needs usable mobile layout for horizontal overflow. Device-specific breakpoints require more devices. |
| TEC-069 | Hreflang coverage | No sample | Needs localized versions or alternate tags. Confirm page equivalence and external annotations. |
| TEC-070 | Reciprocal hreflang | No sample | Needs visited alternate destinations and reciprocal HTML links. |
| TEC-071 | Alternate quality | No sample | Needs alternate hrefs and destination responses. Cross-host locales remain outside the crawler. |
| TEC-072 | Locale codes | No sample | Needs hreflang values. Checks language, optional script and region codes plus x-default. |
| TEC-073 | Default locale | No sample | Needs a visible locale selector with alternate annotations. A fallback is optional. |
| TEC-074 | Localized canonicals | No sample | Needs equivalent localized paths and canonical declarations. |
| TEC-075 | Geographic redirects | No sample | Needs the same URL sampled from different regions. Verify changes against deployment history. |
| TEC-076 | HTTPS consistency | No sample | Needs HTTP references and verified HTTPS equivalents in the sample. |
| TEC-077 | Mixed content | Sampled (20) | Looks for literal HTTP resource references on HTTPS pages. Browser upgrade policies may change the result. |
| TEC-078 | Protocol redirects | Sampled (20) | Checks observed same-host protocol-changing chains. Cross-host www changes require authorized host coverage. |
| TEC-079 | Conditional requests | No sample | Requires repeat crawls of an unchanged response. Active conditional GET revalidation remains untested. |
| TEC-080 | HTTP status accuracy | Sampled (20) | Checks returned HTTP errors. Confirm intentional removals and temporary failures before changing status codes. |
