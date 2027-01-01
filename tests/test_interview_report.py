"""Markdown export for saved mock interviews."""

from __future__ import annotations

from findjobs import storage
from findjobs.interview_report import (
    build_interview_report_data,
    interview_report_filename,
    render_interview_report,
)


def _msg(role, content, *, question=None, evaluation=None):
    return {
        "id": f"m-{role}-{content[:4]}",
        "role": role,
        "content": content,
        "created_at": "2026-12-30T10:00:00",
        "question": question,
        "evaluation": evaluation,
    }


def _completed_session():
    return {
        "id": "sess-42",
        "resume_id": "resume-1",
        "job_id": "job-1",
        "started_at": "2026-12-30T10:00:00",
        "finished_at": "2026-12-30T10:05:00",
        "status": "completed",
        "stage": "summary",
        "qa_count": 2,
        "max_qa": 2,
        "average_score": 4.5,
        "final_feedback": "整体不错，继续练习系统设计。",
        "messages": [
            _msg("assistant", "欢迎参加模拟面试，请先做自我介绍。"),
            _msg("user", "我叫 Ada，五年后端经验。"),
            _msg("assistant", "谢谢介绍。\n\nQuestion 1:\n什么是 GIL？", question="什么是 GIL？"),
            _msg("user", "GIL 是 CPython 的全局解释器锁。"),
            _msg(
                "assistant",
                "[Score: 4/5]\n回答清楚。\n\nQuestion 2:\n解释一下读写锁。",
                question="解释一下读写锁。",
                evaluation={
                    "score": 4,
                    "feedback": "回答清楚。",
                    "strengths": ["概念准确"],
                    "improvements": ["补充适用场景"],
                },
            ),
            _msg("user", "读写锁允许多个读者并发，写者独占。"),
            _msg(
                "assistant",
                "面试结束，这是总评。",
                evaluation={
                    "score": 5,
                    "feedback": "答得很完整。",
                    "strengths": ["边界清楚", "例子具体"],
                    "improvements": [],
                },
            ),
        ],
    }


def test_report_pairs_each_answer_with_the_evaluation_it_earned():
    report = render_interview_report(
        _completed_session(),
        job={"title": "Backend Engineer", "company": "Acme"},
        resume={"file_name": "ada.pdf"},
    )

    assert report.startswith("# 模拟面试报告")
    assert "**目标岗位：** Backend Engineer @ Acme" in report
    assert "**简历：** ada.pdf" in report
    assert "**状态：** 已完成" in report
    assert "**完成题数：** 2/2" in report
    assert "**平均分：** 4.5/5" in report
    assert "## 综合反馈" in report and "整体不错，继续练习系统设计。" in report
    assert "## 开场与自我介绍" in report
    assert "我叫 Ada，五年后端经验。" in report

    first, second = report.split("### 问题 2", 1)
    assert "什么是 GIL？" in first
    assert "GIL 是 CPython 的全局解释器锁。" in first
    assert "**评分：** 4/5" in first
    assert "补充适用场景" in first
    assert "解释一下读写锁。" in second
    assert "读写锁允许多个读者并发，写者独占。" in second
    assert "**评分：** 5/5" in second
    assert "例子具体" in second


def test_report_handles_active_and_legacy_sessions_without_scores():
    session = {
        "id": "sess-active",
        "resume_id": None,
        "job_id": None,
        "started_at": "2026-12-30T10:00:00",
        "status": "active",
        "stage": "qa",
        "qa_count": 0,
        "max_qa": 5,
        "messages": [
            _msg("assistant", "欢迎参加面试。"),
            _msg("user", "你好。"),
            _msg("assistant", "Question 1:\n说说你的项目。", question="说说你的项目。"),
            _msg("user", "做过一个分布式缓存。"),
        ],
    }

    report = render_interview_report(session)

    assert "**状态：** 进行中" in report
    assert "**平均分：** 暂无" in report
    assert "**目标岗位：** 未指定" in report
    assert "### 问题 1" in report
    assert "做过一个分布式缓存。" in report
    assert "**评分：** 未评分" in report


def test_report_data_contains_structured_questions_and_scores():
    report = build_interview_report_data(
        _completed_session(),
        job={"title": "Backend Engineer", "company": "Acme"},
        resume={"file_name": "ada.pdf"},
    )

    assert report["id"] == "sess-42"
    assert report["status"] == "completed"
    assert report["job"] == {"id": "job-1", "title": "Backend Engineer", "company": "Acme"}
    assert report["resume"] == {"id": "resume-1", "file_name": "ada.pdf"}
    assert report["qa_count"] == 2 and report["max_qa"] == 2
    assert report["average_score"] == 4.5
    assert report["final_feedback"] == "整体不错，继续练习系统设计。"
    assert report["intro"] == [
        {"role": "assistant", "content": "欢迎参加模拟面试，请先做自我介绍。"},
        {"role": "user", "content": "我叫 Ada，五年后端经验。"},
    ]
    assert len(report["questions"]) == 2
    assert report["questions"][0]["question"] == "什么是 GIL？"
    assert report["questions"][0]["answer"] == "GIL 是 CPython 的全局解释器锁。"
    assert report["questions"][0]["evaluation"] == {
        "score": 4,
        "feedback": "回答清楚。",
        "strengths": ["概念准确"],
        "improvements": ["补充适用场景"],
    }
    assert report["questions"][1]["evaluation"] == {
        "score": 5,
        "feedback": "答得很完整。",
        "strengths": ["边界清楚", "例子具体"],
        "improvements": [],
    }


def test_report_data_handles_missing_scores_and_fields():
    report = build_interview_report_data(
        {
            "id": "legacy",
            "resume_id": None,
            "job_id": "job-9",
            "started_at": "2026-12-30T10:00:00",
            "status": "active",
            "messages": [
                _msg("assistant", "Question 1:\n说说你的项目。", question="说说你的项目。"),
                _msg("user", "做过一个分布式缓存。"),
            ],
        }
    )

    assert report["job"]["id"] == "job-9"
    assert report["average_score"] is None
    assert report["finished_at"] is None
    assert report["intro"] == []
    assert report["questions"][0]["evaluation"] is None


def test_report_empty_session_is_still_markdown():
    report = render_interview_report({"id": "empty", "messages": []})
    assert "# 模拟面试报告" in report
    assert "暂无面试记录。" in report


def test_report_filename_is_ascii_and_sanitized():
    name = interview_report_filename(
        {"id": "sess/42"},
        {"title": 'Backend "API" / Lead\nEngineer'},
    )
    assert name.startswith("interview-report-Backend-API-Lead-Engineer-")
    assert name.endswith("-sess-42.md")
    assert "/" not in name and '"' not in name and " " not in name and "\n" not in name


def test_report_route_exports_saved_session_without_mutating_it(tmp_path, monkeypatch):
    from findjobs import api_server

    db_path = tmp_path / "jobs.db"
    monkeypatch.setenv("FINDJOBS_DB", str(db_path))
    monkeypatch.delenv("FINDJOBS_DEMO", raising=False)
    storage.save_resume(
        db_path,
        {
            "id": "resume-1",
            "file_name": "ada.pdf",
            "extracted_info": {"name": "Ada"},
            "skills": [],
        },
    )
    storage.upsert_jobs(
        db_path,
        [
            {
                "job_id": "report-job-1",
                "job_title": "Backend Engineer",
                "company_name": "Acme",
            }
        ],
    )
    session = _completed_session()
    session["job_id"] = "report-job-1"
    storage.save_interview_session(db_path, session)
    for index, message in enumerate(session["messages"]):
        stored_message = dict(message)
        stored_message["id"] = f"msg-{index}"
        storage.append_interview_message(db_path, session["id"], stored_message)
    before = storage.load_interview_session(db_path, "sess-42")

    client = api_server.app.test_client()
    response = client.get("/api/interview/sess-42/report.md")

    assert response.status_code == 200
    assert response.content_type.startswith("text/markdown")
    assert "charset=utf-8" in response.content_type
    assert (
        response.headers["Content-Disposition"]
        == 'attachment; filename="interview-report-Backend-Engineer-sess-42.md"'
    )
    text = response.get_data(as_text=True)
    assert "Backend Engineer @ Acme" in text
    assert "ada.pdf" in text
    assert "**评分：** 4/5" in text
    assert "整体不错，继续练习系统设计。" in text
    assert storage.load_interview_session(db_path, "sess-42") == before

    json_response = client.get("/api/interview/sess-42/report.json")
    assert json_response.status_code == 200
    assert (
        json_response.headers["Content-Disposition"]
        == 'attachment; filename="interview-report-Backend-Engineer-sess-42.json"'
    )
    payload = json_response.get_json()
    assert payload["job"]["title"] == "Backend Engineer"
    assert payload["resume"]["file_name"] == "ada.pdf"
    assert payload["average_score"] == 4.5
    assert len(payload["questions"]) == 2
    assert storage.load_interview_session(db_path, "sess-42") == before

    missing = client.get("/api/interview/ghost/report.md")
    assert missing.status_code == 404
    assert missing.get_json() == {"error": "Session not found"}
    missing_json = client.get("/api/interview/ghost/report.json")
    assert missing_json.status_code == 404
    assert missing_json.get_json() == {"error": "Session not found"}
