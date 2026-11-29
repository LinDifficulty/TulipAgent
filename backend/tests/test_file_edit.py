"""文件编辑服务与 file_tool 测试"""
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.app.config import get_settings
from backend.app.services.file_edit_service import (
    FileEditError,
    attachment_path,
    create_file,
    edit_attachment,
    read_attachment_text,
)
from backend.app.services.chat_files import build_user_message_content


@pytest.fixture
def files_dir(tmp_path, monkeypatch):
    """把 FILES_DIR 指到临时目录，避免污染 data/files"""
    monkeypatch.setattr(get_settings(), "FILES_DIR", str(tmp_path))
    return tmp_path


def _attachment(files_dir: Path, filename: str, data: bytes, att_id: int = 1):
    stored = files_dir / "chat" / f"att-{att_id}.bin"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(data)
    return SimpleNamespace(
        id=att_id,
        account_id=1,
        filename=filename,
        stored_name=f"chat/att-{att_id}.bin",
        kind="file",
        mime_type="application/octet-stream",
        size=len(data),
        extracted_text=None,
        description=None,
        created_at=None,
    )


def _docx_bytes(paragraph_runs: list[list[str]]) -> bytes:
    from docx import Document

    document = Document()
    for runs in paragraph_runs:
        paragraph = document.add_paragraph()
        for text in runs:
            paragraph.add_run(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _load_docx_text(path: Path) -> list[str]:
    from docx import Document

    return [paragraph.text for paragraph in Document(str(path)).paragraphs]


# ==================== 文本文件 ====================

def test_text_replace_and_read(files_dir):
    att = _attachment(files_dir, "笔记.txt", "hello world hello".encode("utf-8"))

    assert "hello world" in read_attachment_text(att)

    result = edit_attachment(att, old_text="hello", new_text="hi", replace_all=True)
    assert result["replacements"] == 2
    assert result["filename"] == "笔记_已修改.txt"
    output = files_dir / result["stored_name"]
    assert output.read_text(encoding="utf-8") == "hi world hi"
    assert result["url"].startswith("/files/chat/generated/")
    # 原文件不被修改
    assert (files_dir / att.stored_name).read_text(encoding="utf-8") == "hello world hello"


def test_text_whole_rewrite(files_dir):
    att = _attachment(files_dir, "code.py", b"print('old')")
    result = edit_attachment(att, content="print('new')")
    assert result["whole_rewrite"] is True
    assert (files_dir / result["stored_name"]).read_text(encoding="utf-8") == "print('new')"


def test_text_missing_old_text(files_dir):
    att = _attachment(files_dir, "a.txt", b"abc")
    with pytest.raises(FileEditError, match="没有找到"):
        edit_attachment(att, old_text="zzz", new_text="x")


def test_unsupported_edit_type(files_dir):
    att = _attachment(files_dir, "a.pdf", b"%PDF-1.4")
    with pytest.raises(FileEditError, match="暂不支持"):
        edit_attachment(att, old_text="a", new_text="b")


def test_attachment_path_traversal_rejected(files_dir):
    att = SimpleNamespace(stored_name="../secret.txt", filename="secret.txt")
    with pytest.raises(FileEditError, match="不存在"):
        attachment_path(att)


# ==================== Word ====================

def test_docx_replace_across_runs(files_dir):
    att = _attachment(
        files_dir,
        "报告.docx",
        _docx_bytes([["Hello ", "World"], ["第二段"]]),
    )
    result = edit_attachment(att, old_text="Hello World", new_text="Hi There")
    assert result["replacements"] == 1
    assert _load_docx_text(files_dir / result["stored_name"]) == ["Hi There", "第二段"]


def test_docx_not_found(files_dir):
    att = _attachment(files_dir, "报告.docx", _docx_bytes([["正文"]]))
    with pytest.raises(FileEditError, match="没有找到"):
        edit_attachment(att, old_text="不存在", new_text="x")


def test_create_docx(files_dir):
    result = create_file("周报.docx", "# 本周工作\n- 完成文件编辑\n正文内容")
    from docx import Document

    document = Document(str(files_dir / result["stored_name"]))
    assert [(p.style.name, p.text) for p in document.paragraphs] == [
        ("Heading 1", "本周工作"),
        ("List Bullet", "完成文件编辑"),
        ("Normal", "正文内容"),
    ]


# ==================== Excel ====================

def test_xlsx_cell_update(files_dir):
    from openpyxl import Workbook, load_workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = "旧标题"
    sheet["B2"] = 42
    buffer = io.BytesIO()
    workbook.save(buffer)

    att = _attachment(files_dir, "表.xlsx", buffer.getvalue())
    result = edit_attachment(att, sheet="Sheet", cell="B2", value="99")
    assert result["replacements"] == 1
    reopened = load_workbook(files_dir / result["stored_name"])
    assert reopened["Sheet"]["B2"].value == 99
    assert reopened["Sheet"]["A1"].value == "旧标题"


def test_xlsx_text_replace(files_dir):
    from openpyxl import Workbook, load_workbook

    workbook = Workbook()
    workbook.active["A1"] = "旧标题"
    buffer = io.BytesIO()
    workbook.save(buffer)

    att = _attachment(files_dir, "表.xlsx", buffer.getvalue())
    result = edit_attachment(att, old_text="旧标题", new_text="新标题")
    assert result["replacements"] == 1
    reopened = load_workbook(files_dir / result["stored_name"])
    assert reopened.active["A1"].value == "新标题"


def test_create_xlsx_from_csv(files_dir):
    from openpyxl import load_workbook

    result = create_file("数据.xlsx", "名称,数量\n苹果,3\n香蕉,5")
    workbook = load_workbook(files_dir / result["stored_name"])
    assert list(workbook.active.values) == [("名称", "数量"), ("苹果", 3), ("香蕉", 5)]


# ==================== PPT ====================

def test_pptx_replace_title(files_dir):
    from pptx import Presentation

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "旧标题"
    buffer = io.BytesIO()
    presentation.save(buffer)

    att = _attachment(files_dir, "演示.pptx", buffer.getvalue())
    result = edit_attachment(att, old_text="旧标题", new_text="新标题")
    assert result["replacements"] == 1
    reopened = Presentation(str(files_dir / result["stored_name"]))
    assert reopened.slides[0].shapes.title.text == "新标题"


def test_create_pptx(files_dir):
    from pptx import Presentation

    result = create_file("汇报.pptx", "# 第一页\n- 要点一\n- 要点二\n# 第二页\n- 要点三")
    presentation = Presentation(str(files_dir / result["stored_name"]))
    assert [slide.shapes.title.text for slide in presentation.slides] == [
        "第一页", "第二页",
    ]


# ==================== 生成文件与清单 ====================

def test_create_rejects_unsupported_extension(files_dir):
    with pytest.raises(FileEditError, match="只能创建"):
        create_file("图片.jpg", "x")


def test_create_rejects_empty_content(files_dir):
    with pytest.raises(FileEditError, match="不能为空"):
        create_file("空.txt", "   ")


def test_generated_files_suffix():
    from backend.app.routers.chat import _generated_files_suffix

    generated = [{"filename": "a.docx", "url": "/files/chat/generated/x/a.docx"}]
    assert _generated_files_suffix("好的", generated).startswith("\n\n📎")
    assert "/files/chat/generated/x/a.docx" in _generated_files_suffix("好的", generated)
    # 模型已经带了链接就不重复
    assert _generated_files_suffix(
        "下载：/files/chat/generated/x/a.docx", generated
    ) == ""
    # 同一个链接去重
    suffix = _generated_files_suffix("好的", generated + generated)
    assert suffix.count("/files/chat/generated/x/a.docx") == 1


@pytest.mark.asyncio
async def test_load_attachment_enforces_owner(
    files_dir, db_session, auth_headers, monkeypatch
):
    """附件只能被上传者本人读取/编辑"""
    from backend.app.models.chat_attachment import ChatAttachment
    from backend.app.services import file_edit_service

    class TestSessionContext:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc_info):
            return False

    monkeypatch.setattr(
        file_edit_service, "async_session_factory", lambda: TestSessionContext()
    )

    row = ChatAttachment(
        account_id=1,
        filename="a.txt",
        stored_name="chat/a.bin",
        url="/files/chat/a.bin",
        mime_type="text/plain",
        size=3,
        kind="file",
    )
    db_session.add(row)
    await db_session.commit()
    await db_session.refresh(row)

    loaded = await file_edit_service.load_attachment(row.id, 1)
    assert loaded.filename == "a.txt"
    with pytest.raises(FileEditError):
        await file_edit_service.load_attachment(row.id, 2)


@pytest.mark.asyncio
async def test_attachment_manifest_in_user_message(files_dir):
    att = _attachment(files_dir, "报告.docx", _docx_bytes([["正文"]]), att_id=42)
    att.extracted_text = "正文"
    content = await build_user_message_content("帮我改一下", [att])
    assert isinstance(content, str)
    assert "【附件清单" in content
    assert "id=42" in content
    assert "file_tool" in content


@pytest.mark.asyncio
async def test_stream_appends_generated_file_link(
    client, db_session, auth_headers, files_dir, monkeypatch
):
    """file_tool 在流式会话里生成文件后，即使模型忘了链接，SSE 也会补上"""
    from langchain_core.messages import AIMessage, AIMessageChunk

    from backend.app.agent import file_tools
    from backend.app.routers import chat as chat_router

    class FileGraph:
        async def astream(self, graph_input, stream_mode=None):
            output = await file_tools.file_tool.ainvoke({
                "action": "create",
                "filename": "回复.md",
                "content": "# 内容",
            })
            assert "已创建新文件" in output
            yield (
                "messages",
                (
                    AIMessageChunk(content="已经帮你生成好了。", id="c1"),
                    {"langgraph_node": "agent"},
                ),
            )
            yield (
                "updates",
                {"agent": {"messages": [AIMessage(content="已经帮你生成好了。")]}},
            )

    monkeypatch.setattr(chat_router, "get_agent_graph", lambda: FileGraph())

    class TestSessionContext:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc_info):
            return False

    monkeypatch.setattr(
        chat_router, "async_session_factory", lambda: TestSessionContext()
    )

    response = await client.post(
        "/api/chat/stream",
        json={"message": "生成一个文件", "session_id": "file-stream-session"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    body = response.text
    assert "event: delta" in body
    assert "📎 已生成文件" in body

    done_payload = None
    for frame in body.split("\n\n"):
        for line in frame.splitlines():
            if line.startswith("data: "):
                payload = json.loads(line[6:])
                if payload.get("type") == "done":
                    done_payload = payload
    assert done_payload is not None
    assert "📎 已生成文件" in done_payload["response"]
    assert "/files/chat/generated/" in done_payload["response"]
    await chat_router.sessions.delete(1, "file-stream-session")


@pytest.mark.asyncio
async def test_file_tool_edit_and_registry(files_dir, monkeypatch):
    from backend.app.agent import file_tools
    from backend.app.agent.context import (
        current_account_id,
        current_generated_files,
    )

    att = _attachment(files_dir, "笔记.txt", b"hello", att_id=7)

    async def fake_load(attachment_id, account_id):
        assert int(attachment_id) == 7
        assert int(account_id) == 1
        return att

    async def fake_list(account_id, limit=20):
        return [att]

    monkeypatch.setattr(file_tools, "load_attachment", fake_load)
    monkeypatch.setattr(file_tools, "list_recent_attachments", fake_list)

    current_account_id.set("1")
    generated = []
    current_generated_files.set(generated)

    listed = await file_tools.file_tool.ainvoke({"action": "list"})
    assert "id=7" in listed

    edited = await file_tools.file_tool.ainvoke({
        "action": "edit",
        "attachment_id": 7,
        "old_text": "hello",
        "new_text": "hi",
    })
    assert "已生成新文件" in edited
    assert "/files/chat/generated/" in edited
    assert len(generated) == 1
    assert generated[0]["filename"] == "笔记_已修改.txt"

    created = await file_tools.file_tool.ainvoke({
        "action": "create",
        "filename": "提纲.md",
        "content": "# 提纲",
    })
    assert "已创建新文件" in created
    assert len(generated) == 2

    missing = await file_tools.file_tool.ainvoke({
        "action": "edit",
        "attachment_id": 7,
        "old_text": "不存在",
        "new_text": "x",
    })
    assert missing.startswith("❌")

    current_generated_files.set(None)


def test_sanitize_filename_replaces_windows_illegal_chars():
    """Windows 下 : ? * < > | " 会保存失败或产生 NTFS 备用数据流，必须替换"""
    from backend.app.services.file_names import sanitize_filename

    assert sanitize_filename("总结:2026?.md") == "总结_2026_.md"
    assert sanitize_filename('a<b>c"d|e*f.txt') == "a_b_c_d_e_f.txt"
    assert sanitize_filename("../../etc/passwd") == "passwd"


def test_docx_replace_all_false_only_first_paragraph(files_dir):
    """replace_all=False 时整个 Word 文档只替换第一处"""
    att = _attachment(
        files_dir, "多段.docx", _docx_bytes([["foo"], ["foo"]])
    )
    result = edit_attachment(
        att, old_text="foo", new_text="bar", replace_all=False
    )
    assert result["replacements"] == 1
    assert _load_docx_text(files_dir / result["stored_name"]) == ["bar", "foo"]


def test_pptx_replace_all_false_only_first_text_frame(files_dir):
    """replace_all=False 时整个 PPT 只替换第一处"""
    from pptx import Presentation

    presentation = Presentation()
    for _ in range(2):
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = "foo"
    buffer = io.BytesIO()
    presentation.save(buffer)

    att = _attachment(files_dir, "多页.pptx", buffer.getvalue())
    result = edit_attachment(
        att, old_text="foo", new_text="bar", replace_all=False
    )
    assert result["replacements"] == 1
    reopened = Presentation(str(files_dir / result["stored_name"]))
    assert [slide.shapes.title.text for slide in reopened.slides] == ["bar", "foo"]


def test_read_docx_includes_header_and_footer(files_dir):
    """read 与 edit 的覆盖范围要一致：页眉/页脚也能被读到"""
    from docx import Document

    document = Document()
    document.add_paragraph("正文内容")
    document.sections[0].header.paragraphs[0].text = "页眉公司名"
    document.sections[0].footer.paragraphs[0].text = "页脚电话 123"
    buffer = io.BytesIO()
    document.save(buffer)

    att = _attachment(files_dir, "带页眉.docx", buffer.getvalue())
    text = read_attachment_text(att)
    assert "正文内容" in text
    assert "页眉公司名" in text
    assert "页脚电话 123" in text


def test_read_pptx_includes_notes_and_group_shapes(files_dir):
    """read 与 edit 的覆盖范围要一致：PPT 备注/组合形状也能被读到"""
    from pptx import Presentation

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "标题"
    slide.notes_slide.notes_text_frame.text = "演讲者备注内容"
    buffer = io.BytesIO()
    presentation.save(buffer)

    att = _attachment(files_dir, "带备注.pptx", buffer.getvalue())
    text = read_attachment_text(att)
    assert "标题" in text
    assert "演讲者备注内容" in text
