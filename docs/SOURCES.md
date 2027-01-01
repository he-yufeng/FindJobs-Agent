# Job sources

Bundled adapters, how to enable each one, and the latest live-verification notes.

An optional aggregator source is available via [freehire.me](https://freehire.me), an open IT job board whose public API needs no key. Each result already carries the full markdown JD and the employer's own ATS apply link, so there is no detail page to re-fetch. It stays off by default; flip it on with `--freehire`, or run it standalone:

```bash
findjobs --freehire --freehire-query "backend"                    # company crawlers + freehire
python -m findjobs.freehire_source -q "ml engineer" --skills python,pytorch --countries us,de -m 100
python -m findjobs.freehire_source --list-facets skills           # live filter vocabulary (skill slugs, country codes)
```

**Pluggable job sources.** Crawlers, third-party APIs, and local JSON files all enter through one `JobSource` interface (`findjobs/job_source.py`): implement `name` + `fetch()` returning canonical job dicts, then `register_source(...)` — no pipeline edits. The pipeline walks the registry (`company crawlers` by default, `freehire` when enabled), dedupes across sources, and `pipeline.step1_crawl_jobs(sources=[...])` accepts a full replacement list for custom feeds.

A third bundled source, [Remotive](https://remotive.com), widens coverage to general remote jobs (their public API also needs no key). Unlike the aggregator adapters it is a direct `JobSource` with no subprocess: instantiate it yourself or swap it into the registry:

```python
from findjobs.job_source import register_source
from findjobs.remotive_source import RemotiveSource

register_source(RemotiveSource(search="llm", category="software-dev", limit=100))
# or take the whole pipeline over with a custom list:
# pipeline.step1_crawl_jobs(sources=[RemotiveSource(limit=100)])
```

A fourth bundled source, **Greenhouse**, reads the public job board API behind Anthropic, Databricks, Scale AI, Figma, and Coinbase. One key-less call per board brings back every live opening with its full description, which is HTML-decoded to plain text before it reaches the analyzer. It stays off by default; enable it with `--greenhouse` or run it standalone:

```bash
findjobs --greenhouse --greenhouse-companies anthropic,databricks --greenhouse-max 200
python -m findjobs.greenhouse_source -c anthropic,scaleai -m 100
```

A fifth bundled source, **Lever**, reads the public Postings API behind Palantir, Spotify, Shield AI, and other companies. Each key-less call returns the board's current openings with team, location, commitment, plain-text description, and apply URL. It is also off by default:

```bash
findjobs --lever --lever-companies palantir,spotify --lever-max 100
python -m findjobs.lever_source -c palantir -m 50
```

A sixth bundled source, **SmartRecruiters**, reads the key-less public Postings API with real `offset` / `limit` / `totalFound` pagination. Each listed job is hydrated through its `ref` detail URL, bringing back the full JD, qualifications, released date, workplace type, and apply URL. Repeated pages stop the crawl instead of looping; a detail failure keeps the summary without inventing description text. It is off by default:

```bash
findjobs --smartrecruiters --smartrecruiters-companies smartrecruiters --smartrecruiters-max 100
python -m findjobs.smartrecruiters_source -c smartrecruiters -m 50
```

A seventh bundled source, **Meituan (美团)**, reads the key-less public recruitment JSON API with nested `page` pagination (`pageNo` / `pageSize` / `totalPage`). Every row already carries duties, requirements, cities, job family and refresh time, so it needs neither detail hydration nor a local browser. It is off by default:

```bash
findjobs --meituan --meituan-max 100
python -m findjobs.meituan_source -m 50
```

An eighth bundled source, **Arbeitnow**, reads the key-less public job board API with `page` pagination (300 rows per page, `links.next` for the next page). Each row already carries the company, title, HTML description (raw and entity-escaped markup decoded to plain text), location, tags, job types, remote flag, apply URL and creation time, so it needs no detail hydration. It is off by default:

```bash
findjobs --arbeitnow --arbeitnow-max 100
python -m findjobs.arbeitnow_source -m 50
```

A ninth bundled source, **Himalayas**, reads the key-less public remote-job API with `nextCursor` pagination (20 rows per page; the opaque cursor is sent back unchanged). Each row already carries the company, title, HTML description, salary range and period, seniority, location and timezone restrictions, categories, publication and expiry dates, apply URL and canonical `guid`, so it needs no detail hydration. Repeated pages or cursors stop paging instead of looping. It is off by default:

```bash
findjobs --himalayas --himalayas-max 100
python -m findjobs.himalayas_source -m 50
```

A tenth bundled source, **Remote OK**, reads the key-less public remote-job list at `remoteok.com/api`. The first array entry is the API terms notice and is skipped; job rows carry the company, title, HTML description, location, tags, salary range, publish date and Remote OK apply URL, so they need no detail hydration. The adapter keeps the Remote OK job URL in `source_url` for attribution, marks every row remote, and writes salary as USD per year when the numeric bounds are positive. It is off by default:

```bash
findjobs --remoteok --remoteok-max 100
python -m findjobs.remoteok_source -m 50
```

An eleventh bundled source, **Jobicy**, reads the key-less public remote-job API at `jobicy.com/api/jobs` with `count` (up to 50 rows per page) and opaque `nextCursor` pagination. Each row carries the company, title, HTML description, industry, job types and level, location, publication and expiry dates, salary range and period, and the Jobicy job URL, so it needs no detail hydration. Following Jobicy's API notice, the adapter credits Jobicy and keeps both `source_url` and `apply_url` pointing at the job URL from the feed. Repeated pages or cursors stop paging instead of looping. It is off by default:

```bash
findjobs --jobicy --jobicy-max 100
python -m findjobs.jobicy_source -m 50
```

A twelfth bundled source, **We Work Remotely**, reads the key-less public RSS feed at `weworkremotely.com/remote-jobs.rss` (latest 100 items, no pagination; repeated guids are skipped). Each item carries the company and job title separated by the first colon, region/state/country, skills, category, employment type, an HTML description, publish and expiry dates, a canonical job URL and a logo URL, so it needs no detail hydration. The adapter marks every row remote, strips the HTML description to plain text, credits We Work Remotely by keeping both `source_url` and `apply_url` on the canonical job URL, and stops at the configured limit. It is off by default:

```bash
findjobs --weworkremotely --weworkremotely-max 100
python -m findjobs.weworkremotely_source -m 50
```

A thirteenth bundled source, **Working Nomads**, reads the key-less public remote-job JSON list at `workingnomads.com/api/exposed_jobs/` (no pagination). Each row carries the company, title, HTML description, category, location, comma-separated tags and publish time, plus a Working Nomads job URL, so it needs no detail hydration. The adapter marks every row remote, strips the HTML description to plain text, credits Working Nomads by keeping both `source_url` and `apply_url` on the job URL, and stops at the configured limit. It is off by default:

```bash
findjobs --workingnomads --workingnomads-max 100
python -m findjobs.workingnomads_source -m 50
```

A fourteenth bundled source, **Landing.jobs**, reads the key-less public job API at `landing.jobs/api/v1/jobs` with `limit` (up to 50 rows per page) and `offset` pagination. Each row carries the title, HTML role description, main requirements, nice-to-have items, perks, locations, remote flag, job type, tags, salary bounds with currency, publish and expiry dates, and the Landing.jobs job URL, so it needs no detail hydration. Because the list payload has no company field, the adapter extracts the company slug from `/at/<slug>/...` in the job URL and keeps it in both `company_name` and `company_slug`. It strips the HTML sections to plain text, keeps both `source_url` and `apply_url` on the job URL, and stops paging on empty or repeated pages. It is off by default:

```bash
findjobs --landingjobs --landingjobs-max 100
python -m findjobs.landingjobs_source -m 50
```

A fifteenth bundled source, **Recruitee**, reads the key-less public offers API at `https://{company}.recruitee.com/api/offers/` with one call per company subdomain. Each offer carries the title, department, location, HTML description and requirements, employment type, remote/hybrid/on-site flags, salary bounds with currency and period, tags, publish/update/close dates and the Recruitee careers URL and apply URL. Only published offers are kept; the adapter cleans the HTML to text, keeps `source_url` on the careers URL and `apply_url` on the apply URL, and skips boards that answer 404. It is off by default:

```bash
findjobs --recruitee --recruitee-companies bunq,personio --recruitee-max 100
python -m findjobs.recruitee_source -m 50
```

A sixteenth bundled source, **Jobspresso**, reads the key-less public RSS feed at `jobspresso.co/feed/?post_type=job_listing` (latest 20 items, no pagination). Each item carries the job title, a `dc:creator` field shaped `Company<br>⚲&nbsp;United States` that the adapter splits into company and location, a canonical job URL in `link` and `guid`, an RFC 2822 publish date, the full HTML description in `content:encoded` (falling back to `description` when empty), a post id and a company logo. Every row is marked remote, the description is cleaned to plain text, and both `source_url` and `apply_url` keep the canonical job URL. It is off by default:

```bash
findjobs --jobspresso --jobspresso-max 100
python -m findjobs.jobspresso_source -m 50
```

A seventeenth bundled source, **Workable**, reads the key-less public job search API at `jobs.workable.com/api/v1/jobs` with `query`, `location`, `workplace` (`remote`, `hybrid` or `on_site`) filters and `nextPageToken` pagination (20 rows per page). Each row carries the company, title, HTML description, requirements and benefits sections, locations, workplace type, employment type, publish time and canonical Workable job URL, so it needs no detail hydration. The adapter keeps the company website and logo, strips the HTML sections to plain text, marks `remote` only for `remote` rows, and stops on a repeated cursor. It is off by default:

```bash
findjobs --workable --workable-query "software engineer" --workable-location "United States" --workable-workplace remote --workable-max 100
python -m findjobs.workable_source -q "software engineer" -m 50
```

Filter vocabularies are read from `/api/v1/jobs/facets` at runtime instead of being hardcoded.

An eighteenth bundled source, **Hacker News Who is hiring?**, reads the monthly `Ask HN: Who is hiring?` thread through Algolia's key-less public search and item APIs. It finds the latest `whoishiring` story (or takes an explicit `--hackernews-thread` item id), fetches the thread once, and normalizes each top-level comment into a job: the first paragraph's common `Company | Role | Location | ...` shape is split on pipes (with fallbacks when a field is a workplace or employment type instead of a role), HTML is cleaned to plain text, the first external http(s) link becomes the apply URL, and the HN comment permalink stays in `source_url`. Remote, hybrid and onsite markers come from the first line; `--hackernews-max` caps the rows. It is off by default:

```bash
findjobs --hackernews --hackernews-max 100
python -m findjobs.hackernews_source -m 50 --thread 50716606
```

A nineteenth bundled source, **Personio**, reads the key-less public XML feed at `https://{company}.jobs.personio.de/xml?language=en` with one call per company subdomain. Each `<position>` carries the id, company, office (plus optional additional offices), department, title, combined HTML description, employment type, schedule, seniority, occupation, creation time, apply URL and optional experience/keywords; the adapter cleans HTML to plain text, keeps the apply URL in both `apply_url` and `source_url`, skips rows without a title or duplicate ids, and leaves workplace type blank because the feed does not state it. It is off by default:

```bash
findjobs --personio --personio-companies personio --personio-language en --personio-max 100
python -m findjobs.personio_source -c personio -l en -m 50
```

A twentieth bundled source, **Breezy HR**, reads the key-less public JSON feed at `https://{company}.breezy.hr/json` with one call per company subdomain. Each posting carries the id, title, canonical URL, publish time, employment type, department, primary and additional locations with an `is_remote` flag, optional salary text, and company name/logo/slug; the adapter normalizes timestamps and remote flags, skips invalid slugs, untitled rows, duplicate ids and boards that answer 404, and leaves job description empty because the list feed does not provide one. It is off by default:

```bash
findjobs --breezy --breezy-companies lufco,simera-sense --breezy-max 100
python -m findjobs.breezy_source -c lufco -m 50
```

A twenty-first bundled source, **FreshRemoteRoles**, reads the key-less public API at `https://freshremoteroles.com/api/v1/jobs?include=description`. Every listing is verified fully remote; responses include plain-text descriptions and a `next` link that must be followed as returned (pages can be shorter than 100 because of a 192 KiB data budget), plus `next_description` parts that are appended without separators until complete. The adapter retries 429/503 with `Retry-After`, restarts once on HTTP 409 or snapshot changes, rejects off-site links, uses the returned `url` as both `source_url` and `apply_url`, and accepts one optional filter (`country`, `region`, `direction`, `technology`, or `worldwide`). It defaults to 2 s between requests to stay within the 30 requests/minute limit and is off by default:

```bash
findjobs --freshremote --freshremote-country DE --freshremote-max 100
findjobs --freshremote --freshremote-worldwide --freshremote-max 100
python -m findjobs.freshremote_source --country DE -m 50
```

A twenty-second bundled source, **Workday**, reads the key-less public CXS API used by Workday-hosted careers sites. A site is identified by `tenant/wdN/site` (or a full `https://{tenant}.{wd}.myworkdayjobs.com/{site}` URL); the list endpoint is paginated in pages of up to 20 and exposes the title, location, relative posted age, requisition id and `externalPath`. The adapter fetches each posting's detail for the full HTML description, time type, remote type, start date and canonical apply URL, maps requisition ids to `WORKDAY_<tenant>_<id>` ids, and degrades to the list fields if one detail request fails. It retries 429/5xx with `Retry-After`, skips invalid specs and failing sites, and is off by default:

```bash
findjobs --workday --workday-companies salesforce/wd12/External_Career_Site --workday-max 50
findjobs --workday --workday-companies https://capitalone.wd12.myworkdayjobs.com/Capital_One --workday-max 20
python -m findjobs.workday_source -c salesforce/wd12/External_Career_Site -m 5 --no-details
```

### Job data sources

The crawler registry only lists adapters verified live (`--list`), all fetched through the public job APIs that each careers site serves to job seekers. No login, no key, no page scraping behind a wall.

Last full verification 2026-10-13 (`python scripts/verify_crawlers_v2.py` reruns it on demand): six targeted crawlers are live, plus the Remotive remote-jobs source (verified 2026-09-17):

| Source | Endpoint | Notes |
|--------|----------|-------|
| Tencent (腾讯) | `careers.tencent.com` query API | up to 400 per pull |
| ByteDance (字节跳动) | `jobs.bytedance.com` portal API | moved to the current POST payload; the old GET form is gone |
| NetEase (网易) | public search API | social + campus |
| Amazon | `amazon.jobs` search API | global, CN filter supported |
| DJI (大疆) | Moka ATS (`apply.careers.dji.com`) | social; responses are AES-encrypted, decrypted locally (pycryptodome) |
| Ctrip (携程) | Moka ATS (`app.mokahr.com`) | campus channel; adapter verified healthy, zero openings as of 2026-10 |
| Remotive | `remotive.com/api/remote-jobs` | key-less remote-jobs API; full JD (HTML stripped to text) and apply links included |
| Ashby board | `api.ashbyhq.com/posting-api/job-board/{company}` | key-less board API used by OpenAI, Perplexity, Notion, Linear, Ramp; one call returns every listed opening with the full plain-text JD. Opt in with `--ashby` (plus `--ashby-companies` to pick slugs), verified live 2026-10-22 |
| Greenhouse board | `boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true` | key-less board API used by Anthropic, Databricks, Scale AI, Figma, Coinbase; one call returns every live opening with the full JD (HTML-escaped HTML decoded to text). Opt in with `--greenhouse` (plus `--greenhouse-companies` to pick board tokens), verified live 2026-12-16 |
| Lever board | `api.lever.co/v0/postings/{company}?mode=json` | key-less Postings API; each row includes title, team, location, commitment, plain-text JD and apply URL. Opt in with `--lever` (plus `--lever-companies` to pick company slugs); defaults to `palantir,spotify,shieldai`, verified live 2026-12-17 (Palantir has openings; the other two are valid empty boards) |
| SmartRecruiters board | `api.smartrecruiters.com/v1/companies/{company}/postings` | key-less paginated Postings API plus per-job detail hydration; full JD, qualifications, released date, workplace type and apply URL. Opt in with `--smartrecruiters` (plus `--smartrecruiters-companies`); verified live 2026-12-17 with one real posting |
| Meituan (美团) | `zhaopin.meituan.com/api/official/job/getJobList` | key-less public JSON API with nested `page` pagination; each row includes duties, requirements, cities and job family. Opt in with `--meituan` (plus `--meituan-max`), no browser required; verified live 2026-12-17 with 3,460 listed postings |
| Arbeitnow | `arbeitnow.com/api/job-board-api` | key-less public JSON job board API with `page` pagination (300 rows per page); full JD cleaned from HTML, tags, job types, remote flag, location and apply link included. Opt in with `--arbeitnow` (plus `--arbeitnow-max`); verified live 2026-12-18 with 300 rows on page 1 and a next-page link |
| Himalayas | `himalayas.app/jobs/api` | key-less public remote-job JSON API with `nextCursor` pagination (20 rows per page); full JD cleaned from HTML, salary range and period, seniority, categories, location and timezone restrictions, publish/expiry dates and apply link included. Opt in with `--himalayas` (plus `--himalayas-max`), verified live 2026-12-18 with 25 unique jobs across two cursor pages |
| Remote OK | `remoteok.com/api` | key-less public remote-job JSON list; first entry is the terms notice, job rows include company, title, HTML description, location, tags, salary range, publish date and Remote OK apply URL. Opt in with `--remoteok` (plus `--remoteok-max`), verified live 2026-12-18 |
| Jobicy | `jobicy.com/api/jobs` | key-less public remote-job JSON API with `count` and `nextCursor` pagination (up to 50 rows per page); company, title, HTML description, industry, job types and level, location, salary range and period, publish/expiry dates and Jobicy job URL included. Opt in with `--jobicy` (plus `--jobicy-max`), verified live 2026-12-19 |
| We Work Remotely | `weworkremotely.com/remote-jobs.rss` | key-less public remote-job RSS feed (latest 100 items, no pagination); company and title split on the first colon, region/state/country, skills, category, type, HTML description cleaned to text, publish/expiry dates, logo and canonical job URL included. Opt in with `--weworkremotely` (plus `--weworkremotely-max`), verified live 2026-12-19 with 99 unique jobs from 100 items (one repeated guid skipped) |
| Working Nomads | `workingnomads.com/api/exposed_jobs/` | key-less public remote-job JSON list (no pagination); company, title, HTML description cleaned to text, category, location, tags and publish time, plus Working Nomads job URL included. Opt in with `--workingnomads` (plus `--workingnomads-max`), verified live 2026-12-20 with 38 unique jobs |
| Landing.jobs | `landing.jobs/api/v1/jobs` | key-less public job JSON API with `limit` (up to 50 rows per page) and `offset` pagination; company slug parsed from `/at/<slug>/...` job URLs, HTML role description, requirements, nice-to-have items, perks, locations, tags, job type, salary bounds and currency, publish/expiry dates and job URL included. Opt in with `--landingjobs` (plus `--landingjobs-max`), verified live 2026-12-20 with 60 unique jobs across two offset pages |
| Recruitee board | `{company}.recruitee.com/api/offers/` | key-less public offers JSON (one call per company subdomain); title, department, location, HTML description and requirements, employment type, remote/hybrid/on-site, salary bounds and currency/period, tags, publish/update/close dates and careers/apply URL included. Opt in with `--recruitee` (plus `--recruitee-companies`); verified live 2026-12-23 with 20 offers on bunq |
| Jobspresso | `jobspresso.co/feed/?post_type=job_listing` | key-less public remote-job RSS feed (latest 20 items, no pagination); title, company and location split from `dc:creator`, full HTML description from `content:encoded` cleaned to text, publish date, post id, logo and canonical job URL included. Opt in with `--jobspresso` (plus `--jobspresso-max`), verified live 2026-12-23 with 20 items |
| Workable | `jobs.workable.com/api/v1/jobs` | key-less public job search API with `query`, `location` and `workplace` filters plus `nextPageToken` pagination (20 rows per page); company, title, HTML description and requirements, locations, workplace type, employment type, publish time and Workable job URL included. Opt in with `--workable` (plus `--workable-query`, `--workable-location`, `--workable-workplace`, `--workable-max`), verified live 2026-12-25 with 5 rows across one page |
| Hacker News Who is hiring? | `hn.algolia.com/api/v1/search_by_date` and `/items/{thread_id}` | key-less monthly `Ask HN: Who is hiring?` thread via Algolia public API; top-level comments parsed as `Company \| Role \| Location` headers with plain-text descriptions, first external http(s) apply link, HN comment permalink in `source_url`, remote/hybrid/onsite flags and publish time. Opt in with `--hackernews` (plus `--hackernews-thread`, `--hackernews-max`); verified live 2026-12-25 on the December 2026 thread with 5 parsed comments |
| Personio | `{company}.jobs.personio.de/xml` | key-less public XML job feed (one call per company subdomain); id, company, office/additional offices, department, title, combined HTML description cleaned to text, employment type, schedule, seniority, occupation, creation time, apply URL, optional experience and comma-separated keywords. Opt in with `--personio` (plus `--personio-companies`, `--personio-language`, `--personio-max`); verified live 2026-12-30 with 68 positions on personio |
| Breezy HR board | `{company}.breezy.hr/json` | key-less public JSON list (one call per company subdomain); id, title, URL, publish time, employment type, department, locations with remote flag, optional salary text, company name/logo/slug; list feed has no description. Opt in with `--breezy` (plus `--breezy-companies`, `--breezy-max`); verified live 2026-12-30 with 30 postings on lufco and 15 on simera-sense |
| FreshRemoteRoles | `freshremoteroles.com/api/v1/jobs` | key-less public fully-remote jobs API; paginated by returned `next` (short pages possible), plain-text description parts via `next_description`, `next` and `snapshot` must be followed unchanged; `url` used as `source_url`. Opt in with `--freshremote` (plus one of `--freshremote-country/region/direction/technology/worldwide`, `--freshremote-max`); verified live 2027-01-01 page 1 returned 42 rows out of 9,115 total with a next link |
| Workday | `{tenant}.wdN.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs` | key-less public CXS list plus per-posting detail; tenant/wdN/site or full careers URL, 20-row offset pagination, title, location, relative posted age, requisition id, HTML description cleaned to text, time type, remote type, start date and canonical URL. Opt in with `--workday` (plus `--workday-companies`, `--workday-search`, `--workday-max`, `--workday-no-details`); verified live 2027-01-01 Salesforce returned 1,101 postings (3 hydrated) and Capital One 1,932 |

`data/latest_jobs.json` holds the latest snapshot: 1,180 postings across these four (refreshed 2026-09-24), committed so the pipeline has real data to chew on without a fresh crawl. `data/latest_enriched.jsonl` is the same set after LLM analysis (degree, major requirement, scored skill tags, job family), so the site and the matcher work out of the box with zero API spend.

Skill tags only mean "the model found a genuine match in the technical label library": planning/design/operations jobs are never force-labeled, so an empty tag list is a legitimate result that reads as "non-technical role", not missing data.

Alibaba and JD stay in the registry as Selenium adapters and want a local Chrome plus `webdriver-manager`. The legacy `-c meituan` Selenium adapter also remains, while `--meituan` uses the public JSON source above without a browser. The other 2023-era adapters (Baidu, Kuaishou, Xiaomi, Bilibili, DiDi, Pinduoduo, Huawei, NIO, XPeng, Li Auto, OPPO, VIVO, SenseTime, MiHoYo, SHEIN, Shopee, KE, Yuanfudao, Zuoyebang, Zhilian, Lagou, Microsoft, Google) all failed the 2026-10-13 verification, mostly WAF gates or moved endpoints, and were removed from the registry; their code stays in git history as repair reference, and an issue asking for one moves it up the queue.
