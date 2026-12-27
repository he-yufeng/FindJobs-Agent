<div align="center">

<img src="docs/banner.png" alt="FindJobs-Agent" width="100%">

[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![PyPI](https://img.shields.io/pypi/v/findjobs-agent.svg)](https://pypi.org/project/findjobs-agent/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![CI](https://github.com/he-yufeng/FindJobs-Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/he-yufeng/FindJobs-Agent/actions/workflows/ci.yml)

**[English](README.md) · [中文](README_CN.md)** &nbsp;·&nbsp; [两分钟演示](#两分钟跑个演示demo-模式) · [快速开始](#快速开始) · [工作流程](#工作流程) · [核心功能](#核心功能)

</div>

---

## 简介

一个集成了岗位数据爬取、LLM 智能分析、简历解析和 AI 模拟面试的全栈求职辅助系统。

<p align="center">
  <img src="assets/full-journey-demo.gif" alt="全流程演示：爬取 → LLM 分析 → 技能缺口 → 模拟面试" width="100%">
</p>

<p align="center"><em>一条命令跑完整条链路，全程离线：56 个示例岗位爬取并结构化、简历×岗位技能缺口分析、一场带反馈报告的模拟面试。运行 <code>python examples/full_journey_demo.py</code> 即可复现。</em></p>

## 两分钟跑个演示（Demo 模式）

不想先配 API Key，也能把整套流程完整跑一遍。Demo 模式完全离线：

```bash
pip install findjobs-agent        # 源码检出可用 pip install -e .
python -m findjobs.api_server --demo   # 后端 :5000，首次启动自动写入示例岗位
cd FrontEnd && npm install && npm run dev   # 前端 :5173
```

`--demo`（或环境变量 `FINDJOBS_DEMO=1`）会使用独立的 `jobs.demo.db`，从随包内置的 `sample_jobs.json` 写入 56 条手工编写的示例岗位（覆盖爬虫支持的那些公司）；正式（live）运行继续使用 `jobs.db`，两边数据不会混在一起，`FINDJOBS_DB` 或 `--db PATH` 可以显式覆盖路径。所有 LLM 调用改走 `demo_llm.py` 里的确定性离线桩，根据 prompt 内容生成回答，不发任何网络请求，即使本地已经配了 Key。启动日志会打印内置示例简历的路径，在简历页上传它，就能把简历解析、岗位匹配、三阶段模拟面试和投递看板整条链路体验一遍。后端以 Demo 模式运行时，导航栏会多出一个「Demo」小标记，`GET /api/health` 会返回 `demo`、`mode`（`demo` 或 `live`）和当前 `database` 文件名。示例数据已经打进 PyPI 的 wheel，装完即可直接体验两分钟演示。

两个演示数据文件都可以重新生成：`python scripts/seed_demo_data.py` 和 `python scripts/make_sample_resume.py`。

## 工作流程

四块拼成一条链路：爬虫从各公司招聘页抓岗位，LLM 逐条读出岗位要求和技能，简历解析后跟这些要求打分匹配，任意一个岗位都能拿它的 JD 直接发起一场 AI 模拟面试。React 前端把这几步串起来，让你从「外面有哪些岗」一路走到「我来练练这家」，全程不用离开应用。

![FindJobs-Agent 架构](docs/architecture.png)

## 核心功能

- **智能岗位爬虫** — 从腾讯、网易、字节跳动、Amazon 等抓取岗位，支持 API 与 Selenium 双模式，自动清洗和标准化。
- **LLM 智能分析** — 自动提取学历/专业要求，给技能标签打重要性分（1-5），并按岗位族谱分类。
- **简历解析与匹配** — 解析 PDF/Word 简历、给技能打分，算出不区分大小写的岗位-简历匹配度。
- **技能缺口与匹配明细**：`/api/jobs/match` 除每个岗位的 `matched_skills` 和 `missing_skills` 外，还会返回按缺口出现频次排序的 `top_skill_gaps`（最多 10 项）。岗位页用绿色标出已匹配技能、黄色标出待补齐技能，每张卡片显示已匹配和待补齐数量，并在列表上方汇总当前岗位里最常出现的技能缺口，方便求职者优先补齐。
- **投递跟进看板**：持久保存每个岗位的状态和备注，还可记录 `YYYY-MM-DD` 格式的下次跟进日期。看板会标出已逾期和今天到期的岗位，也能按这两类筛选，不依赖外部通知服务。每次状态、备注或跟进日期实际变化都会追加一条带时间的状态历史，点击每行的历史按钮可以查看从收藏到当前状态的完整时间线；旧数据库里已有的投递记录会在首次打开时补上一条基线记录。`GET /api/applications/summary` 额外给出看板汇总：各状态数量、已逾期/今天/未来七天/未安排的跟进分布，以及最近七天的状态变更条数，方便一眼回顾整个投递漏斗。`GET /api/applications/export.csv` 把同一份看板导出为带 BOM 的 UTF-8 CSV（含岗位标题、公司、状态、备注、跟进日期和最后更新时间），表格软件可直接打开；看板标题栏提供导出入口。`POST /api/applications/import.csv` 接收同一格式的 CSV（multipart `file` 或原始请求体），先校验全部行再写入，缺失的岗位标题和公司会一并恢复，未变化的行不写历史记录；遇到非法状态、日期、缺失或重复的 job_id 会整份拒绝并返回行号错误；看板标题栏提供导入入口。`GET /api/applications/calendar.ics` 把所有设置了下一次跟进日期的投递导出为全天 iCalendar 事件（描述中包含状态和备注），使用 CRLF 换行并遵循 RFC 5545 的转义与折行规则；看板标题栏也提供 `.ics` 下载入口。
- **AI 模拟面试** — 基于任意岗位 JD 生成针对性问题，多轮对话面试并实时反馈。会话保存在 SQLite 中；面试页会列出当前岗位的历史记录，可查看已完成面试的完整对话、继续未结束的面试，并在进入反馈报告或提前结束时把会话标记为已完成。
- **语音模拟面试** — 面试室可单条朗读面试官回复，也可开启自动朗读；输入框旁的麦克风按钮用浏览器语音识别把回答填入文本框，确认后再发送。功能基于浏览器原生语音合成与识别 API，不支持时会禁用按钮并给出说明，权限和麦克风错误在输入框下方提示，面试接口与记录流程保持不变。可用性和麦克风授权取决于浏览器，Chrome 和 Edge 双向支持较完整，前端不需要额外 Key 或后端服务。
- **Demo 模式**：运行 `python -m findjobs.api_server --demo`（或设 `FINDJOBS_DEMO=1`）即可离线跑通整个应用，内置示例岗位、示例简历、确定性桩 LLM 都备好了，不需要付费 Key。Demo 只读写 `jobs.demo.db`，live 运行留在 `jobs.db`，也可用 `FINDJOBS_DB` 或 `--db` 显式指定路径。
- **SQLite 持久化** — 分析结果写入本地 `jobs.db`，首次启动自动迁移已有的 CSV 数据，数据库为空时回退原 CSV/JSON 路径。上传的简历和模拟面试记录也存在同一个库里，重启 API 服务不再丢失。Demo 模式使用独立的 `jobs.demo.db`，示例数据不会混进正式数据库。
- **结构化岗位元数据与筛选** — 各数据源归一出的薪资、发布/过期日期、远程/办公方式与资历会写入 `jobs.db` 并由 `/api/jobs` 返回，旧数据库自动补齐新列。岗位页展示真实薪资、发布日期与远程徽标，并支持只看远程、近 7/30 天发布筛选以及按匹配度或最新发布排序。
- **增量爬取** — `python pipeline.py --incremental` 在 `jobs.db` 里维护一份已见账本：之前爬过的岗位不再进入分析和 LLM 预算；按更新时间倒序返回的源（腾讯，已对线上 API 核实）在一整页都是已见岗位时提前停止翻页。每个源都会报告「拉到 X、新岗位 Y」；一趟没有任何新岗位时直接跳过分析和导出。

## 项目结构

```
FindJobs-Agent/
├── FrontEnd/                # React 前端
│   ├── src/
│   │   ├── components/      # 页面组件
│   │   │   ├── JobsPage.tsx       # 岗位浏览
│   │   │   ├── ResumePage.tsx     # 简历分析
│   │   │   └── InterviewPage.tsx  # AI 面试
│   │   └── App.tsx
│   └── package.json
├── findjobs/                # 包本体：爬虫、匹配、简历、面试、流水线
│   ├── pipeline.py          # 主流水线，也是 `findjobs` CLI 入口
│   ├── job_agent.py         # LLM 岗位分析 Agent
│   ├── api_server.py        # Flask API 服务
│   ├── storage.py           # SQLite 存储：岗位、投递状态、简历、面试记录（jobs.db）
│   ├── interview_agent.py   # AI 面试模块
│   ├── resume_parser.py     # 简历解析
│   └── ...                  # 爬虫、评分、LLM 客户端、demo 桩
├── data/                    # 标签库 + 岗位分类体系 + 演示数据
├── config/                  # llm_config.json 与部署配置
├── docs/                    # API 参考与项目文档
├── scripts/                 # 辅助脚本：演示数据写入、示例简历生成、爬虫冒烟测试
├── tests/                   # pytest 测试
├── pyproject.toml
└── requirements.txt
```

## 快速开始

### 环境要求
- Python 3.10+
- Node.js 18+
- Chrome 浏览器（Selenium 爬虫需要）

### 1. 克隆项目
```bash
git clone https://github.com/he-yufeng/FindJobs-Agent.git
cd FindJobs-Agent
```

### 2. 安装后端依赖
```bash
pip install findjobs-agent   # 直接从 PyPI 装
# 或者本仓开发模式：
pip install -e .
```

### 3. 配置 API Key
导出 `OPENAI_API_KEY=sk-your-api-key-here`（换兼容 OpenAI 的服务时同时设 `OPENAI_BASE_URL` 和 `LLM_MODEL`）。源码检出也可以在仓库根放 `API_key-openai.md`，每行一个 key；用 `pip install findjobs-agent` 安装时直接设环境变量最省事。

### 4. 启动后端服务
```bash
python -m findjobs.api_server
```

### 5. 启动前端
```bash
cd FrontEnd
npm install
npm run dev
```

### 6. 访问应用
打开浏览器访问 http://localhost:5173

## 数据处理流程

`findjobs` 把爬取 → 分析 → 评分 → 展示串成一条链路。可以整条跑，也可以只跑某一步：

```bash
findjobs                                                        # 爬取 + 分析 + 生成网站数据
python -m findjobs.job_crawler_v2 -c tencent netease amazon -m 300   # 仅爬取（--list 查看支持的公司）
findjobs --analyze-only --max-jobs 50                           # 仅分析（测试）
```

另有一个可选的聚合源：[freehire.me](https://freehire.me) 是开源 IT 职位聚合站，公开 API 免 key，搜索结果自带完整 markdown JD 和公司官方 ATS 投递链接，不用二次抓详情页。默认关闭，用 `--freehire` 打开，也可以单独跑：

```bash
findjobs --freehire --freehire-query "backend"                    # 公司爬虫之外再拉 freehire
python -m findjobs.freehire_source -q "ml engineer" --skills python,pytorch --countries us,de -m 100
python -m findjobs.freehire_source --list-facets skills           # 查看实时筛选词表（skill slug、国家码等）
```

**数据源可插拔**。爬虫、第三方招聘 API、本地 JSON 文件统一走 `JobSource` 接口（`findjobs/job_source.py`）：实现 `name` + `fetch()` 返回统一 schema 的岗位字典，然后 `register_source(...)` 挂上即可，不用改 pipeline 代码。pipeline 只遍历注册表（默认公司爬虫组，开 `--freehire` 时追加聚合源），跨源自动去重；`pipeline.step1_crawl_jobs(sources=[...])` 也接受整体替换的自定义源列表。

第三个内置源 [Remotive](https://remotive.com) 把覆盖面扩到全品类远程岗（公开 API 同样免 key）。与聚合适配器不同，它是不起子进程的直接 `JobSource`，自己实例化或挂进注册表都行：

```python
from findjobs.job_source import register_source
from findjobs.remotive_source import RemotiveSource

register_source(RemotiveSource(search="llm", category="software-dev", limit=100))
# 或者整管线换源：
# pipeline.step1_crawl_jobs(sources=[RemotiveSource(limit=100)])
```

第四个内置源 **Greenhouse** 走 Anthropic、Databricks、Scale AI、Figma、Coinbase 等海外公司使用的公开招聘板 API：免 key，一个公司一次调用返回全部在招岗位和完整 JD，HTML 内容先解码转纯文本再交给分析器。默认关闭，用 `--greenhouse` 打开，也可以单独跑：

```bash
findjobs --greenhouse --greenhouse-companies anthropic,databricks --greenhouse-max 200
python -m findjobs.greenhouse_source -c anthropic,scaleai -m 100
```

第五个内置源 **Lever** 读取 Palantir、Spotify、Shield AI 等公司使用的公开招聘板 API，一次调用返回全部在招岗位、团队、地点、雇佣类型、纯文本 JD 和申请链接；默认关闭：

```bash
findjobs --lever --lever-companies palantir,spotify --lever-max 100
python -m findjobs.lever_source -c palantir -m 50
```

第六个内置源 **SmartRecruiters** 读取免 key 的公开 Postings API，按 `offset` / `limit` / `totalFound` 服务端分页，并通过每条岗位的 `ref` 补齐完整 JD、任职要求、发布日期、工作方式和申请链接；重复页会停止翻页，详情失败保留列表摘要；默认关闭：

```bash
findjobs --smartrecruiters --smartrecruiters-companies smartrecruiters --smartrecruiters-max 100
python -m findjobs.smartrecruiters_source -c smartrecruiters -m 50
```

第七个内置源 **美团** 读取免 key 的公开招聘 JSON API，分页参数放在嵌套的 `page` 对象（`pageNo` / `pageSize` / `totalPage`）；每条岗位自带职责、任职要求、城市、岗位族和刷新时间，无需详情补齐，也无需本地浏览器；默认关闭：

```bash
findjobs --meituan --meituan-max 100
python -m findjobs.meituan_source -m 50
```

第八个内置源 **Arbeitnow** 读取免 key 的公开岗位 JSON API，按 `page` 参数分页（每页 300 条，`links.next` 指向下一页）；每条岗位自带公司、标题、HTML 描述（原始 HTML 和实体转义两种形式都会转成纯文本）、地点、标签、岗位类型、远程标记、申请链接和创建时间，无需详情补齐；默认关闭：

```bash
findjobs --arbeitnow --arbeitnow-max 100
python -m findjobs.arbeitnow_source -m 50
```

第九个内置源 **Himalayas** 读取免 key 的公开远程岗位 JSON API，按 `nextCursor` 游标分页（每页最多 20 条，响应里的不透明游标原样带回）；每条岗位自带公司、标题、HTML 描述、薪资范围与周期、资历、地点和时区限制、分类、发布与过期时间、申请链接和规范 `guid`，无需详情补齐。重复页或重复游标会立即停止翻页，不会死循环；默认关闭：

```bash
findjobs --himalayas --himalayas-max 100
python -m findjobs.himalayas_source -m 50
```

第十个内置源 **Remote OK** 读取免 key 的公开远程岗位列表 `remoteok.com/api`。数组首条是 API 条款说明，会被跳过；其余岗位自带公司、标题、HTML 描述、地点、标签、薪资范围、发布日期和 Remote OK 申请链接，无需详情补齐。适配器把 Remote OK 岗位链接保留在 `source_url` 以符合署名要求，所有岗位标记为远程，薪资上下界为正数时写成 USD 年薪。默认关闭：

```bash
findjobs --remoteok --remoteok-max 100
python -m findjobs.remoteok_source -m 50
```

第十一个内置源 **Jobicy** 读取免 key 的公开远程岗位 JSON API `jobicy.com/api/jobs`，按 `count`（每页最多 50 条）和不透明的 `nextCursor` 游标分页。每条岗位自带公司、标题、HTML 描述、行业、岗位类型与职级、地点、发布与过期日期、薪资范围与周期和 Jobicy 岗位链接，无需详情补齐。按照 Jobicy API 的 friendly notice，适配器明确署名 Jobicy，并把 `source_url` 和 `apply_url` 都指向 feed 提供的岗位原链接。重复页或重复游标会立即停止翻页，不会死循环；默认关闭：

```bash
findjobs --jobicy --jobicy-max 100
python -m findjobs.jobicy_source -m 50
```

第十二个内置源 **We Work Remotely** 读取免 key 的公开 RSS `weworkremotely.com/remote-jobs.rss`（最新 100 条、无分页，重复 guid 会跳过）。每条岗位自带以第一个冒号分隔的公司与职位标题、地区/州/国家、技能、分类、雇佣类型、HTML 描述、发布与过期日期、规范岗位链接和 logo 链接，无需详情补齐。适配器把每行标为远程，把 HTML 描述清成纯文本，`source_url` 和 `apply_url` 都保留规范岗位链接以署名 We Work Remotely，并按配置上限截断。默认关闭：

```bash
findjobs --weworkremotely --weworkremotely-max 100
python -m findjobs.weworkremotely_source -m 50
```

第十三个内置源 **Working Nomads** 读取免 key 的公开远程岗位 JSON 列表 `workingnomads.com/api/exposed_jobs/`（无分页）。每条岗位自带公司、标题、HTML 描述、分类、地点、逗号分隔标签与发布时间，以及 Working Nomads 岗位跳转链接，无需详情补齐。适配器把每行标为远程，把 HTML 描述清成纯文本，`source_url` 和 `apply_url` 都保留岗位链接以署名 Working Nomads，并按配置上限截断。默认关闭：

```bash
findjobs --workingnomads --workingnomads-max 100
python -m findjobs.workingnomads_source -m 50
```

第十四个内置源 **Landing.jobs** 读取免 key 的公开岗位 API `landing.jobs/api/v1/jobs`，通过 `limit`（单页最多 50 条）和 `offset` 分页。每条岗位自带标题、HTML 职责描述、主要任职要求、加分项、福利、地点、远程标记、岗位类型、标签、薪资区间与币种、发布和过期日期，以及 Landing.jobs 岗位链接，无需详情补齐。列表响应不含公司字段，适配器从岗位 URL 的 `/at/<slug>/...` 提取公司 slug，同时写入 `company_name` 和 `company_slug`。它把各段 HTML 清成纯文本，`source_url` 和 `apply_url` 都保留岗位链接，遇到空页或重复页立即停止翻页。默认关闭：

```bash
findjobs --landingjobs --landingjobs-max 100
python -m findjobs.landingjobs_source -m 50
```

第十五个内置源 **Recruitee** 读取免 key 的公开 offers API `https://{company}.recruitee.com/api/offers/`，按公司 subdomain 一次调用。每条 offer 自带标题、部门、地点、HTML 描述与任职要求、雇佣类型、remote/hybrid/on-site 标记、薪资上下界与币种/周期、标签、发布/更新/关闭日期和 Recruitee 的 careers URL 与 apply URL。只保留 published 状态的岗位；适配器把 HTML 清成纯文本，`source_url` 保留 careers URL，`apply_url` 用申请链接，返回 404 的招聘板直接跳过。默认关闭：

```bash
findjobs --recruitee --recruitee-companies bunq,personio --recruitee-max 100
python -m findjobs.recruitee_source -m 50
```

第十六个内置源 **Jobspresso** 读取免 key 的公开 RSS `jobspresso.co/feed/?post_type=job_listing`（最新 20 条、无分页）。每条 item 自带职位标题、形如 `Company<br>⚲&nbsp;United States` 的 `dc:creator`（适配器拆成公司与地点）、`link`/`guid` 里的规范岗位链接、RFC 2822 发布时间、`content:encoded` 里的完整 HTML 描述（为空时回退到 `description`）、post id 和公司 logo。所有岗位标记为远程，描述清成纯文本，`source_url` 和 `apply_url` 都保留规范岗位链接。默认关闭：

```bash
findjobs --jobspresso --jobspresso-max 100
python -m findjobs.jobspresso_source -m 50
```

第十七个内置源 **Workable** 读取免 key 的公开职位搜索 API `jobs.workable.com/api/v1/jobs`，支持 `query`、`location`、`workplace`（`remote` / `hybrid` / `on_site`）筛选和 `nextPageToken` 分页（每页 20 条）。每条岗位自带公司、标题、HTML 描述/任职要求/福利、地点、工作方式、雇佣类型、发布时间和规范 Workable 岗位链接，无需详情补齐。适配器保留公司网站与 logo，把各段 HTML 清成纯文本，只有 `remote` 岗位标记为远程，遇到重复游标立即停止翻页。默认关闭：

```bash
findjobs --workable --workable-query "software engineer" --workable-location "United States" --workable-workplace remote --workable-max 100
python -m findjobs.workable_source -q "software engineer" -m 50
```

筛选词表（技能 slug、国家码、枚举值）运行时从 `/api/v1/jobs/facets` 拉取，代码里不硬编码。

第十八个内置源 **Hacker News Who is hiring?** 通过 Algolia 公开搜索与条目 API（免 key）读取每月 `Ask HN: Who is hiring?` 线程：自动找最近一期 `whoishiring` 帖子（也可以用 `--hackernews-thread` 指定线程 item id），一次拉取线程并把每条顶层评论归一为岗位。首段常见的 `Company | Role | Location | ...` 会按竖线拆分（字段实际是工作方式或雇佣类型时回退为首行文本），HTML 清成纯文本，第一个外部 http(s) 链接作为申请链接，HN 评论固定链接保留在 `source_url`；首行里的 remote / hybrid / onsite 标记会写入工作方式，`--hackernews-max` 控制上限。默认关闭：

```bash
findjobs --hackernews --hackernews-max 100
python -m findjobs.hackernews_source -m 50 --thread 50716606
```

### 岗位数据来源

爬虫注册表只收实测存活的适配器（`--list` 可查），全部走各家招聘官网面向求职者的公开职位 API，不需要登录、不需要 key、不绕反爬。

最近一次全量验证在 2026-10-13（`python scripts/verify_crawlers_v2.py` 可随时重跑）：6 家定向爬虫是活源；Remotive 远程聚合源 2026-09-17 实测可用：

| 来源 | 接口 | 说明 |
|------|------|------|
| 腾讯 | `careers.tencent.com` 查询 API | 单次最多拉 400 条 |
| 字节跳动 | `jobs.bytedance.com` 门户 API | 已切到现在的 POST 请求格式，旧的 GET 已失效 |
| 网易 | 公开搜索 API | 社招 + 校招 |
| Amazon | `amazon.jobs` 搜索 API | 全球岗位，支持按国家过滤 |
| 大疆 | Moka ATS（`apply.careers.dji.com`）| 社招；接口响应是 AES 加密，本地解密（pycryptodome） |
| 携程 | Moka ATS（`app.mokahr.com`）| 校招频道；适配器实测健康，2026-10 当期 0 在招 |
| Remotive | `remotive.com/api/remote-jobs` | 免 key 远程岗聚合，JD 全文（HTML 已转纯文本）和申请链接一次给齐 |
| Ashby 招聘板 | `api.ashbyhq.com/posting-api/job-board/{company}` | OpenAI、Perplexity、Notion、Linear、Ramp 等海外公司在用的免 key 招聘板 API，一次调用返回全部在招岗位（含完整 JD 纯文本）。`--ashby` 开启，`--ashby-companies` 自选公司 slug，2026-10-22 实测在线 |
| Greenhouse 招聘板 | `boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true` | Anthropic、Databricks、Scale AI、Figma、Coinbase 等公司在用的免 key 招聘板 API，一次调用返回全部在招岗位（含完整 JD，已解 HTML 转义并转纯文本）。`--greenhouse` 开启，`--greenhouse-companies` 自选板 token，2026-12-16 实测在线 |
| Lever 招聘板 | `api.lever.co/v0/postings/{company}?mode=json` | 免 key Postings API；返回标题、团队、地点、雇佣类型、纯文本 JD 与申请链接。`--lever` 开启并配 `--lever-companies`，默认 `palantir,spotify,shieldai`，2026-12-17 实测在线 |
| SmartRecruiters 招聘板 | `api.smartrecruiters.com/v1/companies/{company}/postings` | 免 key 分页 Postings API 加逐岗详情补齐，返回完整 JD、任职要求、发布日期、工作方式与申请链接。`--smartrecruiters` 开启并配 `--smartrecruiters-companies`，2026-12-17 实测在线 |
| 美团 | `zhaopin.meituan.com/api/official/job/getJobList` | 免 key 公开招聘 JSON API，嵌套 `page` 分页；每条岗位含职责、任职要求、城市和岗位族。`--meituan` 开启并配 `--meituan-max`，无需浏览器，2026-12-17 实测在线（3,460 条在招） |
| Arbeitnow | `arbeitnow.com/api/job-board-api` | 免 key 公开 JSON 岗位 API，按 `page` 分页（每页 300 条）；自带清洗后的完整 JD、标签、岗位类型、远程标记、地点与申请链接。`--arbeitnow` 开启并配 `--arbeitnow-max`，2026-12-18 实测在线（首页 300 条且有下一页） |
| Himalayas | `himalayas.app/jobs/api` | 免 key 公开远程岗位 JSON API，按 `nextCursor` 游标分页（每页最多 20 条）；自带清洗后的完整 JD、薪资范围与周期、资历、分类、地点/时区限制、发布/过期时间与申请链接。`--himalayas` 开启并配 `--himalayas-max`，2026-12-18 实测在线（两页游标共 25 条且无重复） |
| Remote OK | `remoteok.com/api` | 免 key 公开远程岗位 JSON 列表；首条是条款说明，岗位含公司、标题、HTML 描述、地点、标签、薪资范围、发布日期与 Remote OK 申请链接。`--remoteok` 开启并配 `--remoteok-max`，2026-12-18 实测在线 |
| Jobicy | `jobicy.com/api/jobs` | 免 key 公开远程岗位 JSON API，按 `count` 与 `nextCursor` 游标分页（每页最多 50 条）；自带公司、标题、HTML 描述、行业、岗位类型与职级、地点、薪资范围与周期、发布/过期日期和 Jobicy 岗位链接。`--jobicy` 开启并配 `--jobicy-max`，2026-12-19 实测在线 |
| We Work Remotely | `weworkremotely.com/remote-jobs.rss` | 免 key 公开远程岗位 RSS（最新 100 条、无分页）；公司与标题按第一个冒号分隔，自带地区/州/国家、技能、分类、雇佣类型、清洗为纯文本的 HTML 描述、发布/过期日期、logo 与规范岗位链接。`--weworkremotely` 开启并配 `--weworkremotely-max`，2026-12-19 实测在线（100 条中 99 个唯一岗位，1 条重复 guid 已跳过） |
| Working Nomads | `workingnomads.com/api/exposed_jobs/` | 免 key 公开远程岗位 JSON 列表（无分页）；自带公司、标题、清洗为纯文本的 HTML 描述、分类、地点、标签与发布时间、Working Nomads 岗位链接。`--workingnomads` 开启并配 `--workingnomads-max`，2026-12-20 实测在线（38 个唯一岗位） |
| Landing.jobs | `landing.jobs/api/v1/jobs` | 免 key 公开岗位 JSON API，按 `limit`（单页最多 50 条）和 `offset` 分页；公司 slug 从 `/at/<slug>/...` 岗位 URL 提取，自带 HTML 职责描述、任职要求、加分项、福利、地点、标签、岗位类型、薪资区间与币种、发布/过期日期和岗位链接。`--landingjobs` 开启并配 `--landingjobs-max`，2026-12-20 实测在线（跨两页 60 个唯一岗位） |
| Recruitee 招聘板 | `{company}.recruitee.com/api/offers/` | 免 key 公开 offers JSON（按公司 subdomain 一次调用）；标题、部门、地点、HTML 描述与任职要求、雇佣类型、remote/hybrid/on-site、薪资区间与币种/周期、标签、发布/更新/关闭日期和 careers/apply URL 齐全。`--recruitee` 开启并配 `--recruitee-companies`；2026-12-23 实测 bunq 有 20 条岗位 |
| Jobspresso | `jobspresso.co/feed/?post_type=job_listing` | 免 key 公开远程岗位 RSS（最新 20 条、无分页）；标题、从 `dc:creator` 拆出的公司与地点、清洗为纯文本的完整 `content:encoded` HTML 描述、发布时间、post id、logo 与规范岗位链接齐全。`--jobspresso` 开启并配 `--jobspresso-max`，2026-12-23 实测在线（20 条） |
| Workable | `jobs.workable.com/api/v1/jobs` | 免 key 公开职位搜索 API，支持 `query`、`location`、`workplace` 筛选和 `nextPageToken` 分页（每页 20 条）；公司、标题、HTML 描述与要求、地点、工作方式、雇佣类型、发布时间和 Workable 岗位链接齐全。`--workable` 开启并配 `--workable-query`、`--workable-location`、`--workable-workplace`、`--workable-max`，2026-12-25 实测在线（5 条） |
| Hacker News Who is hiring? | `hn.algolia.com/api/v1/search_by_date` 与 `/items/{thread_id}` | 免 key 的 Algolia 公开 API，读取每月 `Ask HN: Who is hiring?` 线程；顶层评论按 `Company \| Role \| Location` 解析，描述清为纯文本，第一个外部 http(s) 链接作为申请链接，`source_url` 保留 HN 评论链接，带 remote/hybrid/onsite 标记与发布时间。`--hackernews` 开启并配 `--hackernews-thread`、`--hackernews-max`；2026-12-25 在 2026 年 12 月线程实测解析 5 条评论 |

`data/latest_jobs.json` 是最近一次抓取的快照，共 1,180 条岗位（以上 4 家，2026-09-24 刷新），已提交进仓库，不重新爬也有真实数据可跑。`data/latest_enriched.jsonl` 是同一批岗位跑完 LLM 分析的结果（学历、专业要求、带评分的技能标签、岗位族分类），网站和匹配开箱即用，零 API 花费。

技能标签只代表"模型在纯技术标签库中找到了真实匹配"：策划/设计/运营类岗位没有强行凑标签，标签为空是合法结果，匹配与筛选时应把空标签当"非技术岗"信号而不是数据缺失。

阿里、京东以 Selenium 适配器留在注册表，需要本机 Chrome 和 `webdriver-manager`。旧版 `-c meituan` Selenium 适配器仍保留，但 `--meituan` 已改走上面的公开 JSON 源，不需要浏览器。其余 2023 年接口的适配器（百度、快手、小米、哔哩哔哩、滴滴、拼多多、华为、蔚来、小鹏、理想、OPPO、VIVO、商汤、米哈游、SHEIN、Shopee、贝壳、猿辅导、作业帮、智联、拉勾、Microsoft、Google）在 2026-10-13 的验证里全部不通过，多数是反爬网关拦截或接口迁移，已从注册表移出；代码留在 git 历史里作修复参考，需要哪家开个 issue，我优先修。

## API 接口

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/health` | GET | 健康检查 |
| `/api/resume/upload` | POST | 上传 PDF 简历，返回解析结果与技能评分 |
| `/api/resume/<id>` | GET | 简历详情 |
| `/api/resume/file/<id>` | GET | 取回原 PDF |
| `/api/jobs` | GET | 岗位列表 |
| `/api/jobs/match` | POST | 简历×岗位匹配：返回按匹配度排序的岗位及 `matched_skills`、`missing_skills`，并附按缺口频次排序的 `top_skill_gaps`（`{"resume_id": "..."}`） |
| `/api/interview/start` | POST | 开始模拟面试，返回 `session_id` |
| `/api/interview/<id>/message` | POST | 发送回答，返回评分、下一题、阶段、状态与已答题数 |
| `/api/interview/<id>/finish` | POST | 将面试标记为已完成并保留对话；重复调用不会改写首次结束时间 |
| `/api/interview` | GET | 面试会话索引，按开始时间倒序 |
| `/api/interview/<id>` | GET | 单个会话详情，含完整消息与结束状态 |
| `/api/applications` | GET | 投递看板：每个被跟踪岗位的当前状态 |
| `/api/applications/summary` | GET | 看板汇总：各状态数量、跟进日期分布与最近七天的状态变更数 |
| `/api/applications/export.csv` | GET | 导出投递看板为 UTF-8 CSV（带 BOM），含岗位标题、公司、状态、备注、跟进日期与最后更新时间 |
| `/api/applications/import.csv` | POST | 导入投递看板 CSV（multipart `file` 或原始请求体），先校验全部行，返回新增/更新/未变化计数或逐行错误 |
| `/api/applications/calendar.ics` | GET | 导出跟进日历：每个设置了跟进日期的投递生成一个全天 iCalendar 事件，描述含状态与备注 |
| `/api/applications/<job_id>` | PUT | 标记或更新投递状态；实际变化时追加一条历史 |
| `/api/applications/<job_id>/history` | GET | 该岗位的状态历史，最新记录在前；未知岗位返回 404 |
| `/api/applications/<job_id>` | DELETE | 从看板移除岗位及其历史 |

## 后续规划

爬取、分析、简历匹配、模拟面试、投递看板已经能跑通整条链路，语音输入输出也接入了现有面试流程，接下来把入口继续拓宽：

- **更多岗位来源**：把爬虫从当前的公司列表扩展到招聘平台和聚合站，让匹配不再局限于固定名单。

## 相关项目

FindJobs-Agent 是我做的应用级 agent 之一，下面几个也许对你有用：

- **[CoreCoder](https://github.com/he-yufeng/CoreCoder)** — 想搞懂一个 coding agent 到底怎么运作？把整套约 1000 行引擎从头读到尾，而不是当黑箱。
- **[RepoWiki](https://github.com/he-yufeng/RepoWiki)** — 被丢进一个陌生代码库？它给你一份带「从哪读起」路径的 wiki，一个可自托管的 DeepWiki 替代。
- **[ContractGuard](https://github.com/he-yufeng/ContractGuard)** — 签字前先把有风险的条款挑出来：它读合同、标出危险点。
- **[GitSense](https://github.com/he-yufeng/GitSense)** — 想给开源做贡献？它帮你找到值得做的 issue，还能估你的 PR 多大概率被合。
- **[CodeABC](https://github.com/he-yufeng/CodeABC)** — 不会写代码也能看懂一个项目，专给小白做的。

## 贡献

欢迎提交 Issue 和 Pull Request！

## 许可证

MIT License
