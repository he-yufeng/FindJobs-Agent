#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
岗位数据处理流水线

完整流程：
1. 爬取原始岗位数据 (job_crawler_v2.py)
2. 智能分析提取 (job_agent.py) - 使用LLM提取学历、技能、评分等
3. 生成网站可用数据

这个脚本整合了爬虫和智能分析两个步骤！
"""

import argparse
import json
import logging
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any

ROOT_DIR = Path(__file__).resolve().parent.parent

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def _db_path():
    from .runtime import resolve_db_path
    return resolve_db_path(ROOT_DIR)


def print_banner(text: str):
    """打印横幅"""
    width = 60
    print(f"\n{'='*width}")
    print(f"  {text}")
    print(f"{'='*width}\n")


def backup_existing_data():
    """备份现有数据"""
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    
    # 备份原始JSON
    raw_file = ROOT_DIR / 'crawled_jobs_raw.json'
    if raw_file.exists():
        backup = ROOT_DIR / f'backup/crawled_jobs_raw_{timestamp}.json'
        backup.parent.mkdir(exist_ok=True)
        shutil.copy(raw_file, backup)
        logger.info(f"📦 备份原始数据: {backup.name}")
    
    # 备份分析后的CSV
    enriched_file = ROOT_DIR / 'jobs_enriched.csv'
    if enriched_file.exists():
        backup = ROOT_DIR / f'backup/jobs_enriched_{timestamp}.csv'
        backup.parent.mkdir(exist_ok=True)
        shutil.copy(enriched_file, backup)
        logger.info(f"📦 备份分析数据: {backup.name}")


def _export_full_csv() -> None:
    """把 jobs.db 的全量内容回写成 jobs_enriched.csv。

    增量分析后 jobs_enriched.csv 只含新分析的岗位；jobs.db 是唯一全量真源，
    回写让 step3 和手工打开 CSV 看到的都是完整集合。
    """
    enriched_csv = ROOT_DIR / 'jobs_enriched.csv'
    try:
        import pandas as pd
        from . import storage
        rows = storage.load_jobs(_db_path())
        if rows:
            pd.DataFrame(rows).to_csv(enriched_csv, index=False)
            logger.info(f"   - jobs_enriched.csv 已回写全量 {len(rows)} 个岗位")
    except Exception as exc:
        logger.warning(f"   - 回写全量 CSV 失败（不影响 jobs.db）: {exc}")


def step1_crawl_jobs(companies: Optional[List[str]] = None, freehire: Optional[Dict[str, Any]] = None, remotive: Optional[Dict[str, Any]] = None, ashby: Optional[Dict[str, Any]] = None, sources: Optional[List] = None, incremental: bool = False, greenhouse: Optional[Dict[str, Any]] = None, lever: Optional[Dict[str, Any]] = None, smartrecruiters: Optional[Dict[str, Any]] = None, meituan: Optional[Dict[str, Any]] = None, arbeitnow: Optional[Dict[str, Any]] = None, himalayas: Optional[Dict[str, Any]] = None, remoteok: Optional[Dict[str, Any]] = None, jobicy: Optional[Dict[str, Any]] = None, weworkremotely: Optional[Dict[str, Any]] = None, workingnomads: Optional[Dict[str, Any]] = None, landingjobs: Optional[Dict[str, Any]] = None, recruitee: Optional[Dict[str, Any]] = None, jobspresso: Optional[Dict[str, Any]] = None, workable: Optional[Dict[str, Any]] = None, hackernews: Optional[Dict[str, Any]] = None, personio: Optional[Dict[str, Any]] = None, breezy: Optional[Dict[str, Any]] = None, freshremote: Optional[Dict[str, Any]] = None, workday: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    步骤1: 爬取原始岗位数据

    数据源走 JobSource 注册表（findjobs/job_source.py）：默认公司爬虫组，
    配置了 freehire/remotive/ashby/greenhouse/lever/smartrecruiters/meituan/arbeitnow/himalayas/remoteok/jobicy/weworkremotely/workingnomads/landingjobs/recruitee/jobspresso/workable/hackernews/personio/breezy/freshremote/workday 时追加聚合源；传 sources 可整体替换（用户自定义源）。

    incremental=True 时按 jobs.db 的已见账本过滤：每个源拉到的岗位里，
    之前爬过的不再进入后续分析（也不重复占 LLM 预算），只把新岗位写进
    原始文件；账本仍按"本次拉到的全量"刷新。声明了支持早停的源还会在
    翻页时提前收工（比如按更新时间倒序返回的腾讯）。
    """
    print_banner("步骤 1/3: 爬取原始岗位数据")

    from . import job_source as job_source_mod
    from . import storage

    active = sources if sources is not None else job_source_mod.all_sources(
        companies=companies, freehire=freehire, remotive=remotive, ashby=ashby,
        greenhouse=greenhouse, lever=lever, smartrecruiters=smartrecruiters,
        meituan=meituan, arbeitnow=arbeitnow, himalayas=himalayas, remoteok=remoteok,
        jobicy=jobicy, weworkremotely=weworkremotely,
        workingnomads=workingnomads, landingjobs=landingjobs, recruitee=recruitee,
        jobspresso=jobspresso, workable=workable, hackernews=hackernews,
        personio=personio, breezy=breezy, freshremote=freshremote,
        workday=workday, root=ROOT_DIR
    )

    db_path = _db_path()
    jobs: List[Dict[str, Any]] = []
    total_fetched = 0
    for source in active:
        seen: set = set()
        try:
            if incremental:
                seen = storage.load_seen_keys(db_path, source.name)
                if seen and hasattr(source, 'set_seen'):
                    source.set_seen(seen)
            fetched = source.fetch()
        except Exception as exc:
            logger.warning(f"⚠️  {source.name} 源拉取失败，跳过: {exc}")
            continue
        total_fetched += len(fetched)
        if incremental:
            new_jobs = [j for j in fetched if job_source_mod.job_key(j) not in seen]
            storage.mark_seen(db_path, source.name, [job_source_mod.job_key(j) for j in fetched])
            if fetched:
                logger.info(
                    f"   - {source.name}: 拉到 {len(fetched)}，"
                    f"新岗位 {len(new_jobs)}，已见跳过 {len(fetched) - len(new_jobs)}"
                )
            jobs.extend(new_jobs)
        else:
            jobs.extend(fetched)

    if incremental and total_fetched and not jobs:
        logger.info("✅ 增量爬取完成: 所有源都没有新岗位")
        raw_file = ROOT_DIR / 'crawled_jobs_raw.json'
        with open(raw_file, 'w', encoding='utf-8') as f:
            json.dump([], f, ensure_ascii=False, indent=2)
        return {'success': True, 'count': 0, 'file': str(raw_file)}

    if not jobs:
        logger.error("❌ 爬取失败: 所有源都没有产出")
        return {'success': False, 'count': 0}

    jobs = job_source_mod.dedupe_jobs(jobs)
    raw_file = ROOT_DIR / 'crawled_jobs_raw.json'
    with open(raw_file, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f"✅ 爬取完成: {len(jobs)} 个原始岗位（{len(active)} 个源）")
    return {'success': True, 'count': len(jobs), 'file': str(raw_file)}


def step2_analyze_with_llm(max_jobs: Optional[int] = None, reanalyze_all: bool = False) -> Dict[str, Any]:
    """
    步骤2: 使用LLM智能分析（调用job_agent.py）
    
    这一步会：
    - 分析每个岗位的学历要求
    - 提取专业要求
    - 从技能库中匹配技能并评分(1-5分)
    - 分类岗位族(job_level1, job_level2)
    """
    print_banner("步骤 2/3: LLM智能分析提取")
    
    raw_file = ROOT_DIR / 'crawled_jobs_raw.json'
    if not raw_file.exists():
        logger.error("❌ 未找到原始数据文件")
        return {'success': False}
    
    # 读取原始数据
    with open(raw_file, 'r', encoding='utf-8') as f:
        jobs = json.load(f)
    
    total_jobs = len(jobs)
    logger.info(f"📊 待分析岗位总数: {total_jobs}")

    # 增量分析：jobs.db 里已有的岗位不再重复花 token（--reanalyze-all 可关）
    if not reanalyze_all:
        try:
            from . import storage
            known_ids = storage.load_job_ids(_db_path())
        except Exception as exc:
            logger.warning(f"   - 读取 jobs.db 失败，改为全量分析: {exc}")
            known_ids = set()
        if known_ids:
            new_jobs = [j for j in jobs if str(j.get('job_id', '')) not in known_ids]
            logger.info(f"   - 增量模式: 新增 {len(new_jobs)} 个，跳过已分析 {total_jobs - len(new_jobs)} 个")
            jobs = new_jobs
            if not jobs:
                logger.info("✅ 没有新岗位需要分析")
                _export_full_csv()
                return {'success': True, 'count': 0, 'skipped': total_jobs}
    
    # 如果指定了最大数量，截取部分数据
    if max_jobs and max_jobs < len(jobs):
        logger.info(f"⚠️  将只分析前 {max_jobs} 个岗位（完整分析请移除 --max-jobs 参数）")
        jobs = jobs[:max_jobs]
        # 保存截取后的数据
        temp_file = ROOT_DIR / 'temp_jobs_for_analysis.json'
        with open(temp_file, 'w', encoding='utf-8') as f:
            json.dump(jobs, f, ensure_ascii=False, indent=2)
        input_file = temp_file
    elif len(jobs) < total_jobs:
        # 增量过滤后的子集
        temp_file = ROOT_DIR / 'temp_jobs_for_analysis.json'
        with open(temp_file, 'w', encoding='utf-8') as f:
            json.dump(jobs, f, ensure_ascii=False, indent=2)
        input_file = temp_file
    else:
        input_file = raw_file
    
    output_file = ROOT_DIR / 'jobs_enriched.csv'
    
    # 调用 job_agent 进行智能分析
    cmd = [
        sys.executable,
        '-m', 'findjobs.job_agent',
        '--jobs-file', str(input_file),
        '--output-file', str(output_file),
        '--min-skills', '3',
        '--max-skills', '10',
        '--max-workers', '5',  # 控制并发，避免API限流
    ]
    
    logger.info("运行智能分析: job_agent.py")
    logger.info(f"输入文件: {input_file}")
    logger.info(f"输出文件: {output_file}")
    logger.info("")
    logger.info("🤖 正在调用LLM分析（这可能需要较长时间）...")
    logger.info("   - 提取学历要求")
    logger.info("   - 提取专业要求")
    logger.info("   - 匹配技能并评分(1-5分)")
    logger.info("   - 分类岗位族")
    logger.info("")
    
    started_at = time.time()
    try:
        result = subprocess.run(cmd, cwd=str(ROOT_DIR), timeout=7200)  # 2小时超时

        # A crashed analyzer must not read the previous run's CSV as success.
        if result.returncode != 0:
            logger.error(f"❌ 分析失败: 子进程退出码 {result.returncode}")
            return {'success': False}
        if output_file.exists() and output_file.stat().st_mtime >= started_at:
            # 读取分析后的数据统计
            import pandas as pd
            df = pd.read_csv(output_file)
            
            # 统计有技能标签的岗位
            has_skills = df['skill_tags'].notna().sum()
            
            logger.info("✅ 智能分析完成")
            logger.info(f"   - 总岗位数: {len(df)}")
            logger.info(f"   - 有技能标签: {has_skills}")

            # 同步进 SQLite（API 的一等读源；CSV 保留作导出）
            try:
                from . import storage
                written = storage.upsert_jobs(
                    _db_path(), df.fillna("").to_dict("records")
                )
                logger.info(f"   - 已同步 {written} 个岗位到 jobs.db")
            except Exception as exc:
                logger.warning(f"   - 同步 jobs.db 失败（不影响 CSV 输出）: {exc}")
            else:
                # 增量模式下 CSV 只有新岗位；以 jobs.db 为真源回写全量
                _export_full_csv()
            
            return {
                'success': True,
                'count': len(df),
                'file': str(output_file),
            }
        else:
            logger.error("❌ 分析失败: 未生成新的输出文件")
            return {'success': False}
            
    except subprocess.TimeoutExpired:
        logger.error("❌ 分析超时（超过2小时）")
        return {'success': False}
    except Exception as e:
        logger.error(f"❌ 分析失败: {e}")
        return {'success': False}


def step3_prepare_for_website() -> Dict[str, Any]:
    """
    步骤3: 准备网站数据
    
    将分析后的CSV转换为网站使用的JSON格式
    """
    print_banner("步骤 3/3: 准备网站数据")
    
    enriched_csv = ROOT_DIR / 'jobs_enriched.csv'
    output_json = ROOT_DIR / 'all_companies_jobs.json'
    
    if not enriched_csv.exists():
        # 如果没有分析后的数据，使用原始数据
        raw_json = ROOT_DIR / 'crawled_jobs_raw.json'
        if raw_json.exists():
            logger.warning("⚠️  未找到分析后的数据，将使用原始数据")
            shutil.copy(raw_json, output_json)
            with open(output_json, 'r', encoding='utf-8') as f:
                jobs = json.load(f)
            logger.info(f"📁 网站数据已更新: {output_json.name} ({len(jobs)} 个岗位)")
            return {'success': True, 'count': len(jobs), 'enriched': False}
        else:
            logger.error("❌ 未找到任何数据文件")
            return {'success': False}
    
    # 读取分析后的CSV
    import pandas as pd
    df = pd.read_csv(enriched_csv)
    
    # 转换为JSON格式（保持与原有格式兼容）
    from .storage import cell_text

    jobs = []
    for _, row in df.iterrows():
        def optional(key):
            return cell_text(row.get(key, ''))

        job = {
            'company_name': str(row.get('company_name', '')),
            'job_title': str(row.get('job_title', '')),
            'job_id': str(row.get('job_id', '')),
            'category': str(row.get('category', '')),
            'location': str(row.get('location', '')),
            'job_type': str(row.get('job_type', '')),
            'special_program': str(row.get('special_program', '')),
            'job_description': str(row.get('job_description', '')),
            'job_requirements': str(row.get('job_requirements', '')),
            'apply_url': str(row.get('apply_url', '')),
            'source_url': str(row.get('source_url', '')),
            # 智能分析提取的字段
            'min_degree': str(row.get('min_degree', '')),
            'degree_priority': str(row.get('degree_priority', '')),
            'major_requirement': str(row.get('major_requirement_text', '')),
            'skill_tags': str(row.get('skill_tags', '')),
            'job_level1': str(row.get('job_level1', '')),
            'job_level2': str(row.get('job_level2', '')),
            'salary': optional('salary'),
            'publication_date': optional('publication_date'),
            'expiry_date': optional('expiry_date'),
            'remote': optional('remote'),
            'workplace_type': optional('workplace_type'),
            'seniority': optional('seniority'),
        }
        jobs.append(job)
    
    # 保存JSON
    with open(output_json, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    
    logger.info(f"✅ 网站数据已更新: {output_json.name}")
    logger.info(f"   - 总岗位数: {len(jobs)}")
    
    # 统计
    companies = {}
    for job in jobs:
        company = job['company_name']
        companies[company] = companies.get(company, 0) + 1
    
    logger.info("\n📊 按公司统计:")
    for company, count in sorted(companies.items(), key=lambda x: -x[1]):
        has_skills = sum(1 for j in jobs if j['company_name'] == company and j.get('skill_tags'))
        logger.info(f"   {company:15}: {count:5} 个 (含技能标签: {has_skills})")
    
    return {'success': True, 'count': len(jobs), 'enriched': True}


def show_next_steps():
    """显示下一步操作"""
    print_banner("下一步操作")
    
    print("""
数据更新完成！请按以下步骤操作：

1. 重启后端服务:
   pkill -f "python api_server.py"
   PORT=5001 python api_server.py &

2. 打开网站查看:
   http://localhost:8080

3. 网站将显示:
   - 岗位列表（含技能标签和评分）
   - 学历要求、专业要求
   - 岗位分类(job_level1/job_level2)
""")


def main():
    parser = argparse.ArgumentParser(
        description='岗位数据处理流水线',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python pipeline.py                    # 完整流程（爬取+分析+更新网站）
  python pipeline.py --crawl-only       # 只爬取，不分析
  python pipeline.py --analyze-only     # 只分析已爬取的数据
  python pipeline.py --max-jobs 100     # 只分析前100个岗位（测试用）
  python pipeline.py -c tencent amazon  # 只爬取指定公司
  python pipeline.py --incremental      # 增量爬取：已见岗位不再进分析和 LLM 预算
  python pipeline.py --freehire --freehire-query "backend"  # 公司爬虫之外再拉 freehire 聚合源
  python pipeline.py --ashby --ashby-companies openai,notion  # 再拉 Ashby 海外公司招聘板
  python pipeline.py --greenhouse --greenhouse-companies anthropic,databricks  # 再拉 Greenhouse 招聘板
  python pipeline.py --lever --lever-companies palantir,spotify  # 再拉 Lever 招聘板
  python pipeline.py --meituan --meituan-max 100  # 再拉美团公开 JSON 源（免浏览器）
  python pipeline.py --arbeitnow --arbeitnow-max 100  # 再拉 Arbeitnow 公开 JSON 岗位源
  python pipeline.py --himalayas --himalayas-max 100  # 再拉 Himalayas 公开远程岗位源
  python pipeline.py --remoteok --remoteok-max 100  # 再拉 Remote OK 公开远程岗位源
  python pipeline.py --jobicy --jobicy-max 100  # 再拉 Jobicy 公开远程岗位源
  python pipeline.py --weworkremotely --weworkremotely-max 100  # 再拉 We Work Remotely 公开远程岗位源
  python pipeline.py --workingnomads --workingnomads-max 100  # 再拉 Working Nomads 公开远程岗位源
  python pipeline.py --landingjobs --landingjobs-max 100  # 再拉 Landing.jobs 公开岗位源
  python pipeline.py --recruitee --recruitee-companies bunq  # 再拉 Recruitee 招聘板源
  python pipeline.py --jobspresso --jobspresso-max 100  # 再拉 Jobspresso 公开远程岗位源
  python pipeline.py --workable --workable-query "software engineer"  # 再拉 Workable 公开招聘岗位源
  python pipeline.py --hackernews --hackernews-max 100  # 再拉 Hacker News Who is hiring? 公开岗位源
  python pipeline.py --personio --personio-companies personio  # 再拉 Personio 公开招聘 XML 源
  python pipeline.py --workday --workday-companies salesforce/wd12/External_Career_Site  # 再拉 Workday 公开岗位源
        """
    )

    parser.add_argument('-c', '--companies', nargs='*', default=None,
                        help='指定要爬取的公司')
    parser.add_argument('--crawl-only', action='store_true',
                        help='只执行爬取步骤')
    parser.add_argument('--analyze-only', action='store_true',
                        help='只执行分析步骤（使用已有的原始数据）')
    parser.add_argument('--max-jobs', type=int, default=None,
                        help='限制分析的岗位数量（用于测试）')
    parser.add_argument('--no-backup', action='store_true',
                        help='不备份现有数据')
    parser.add_argument('--reanalyze-all', action='store_true',
                        help='重新分析全部岗位（默认增量：只分析 jobs.db 里没有的新岗位）')
    parser.add_argument('--freehire', action='store_true',
                        help='同时拉取 freehire.me 聚合源（IT 岗位，免 key，默认关闭）')
    parser.add_argument('--freehire-query', default='',
                        help='freehire 全文关键词')
    parser.add_argument('--freehire-skills', default='',
                        help='freehire 技能 slug，逗号分隔')
    parser.add_argument('--freehire-countries', default='',
                        help='freehire 国家码，逗号分隔，如 us,de')
    parser.add_argument('--freehire-max', type=int, default=300,
                        help='freehire 源最大岗位数')
    parser.add_argument('--remotive', action='store_true',
                        help='同时拉取 Remotive 远程岗位源（免 key 公开 API，默认关闭）')
    parser.add_argument('--remotive-search', default='',
                        help='Remotive 全文关键词')
    parser.add_argument('--remotive-category', default='',
                        help='Remotive 分类 slug，如 software-dev')
    parser.add_argument('--remotive-max', type=int, default=200,
                        help='Remotive 源最大岗位数')
    parser.add_argument('--ashby', action='store_true',
                        help='同时拉取 Ashby 招聘板源（OpenAI/Perplexity/Notion 等海外公司，免 key，默认关闭）')
    parser.add_argument('--ashby-companies', default='',
                        help='Ashby 公司 slug，逗号分隔（默认 openai,perplexity,notion,linear,ramp）')
    parser.add_argument('--ashby-max', type=int, default=300,
                        help='Ashby 源最大岗位数')
    parser.add_argument('--greenhouse', action='store_true',
                        help='同时拉取 Greenhouse 招聘板源（Anthropic/Databricks/Scale AI 等海外公司，免 key，默认关闭）')
    parser.add_argument('--greenhouse-companies', default='',
                        help='Greenhouse 板 token，逗号分隔（默认 anthropic,databricks,scaleai,figma,coinbase）')
    parser.add_argument('--greenhouse-max', type=int, default=300,
                        help='Greenhouse 源最大岗位数')
    parser.add_argument('--lever', action='store_true',
                        help='同时拉取 Lever 招聘板源（Palantir/Spotify/Shield AI 等，免 key，默认关闭）')
    parser.add_argument('--lever-companies', default='',
                        help='Lever 公司 slug，逗号分隔（默认 palantir,spotify,shieldai）')
    parser.add_argument('--lever-max', type=int, default=300,
                        help='Lever 源最大岗位数')
    parser.add_argument('--smartrecruiters', action='store_true',
                        help='同时拉取 SmartRecruiters 招聘板源（分页公开 API，免 key，默认关闭）')
    parser.add_argument('--smartrecruiters-companies', default='',
                        help='SmartRecruiters 公司 identifier，逗号分隔（默认 smartrecruiters）')
    parser.add_argument('--smartrecruiters-max', type=int, default=300,
                        help='SmartRecruiters 源最大岗位数')
    parser.add_argument('--meituan', action='store_true',
                        help='同时拉取美团招聘公开 JSON 源（免 key、免浏览器，默认关闭）')
    parser.add_argument('--meituan-max', type=int, default=300,
                        help='美团源最大岗位数')
    parser.add_argument('--arbeitnow', action='store_true',
                        help='同时拉取 Arbeitnow 公开 JSON 岗位源（免 key，默认关闭）')
    parser.add_argument('--arbeitnow-max', type=int, default=300,
                        help='Arbeitnow 源最大岗位数')
    parser.add_argument('--himalayas', action='store_true',
                        help='同时拉取 Himalayas 公开远程岗位源（免 key，默认关闭）')
    parser.add_argument('--himalayas-max', type=int, default=300,
                        help='Himalayas 源最大岗位数')
    parser.add_argument('--remoteok', action='store_true',
                        help='同时拉取 Remote OK 公开远程岗位源（免 key，默认关闭）')
    parser.add_argument('--remoteok-max', type=int, default=300,
                        help='Remote OK 源最大岗位数')
    parser.add_argument('--jobicy', action='store_true',
                        help='同时拉取 Jobicy 公开远程岗位源（免 key，默认关闭）')
    parser.add_argument('--jobicy-max', type=int, default=300,
                        help='Jobicy 源最大岗位数')
    parser.add_argument('--weworkremotely', action='store_true',
                        help='同时拉取 We Work Remotely 公开远程岗位源（免 key RSS，默认关闭）')
    parser.add_argument('--weworkremotely-max', type=int, default=300,
                        help='We Work Remotely 源最大岗位数')
    parser.add_argument('--workingnomads', action='store_true',
                        help='同时拉取 Working Nomads 公开远程岗位源（免 key JSON，默认关闭）')
    parser.add_argument('--workingnomads-max', type=int, default=300,
                        help='Working Nomads 源最大岗位数')
    parser.add_argument('--landingjobs', action='store_true',
                        help='同时拉取 Landing.jobs 公开岗位源（免 key JSON，默认关闭）')
    parser.add_argument('--landingjobs-max', type=int, default=300,
                        help='Landing.jobs 源最大岗位数')
    parser.add_argument('--recruitee', action='store_true',
                        help='同时拉取 Recruitee 招聘板源（bunq/Personio 等，免 key，默认关闭）')
    parser.add_argument('--recruitee-companies', default='',
                        help='Recruitee 公司 subdomain，逗号分隔（默认 bunq,personio,peak）')
    parser.add_argument('--recruitee-max', type=int, default=300,
                        help='Recruitee 源最大岗位数')
    parser.add_argument('--jobspresso', action='store_true',
                        help='同时拉取 Jobspresso 公开远程岗位源（免 key RSS，默认关闭）')
    parser.add_argument('--jobspresso-max', type=int, default=300,
                        help='Jobspresso 源最大岗位数')
    parser.add_argument('--workable', action='store_true',
                        help='同时拉取 Workable 公开招聘岗位源（免 key 搜索 API，默认关闭）')
    parser.add_argument('--workable-query', default='',
                        help='Workable 关键词筛选（例如 "software engineer"）')
    parser.add_argument('--workable-location', default='',
                        help='Workable 地点筛选（例如 London）')
    parser.add_argument('--workable-workplace', choices=['remote', 'hybrid', 'on_site'], default='',
                        help='Workable 工作方式筛选')
    parser.add_argument('--workable-max', type=int, default=100,
                        help='Workable 源最大岗位数（每页最多 20 条）')
    parser.add_argument('--hackernews', action='store_true',
                        help='同时拉取 Hacker News “Ask HN: Who is hiring?” 公开岗位源（免 key，默认关闭）')
    parser.add_argument('--hackernews-thread', default='',
                        help='指定 Hacker News 线程 item id（不填则取最近一期）')
    parser.add_argument('--hackernews-max', type=int, default=100,
                        help='Hacker News 源最大岗位数')
    parser.add_argument('--personio', action='store_true',
                        help='同时拉取 Personio 公开招聘 XML 源（免 key，默认关闭）')
    parser.add_argument('--personio-companies', default='',
                        help='Personio 公司 subdomain，逗号分隔（默认 personio）')
    parser.add_argument('--personio-language', default='en',
                        help='Personio feed 语言（默认 en）')
    parser.add_argument('--personio-max', type=int, default=300,
                        help='Personio 源最大岗位数')
    parser.add_argument('--breezy', action='store_true',
                        help='同时拉取 Breezy HR 公开招聘 JSON 源（免 key，默认关闭）')
    parser.add_argument('--breezy-companies', default='',
                        help='Breezy HR 公司 subdomain，逗号分隔（默认 lufco,simera-sense）')
    parser.add_argument('--breezy-max', type=int, default=300,
                        help='Breezy HR 源最大岗位数')
    parser.add_argument('--freshremote', action='store_true',
                        help='同时拉取 FreshRemoteRoles 全远程岗位公开 API（免 key，默认关闭）')
    parser.add_argument('--freshremote-country', default='',
                        help='FreshRemoteRoles 国家代码，如 DE（只允许单个筛选）')
    parser.add_argument('--freshremote-region', default='',
                        help='FreshRemoteRoles 地区代码，如 europe')
    parser.add_argument('--freshremote-direction', default='',
                        help='FreshRemoteRoles 职能方向，如 engineering')
    parser.add_argument('--freshremote-technology', default='',
                        help='FreshRemoteRoles 技术代码，如 python')
    parser.add_argument('--freshremote-worldwide', action='store_true',
                        help='FreshRemoteRoles 只取 worldwide 岗位')
    parser.add_argument('--freshremote-max', type=int, default=300,
                        help='FreshRemoteRoles 源最大岗位数')
    parser.add_argument('--workday', action='store_true',
                        help='同时拉取 Workday 公开招聘站源（免 key，默认关闭）')
    parser.add_argument('--workday-companies', default='',
                        help='Workday 站点 tenant/wdN/site 或招聘页 URL，逗号分隔（默认 salesforce,capitalone）')
    parser.add_argument('--workday-search', default='',
                        help='Workday 搜索关键词（默认空）')
    parser.add_argument('--workday-max', type=int, default=100,
                        help='Workday 源最大岗位数')
    parser.add_argument('--workday-no-details', action='store_true',
                        help='Workday 只取列表字段，不逐岗请求详情')
    parser.add_argument('--incremental', action='store_true',
                        help='增量爬取：jobs.db 已见账本里的岗位不再进入分析和 LLM 预算，'
                             '支持早停的源会提前收工；默认仍全量爬取')

    args = parser.parse_args()

    freehire_opts = None
    if args.freehire:
        freehire_opts = {
            'query': args.freehire_query,
            'skills': args.freehire_skills,
            'countries': args.freehire_countries,
            'max_jobs': args.freehire_max,
        }

    remotive_opts = None
    if args.remotive:
        remotive_opts = {
            'search': args.remotive_search,
            'category': args.remotive_category,
            'max_jobs': args.remotive_max,
        }

    ashby_opts = None
    if args.ashby:
        ashby_opts = {
            'companies': args.ashby_companies,
            'max_jobs': args.ashby_max,
        }

    greenhouse_opts = None
    if args.greenhouse:
        greenhouse_opts = {
            'companies': args.greenhouse_companies,
            'max_jobs': args.greenhouse_max,
        }
    lever_opts = None
    if args.lever:
        lever_opts = {
            'companies': args.lever_companies,
            'max_jobs': args.lever_max,
        }
    smartrecruiters_opts = None
    if args.smartrecruiters:
        smartrecruiters_opts = {
            'companies': args.smartrecruiters_companies,
            'max_jobs': args.smartrecruiters_max,
        }
    meituan_opts = None
    if args.meituan:
        meituan_opts = {'max_jobs': args.meituan_max}
    arbeitnow_opts = None
    if args.arbeitnow:
        arbeitnow_opts = {'max_jobs': args.arbeitnow_max}
    himalayas_opts = None
    if args.himalayas:
        himalayas_opts = {'max_jobs': args.himalayas_max}
    remoteok_opts = None
    if args.remoteok:
        remoteok_opts = {'max_jobs': args.remoteok_max}
    jobicy_opts = None
    if args.jobicy:
        jobicy_opts = {'max_jobs': args.jobicy_max}
    weworkremotely_opts = None
    if args.weworkremotely:
        weworkremotely_opts = {'max_jobs': args.weworkremotely_max}
    workingnomads_opts = None
    if args.workingnomads:
        workingnomads_opts = {'max_jobs': args.workingnomads_max}
    landingjobs_opts = None
    if args.landingjobs:
        landingjobs_opts = {'max_jobs': args.landingjobs_max}
    recruitee_opts = None
    if args.recruitee:
        recruitee_opts = {
            'companies': args.recruitee_companies,
            'max_jobs': args.recruitee_max,
        }
    jobspresso_opts = None
    if args.jobspresso:
        jobspresso_opts = {'max_jobs': args.jobspresso_max}
    workable_opts = None
    if args.workable:
        workable_opts = {
            'query': args.workable_query,
            'location': args.workable_location,
            'workplace': args.workable_workplace,
            'max_jobs': args.workable_max,
        }
    hackernews_opts = None
    if args.hackernews:
        hackernews_opts = {
            'thread': args.hackernews_thread,
            'max_jobs': args.hackernews_max,
        }
    personio_opts = None
    if args.personio:
        personio_opts = {
            'companies': args.personio_companies,
            'language': args.personio_language,
            'max_jobs': args.personio_max,
        }
    breezy_opts = None
    if args.breezy:
        breezy_opts = {
            'companies': args.breezy_companies,
            'max_jobs': args.breezy_max,
        }
    freshremote_opts = None
    if args.freshremote:
        active_filters = [
            name
            for name, enabled in (
                ('--freshremote-country', args.freshremote_country),
                ('--freshremote-region', args.freshremote_region),
                ('--freshremote-direction', args.freshremote_direction),
                ('--freshremote-technology', args.freshremote_technology),
                ('--freshremote-worldwide', args.freshremote_worldwide),
            )
            if enabled
        ]
        if len(active_filters) > 1:
            parser.error('FreshRemoteRoles accepts at most one filter: ' + ', '.join(active_filters))
        freshremote_opts = {
            'country': args.freshremote_country,
            'region': args.freshremote_region,
            'direction': args.freshremote_direction,
            'technology': args.freshremote_technology,
            'worldwide': args.freshremote_worldwide,
            'max_jobs': args.freshremote_max,
        }
    workday_opts = None
    if args.workday:
        workday_opts = {
            'companies': args.workday_companies,
            'search': args.workday_search,
            'max_jobs': args.workday_max,
            'include_details': not args.workday_no_details,
        }

    print_banner("岗位数据处理流水线")
    
    print("""
本流水线包含三个步骤:
  1. 爬取原始岗位数据
  2. LLM智能分析提取（学历、技能评分、岗位分类）
  3. 生成网站可用数据
""")
    
    # 备份
    if not args.no_backup:
        backup_existing_data()
    
    # 执行步骤
    if args.analyze_only:
        # 只分析
        result2 = step2_analyze_with_llm(args.max_jobs, reanalyze_all=args.reanalyze_all)
        if result2['success']:
            step3_prepare_for_website()
    elif args.crawl_only:
        # 只爬取
        step1_crawl_jobs(args.companies, freehire=freehire_opts, remotive=remotive_opts,
                         ashby=ashby_opts, greenhouse=greenhouse_opts, lever=lever_opts, smartrecruiters=smartrecruiters_opts,
                         meituan=meituan_opts, arbeitnow=arbeitnow_opts,
                         himalayas=himalayas_opts, remoteok=remoteok_opts,
                         jobicy=jobicy_opts, weworkremotely=weworkremotely_opts,
                         workingnomads=workingnomads_opts, landingjobs=landingjobs_opts,
                         recruitee=recruitee_opts, jobspresso=jobspresso_opts,
                         workable=workable_opts, hackernews=hackernews_opts,
                         personio=personio_opts, breezy=breezy_opts, freshremote=freshremote_opts,
                         workday=workday_opts, incremental=args.incremental)
    else:
        # 完整流程
        result1 = step1_crawl_jobs(args.companies, freehire=freehire_opts, remotive=remotive_opts,
                                   ashby=ashby_opts, greenhouse=greenhouse_opts, lever=lever_opts,
                                   smartrecruiters=smartrecruiters_opts, meituan=meituan_opts,
                                   arbeitnow=arbeitnow_opts, himalayas=himalayas_opts,
                                   remoteok=remoteok_opts, jobicy=jobicy_opts,
                                   weworkremotely=weworkremotely_opts,
                                   workingnomads=workingnomads_opts, landingjobs=landingjobs_opts,
                                   recruitee=recruitee_opts, jobspresso=jobspresso_opts,
                                   workable=workable_opts, hackernews=hackernews_opts,
                                   personio=personio_opts, breezy=breezy_opts, freshremote=freshremote_opts,
                                   workday=workday_opts, incremental=args.incremental)
        if result1['success'] and args.incremental and result1.get('count') == 0:
            logger.info("没有新岗位，跳过分析和导出（jobs.db 未变化）")
            return
        if result1['success']:
            result2 = step2_analyze_with_llm(args.max_jobs, reanalyze_all=args.reanalyze_all)
            if result2['success']:
                step3_prepare_for_website()
            else:
                logger.warning("智能分析失败，使用原始数据")
                step3_prepare_for_website()
        else:
            logger.error("爬取失败，流水线中止")
            return
    
    show_next_steps()


if __name__ == '__main__':
    main()
