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
- **Resume parsing & matching** — parses PDF and Word (.docx) resumes, scores skills, and computes a case-insensitive job-resume match percentage.
- **Skill gaps and match breakdown**: `/api/jobs/match` returns the ranked top-10 `top_skill_gaps` summary alongside each job's `matched_skills` and `missing_skills`. The jobs page highlights matched skills in green and missing ones in amber, shows matched and missing counts on every card, and adds a top-gaps panel so candidates can see which requirements recur across the current job list.
- **Application tracking**: keeps status and notes on a persistent board, with an optional `YYYY-MM-DD` follow-up date per job. The board flags overdue and today’s follow-ups and can filter either group; no external notification service is required. Every real change to status, note or follow-up date appends a timestamped history event, and the history button on each row opens the timeline from bookmark to the current stage. Older databases get one baseline event from the stored row on first open. `GET /api/applications/summary` adds a pipeline digest: counts per status, overdue/today/next-7-days/unscheduled follow-up buckets and the number of status-change events in the last seven days, so the board can be reviewed at a glance. `GET /api/applications/export.csv` downloads the same board as UTF-8 CSV with a BOM for spreadsheet tools, including job title, company, status, note, follow-up date and last update; the board header links to it. `POST /api/applications/import.csv` accepts the same CSV (multipart `file` or raw body), validates every row before writing, restores missing job title and company rows, treats unchanged rows as no-ops without adding history, and rejects the whole file with row errors on unknown statuses, bad dates, or missing or duplicate job ids; the board header has an import button. `GET /api/applications/calendar.ics` exports every tracked job that has a follow-up date as an all-day iCalendar event (status and note in the description), with CRLF line endings and RFC 5545 escaping and folding; the board header also links to a downloadable `.ics`.
- **AI mock interview**: generates questions from any job description and runs a multi-turn interview with real-time feedback. Sessions persist in SQLite; completed sessions keep the averaged score from every answer and the final feedback report, saved history shows the score, and the interview page reloads saved job context after an API restart. The history panel opens completed transcripts for review, resumes unfinished interviews, and marks a session completed when the feedback report is reached or the candidate ends it early. `GET /api/interview/<id>/report.md` downloads a Markdown report with per-question scores, feedback, strengths, improvements, and the final summary; `GET /api/interview/<id>/report.json` returns the same saved facts as a structured JSON attachment.
- **Voice mock interviews** — the interview room can read interviewer replies aloud message by message or with the opt-in auto-read toggle, and a microphone button fills the answer box with browser speech recognition before you send it. It uses the browser's native speech synthesis and recognition APIs, disables controls with an explanation when a browser lacks them, reports permission and microphone errors inline, and keeps the same interview API and transcript flow. Support and microphone permission vary by browser; Chrome and Edge cover both directions, and the app needs no extra key or backend for voice.
- **Demo mode**: run `python -m findjobs.api_server --demo` (or set `FINDJOBS_DEMO=1`) for the full app offline with bundled sample jobs, sample resume, and a deterministic stub LLM instead of a paid key. Demo reads and seeds `jobs.demo.db`; live runs stay on `jobs.db`, and `FINDJOBS_DB` or `--db` overrides either path.
- **SQLite persistence** — analyzed postings are stored in a local `jobs.db`; existing CSV data is migrated automatically on first run, with CSV/JSON as fallback. Uploaded resumes and mock-interview transcripts live in the same database, so restarting the API server no longer wipes them. Demo mode keeps its own `jobs.demo.db`, so sample data never leaks into a live database.
- **Structured job metadata and filters** — salaries, publication/expiry dates, remote/workplace type, and seniority from the source adapters are persisted in `jobs.db` and returned by `/api/jobs`; older databases get the new columns automatically. The jobs page shows the real salary, date, and remote badge, and can filter for remote roles or postings from the last 7/30 days and sort by match score or newest posting.
- **Incremental crawls** — `python pipeline.py --incremental` keeps a seen-ledger in `jobs.db`: postings a previous run already fetched skip the analysis step and the LLM budget, and sources that list newest-first (Tencent, verified against the live API) stop paging once a full page is already-seen. Repeats report "pulled X, new Y" per source; a run with nothing new skips analysis and export entirely.
- **Offline regression evals** — `python -m evals.run_matching_eval` pins matcher ordering, scores, matched/missing skills and top skill gaps on synthetic resumes and job lists; the tagging and interview fixtures remain opt-in with `FINDJOBS_EVAL=1`.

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

### Job sources

Bundled adapters cover company career sites (Tencent, ByteDance, NetEase, Amazon, DJI, Ctrip), key-less boards (Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Personio, Breezy HR, Workday, Meituan), and remote feeds (Remotive, freehire, Himalayas, Remote OK, Jobicy, We Work Remotely, Working Nomads, Landing.jobs, Jobspresso, Arbeitnow, Workable, Hacker News, FreshRemoteRoles). Each is opt-in with a `--<name>` flag and needs no API key; `--list` shows the verified entries. See [docs/SOURCES.md](docs/SOURCES.md) for full flags, endpoints, and live-verification notes.

**Pluggable job sources.** Crawlers, third-party APIs, and local JSON files share one `JobSource` interface (`findjobs/job_source.py`): implement `name` + `fetch()` returning canonical job dicts, then call `register_source(...)`. The pipeline walks the registry, dedupes across sources, and `pipeline.step1_crawl_jobs(sources=[...])` accepts a custom replacement list.

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/health` | GET | Health check |
| `/api/resume/upload` | POST | Upload a PDF resume, returns parsed info + skill scores |
| `/api/resume/<id>` | GET | Resume details |
| `/api/resume/file/<id>` | GET | Original PDF or DOCX |
| `/api/jobs` | GET | List job postings with cleaned, deduplicated `required_skills`; optional `q`, `company`, `location`, `skill`, `remote`, `limit`, `offset` filters |
| `/api/jobs/match` | POST | Match a resume against jobs: returns sorted matches with `matched_skills` and `missing_skills`, plus ranked `top_skill_gaps` (`{"resume_id": "..."}`) |
| `/api/interview/start` | POST | Start a mock interview, returns `session_id` |
| `/api/interview/<id>/message` | POST | Send an answer, get score + next question, stage, status, and answered count |
| `/api/interview/<id>/finish` | POST | Mark an active interview completed and keep its transcript; repeated calls preserve `finished_at` |
| `/api/interview` | GET | List interview sessions newest first, including `average_score` and `final_feedback` |
| `/api/interview/<id>` | GET | Session detail with transcript, completion metadata, `average_score` and `final_feedback` |
| `/api/interview/<id>/report.md` | GET | Download a Markdown report with per-question scores, feedback, strengths, improvements, and the final summary |
| `/api/interview/<id>/report.json` | GET | Download the same saved report as structured JSON for scripts and downstream tools |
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
