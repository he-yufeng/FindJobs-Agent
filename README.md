<div align="center">

<img src="docs/banner.png" alt="FindJobs-Agent" width="100%">

[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![PyPI](https://img.shields.io/pypi/v/findjobs-agent.svg)](https://pypi.org/project/findjobs-agent/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![CI](https://github.com/he-yufeng/FindJobs-Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/he-yufeng/FindJobs-Agent/actions/workflows/ci.yml)

**[English](README.md) · [中文](README_CN.md)** &nbsp;·&nbsp; [Demo](#try-it-in-2-minutes-demo-mode) · [Quick Start](#quick-start) · [How It Works](#how-it-works) · [Features](#features)

</div>

---

## What is FindJobs-Agent?

A full-stack job search assistant that crawls postings from major tech companies, analyzes them with LLMs, parses your resume, and runs AI mock interviews — so you can focus on preparing, not sifting through job boards.

<p align="center">
  <img src="assets/full-journey-demo.gif" alt="Full journey: crawl → LLM analysis → skill gaps → mock interview" width="100%">
</p>

<p align="center"><em>The whole loop in one terminal run, offline: 56 sample postings crawled and structured, resume×job skill gaps, and a mock interview with a feedback report. Replay it with <code>python examples/full_journey_demo.py</code>.</em></p>

## Try It in 2 Minutes (Demo Mode)

No API key? No problem. Demo mode runs the whole app offline:

```bash
pip install findjobs-agent        # or pip install -e . for a source checkout
python -m findjobs.api_server --demo   # backend on :5000, seeds the demo database on first run
cd FrontEnd && npm install && npm run dev   # frontend on :5173
```

`--demo` (or `FINDJOBS_DEMO=1`) uses its own SQLite file, `jobs.demo.db`, filled from the bundled sample postings (56 hand-written postings from the companies the crawlers target); a live run keeps using `jobs.db`, so the two never mix, and `FINDJOBS_DB` or `--db PATH` overrides the path explicitly. Every LLM call is routed through `demo_llm.py`, a deterministic stub that answers from the prompt content and never touches the network, even if a key is configured. The startup line prints the bundled sample resume path; upload it on the resume page to walk the full loop: parsing, match scores, a 3-stage mock interview, and the tracking board. While the backend runs in demo mode, a small "Demo" badge shows in the navbar, and `GET /api/health` reports `demo`, `mode` (`demo` or `live`) and the active `database` file. The sample fixtures ship inside the PyPI wheel, so the two-minute demo works straight from an installed package.

Both fixtures can be regenerated with `python scripts/seed_demo_data.py` and `python scripts/make_sample_resume.py`.

## How It Works

Four pieces wired into one flow: a crawler pulls postings from company career sites, an LLM reads each one for requirements and skills, your resume gets parsed and scored against them, and any posting can drive an AI mock interview straight off its job description. The React frontend ties it together, so you go from "what's out there" to "let me practice for this one" without leaving the app.

![FindJobs-Agent architecture](docs/architecture.png)

## Features

- **Job crawler** — pulls postings from Tencent, NetEase, ByteDance, Amazon and more, via API or Selenium, with automatic cleaning and normalization.
- **LLM analysis** — extracts education/major requirements, scores skill tags (1–5), and classifies each posting into a job taxonomy.
- **Resume parsing & matching** — parses PDF/Word resumes, scores skills, and computes a case-insensitive job-resume match percentage.
- **Skill gaps and match breakdown**: `/api/jobs/match` returns the ranked top-10 `top_skill_gaps` summary alongside each job's `matched_skills` and `missing_skills`. The jobs page highlights matched skills in green and missing ones in amber, shows matched and missing counts on every card, and adds a top-gaps panel so candidates can see which requirements recur across the current job list.
- **Application tracking**: keeps status and notes on a persistent board, with an optional `YYYY-MM-DD` follow-up date per job. The board flags overdue and today’s follow-ups and can filter either group; no external notification service is required. Every real change to status, note or follow-up date appends a timestamped history event, and the history button on each row opens the timeline from bookmark to the current stage. Older databases get one baseline event from the stored row on first open. `GET /api/applications/summary` adds a pipeline digest: counts per status, overdue/today/next-7-days/unscheduled follow-up buckets and the number of status-change events in the last seven days, so the board can be reviewed at a glance. `GET /api/applications/export.csv` downloads the same board as UTF-8 CSV with a BOM for spreadsheet tools, including job title, company, status, note, follow-up date and last update; the board header links to it. `POST /api/applications/import.csv` accepts the same CSV (multipart `file` or raw body), validates every row before writing, restores missing job title and company rows, treats unchanged rows as no-ops without adding history, and rejects the whole file with row errors on unknown statuses, bad dates, or missing or duplicate job ids; the board header has an import button. `GET /api/applications/calendar.ics` exports every tracked job that has a follow-up date as an all-day iCalendar event (status and note in the description), with CRLF line endings and RFC 5545 escaping and folding; the board header also links to a downloadable `.ics`.
- **AI mock interview** — generates questions from any job description and runs a multi-turn interview with real-time feedback. Sessions persist in SQLite; the interview page lists saved sessions for the current job, opens completed transcripts for review, resumes unfinished interviews, and marks a session completed when the feedback report is reached or the candidate ends it early.
- **Voice mock interviews** — the interview room can read interviewer replies aloud message by message or with the opt-in auto-read toggle, and a microphone button fills the answer box with browser speech recognition before you send it. It uses the browser's native speech synthesis and recognition APIs, disables controls with an explanation when a browser lacks them, reports permission and microphone errors inline, and keeps the same interview API and transcript flow. Support and microphone permission vary by browser; Chrome and Edge cover both directions, and the app needs no extra key or backend for voice.
- **Demo mode**: run `python -m findjobs.api_server --demo` (or set `FINDJOBS_DEMO=1`) for the full app offline with bundled sample jobs, sample resume, and a deterministic stub LLM instead of a paid key. Demo reads and seeds `jobs.demo.db`; live runs stay on `jobs.db`, and `FINDJOBS_DB` or `--db` overrides either path.
- **SQLite persistence** — analyzed postings are stored in a local `jobs.db`; existing CSV data is migrated automatically on first run, with CSV/JSON as fallback. Uploaded resumes and mock-interview transcripts live in the same database, so restarting the API server no longer wipes them. Demo mode keeps its own `jobs.demo.db`, so sample data never leaks into a live database.
- **Structured job metadata and filters** — salaries, publication/expiry dates, remote/workplace type, and seniority from the source adapters are persisted in `jobs.db` and returned by `/api/jobs`; older databases get the new columns automatically. The jobs page shows the real salary, date, and remote badge, and can filter for remote roles or postings from the last 7/30 days and sort by match score or newest posting.
- **Incremental crawls** — `python pipeline.py --incremental` keeps a seen-ledger in `jobs.db`: postings a previous run already fetched skip the analysis step and the LLM budget, and sources that list newest-first (Tencent, verified against the live API) stop paging once a full page is already-seen. Repeats report "pulled X, new Y" per source; a run with nothing new skips analysis and export entirely.

## Project Structure

```
FindJobs-Agent/
├── FrontEnd/                # React frontend
│   ├── src/
│   │   ├── components/      # Page components
│   │   │   ├── JobsPage.tsx       # Job browsing
│   │   │   ├── ResumePage.tsx     # Resume analysis
│   │   │   └── InterviewPage.tsx  # AI interview
│   │   └── App.tsx
│   └── package.json
├── findjobs/                # The package: crawler, matcher, resume, interview, pipeline
│   ├── pipeline.py          # Main pipeline; also the `findjobs` CLI entry
│   ├── job_agent.py         # LLM job analysis agent
│   ├── api_server.py        # Flask API server
│   ├── storage.py           # SQLite store: jobs, applications, resumes, interviews (jobs.db)
│   ├── interview_agent.py   # AI interview module
│   ├── resume_parser.py     # Resume parser
│   └── ...                  # crawlers, scoring, LLM client, demo stub
├── data/                    # Label library + taxonomy + demo fixtures
├── config/                  # llm_config.json and deployment configs
├── docs/                    # API reference and project notes
├── scripts/                 # Helpers: demo seeding, sample resume generator, crawler smoke test
├── tests/                   # pytest suite
├── pyproject.toml
└── requirements.txt
```

## Quick Start

### Prerequisites
- Python 3.10+
- Node.js 18+
- Chrome (required for Selenium crawler)

### 1. Clone the repo
```bash
git clone https://github.com/he-yufeng/FindJobs-Agent.git
cd FindJobs-Agent
```

### 2. Install the backend
```bash
pip install findjobs-agent   # straight from PyPI
# or, for development from this repo:
pip install -e .
```

### 3. Set up your API key
Export `OPENAI_API_KEY=sk-your-api-key-here` (or `OPENAI_BASE_URL` and `LLM_MODEL` for another OpenAI-compatible provider). In a source checkout you can also keep the key in a root-level `API_key-openai.md` file, one key per line; environment variables are the simplest option for `pip install findjobs-agent`.

### 4. Start the backend
```bash
python -m findjobs.api_server
```

### 5. Start the frontend
```bash
cd FrontEnd
npm install
npm run dev
```

### 6. Open the app
Visit http://localhost:5173 in your browser.

## Data Pipeline

`findjobs` chains crawl → analyze → score → serve. Run the whole thing, or a single stage:

```bash
findjobs                                                        # crawl + analyze + build site data
python -m findjobs.job_crawler_v2 -c tencent netease amazon -m 300   # crawl only (--list shows companies)
findjobs --analyze-only --max-jobs 50                           # analyze only (for testing)
```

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

`data/latest_jobs.json` holds the latest snapshot: 1,180 postings across these four (refreshed 2026-09-24), committed so the pipeline has real data to chew on without a fresh crawl. `data/latest_enriched.jsonl` is the same set after LLM analysis (degree, major requirement, scored skill tags, job family), so the site and the matcher work out of the box with zero API spend.

Skill tags only mean "the model found a genuine match in the technical label library": planning/design/operations jobs are never force-labeled, so an empty tag list is a legitimate result that reads as "non-technical role", not missing data.

Alibaba and JD stay in the registry as Selenium adapters and want a local Chrome plus `webdriver-manager`. The legacy `-c meituan` Selenium adapter also remains, while `--meituan` uses the public JSON source above without a browser. The other 2023-era adapters (Baidu, Kuaishou, Xiaomi, Bilibili, DiDi, Pinduoduo, Huawei, NIO, XPeng, Li Auto, OPPO, VIVO, SenseTime, MiHoYo, SHEIN, Shopee, KE, Yuanfudao, Zuoyebang, Zhilian, Lagou, Microsoft, Google) all failed the 2026-10-13 verification, mostly WAF gates or moved endpoints, and were removed from the registry; their code stays in git history as repair reference, and an issue asking for one moves it up the queue.

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/health` | GET | Health check |
| `/api/resume/upload` | POST | Upload a PDF resume, returns parsed info + skill scores |
| `/api/resume/<id>` | GET | Resume details |
| `/api/resume/file/<id>` | GET | Original PDF |
| `/api/jobs` | GET | List job postings |
| `/api/jobs/match` | POST | Match a resume against jobs: returns sorted matches with `matched_skills` and `missing_skills`, plus ranked `top_skill_gaps` (`{"resume_id": "..."}`) |
| `/api/interview/start` | POST | Start a mock interview, returns `session_id` |
| `/api/interview/<id>/message` | POST | Send an answer, get score + next question, stage, status, and answered count |
| `/api/interview/<id>/finish` | POST | Mark an active interview completed and keep its transcript; repeated calls preserve `finished_at` |
| `/api/interview` | GET | List interview sessions newest first |
| `/api/interview/<id>` | GET | Session detail with transcript and completion metadata |
| `/api/applications` | GET | Application board: status per tracked job; `?due=overdue` or `?due=today` filters by follow-up date |
| `/api/applications/summary` | GET | Pipeline digest: per-status counts, follow-up buckets and status-change events in the last seven days |
| `/api/applications/export.csv` | GET | Download the application board as UTF-8 CSV (with BOM) including job title, company, status, note, follow-up date and last update |
| `/api/applications/import.csv` | POST | Import the board CSV (multipart `file` or raw body); validates every row first and returns created/updated/unchanged counts or per-row errors |
| `/api/applications/calendar.ics` | GET | Download a follow-up calendar: one all-day iCalendar event per tracked job with a follow-up date, including status and note |
| `/api/applications/<job_id>` | PUT | Set or update an application's status, note, and optional `follow_up_at` (`YYYY-MM-DD`, or `null` to clear); real changes append a history event |
| `/api/applications/<job_id>/history` | GET | Timestamped status history for one application, newest first; unknown jobs return 404 |
| `/api/applications/<job_id>` | DELETE | Remove a job and its history from the board |

## Roadmap

Crawl, analyze, resume match, mock interview, and the application board all work end to end. Voice input and playback now sit on top of the existing interview flow, so the remaining item here is widening the funnel:

- **More job sources** — extend the crawler beyond the current company set to job boards and aggregators, so matching isn't limited to a fixed list.

## Related Projects

FindJobs-Agent is one of the applied agents I've built. A few others you might find useful:

- **[CoreCoder](https://github.com/he-yufeng/CoreCoder)** — want to understand how a coding agent really works? Read the whole ~1k-line engine end to end, not a black box.
- **[RepoWiki](https://github.com/he-yufeng/RepoWiki)** — dropped into an unfamiliar codebase? It gives you a guided wiki and a where-to-start reading path, a self-hostable DeepWiki alternative.
- **[ContractGuard](https://github.com/he-yufeng/ContractGuard)** — catch the risky clauses before you sign: it reads contracts and flags the dangerous bits.
- **[GitSense](https://github.com/he-yufeng/GitSense)** — want to contribute to open source? It finds issues worth your time and gauges whether your PR will get merged.
- **[CodeABC](https://github.com/he-yufeng/CodeABC)** — understand any codebase even if you don't code, built for non-programmers.

## Contributing

Issues and pull requests are welcome!

## License

MIT License
