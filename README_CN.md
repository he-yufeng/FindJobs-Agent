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
- **简历解析与匹配** — 解析 PDF 与 Word（.docx）简历、给技能打分，算出不区分大小写的岗位-简历匹配度。
- **技能缺口与匹配明细**：`/api/jobs/match` 除每个岗位的 `matched_skills` 和 `missing_skills` 外，还会返回按缺口出现频次排序的 `top_skill_gaps`（最多 10 项）。岗位页用绿色标出已匹配技能、黄色标出待补齐技能，每张卡片显示已匹配和待补齐数量，并在列表上方汇总当前岗位里最常出现的技能缺口，方便求职者优先补齐。
- **投递跟进看板**：持久保存每个岗位的状态和备注，还可记录 `YYYY-MM-DD` 格式的下次跟进日期。看板会标出已逾期和今天到期的岗位，也能按这两类筛选，不依赖外部通知服务。每次状态、备注或跟进日期实际变化都会追加一条带时间的状态历史，点击每行的历史按钮可以查看从收藏到当前状态的完整时间线；旧数据库里已有的投递记录会在首次打开时补上一条基线记录。`GET /api/applications/summary` 额外给出看板汇总：各状态数量、已逾期/今天/未来七天/未安排的跟进分布，以及最近七天的状态变更条数，方便一眼回顾整个投递漏斗。`GET /api/applications/export.csv` 把同一份看板导出为带 BOM 的 UTF-8 CSV（含岗位标题、公司、状态、备注、跟进日期和最后更新时间），表格软件可直接打开；看板标题栏提供导出入口。`POST /api/applications/import.csv` 接收同一格式的 CSV（multipart `file` 或原始请求体），先校验全部行再写入，缺失的岗位标题和公司会一并恢复，未变化的行不写历史记录；遇到非法状态、日期、缺失或重复的 job_id 会整份拒绝并返回行号错误；看板标题栏提供导入入口。`GET /api/applications/calendar.ics` 把所有设置了下一次跟进日期的投递导出为全天 iCalendar 事件（描述中包含状态和备注），使用 CRLF 换行并遵循 RFC 5545 的转义与折行规则；看板标题栏也提供 `.ics` 下载入口。
- **AI 模拟面试**：基于任意岗位 JD 生成针对性问题，多轮对话面试并实时反馈。会话保存在 SQLite 中；完成面试后会保存全部回答的平均分和最终反馈报告，历史记录直接显示平均分，API 重启后仍能恢复目标岗位上下文。面试页会列出当前岗位的历史记录，可查看已完成面试的完整对话、继续未结束的面试，并在进入反馈报告或提前结束时把会话标记为已完成。`GET /api/interview/<id>/report.md` 可下载 Markdown 面试报告，包含逐题评分、点评、亮点、改进建议和综合反馈；`GET /api/interview/<id>/report.json` 返回同一份已保存事实的结构化 JSON 附件。
- **语音模拟面试** — 面试室可单条朗读面试官回复，也可开启自动朗读；输入框旁的麦克风按钮用浏览器语音识别把回答填入文本框，确认后再发送。功能基于浏览器原生语音合成与识别 API，不支持时会禁用按钮并给出说明，权限和麦克风错误在输入框下方提示，面试接口与记录流程保持不变。可用性和麦克风授权取决于浏览器，Chrome 和 Edge 双向支持较完整，前端不需要额外 Key 或后端服务。
- **Demo 模式**：运行 `python -m findjobs.api_server --demo`（或设 `FINDJOBS_DEMO=1`）即可离线跑通整个应用，内置示例岗位、示例简历、确定性桩 LLM 都备好了，不需要付费 Key。Demo 只读写 `jobs.demo.db`，live 运行留在 `jobs.db`，也可用 `FINDJOBS_DB` 或 `--db` 显式指定路径。
- **SQLite 持久化** — 分析结果写入本地 `jobs.db`，首次启动自动迁移已有的 CSV 数据，数据库为空时回退原 CSV/JSON 路径。上传的简历和模拟面试记录也存在同一个库里，重启 API 服务不再丢失。Demo 模式使用独立的 `jobs.demo.db`，示例数据不会混进正式数据库。
- **结构化岗位元数据与筛选** — 各数据源归一出的薪资、发布/过期日期、远程/办公方式与资历会写入 `jobs.db` 并由 `/api/jobs` 返回，旧数据库自动补齐新列。岗位页展示真实薪资、发布日期与远程徽标，并支持只看远程、近 7/30 天发布筛选以及按匹配度或最新发布排序。
- **增量爬取** — `python pipeline.py --incremental` 在 `jobs.db` 里维护一份已见账本：之前爬过的岗位不再进入分析和 LLM 预算；按更新时间倒序返回的源（腾讯，已对线上 API 核实）在一整页都是已见岗位时提前停止翻页。每个源都会报告「拉到 X、新岗位 Y」；一趟没有任何新岗位时直接跳过分析和导出。
- **离线回归评测** — `python -m evals.run_matching_eval` 在合成简历和岗位列表上钉住匹配排序、匹配分、已匹配/缺失技能与技能缺口汇总；标签打分和面试评分 fixture 继续通过 `FINDJOBS_EVAL=1` 显式开启。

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

### 岗位数据源

内置适配器覆盖公司招聘站（腾讯、字节跳动、网易、Amazon、大疆、携程）、免 key 招聘平台（Greenhouse、Lever、Ashby、SmartRecruiters、Recruitee、Personio、Breezy HR、Workday、美团）和远程岗位源（Remotive、freehire、Himalayas、Remote OK、Jobicy、We Work Remotely、Working Nomads、Landing.jobs、Jobspresso、Arbeitnow、Workable、Hacker News、FreshRemoteRoles）。每个源默认关闭，用对应 `--<name>` 打开，无需 API key；`--list` 列出已实测通过的条目。完整参数、接口地址和实测记录见 [docs/SOURCES_CN.md](docs/SOURCES_CN.md)。

**数据源可插拔**。爬虫、第三方招聘 API、本地 JSON 文件统一走 `JobSource` 接口（`findjobs/job_source.py`）：实现 `name` + `fetch()` 返回统一 schema 的岗位字典，再调用 `register_source(...)` 挂上即可。pipeline 遍历注册表、跨源去重，`pipeline.step1_crawl_jobs(sources=[...])` 也接受整体替换的自定义源列表。

## API 接口

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/health` | GET | 健康检查 |
| `/api/resume/upload` | POST | 上传 PDF 或 DOCX 简历，返回解析结果与技能评分 |
| `/api/resume/<id>` | GET | 简历详情 |
| `/api/resume/file/<id>` | GET | 取回原 PDF 或 DOCX |
| `/api/jobs` | GET | 岗位列表，`required_skills` 返回清洗并去重的技能名；支持 `q`、`company`、`location`、`skill`、`remote`、`limit`、`offset` 筛选和分页 |
| `/api/jobs/match` | POST | 简历×岗位匹配：返回按匹配度排序的岗位及 `matched_skills`、`missing_skills`，并附按缺口频次排序的 `top_skill_gaps`（`{"resume_id": "..."}`） |
| `/api/interview/start` | POST | 开始模拟面试，返回 `session_id` |
| `/api/interview/<id>/message` | POST | 发送回答，返回评分、下一题、阶段、状态与已答题数 |
| `/api/interview/<id>/finish` | POST | 将面试标记为已完成并保留对话；重复调用不会改写首次结束时间 |
| `/api/interview` | GET | 面试会话索引，按开始时间倒序，含 `average_score` 与 `final_feedback` |
| `/api/interview/<id>` | GET | 单个会话详情，含完整消息、结束状态、`average_score` 与 `final_feedback` |
| `/api/interview/<id>/report.md` | GET | 下载 Markdown 面试报告，含逐题评分、点评、亮点、改进建议与综合反馈 |
| `/api/interview/<id>/report.json` | GET | 下载同一份已保存报告的结构化 JSON，便于脚本和下游工具使用 |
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
