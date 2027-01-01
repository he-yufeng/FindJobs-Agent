"""Render a saved mock-interview session as a portable Markdown report."""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _score(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _format_score(value: Any) -> str:
    number = _score(value)
    if number is None:
        return "未评分"
    text = f"{number:.2f}".rstrip("0").rstrip(".")
    return f"{text}/5"


def _words(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    return [item for item in (_text(entry) for entry in value) if item]


def _question_pairs(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Pair each asked question with its answer and the evaluation it earned."""
    pairs: List[Dict[str, Any]] = []
    question: Optional[str] = None
    answer: Optional[str] = None
    for message in messages:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role == "assistant":
            if question is not None and answer is not None:
                pairs.append(
                    {
                        "question": question,
                        "answer": answer,
                        "evaluation": message.get("evaluation"),
                    }
                )
                question = None
                answer = None
            next_question = _text(message.get("question"))
            if next_question:
                question = next_question
        elif role == "user" and question is not None and answer is None:
            answer = _text(message.get("content"))
    if question is not None and answer is not None:
        pairs.append({"question": question, "answer": answer, "evaluation": None})
    return pairs


def _intro_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    intro: List[Dict[str, Any]] = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        if message.get("role") == "assistant" and _text(message.get("question")):
            break
        if message.get("role") in ("assistant", "user"):
            intro.append(message)
    return intro


def _render_evaluation(evaluation: Any) -> List[str]:
    if not isinstance(evaluation, dict):
        return ["**评分：** 未评分"]
    lines = [f"**评分：** {_format_score(evaluation.get('score'))}"]
    feedback = _text(evaluation.get("feedback"))
    if feedback:
        lines.append(f"- **点评：** {feedback}")
    strengths = _words(evaluation.get("strengths"))
    if strengths:
        lines.append("- **亮点：**")
        lines.extend(f"  - {item}" for item in strengths)
    improvements = _words(evaluation.get("improvements"))
    if improvements:
        lines.append("- **改进建议：**")
        lines.extend(f"  - {item}" for item in improvements)
    return lines


def build_interview_report_data(
    session: Dict[str, Any],
    *,
    job: Optional[Dict[str, Any]] = None,
    resume: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return the same saved interview facts as a JSON-ready dictionary."""
    job = job or {}
    resume = resume or {}
    messages = [item for item in session.get("messages", []) if isinstance(item, dict)]
    title = _text(job.get("title"))
    company = _text(job.get("company"))
    status = _text(session.get("status"))

    def evaluation_data(value: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(value, dict):
            return None
        return {
            "score": _score(value.get("score")),
            "feedback": _text(value.get("feedback")),
            "strengths": _words(value.get("strengths")),
            "improvements": _words(value.get("improvements")),
        }

    intro = [
        {"role": message.get("role"), "content": _text(message.get("content"))}
        for message in _intro_messages(messages)
        if _text(message.get("content"))
    ]
    questions = [
        {
            "question": pair["question"],
            "answer": pair["answer"],
            "evaluation": evaluation_data(pair.get("evaluation")),
        }
        for pair in _question_pairs(messages)
    ]
    return {
        "id": _text(session.get("id")),
        "status": status,
        "started_at": _text(session.get("started_at")),
        "finished_at": _text(session.get("finished_at")) or None,
        "job": {"id": _text(session.get("job_id")), "title": title, "company": company},
        "resume": {
            "id": _text(session.get("resume_id")),
            "file_name": _text(resume.get("file_name")),
        },
        "qa_count": session.get("qa_count", 0),
        "max_qa": session.get("max_qa", 5),
        "average_score": _score(session.get("average_score")),
        "final_feedback": _text(session.get("final_feedback")),
        "intro": intro,
        "questions": questions,
    }


def render_interview_report(
    session: Dict[str, Any],
    *,
    job: Optional[Dict[str, Any]] = None,
    resume: Optional[Dict[str, Any]] = None,
) -> str:
    """Return a Markdown report for a saved interview session.

    The report only projects fields already stored for the session; it never
    calls a model or mutates the database. Older sessions without evaluation
    or average-score fields still render their transcript and metadata.
    """
    job = job or {}
    resume = resume or {}
    messages = [item for item in session.get("messages", []) if isinstance(item, dict)]
    title = _text(job.get("title"))
    company = _text(job.get("company"))
    role_label = " @ ".join(part for part in (title, company) if part)
    if not role_label:
        role_label = _text(session.get("job_id")) or "未指定"
    resume_label = _text(resume.get("file_name")) or _text(session.get("resume_id")) or "未指定"
    status = _text(session.get("status"))
    status_label = "已完成" if status == "completed" else "进行中"
    qa_count = session.get("qa_count", 0)
    max_qa = session.get("max_qa", 5)
    average = session.get("average_score")
    finished = _text(session.get("finished_at"))

    lines = [
        "# 模拟面试报告",
        "",
        f"- **会话 ID：** {_text(session.get('id')) or '未知'}",
        f"- **目标岗位：** {role_label}",
        f"- **简历：** {resume_label}",
        f"- **开始时间：** {_text(session.get('started_at')) or '未知'}",
        f"- **结束时间：** {finished or '未结束'}",
        f"- **状态：** {status_label}",
        f"- **完成题数：** {qa_count}/{max_qa}",
        f"- **平均分：** {_format_score(average) if _score(average) is not None else '暂无'}",
    ]

    final_feedback = _text(session.get("final_feedback"))
    if final_feedback:
        lines.extend(["", "## 综合反馈", "", final_feedback])

    intro = _intro_messages(messages)
    if intro:
        lines.extend(["", "## 开场与自我介绍"])
        for message in intro:
            speaker = "面试官" if message.get("role") == "assistant" else "候选人"
            content = _text(message.get("content"))
            if content:
                lines.extend(["", f"### {speaker}", "", content])

    pairs = _question_pairs(messages)
    if pairs:
        lines.extend(["", "## 问答与评分"])
        for index, pair in enumerate(pairs, start=1):
            lines.extend(["", f"### 问题 {index}", "", pair["question"], "", "**回答：**", "", pair["answer"]])
            lines.extend(["", *_render_evaluation(pair.get("evaluation"))])

    if not intro and not pairs and not final_feedback:
        lines.extend(["", "暂无面试记录。"])
    lines.append("")
    return "\n".join(lines)


def interview_report_filename(
    session: Dict[str, Any], job: Optional[Dict[str, Any]] = None
) -> str:
    """Return an ASCII-safe Markdown attachment name for a session."""
    title = _text((job or {}).get("title")) or "interview"
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", title).strip(".-_") or "interview"
    session_id = _text(session.get("id")) or "session"
    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "-", session_id).strip(".-_") or "session"
    return f"interview-report-{slug[:40]}-{safe_id[:40]}.md"
