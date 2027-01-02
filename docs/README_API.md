# 后端 API 服务器使用说明

## 功能概述

后端服务 `findjobs.api_server`（Flask）提供：

1. **简历解析**：上传 PDF 或 DOCX 简历，自动提取信息并进行技能评分
2. **岗位匹配**：根据简历技能自动匹配最适合的岗位
3. **智能面试（3 阶段）**：开场白（Greeting）→ 5 轮问答（Q&A，自动评分）→ 总结（Summary）
4. **投递看板**：跟踪每个岗位的投递状态

## 安装与启动

```bash
pip install -e .
python -m findjobs.api_server
```

服务器默认在 `http://localhost:5000` 启动（`PORT` 环境变量或 `--port` 可改）。零 Key 的离线演示用 `python -m findjobs.api_server --demo`（等价于 `FINDJOBS_DEMO=1`）：它使用独立的 `jobs.demo.db` 并在空库时写入内置示例岗位，不会读写正式库 `jobs.db`；`--db PATH` 或 `FINDJOBS_DB` 可显式指定数据库路径。`GET /api/health` 返回 `demo`、`mode`（`demo`/`live`）与当前 `database` 文件名。

## API 接口一览

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查：`status`、`demo`、`mode`、`database` |
| POST | `/api/resume/upload` | 上传 PDF 或 DOCX 简历（`multipart/form-data`，字段 `file`），返回解析结果与技能评分 |
| GET | `/api/resume/<resume_id>` | 简历详情 |
| GET | `/api/resume/file/<file_id>` | 取回原 PDF 或 DOCX 文件 |
| GET | `/api/jobs` | 岗位列表（来自当前模式数据库；Demo 模式空库自动播种示例岗位），支持筛选与分页参数，见下文 |
| POST | `/api/jobs/match` | 岗位匹配，请求体 `{"resume_id": "..."}`，返回按匹配度排序的 `matches` |
| POST | `/api/interview/start` | 开场白，可选 `{"resume_id": "...", "job_id": "..."}`，返回 `session_id` |
| POST | `/api/interview/<session_id>/message` | 发送回答，按阶段返回评分与下一题 |
| GET | `/api/interview` | 全部面试会话索引（按开始时间倒序，不含消息正文） |
| GET | `/api/interview/<session_id>` | 单个会话的元数据与消息列表 |
| GET | `/api/interview/<session_id>/report.md` | 下载单场面试的 Markdown 报告：逐题评分、点评、亮点、改进建议与综合反馈 |
| GET | `/api/interview/<session_id>/report.json` | 下载同一份报告的结构化 JSON：岗位、简历、开场、逐题问答与评分、平均分和综合反馈 |
| GET | `/api/applications` | 投递看板：每个被跟踪岗位的当前状态；`?due=overdue` 只看已逾期岗位，`?due=today` 只看今天到期的岗位 |
| PUT | `/api/applications/<job_id>` | 标记或更新投递状态，请求体 `{"status": "...", "note": "...", "follow_up_at": "YYYY-MM-DD"}`；`follow_up_at` 可省略或设为 `null`；状态、备注或跟进日期实际变化时追加历史记录 |
| GET | `/api/applications/<job_id>/history` | 该岗位的状态历史，最新记录在前；未知岗位返回 404 |
| DELETE | `/api/applications/<job_id>` | 从看板移除一个岗位及其历史 |

## 岗位元数据字段

`GET /api/jobs` 的每个岗位包含从源适配器归一的结构化字段：`salary_range`（来自 `salary`，缺失时回退 `面议`）、`posted_date`（`publication_date` 的日期部分，缺失为空串）、`publication_date`、`expiry_date`、`remote`（布尔）、`workplace_type` 与 `seniority`。旧版岗位没有这些字段时保持向后兼容；`jobs.db` 首次读取会自动补齐新列，CSV/JSON 回退路径同样保留这些字段。

## 岗位筛选与分页

`GET /api/jobs` 支持以下可选查询参数，空值视为未提供：

- `q`：空格分隔的关键词，每个词都必须命中标题、公司、描述、要求、地点、类别、资历或技能等字段之一，忽略大小写。
- `company`：公司名，忽略大小写精确匹配。
- `location`：地点子串，忽略大小写。
- `skill`：技能名，忽略大小写精确匹配 `required_skills` 中的一项。
- `remote`：`true`/`false`（也接受 `1`/`0`、`yes`/`no`），只看远程或非远程岗位。
- `limit`、`offset`：`limit` 为正整数，`offset` 为非负整数，按当前岗位顺序分页。

参数可以任意组合，非法 `remote`、`limit` 或 `offset` 返回 400。响应中的 `jobs` 是过滤和分页后的列表，`total` 是过滤后、分页前的命中数，`unfiltered_total` 是当前数据源的岗位总数，`returned` 是本次响应返回的条数。筛选不影响数据库，也不会缩小 `/api/jobs/match` 使用的完整岗位缓存。

## 投递跟进日期

`follow_up_at` 是可选的本地日历日期，严格使用 `YYYY-MM-DD`，不表示具体时间或时区。旧版 PUT 请求省略该字段时会保留原日期；传 `null` 或空字符串会清除。非法日期返回 400，且不覆盖原状态、备注或日期。`due=overdue` 按服务器当天之前的日期筛选，`due=today` 只保留服务器当天到期的岗位，其他筛选值同样返回 400。

已有 `jobs.db` 在首次读取或写入投递看板时自动补上该列，原状态、备注和更新时间都保留，存量岗位的跟进日期为空。该功能只在看板内展示和筛选，不创建后台任务或发送外部通知。

## 面试阶段协议

### 开场白（阶段 1：Greeting）

`POST /api/interview/start` 返回：

```json
{
  "session_id": "SESSION_UUID",
  "message": "<开场白+自我介绍引导>",
  "question": null,
  "stage": "greeting"
}
```

服务端同时初始化会话状态：`phase=greeting, qa_count=0, max_qa=5`。

### 问答与总结（阶段 2&3：Q&A / Summary）

`POST /api/interview/<session_id>/message`，请求体 `{ "message": "用户的回答" }`，按阶段返回：

- `greeting` 阶段：返回过渡话术并给出第 1 题，会话进入 `phase=qa`
- `qa` 阶段：对上一题评分并给出下一题，`evaluation` 带 `score` / `feedback` / `strengths` / `improvements`
- `qa_count` 达到上限（默认 5）后进入 `summary`，返回 `final_feedback` 与 `average_score`。最终反馈会按真实问答顺序配对全部问题与回答，平均分包含最后一次回答；`average_score` 与 `final_feedback` 同时写入 `interview_sessions`，可在会话列表与详情中读取。旧数据库首次打开时自动补列，历史会话保持空值。

### 面试报告导出

`GET /api/interview/<session_id>/report.md` 返回 `text/markdown; charset=utf-8` 附件，包含会话元数据、目标岗位与简历信息、开场与自我介绍、按真实问答顺序配对的逐题评分（点评、亮点、改进建议）、平均分和综合反馈。未完成或缺少评分字段的历史会话仍可导出，缺失项显示为进行中、未评分或暂无；不会修改数据库。未知会话返回 404。

`GET /api/interview/<session_id>/report.json` 返回同一份已保存面试事实的结构化 JSON 附件：`id`、`status`、起止时间、`job`、`resume`、题数、`average_score`、`final_feedback`、`intro` 和按问答顺序配对的 `questions`（每题含 `question`、`answer` 与规范化后的 `evaluation`）。未完成或缺少评分字段时保持结构化空值，不修改数据库；未知会话同样返回 404。

## 前端接入

前端代码在 `FrontEnd/`：

```bash
cd FrontEnd
npm install
npm run dev
```

- 默认地址 `http://localhost:5173`
- 开发服务器已把 `/api` 代理到 `http://localhost:5000`（见 `FrontEnd/vite.config.ts`）；要指向别的后端，设 `VITE_API_URL` 环境变量。

## 部署说明

ModelScope / Docker 部署参考 `config/ms_deploy.example.json`，根目录的 `Dockerfile` 可直接构建后端镜像（默认端口 7860）。真实的 `ms_deploy.json` 属于本地部署文件，已在 `.gitignore` 中忽略；请把 `OPENROUTER_API_KEY` 放在平台密钥或环境变量里，不要提交真实 key。

## 数据与配置

1. 正式（live）运行的岗位、简历、面试与投递数据在 `jobs.db`（SQLite），首次运行自动建表；Demo 模式使用独立的 `jobs.demo.db`，空库时自动从内置的 `sample_jobs.json`（源检出在 `data/`，wheel 内位于 `findjobs/data/`）播种。可用 `FINDJOBS_DB` 或 `--db` 覆盖数据库路径。
2. 技能标签库与岗位族谱等内置数据在源检出 `data/all_labels.csv`、`data/tech_taxonomy.json`（wheel 内置同名副本），由 `findjobs.runtime.data_path` 统一解析。
3. LLM key 从环境变量（`OPENROUTER_API_KEY` / `OPENAI_API_KEY`）读取，也可放根目录 `API_key-openai.md`（多行、每行一个 key 或带别名），该文件已在 `.gitignore` 中忽略。

## 注意事项

1. PDF 解析使用 `pypdf`，DOCX 按 `word/document.xml` 的段落与表格顺序提取文本。
2. 上传的 PDF 或 DOCX 限制 10MB，文件保存在 `uploads/`。
3. Demo 模式下所有 LLM 调用走离线桩 `findjobs/demo_llm.py`，不消耗任何 key。

## 故障排除

### 导入错误
- 确认已执行 `pip install -e .`

### API 调用失败
- 核查 key 是否有效（环境变量或 `API_key-openai.md`）
- 核查代理/防火墙设置，保证能访问对应的 LLM 端点

### 简历解析失败
- 确认 PDF 未加密且内容可复制，DOCX 不是损坏的压缩包且包含可读文本
