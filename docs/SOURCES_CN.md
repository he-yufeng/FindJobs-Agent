# 岗位数据源

内置适配器、启用方式与最近一次实测记录。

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

第十九个内置源 **Personio** 读取免 key 的公开招聘 XML feed `https://{company}.jobs.personio.de/xml?language=en`，按公司 subdomain 一次调用。每条 `<position>` 自带 id、公司、办公室（及可选的其他办公室）、部门、标题、合并后的 HTML 描述、雇佣类型、工时安排、资历、职能、创建时间、申请链接，以及可选的经验要求和逗号分隔关键词；适配器把 HTML 清成纯文本，`apply_url` 与 `source_url` 都保留申请链接，跳过无标题或重复 id 的记录；feed 不提供工作方式，因此 `workplace_type` 留空，不从文本猜测。默认关闭：

```bash
findjobs --personio --personio-companies personio --personio-language en --personio-max 100
python -m findjobs.personio_source -c personio -l en -m 50
```

第二十个内置源 **Breezy HR** 读取免 key 的公开招聘 JSON feed `https://{company}.breezy.hr/json`，按公司 subdomain 一次调用。每条岗位自带 id、标题、规范链接、发布时间、雇佣类型、部门、主/附加地点及 `is_remote` 标记、可选薪资文本和公司名称/logo/slug；适配器归一时间和远程标记，跳过无效 slug、无标题记录、重复 id 和返回 404 的招聘板，并因列表 feed 不提供正文而将岗位描述留空。默认关闭：

```bash
findjobs --breezy --breezy-companies lufco,simera-sense --breezy-max 100
python -m findjobs.breezy_source -c lufco -m 50
```

第二十一个内置源 **FreshRemoteRoles** 读取免 key 的公开 API `https://freshremoteroles.com/api/v1/jobs?include=description`。所有岗位均经过全远程核验；响应自带纯文本描述和必须原样跟随的 `next` 链接（受 192 KiB 数据预算影响，单页可能少于 100 条），描述过长时通过 `next_description` 分段返回，需按顺序无分隔拼接完整。适配器按 `Retry-After` 重试 429/503，遇到 HTTP 409 或 snapshot 变化会从头重试一次，拒绝站点外链接，使用 API 返回的 `url` 作为 `source_url` 与 `apply_url`，并支持单个可选筛选（`country`、`region`、`direction`、`technology` 或 `worldwide`）。默认每次请求间隔 2 秒以遵守每分钟 30 次限流，默认关闭：

```bash
findjobs --freshremote --freshremote-country DE --freshremote-max 100
findjobs --freshremote --freshremote-worldwide --freshremote-max 100
python -m findjobs.freshremote_source --country DE -m 50
```

第二十二个内置源 **Workday** 读取 Workday 托管招聘站的免 key 公开 CXS API。站点用 `tenant/wdN/site` 或完整 `https://{tenant}.{wd}.myworkdayjobs.com/{site}` URL 标识；列表接口按每页最多 20 条 offset 分页，返回标题、地点、相对发布时间、职位编号和 `externalPath`。适配器逐岗请求详情以补齐完整 HTML 描述、工时类型、远程类型、起始日期和规范申请链接，把职位编号映射为 `WORKDAY_<tenant>_<id>`，单个详情失败时保留列表字段。它按 `Retry-After` 重试 429/5xx，跳过无效配置和失败站点，默认关闭：

```bash
findjobs --workday --workday-companies salesforce/wd12/External_Career_Site --workday-max 50
findjobs --workday --workday-companies https://capitalone.wd12.myworkdayjobs.com/Capital_One --workday-max 20
python -m findjobs.workday_source -c salesforce/wd12/External_Career_Site -m 5 --no-details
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
| Personio | `{company}.jobs.personio.de/xml` | 免 key 公开 XML 岗位 feed（按公司 subdomain 一次调用）；自带 id、公司、办公室/其他办公室、部门、标题、清洗为纯文本的合并 HTML 描述、雇佣类型、工时安排、资历、职能、创建时间、申请链接、可选经验要求与逗号分隔关键词。`--personio` 开启并配 `--personio-companies`、`--personio-language`、`--personio-max`；2026-12-30 实测 personio 有 68 条岗位 |
| Breezy HR 招聘板 | `{company}.breezy.hr/json` | 免 key 公开 JSON 列表（按公司 subdomain 一次调用）；自带 id、标题、链接、发布时间、雇佣类型、部门、地点及远程标记、可选薪资文本、公司名称/logo/slug；列表 feed 不含岗位正文。`--breezy` 开启并配 `--breezy-companies`、`--breezy-max`；2026-12-30 实测 lufco 30 条、simera-sense 15 条 |
| FreshRemoteRoles | `freshremoteroles.com/api/v1/jobs` | 免 key 公开全远程岗位 API；按返回的 `next` 分页（可能短页），纯文本描述通过 `next_description` 分段补齐，`next` 与 `snapshot` 原样跟随；`url` 作为 `source_url`。`--freshremote` 开启并配单个筛选（`--freshremote-country/region/direction/technology/worldwide`）与 `--freshremote-max`；2027-01-01 实测首页 42 条、总计 9,115 条且有下一页 |
| Workday | `{tenant}.wdN.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs` | 免 key 公开 CXS 列表加分页逐岗详情；支持 `tenant/wdN/site` 或完整招聘页 URL，每页 20 条 offset 分页，返回标题、地点、相对发布时间、职位编号、清洗为纯文本的 HTML 描述、工时类型、远程类型、起始日期和规范申请链接。`--workday` 开启并配 `--workday-companies`、`--workday-search`、`--workday-max`、`--workday-no-details`；2027-01-01 实测 Salesforce 1,101 条（补全 3 条详情）、Capital One 1,932 条 |

`data/latest_jobs.json` 是最近一次抓取的快照，共 1,180 条岗位（以上 4 家，2026-09-24 刷新），已提交进仓库，不重新爬也有真实数据可跑。`data/latest_enriched.jsonl` 是同一批岗位跑完 LLM 分析的结果（学历、专业要求、带评分的技能标签、岗位族分类），网站和匹配开箱即用，零 API 花费。

技能标签只代表"模型在纯技术标签库中找到了真实匹配"：策划/设计/运营类岗位没有强行凑标签，标签为空是合法结果，匹配与筛选时应把空标签当"非技术岗"信号而不是数据缺失。

阿里、京东以 Selenium 适配器留在注册表，需要本机 Chrome 和 `webdriver-manager`。旧版 `-c meituan` Selenium 适配器仍保留，但 `--meituan` 已改走上面的公开 JSON 源，不需要浏览器。其余 2023 年接口的适配器（百度、快手、小米、哔哩哔哩、滴滴、拼多多、华为、蔚来、小鹏、理想、OPPO、VIVO、商汤、米哈游、SHEIN、Shopee、贝壳、猿辅导、作业帮、智联、拉勾、Microsoft、Google）在 2026-10-13 的验证里全部不通过，多数是反爬网关拦截或接口迁移，已从注册表移出；代码留在 git 历史里作修复参考，需要哪家开个 issue，我优先修。
