#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
搎端API服务器
提供简历解析、岗位匹配、智能面试等功能
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
from flask import Flask, Response, request, jsonify, send_file
from flask_cors import CORS
from werkzeug.utils import secure_filename

from . import storage
from .demo_data import seed_demo_data
from .resume_parser import ResumeParseError, ResumeParser
from .job_matcher import JobMatcher
from .interview_agent import InterviewAgent
from .runtime import data_path, demo_mode_on, resolve_db_path

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

# 初始化Flask应用
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', os.urandom(32).hex())
CORS(app)  # 允许跨域请求

# 配置
ROOT_DIR = Path(__file__).resolve().parent.parent
UPLOAD_FOLDER = ROOT_DIR / 'uploads'
UPLOAD_FOLDER.mkdir(exist_ok=True)
ALLOWED_EXTENSIONS = {'pdf', 'docx'}
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB

app.config['UPLOAD_FOLDER'] = str(UPLOAD_FOLDER)
app.config['MAX_CONTENT_LENGTH'] = MAX_FILE_SIZE

# 初始化服务
resume_parser = ResumeParser()
job_matcher = JobMatcher()
interview_agent = InterviewAgent()


def _db_path() -> Path:
    """SQLite path for the active mode: jobs.demo.db for demo, jobs.db for live."""
    return resolve_db_path(ROOT_DIR)


def enable_demo_mode() -> bool:
    """Route every LLM call through the offline stub. Returns whether demo is on."""
    if not demo_mode_on():
        return False
    from .demo_llm import DemoLLM
    stub = DemoLLM()
    resume_parser.llm = stub
    interview_agent.llm = stub
    return True


def ensure_demo_seed(db_path=None) -> int:
    """Demo mode only: fill an empty demo database from the bundled sample postings."""
    if db_path is None:
        db_path = _db_path()
    if not demo_mode_on() or storage.count_jobs(db_path) > 0:
        return 0
    written = seed_demo_data(db_path)
    if written:
        logging.info(f"演示模式：已写入 {written} 个示例岗位到 {db_path}")
    return written


DEMO_MODE = enable_demo_mode()
if DEMO_MODE:
    ensure_demo_seed(_db_path())

# 简历与面试会话持久化在各自的数据库（见 storage.py 与 runtime.py），重启不丢。
# jobs_store 只是 /api/jobs 的内存缓存：岗位数据本身存在数据库，
# 每次 GET /api/jobs 都会从数据库重新填充它。
jobs_store: List[Dict[str, Any]] = []

# Regex for valid UUID-style file IDs (path traversal protection)
_VALID_FILE_ID_RE = re.compile(r'^[a-zA-Z0-9_-]+$')


def _is_safe_file_id(file_id: str) -> bool:
    """Validate file_id to prevent path traversal attacks."""
    return bool(file_id) and _VALID_FILE_ID_RE.match(file_id) is not None


_RESUME_MIME_TYPES = {
    'pdf': 'application/pdf',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
}


def allowed_file(filename: str) -> bool:
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def _safe_upload_name(filename: str) -> str:
    """Sanitize the stored filename without losing the resume extension."""
    suffix = Path(filename).suffix.lower()
    safe = secure_filename(filename)
    if not safe:
        return f"resume{suffix}"
    if suffix and not safe.lower().endswith(suffix):
        return f"{safe}{suffix}"
    return safe


@app.route('/api/health', methods=['GET'])
def health_check():
    """健康检查"""
    demo = demo_mode_on()
    return jsonify({
        'status': 'ok',
        'message': 'API server is running',
        'demo': demo,
        'mode': 'demo' if demo else 'live',
        'database': _db_path().name,
    })


@app.route('/api/resume/upload', methods=['POST'])
def upload_resume():
    """上传并解析简历"""
    try:
        if 'file' not in request.files:
            return jsonify({'error': 'No file provided'}), 400
        
        file = request.files['file']
        if file.filename == '':
            return jsonify({'error': 'No file selected'}), 400
        
        if not allowed_file(file.filename):
            return jsonify({'error': 'Only PDF and DOCX files are allowed'}), 400
        
        # 保存文件
        filename = _safe_upload_name(file.filename)
        file_id = str(uuid.uuid4())
        file_path = UPLOAD_FOLDER / f"{file_id}_{filename}"
        file.save(str(file_path))
        
        logging.info(f"开始解析简历: {file_path}")
        
        # 解析简历
        try:
            result = resume_parser.parse_resume(str(file_path))
        except ResumeParseError as e:
            file_path.unlink(missing_ok=True)
            return jsonify({'error': str(e)}), 400
        
        # 持久化到 jobs.db
        resume_data = {
            'id': file_id,
            'user_id': 'default_user',  # 可以从认证系统获取
            'file_name': filename,
            'file_url': f'/api/resume/file/{file_id}',
            'extracted_info': result['extracted_info'],
            'upload_date': result['upload_date'],
            'status': 'completed',
            'skills': result['skills']
        }
        storage.save_resume(_db_path(), resume_data)
        
        logging.info(f"简历解析完成: {file_id}")
        
        return jsonify({
            'resume': {
                'id': resume_data['id'],
                'user_id': resume_data['user_id'],
                'file_name': resume_data['file_name'],
                'file_url': resume_data['file_url'],
                'extracted_info': resume_data['extracted_info'],
                'upload_date': resume_data['upload_date'],
                'status': resume_data['status']
            },
            'skills': resume_data['skills']
        }), 200
        
    except Exception as e:
        logging.error(f"简历解析失败: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/resume/file/<file_id>', methods=['GET'])
def get_resume_file(file_id: str):
    """获取箠历文件"""
    try:
        if not _is_safe_file_id(file_id):
            return jsonify({'error': 'Invalid file ID'}), 400
        # 查找文件
        for file_path in UPLOAD_FOLDER.glob(f"{file_id}_*"):
            if file_path.is_file():
                ext = file_path.suffix.lower().lstrip('.')
                mimetype = _RESUME_MIME_TYPES.get(ext, 'application/pdf')
                return send_file(str(file_path), mimetype=mimetype)
        return jsonify({'error': 'File not found'}), 404
    except Exception as e:
        logging.error(f"获取文件失败: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/resume/<resume_id>', methods=['GET'])
def get_resume(resume_id: str):
    """获取箠历详情"""
    resume_data = storage.load_resume(_db_path(), resume_id)
    if resume_data is None:
        return jsonify({'error': 'Resume not found'}), 404

    return jsonify({
        'resume': {
            'id': resume_data['id'],
            'user_id': resume_data['user_id'],
            'file_name': resume_data['file_name'],
            'file_url': resume_data['file_url'],
            'extracted_info': resume_data['extracted_info'],
            'upload_date': resume_data['upload_date'],
            'status': resume_data['status']
        },
        'skills': resume_data['skills']
    }), 200


def _clean_meta(value) -> str:
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, float) and pd.isna(value):
        return ''
    text = str(value).strip()
    if text.lower() in ('nan', 'none'):
        return ''
    return text


def _is_remote(row) -> bool:
    if _clean_meta(row.get('remote')).lower() in ('1', 'true', 'yes', 'remote'):
        return True
    return _clean_meta(row.get('workplace_type')).lower() == 'remote'


def _job_from_row(row, default_company: str = '') -> Dict[str, Any]:
    skill_tags_raw = _clean_meta(row.get('skill_tags'))
    published = _clean_meta(row.get('publication_date'))
    return {
        'id': str(row.get('job_id', uuid.uuid4())),
        'title': _clean_meta(row.get('job_title')),
        'company': _clean_meta(row.get('company_name')) or default_company,
        'description': _clean_meta(row.get('job_description')),
        'required_skills': parse_skill_tags(skill_tags_raw),
        'location': _clean_meta(row.get('location')),
        'salary_range': _clean_meta(row.get('salary')) or '面议',
        'posted_date': published[:10] if len(published) >= 10 else published,
        'publication_date': published,
        'expiry_date': _clean_meta(row.get('expiry_date')),
        'remote': _is_remote(row),
        'workplace_type': _clean_meta(row.get('workplace_type')),
        'seniority': _clean_meta(row.get('seniority')),
        'job_level1': _clean_meta(row.get('job_level1')) or _clean_meta(row.get('job_type')),
        'job_level2': _clean_meta(row.get('job_level2')) or _clean_meta(row.get('special_program')),
        'min_degree': _clean_meta(row.get('min_degree')),
        'degree_priority': _clean_meta(row.get('degree_priority')),
        'major_requirement': _clean_meta(row.get('major_requirement_text')) or _clean_meta(row.get('major_requirement')),
        'skill_tags_raw': skill_tags_raw,
        'apply_url': _clean_meta(row.get('apply_url')),
        'source_url': _clean_meta(row.get('source_url')),
        'category': _clean_meta(row.get('category')),
        'requirements': _clean_meta(row.get('job_requirements')),
    }


_JOB_TEXT_FIELDS = (
    'title', 'company', 'description', 'location', 'workplace_type',
    'seniority', 'job_level1', 'job_level2', 'min_degree', 'major_requirement',
    'category', 'requirements', 'skill_tags_raw',
)


def _load_job_for_interview(db_path: Path, job_id: Any) -> Dict[str, Any] | None:
    """Resolve interview job context from the in-memory cache or SQLite."""
    if not job_id:
        return None
    wanted = str(job_id)
    for job in jobs_store:
        if str(job.get('id')) == wanted:
            return job
    for row in storage.load_jobs(db_path):
        job = _job_from_row(row)
        if job['id'] == wanted:
            return job
    return None


def _job_search_text(job: Dict[str, Any]) -> str:
    parts = [job.get(field, '') for field in _JOB_TEXT_FIELDS]
    parts.extend(job.get('required_skills', []))
    return '\n'.join(str(part) for part in parts if part).casefold()


def _parse_jobs_filters() -> Dict[str, Any]:
    args = request.args
    remote_raw = args.get('remote', '').strip().casefold()
    if not remote_raw:
        remote = None
    elif remote_raw in ('1', 'true', 'yes'):
        remote = True
    elif remote_raw in ('0', 'false', 'no'):
        remote = False
    else:
        raise ValueError('remote must be true or false')

    limit_raw = args.get('limit', '').strip()
    offset_raw = args.get('offset', '').strip()
    limit = None
    offset = 0
    if limit_raw:
        try:
            limit = int(limit_raw)
        except ValueError:
            raise ValueError('limit must be a positive integer') from None
        if limit <= 0:
            raise ValueError('limit must be a positive integer')
    if offset_raw:
        try:
            offset = int(offset_raw)
        except ValueError:
            raise ValueError('offset must be a non-negative integer') from None
        if offset < 0:
            raise ValueError('offset must be a non-negative integer')

    return {
        'q': args.get('q', '').strip(),
        'company': args.get('company', '').strip(),
        'location': args.get('location', '').strip(),
        'skill': args.get('skill', '').strip(),
        'remote': remote,
        'limit': limit,
        'offset': offset,
    }


def _matches_job(job: Dict[str, Any], filters: Dict[str, Any]) -> bool:
    if filters['company'] and job['company'].casefold() != filters['company'].casefold():
        return False
    if filters['location'] and filters['location'].casefold() not in job['location'].casefold():
        return False
    if filters['remote'] is not None and job['remote'] is not filters['remote']:
        return False
    if filters['skill']:
        wanted = filters['skill'].casefold()
        skills = {str(skill).casefold() for skill in job.get('required_skills', [])}
        if wanted not in skills:
            return False
    terms = filters['q'].casefold().split()
    if terms:
        haystack = _job_search_text(job)
        if not all(term in haystack for term in terms):
            return False
    return True


@app.route('/api/jobs', methods=['GET'])
def get_jobs():
    """获取岗位列表

    数据加载优先级：
    1. jobs_enriched.csv - 流水线智能分析后的完整数据（含技能评分）
    2. all_companies_jobs.json - 爬取的JSON数据（可能含技能标签）
    3. bytedance_jobs_enriched.csv - 原始字节跳动数据

    查询参数：
    - q: 空格分隔的关键词，全部命中标题、公司、描述、技能等字段（忽略大小写）
    - company: 公司名（忽略大小写精确匹配）
    - location: 地点子串（忽略大小写）
    - skill: 技能名（忽略大小写精确匹配）
    - remote: true/false，只看远程或非远程岗位
    - limit: 正整数，限制返回条数；offset: 非负整数，跳过条数
    """
    try:
        filters = _parse_jobs_filters()
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    try:
        ensure_demo_seed(_db_path())
        jobs = []
        data_source = "none"
        enriched_csv = ROOT_DIR / 'jobs_enriched.csv'
        db_path = _db_path()

        # 优先级0: SQLite（流水线写入；首跑缺失时从分析 CSV 迁移）
        if not db_path.exists() and enriched_csv.exists():
            try:
                imported = storage.import_csv(db_path, enriched_csv)
                if imported:
                    logging.info(f"已从 jobs_enriched.csv 迁移 {imported} 个岗位到 {db_path.name}")
            except Exception as exc:
                logging.warning(f"迁移 jobs_enriched.csv 到 {db_path.name} 失败，回退 CSV 路径: {exc}")
        if storage.count_jobs(db_path) > 0:
            jobs = [_job_from_row(row) for row in storage.load_jobs(db_path)]
            data_source = "sqlite"
            logging.info(f"从 {db_path.name} 加载了 {len(jobs)} 个岗位")

        # 优先级1: 流水线智能分析后的CSV（包含技能评分）
        elif enriched_csv.exists():
            logging.info(f"从智能分析CSV加载岗位: {enriched_csv}")
            df = pd.read_csv(enriched_csv)
            jobs = [_job_from_row(row.to_dict()) for _, row in df.iterrows()]
            data_source = "enriched_csv"
            logging.info(f"从智能分析CSV加载了 {len(jobs)} 个岗位（含技能评分）")

        # 优先级2: JSON文件（可能经过智能分析，也可能是原始数据）
        elif (ROOT_DIR / 'all_companies_jobs.json').exists():
            json_file = ROOT_DIR / 'all_companies_jobs.json'
            logging.info(f"从JSON文件加载岗位: {json_file}")
            with open(json_file, 'r', encoding='utf-8') as f:
                raw_jobs = json.load(f)
            jobs = [_job_from_row(raw) for raw in raw_jobs]
            with_skills = sum(1 for j in jobs if j['required_skills'])
            data_source = "json"
            logging.info(f"从JSON加载了 {len(jobs)} 个岗位（{with_skills}个含技能标签）")

        # 优先级3: 原始字节跳动CSV
        elif (ROOT_DIR / 'bytedance_jobs_enriched.csv').exists():
            csv_file = ROOT_DIR / 'bytedance_jobs_enriched.csv'
            logging.info(f"从原始CSV文件加载岗位: {csv_file}")
            df = pd.read_csv(csv_file)
            jobs = [
                _job_from_row(row.to_dict(), default_company='字节跳动')
                for _, row in df.iterrows()
            ]
            data_source = "bytedance_csv"
            logging.info(f"从原始CSV加载了 {len(jobs)} 个岗位")

        else:
            return jsonify({
                'jobs': [],
                'total': 0,
                'unfiltered_total': 0,
                'returned': 0,
                'message': 'No jobs file found',
            }), 200

        # jobs_store feeds /api/jobs/match, so it always holds the full list;
        # filters and pagination apply only to this response.
        jobs_store.clear()
        jobs_store.extend(jobs)

        matched = [job for job in jobs if _matches_job(job, filters)]
        total = len(matched)
        if filters['offset']:
            matched = matched[filters['offset']:]
        if filters['limit'] is not None:
            matched = matched[:filters['limit']]

        return jsonify({
            'jobs': matched,
            'total': total,
            'unfiltered_total': len(jobs),
            'returned': len(matched),
            'data_source': data_source,
        }), 200
        
    except Exception as e:
        logging.error(f"加载岗位失败: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


def parse_skill_tags(tag_string: str) -> List[str]:
    """解析技能标签字符串，返回纯技能名称列表（复用匹配器的格式兼容规则）。"""
    return [name for name, _ in job_matcher.parse_job_skills(tag_string)]


@app.route('/api/jobs/match', methods=['POST'])
def match_jobs():
    """岗位匹配"""
    try:
        data = request.json
        resume_id = data.get('resume_id')

        resume_data = storage.load_resume(_db_path(), resume_id) if resume_id else None
        if not resume_id or resume_data is None:
            return jsonify({'error': 'Resume not found'}), 404

        resume_skills = resume_data['skills']
        
        # 加载岗位
        if not jobs_store:
            get_jobs()
        
        # 匹配岗位（已经按匹配度排序）
        matches = job_matcher.match_jobs(resume_skills, jobs_store)
        
        # 返回匹配结果，已经按匹配度从高到低排序
        return jsonify({
            'matches': matches,
            'top_skill_gaps': job_matcher.top_skill_gaps(matches),
            'resume_id': resume_id
        }), 200
        
    except Exception as e:
        logging.error(f"岗位匹配失败: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/interview/start', methods=['POST'])
def start_interview():
    """开始面试"""
    try:
        data = request.json
        resume_id = data.get('resume_id')
        job_id = data.get('job_id')
        db_path = _db_path()

        # 获取简历和岗位信息
        resume_data = storage.load_resume(db_path, resume_id) if resume_id else None
        if resume_id and resume_data is None:
            return jsonify({'error': 'Resume not found'}), 404
        job_data = _load_job_for_interview(db_path, job_id)

        session_id = str(uuid.uuid4())

        # 初始化面试会话
        session = {
            'id': session_id,
            'resume_id': resume_id,
            'job_id': job_id,
            'started_at': datetime.now().isoformat(),
            'status': 'active',
            'messages': [],
            'stage': 'greeting',  # 当前阶段：greeting -> qa -> summary
            'phase': 'greeting',
            'qa_count': 0,
            'max_qa': 5
        }

        # 生成开场白（不出题）
        start_result = interview_agent.start_interview(resume_data, job_data)

        # 添加开场白消息（仅开场白与自我介绍提示）
        greeting_msg = {
            'id': str(uuid.uuid4()),
            'session_id': session_id,
            'role': 'assistant',
            'content': f"{start_result.get('greeting', '')}\n\n{start_result.get('self_intro', '')}",
            'created_at': datetime.now().isoformat(),
            'question': None,
            'stage': start_result.get('stage', 'greeting')
        }
        session['messages'].append(greeting_msg)
        session['stage'] = start_result.get('stage', 'greeting')
        session['phase'] = start_result.get('stage', 'greeting')

        storage.save_interview_session(db_path, session)
        storage.append_interview_message(db_path, session_id, greeting_msg)
        
        return jsonify({
            'session_id': session_id,
            'message': f"{start_result.get('greeting', '')}\n\n{start_result.get('self_intro', '')}",
            'question': None,
            'stage': start_result.get('stage', 'greeting')
        }), 200
        
    except Exception as e:
        logging.error(f"开始面试失败: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/interview/<session_id>/message', methods=['POST'])
def send_interview_message(session_id: str):
    """发送面试消息"""
    try:
        db_path = _db_path()
        session = storage.load_interview_session(db_path, session_id)
        if session is None:
            return jsonify({'error': 'Session not found'}), 404

        data = request.json
        user_message = data.get('message', '')

        if not user_message:
            return jsonify({'error': 'Message is required'}), 400

        current_stage = session.get('stage', 'greeting')

        # 添加用户消息
        user_msg = {
            'id': str(uuid.uuid4()),
            'session_id': session_id,
            'role': 'user',
            'content': user_message,
            'created_at': datetime.now().isoformat()
        }
        session['messages'].append(user_msg)
        storage.append_interview_message(db_path, session_id, user_msg)

        # 获取简历和岗位信息
        resume_data = storage.load_resume(db_path, session['resume_id']) if session['resume_id'] else None
        job_data = _load_job_for_interview(db_path, session['job_id'])

        # 生成AI回复
        response = interview_agent.respond(
            user_message,
            session['messages'],
            resume_data,
            job_data,
            session_state=session
        )

        # 更新阶段与计数器
        new_phase = response.get('phase', session.get('phase', current_stage))
        session['phase'] = new_phase
        session['stage'] = new_phase
        if 'qa_count' in response:
            session['qa_count'] = response['qa_count']
        if new_phase == 'summary':
            session['status'] = 'completed'
            session['finished_at'] = session.get('finished_at') or datetime.now().isoformat()
            if response.get('average_score') is not None:
                session['average_score'] = response['average_score']
            if response.get('final_feedback') is not None:
                session['final_feedback'] = response['final_feedback']

        # 构建回复内容
        reply_content = response.get('message', '')

        # 添加AI回复
        assistant_msg = {
            'id': str(uuid.uuid4()),
            'session_id': session_id,
            'role': 'assistant',
            'content': reply_content,
            'created_at': datetime.now().isoformat(),
            'question': response.get('question'),
            'evaluation': response.get('evaluation'),
            'stage': new_phase
        }
        session['messages'].append(assistant_msg)
        storage.save_interview_session(db_path, session)
        storage.append_interview_message(db_path, session_id, assistant_msg)
        
        return jsonify({
            'message': reply_content,
            'session_id': session_id,
            'stage': new_phase,
            'status': session.get('status', 'active'),
            'qa_count': session.get('qa_count', 0),
            'question': response.get('question'),
            'evaluation': response.get('evaluation'),
            'final_feedback': response.get('final_feedback'),
            'average_score': response.get('average_score')
        }), 200
        
    except Exception as e:
        logging.error(f"发送消息失败: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/api/interview', methods=['GET'])
def list_interviews():
    """面试会话索引：全部会话按开始时间倒序，不含消息正文"""
    try:
        sessions = storage.list_interview_sessions(_db_path())
        return jsonify({'sessions': sessions}), 200
    except Exception as e:
        logging.error(f"读取面试会话列表失败: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/interview/<session_id>', methods=['GET'])
def get_interview_session(session_id: str):
    """获取面试会话"""
    session = storage.load_interview_session(_db_path(), session_id)
    if session is None:
        return jsonify({'error': 'Session not found'}), 404

    return jsonify({
        'session': _interview_session_payload(session),
        'messages': session['messages']
    }), 200


@app.route('/api/interview/<session_id>/report.md', methods=['GET'])
def export_interview_report(session_id: str):
    """导出单场模拟面试的 Markdown 报告，含逐题评分与综合反馈"""
    from .interview_report import interview_report_filename, render_interview_report

    db_path = _db_path()
    session = storage.load_interview_session(db_path, session_id)
    if session is None:
        return jsonify({'error': 'Session not found'}), 404
    resume = storage.load_resume(db_path, session['resume_id']) if session.get('resume_id') else None
    job = _load_job_for_interview(db_path, session.get('job_id'))
    content = render_interview_report(session, job=job, resume=resume)
    filename = interview_report_filename(session, job)
    return Response(
        content,
        content_type='text/markdown; charset=utf-8',
        headers={'Content-Disposition': f'attachment; filename="{filename}"'},
    )


@app.route('/api/interview/<session_id>/report.json', methods=['GET'])
def export_interview_report_json(session_id: str):
    """导出单场模拟面试的结构化 JSON 报告"""
    from .interview_report import build_interview_report_data, interview_report_filename

    db_path = _db_path()
    session = storage.load_interview_session(db_path, session_id)
    if session is None:
        return jsonify({'error': 'Session not found'}), 404
    resume = storage.load_resume(db_path, session['resume_id']) if session.get('resume_id') else None
    job = _load_job_for_interview(db_path, session.get('job_id'))
    payload = build_interview_report_data(session, job=job, resume=resume)
    filename = interview_report_filename(session, job).removesuffix('.md') + '.json'
    response = jsonify(payload)
    response.headers['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def _interview_session_payload(session: dict) -> dict:
    return {
        'id': session['id'],
        'resume_id': session['resume_id'],
        'job_id': session['job_id'],
        'started_at': session['started_at'],
        'finished_at': session.get('finished_at'),
        'status': session['status'],
        'stage': session.get('stage'),
        'qa_count': session.get('qa_count', 0),
        'max_qa': session.get('max_qa', 5),
        'average_score': session.get('average_score'),
        'final_feedback': session.get('final_feedback'),
    }


@app.route('/api/interview/<session_id>/finish', methods=['POST'])
def finish_interview(session_id: str):
    """结束面试并保留完整记录；重复调用不会改写首次结束时间。"""
    db_path = _db_path()
    session = storage.load_interview_session(db_path, session_id)
    if session is None:
        return jsonify({'error': 'Session not found'}), 404

    if session.get('status') != 'completed' or not session.get('finished_at'):
        session['status'] = 'completed'
        session['finished_at'] = session.get('finished_at') or datetime.now().isoformat()
        storage.save_interview_session(db_path, session)

    return jsonify({'session': _interview_session_payload(session)}), 200


@app.route('/api/applications', methods=['GET'])
def list_applications():
    """投递看板：每个被跟踪岗位的当前状态，按最近更新排序"""
    try:
        db_path = _db_path()
        items = storage.load_applications(db_path, due=request.args.get('due'))
        jobs_by_id = {str(j.get('job_id')): j for j in storage.load_jobs(db_path)}
        for item in items:
            job = jobs_by_id.get(item['job_id'], {})
            item['job_title'] = job.get('job_title', '')
            item['company_name'] = job.get('company_name', '')
        return jsonify({
            'success': True,
            'applications': items,
            'statuses': list(storage.APPLICATION_STATUSES),
        }), 200
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    except Exception as e:
        logging.error(f"读取投递看板失败: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/applications/summary', methods=['GET'])
def get_application_summary():
    """看板汇总：各状态数量、跟进日期分布与最近七天的状态变更数"""
    try:
        summary = storage.application_summary(_db_path())
        return jsonify({'success': True, **summary}), 200
    except Exception as e:
        logging.error(f"读取投递汇总失败: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/applications/export.csv', methods=['GET'])
def export_applications_csv():
    """导出投递看板为带 BOM 的 UTF-8 CSV，便于 Excel 直接打开"""
    try:
        payload = storage.applications_csv(_db_path())
        return Response(
            '﻿' + payload,
            mimetype='text/csv',
            headers={'Content-Disposition': 'attachment; filename="applications.csv"'},
        )
    except Exception as e:
        logging.error(f"导出投递看板失败: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/applications/import.csv', methods=['POST'])
def import_applications_csv():
    """导入投递看板 CSV（导出文件或表格软件编辑后的版本），全部校验通过才写入"""
    try:
        upload = request.files.get('file')
        raw = upload.read() if upload else request.get_data()
        if not raw or not raw.strip():
            return jsonify({'success': False, 'error': 'CSV file is empty'}), 400
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            return jsonify({'success': False, 'error': 'CSV must be UTF-8 encoded'}), 400
        result = storage.import_applications_csv(_db_path(), text)
        return jsonify({'success': True, **result}), 200
    except storage.ApplicationCsvError as e:
        return jsonify({'success': False, 'error': str(e), 'errors': e.errors}), 400
    except Exception as e:
        logging.error(f"导入投递看板失败: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/applications/calendar.ics', methods=['GET'])
def export_applications_ics():
    """导出带跟进日期的投递为全天 iCalendar 事件"""
    try:
        payload = storage.applications_ics(_db_path())
        return Response(
            payload,
            mimetype='text/calendar',
            headers={'Content-Disposition': 'attachment; filename="applications-follow-ups.ics"'},
        )
    except Exception as e:
        logging.error(f"导出投递日历失败: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/applications/<job_id>', methods=['PUT'])
def upsert_application(job_id: str):
    """标记或更新一个岗位的投递状态"""
    try:
        payload = request.get_json(force=True, silent=True) or {}
        status = str(payload.get('status', '')).strip()
        note = str(payload.get('note', '')).strip()
        options = {}
        if 'follow_up_at' in payload:
            options['follow_up_at'] = payload['follow_up_at']
        storage.set_application_status(_db_path(), job_id, status, note, **options)
        return jsonify({'success': True}), 200
    except ValueError as e:
        return jsonify({
            'success': False,
            'error': str(e),
            'statuses': list(storage.APPLICATION_STATUSES),
        }), 400
    except Exception as e:
        logging.error(f"更新投递状态失败: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/applications/<job_id>/history', methods=['GET'])
def get_application_history(job_id: str):
    """返回一个岗位的投递状态历史，最新记录在前"""
    try:
        db_path = _db_path()
        history = storage.load_application_history(db_path, job_id)
        if not history:
            return jsonify({'success': False, 'error': 'Application not found'}), 404
        return jsonify({'success': True, 'job_id': job_id, 'history': history}), 200
    except Exception as e:
        logging.error(f"读取投递历史失败: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/applications/<job_id>', methods=['DELETE'])
def remove_application(job_id: str):
    """从看板移除一个岗位"""
    try:
        removed = storage.delete_application(_db_path(), job_id)
        return jsonify({'success': True, 'removed': removed}), 200
    except Exception as e:
        logging.error(f"移除投递状态失败: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


def parse_cli_args(argv=None):
    parser = argparse.ArgumentParser(
        prog='python -m findjobs.api_server',
        description='FindJobs-Agent API server. Use --demo for the offline zero-key demo.',
    )
    parser.add_argument(
        '--demo', action='store_true',
        help='Run the offline demo with bundled sample data and jobs.demo.db',
    )
    parser.add_argument(
        '--db', metavar='PATH',
        help='SQLite database path (default: jobs.db, or jobs.demo.db in demo mode)',
    )
    parser.add_argument('--port', type=int, default=None, help='Port to listen on (default: $PORT or 5000)')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_cli_args(argv)
    if args.demo:
        os.environ['FINDJOBS_DEMO'] = '1'
    if args.db:
        os.environ['FINDJOBS_DB'] = args.db
    if args.demo:
        enable_demo_mode()
        seeded = ensure_demo_seed(_db_path())
        print(f'Demo database: {_db_path()} ({seeded} sample jobs seeded when empty)')
        print(f'Sample resume: {data_path("sample_resume.pdf")}')
    port = args.port if args.port is not None else int(os.environ.get('PORT', 5000))
    debug = os.environ.get('FLASK_DEBUG', '0').lower() in ('1', 'true', 'yes')
    app.run(host='0.0.0.0', port=port, debug=debug)


if __name__ == '__main__':
    main()
