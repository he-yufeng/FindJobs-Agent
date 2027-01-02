"""DOCX resume uploads: text extraction, parser dispatch, and API storage."""

from __future__ import annotations

import io
import zipfile

import pytest

import findjobs.api_server as api_server
import findjobs.resume_parser as resume_parser
from findjobs.resume_parser import ResumeParseError, ResumeParser

_XML_HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _make_docx(path, body: str):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            _XML_HEADER
            + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            + '<Default Extension="xml" ContentType="application/xml"/></Types>',
        )
        zf.writestr(
            "word/document.xml",
            f"{_XML_HEADER}<w:document {_NS}><w:body>{body}</w:body></w:document>",
        )
    return path


def _sample_docx(path):
    return _make_docx(
        path,
        """
        <w:p>
          <w:r><w:t>张三</w:t></w:r>
          <w:r><w:tab/><w:t>后端工程师</w:t></w:r>
        </w:p>
        <w:tbl>
          <w:tr>
            <w:tc><w:p><w:r><w:t>2019-2023</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>某大学</w:t></w:r></w:p></w:tc>
          </w:tr>
          <w:tr>
            <w:tc><w:p><w:r><w:t>技能</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>Python</w:t></w:r><w:r><w:t>、SQL</w:t></w:r></w:p></w:tc>
          </w:tr>
        </w:tbl>
        <w:p>
          <w:r><w:t>项目：订单系统</w:t></w:r>
          <w:del><w:r><w:delText>旧版本</w:delText></w:r></w:del>
          <w:r><w:br/><w:t>FastAPI</w:t></w:r>
        </w:p>
        """,
    )


def test_extract_text_from_docx_keeps_paragraph_and_table_order(tmp_path):
    docx = _sample_docx(tmp_path / "resume.docx")

    text = ResumeParser().extract_text_from_docx(str(docx))

    assert text == (
        "张三\t后端工程师\n"
        "2019-2023 | 某大学\n"
        "技能 | Python、SQL\n"
        "项目：订单系统\n"
        "FastAPI"
    )
    assert "旧版本" not in text


def test_parse_resume_dispatches_docx_without_reading_it_as_pdf(tmp_path, monkeypatch):
    docx = _sample_docx(tmp_path / "resume.docx")
    parser = ResumeParser()
    seen = []

    def fake_extract(text):
        seen.append(text)
        return {"name": "张三"}

    monkeypatch.setattr(parser, "extract_text_from_pdf", lambda _: (_ for _ in ()).throw(
        AssertionError("a DOCX file must not go through PDF extraction")
    ))
    monkeypatch.setattr(parser, "extract_resume_info", fake_extract)
    monkeypatch.setattr(
        parser,
        "score_resume_skills",
        lambda text, info: [{"skill_name": "Python", "score": 5, "category": "编程语言"}],
    )

    result = parser.parse_resume(str(docx))

    assert "某大学" in seen[0]
    assert result["extracted_info"] == {"name": "张三"}
    assert result["skills"] == [{"skill_name": "Python", "score": 5, "category": "编程语言"}]
    assert result["upload_date"]


def test_extract_text_from_docx_rejects_bad_archives_and_xml(tmp_path, monkeypatch):
    parser = ResumeParser()

    corrupt = tmp_path / "corrupt.docx"
    corrupt.write_bytes(b"not a zip archive")
    with pytest.raises(ResumeParseError, match="valid DOCX"):
        parser.extract_text_from_docx(str(corrupt))

    missing = tmp_path / "missing.xml.docx"
    with zipfile.ZipFile(missing, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
    with pytest.raises(ResumeParseError, match="word/document.xml"):
        parser.extract_text_from_docx(str(missing))

    empty = _make_docx(tmp_path / "empty.docx", "")
    with pytest.raises(ResumeParseError, match="no readable text"):
        parser.extract_text_from_docx(str(empty))

    malformed = _make_docx(tmp_path / "malformed.docx", "<w:p>")
    with pytest.raises(ResumeParseError, match="malformed"):
        parser.extract_text_from_docx(str(malformed))

    doctype = tmp_path / "doctype.docx"
    with zipfile.ZipFile(doctype, "w") as zf:
        zf.writestr(
            "word/document.xml",
            _XML_HEADER
            + '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            + f"<w:document {_NS}><w:body><w:p><w:r><w:t>&xxe;</w:t></w:r></w:p></w:body></w:document>",
        )
    with pytest.raises(ResumeParseError, match="DOCTYPE"):
        parser.extract_text_from_docx(str(doctype))

    monkeypatch.setattr(resume_parser, "_MAX_DOCX_XML_BYTES", 100)
    oversized = _make_docx(
        tmp_path / "oversized.docx",
        "<w:p><w:r><w:t>" + ("x" * 200) + "</w:t></w:r></w:p>",
    )
    with pytest.raises(ResumeParseError, match="too large"):
        parser.extract_text_from_docx(str(oversized))


def _wire_api(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(api_server, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(api_server, "UPLOAD_FOLDER", uploads)
    monkeypatch.setattr(api_server, "resume_parser", ResumeParser())
    api_server.app.config["TESTING"] = True
    return uploads, api_server.app.test_client()


def test_upload_docx_parses_stores_and_serves_original_bytes(tmp_path, monkeypatch):
    uploads, client = _wire_api(tmp_path, monkeypatch)
    docx = _sample_docx(tmp_path / "ada_resume.docx")
    original = docx.read_bytes()
    seen = []
    monkeypatch.setattr(
        api_server.resume_parser,
        "extract_resume_info",
        lambda text: seen.append(text) or {"name": "张三"},
    )
    monkeypatch.setattr(
        api_server.resume_parser,
        "score_resume_skills",
        lambda text, info: [{"skill_name": "Python", "score": 5, "category": "编程语言"}],
    )

    resp = client.post(
        "/api/resume/upload",
        data={"file": (io.BytesIO(original), "ada_resume.docx")},
        content_type="multipart/form-data",
    )

    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["resume"]["file_name"] == "ada_resume.docx"
    assert body["resume"]["file_url"].startswith("/api/resume/file/")
    assert body["resume"]["extracted_info"] == {"name": "张三"}
    assert body["skills"] == [{"skill_name": "Python", "score": 5, "category": "编程语言"}]
    assert "某大学" in seen[0] and "Python" in seen[0]
    resume_id = body["resume"]["id"]
    assert len(list(uploads.iterdir())) == 1

    detail = client.get(f"/api/resume/{resume_id}")
    assert detail.status_code == 200
    assert detail.get_json()["resume"]["extracted_info"] == {"name": "张三"}

    download = client.get(body["resume"]["file_url"])
    assert download.status_code == 200
    assert download.data == original
    assert download.mimetype == (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )


def test_upload_keeps_extension_for_non_ascii_names_and_rejects_corrupt_docx(tmp_path, monkeypatch):
    uploads, client = _wire_api(tmp_path, monkeypatch)
    monkeypatch.setattr(
        api_server.resume_parser,
        "extract_resume_info",
        lambda text: {"name": "张三"},
    )
    monkeypatch.setattr(api_server.resume_parser, "score_resume_skills", lambda text, info: [])
    docx = _sample_docx(tmp_path / "resume.docx")

    named = client.post(
        "/api/resume/upload",
        data={"file": (io.BytesIO(docx.read_bytes()), "张三简历.docx")},
        content_type="multipart/form-data",
    )
    assert named.status_code == 200, named.get_data(as_text=True)
    assert named.get_json()["resume"]["file_name"].lower().endswith(".docx")
    assert all(path.suffix == ".docx" for path in uploads.iterdir())

    bad = client.post(
        "/api/resume/upload",
        data={"file": (io.BytesIO(b"not a zip"), "broken.docx")},
        content_type="multipart/form-data",
    )
    assert bad.status_code == 400
    assert "valid DOCX" in bad.get_json()["error"]
    assert len(list(uploads.iterdir())) == 1

    unsupported = client.post(
        "/api/resume/upload",
        data={"file": (io.BytesIO(b"plain text"), "resume.doc")},
        content_type="multipart/form-data",
    )
    assert unsupported.status_code == 400
    assert "PDF and DOCX" in unsupported.get_json()["error"]
