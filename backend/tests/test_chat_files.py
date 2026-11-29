"""聊天附件上传/发送/解析测试（对应实现规范 4.12）"""
import base64
from pathlib import Path

import pytest
from httpx import AsyncClient
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select

from backend.app.agent.graph import _last_user_message
from backend.app.agent.message_utils import content_to_text, prune_image_blocks
from backend.app.config import get_settings
from backend.app.models.account import Account
from backend.app.models.chat_attachment import ChatAttachment
from backend.app.models.conversation import Conversation
from backend.app.routers import chat as chat_router_module
from backend.app.services import chat_files as chat_files_module
from backend.app.services import file_extract as file_extract_module
from backend.app.services.chat_files import CharBudget, build_user_message_content
from backend.app.services.file_extract import extract_text

# 1x1 透明 PNG
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


@pytest.fixture
def upload_settings(tmp_path, monkeypatch):
    """把上传目录隔离到 tmp_path，避免污染真实 data/files"""
    settings = get_settings().model_copy(update={"FILES_DIR": str(tmp_path)})
    for module in (chat_files_module, chat_router_module, file_extract_module):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    return settings


@pytest.fixture(autouse=True)
def disable_upload_image_description(monkeypatch):
    """上传图片时不要真的调用视觉模型（本地 .env 可能配置了 API Key）"""
    async def _no_description(att):
        return None

    monkeypatch.setattr(chat_router_module, "describe_image", _no_description)


async def _upload(
    client: AsyncClient,
    headers: dict | None,
    filename: str,
    contents: bytes,
    content_type: str = "application/octet-stream",
):
    """调用上传接口的小助手"""
    return await client.post(
        "/api/chat/upload",
        headers=headers or {},
        files={"file": (filename, contents, content_type)},
    )


# ==================== 1. 上传 txt ====================

@pytest.mark.asyncio
async def test_upload_txt_extracts_text(
    client: AsyncClient, auth_headers: dict, upload_settings, db_session
):
    body = "这是测试文件内容，包含发票信息。"
    response = await _upload(
        client, auth_headers, "发票.txt", body.encode("utf-8"), "text/plain"
    )
    assert response.status_code == 200, response.text

    data = response.json()
    assert data["kind"] == "file"
    assert data["url"].startswith("/files/chat/")
    assert data["url"].endswith(".bin")
    assert data["filename"] == "发票.txt"
    assert data["mime_type"] == "text/plain"
    assert data["size"] == len(body.encode("utf-8"))

    row = await db_session.get(ChatAttachment, data["id"])
    assert row is not None
    assert row.account_id == 1
    assert row.filename == "发票.txt"
    assert row.extracted_text is not None
    assert body in row.extracted_text
    assert row.extraction_note is None

    # 文件确实落盘到隔离目录
    assert (Path(upload_settings.FILES_DIR) / row.stored_name).is_file()


# ==================== 2. 按魔数识别 PNG ====================

@pytest.mark.asyncio
async def test_upload_png_detected_by_magic_bytes(
    client: AsyncClient, auth_headers: dict, upload_settings, db_session
):
    # 文件名与 Content-Type 都故意伪装成非 PNG
    response = await _upload(
        client, auth_headers, "照片.jpg", PNG_1PX, "application/octet-stream"
    )
    assert response.status_code == 200, response.text

    data = response.json()
    assert data["kind"] == "image"
    assert data["url"].startswith("/files/chat/")
    assert data["url"].endswith(".png")
    assert data["mime_type"] == "image/png"
    assert data["filename"] == "照片.jpg"

    row = await db_session.get(ChatAttachment, data["id"])
    assert row is not None
    assert row.kind == "image"
    assert row.stored_name.endswith(".png")
    # 图片不提取文本
    assert row.extracted_text is None


# ==================== 3. 空文件 ====================

@pytest.mark.asyncio
async def test_upload_empty_file_rejected(
    client: AsyncClient, auth_headers: dict, upload_settings
):
    response = await _upload(client, auth_headers, "空.txt", b"", "text/plain")
    assert response.status_code == 422
    assert "文件内容不能为空" in response.json()["detail"]


# ==================== 4. 未认证上传 ====================

@pytest.mark.asyncio
async def test_upload_requires_auth(client: AsyncClient, upload_settings):
    response = await _upload(client, None, "a.txt", b"hello", "text/plain")
    assert response.status_code == 401


# ==================== 5. 带附件发送消息 ====================

class _FakeGraph:
    """假的 Agent 图：记录最后一条消息并返回固定回复"""

    def __init__(self):
        self.captured: list = []

    async def ainvoke(self, state):
        self.captured.append(state["messages"][-1].content)
        return {"messages": [*state["messages"], AIMessage(content="收到")]}


@pytest.mark.asyncio
async def test_send_message_with_attachment(
    client: AsyncClient,
    auth_headers: dict,
    upload_settings,
    db_session,
    monkeypatch,
):
    body = "报销金额 123.45 元"
    upload = await _upload(
        client, auth_headers, "说明.txt", body.encode("utf-8"), "text/plain"
    )
    assert upload.status_code == 200, upload.text
    attachment_id = upload.json()["id"]

    fake_graph = _FakeGraph()
    monkeypatch.setattr(chat_router_module, "get_agent_graph", lambda: fake_graph)

    response = await client.post(
        "/api/chat/send",
        headers=auth_headers,
        json={"message": "帮我看看这个文件", "attachment_ids": [attachment_id]},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["response"] == "收到"

    # 注入 Agent 的内容包含用户文本、附件标题与文件正文
    assert len(fake_graph.captured) == 1
    injected = content_to_text(fake_graph.captured[0])
    assert "帮我看看这个文件" in injected
    assert "【文件附件：说明.txt" in injected
    assert body in injected

    # 会话持久化的附件快照
    result = await db_session.execute(select(Conversation))
    conversations = result.scalars().all()
    assert len(conversations) == 1
    snapshots = conversations[0].attachments
    assert isinstance(snapshots, list)
    assert len(snapshots) == 1
    assert snapshots[0]["id"] == attachment_id
    assert snapshots[0]["filename"] == "说明.txt"
    assert snapshots[0]["kind"] == "file"
    assert snapshots[0]["url"] == upload.json()["url"]


# ==================== 6. 使用别人的附件 ====================

@pytest.mark.asyncio
async def test_send_with_other_accounts_attachment(
    client: AsyncClient, auth_headers: dict, upload_settings, db_session
):
    upload = await _upload(
        client, auth_headers, "私有.txt", b"private content", "text/plain"
    )
    assert upload.status_code == 200, upload.text
    attachment_id = upload.json()["id"]

    db_session.add(
        Account(
            id=2,
            token="other_token",
            nickname="另一个用户",
            role="user",
            group_id=None,
        )
    )
    await db_session.commit()

    response = await client.post(
        "/api/chat/send",
        headers={"Authorization": "Bearer other_token"},
        json={"message": "看看这个", "attachment_ids": [attachment_id]},
    )
    assert response.status_code == 422
    assert "附件不存在或已失效" in response.json()["detail"]


# ==================== 7. 空消息且无附件 ====================

@pytest.mark.asyncio
async def test_send_empty_message_without_attachments(
    client: AsyncClient, auth_headers: dict
):
    response = await client.post(
        "/api/chat/send", headers=auth_headers, json={"message": "   "}
    )
    assert response.status_code == 422
    assert "请输入消息或上传附件" in response.json()["detail"]


# ==================== 8. content_to_text 单测 ====================

def test_content_to_text_string_and_blocks():
    assert content_to_text(None) == ""
    assert content_to_text("你好") == "你好"
    assert content_to_text(123) == "123"

    blocks = [
        "第一段",
        {"type": "text", "text": "第二段"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
        {"type": "text", "text": ""},
    ]
    assert content_to_text(blocks) == "第一段\n第二段"


# ==================== 纯附件消息的提示语 ====================

@pytest.mark.asyncio
async def test_build_user_message_content_pure_attachment_hint():
    class _FileAttachment:
        filename = "说明.txt"
        kind = "file"
        mime_type = "text/plain"
        size = 6
        extracted_text = "文件正文"
        extraction_note = None
        description = None

    content = await build_user_message_content("   ", [_FileAttachment()])
    assert isinstance(content, str)
    assert content.startswith("请查看我上传的附件。")
    assert "文件正文" in content



# ==================== 9. extract_text 单测 ====================

def test_extract_text_plain_txt(tmp_path):
    path = tmp_path / "正文.txt"
    path.write_bytes("你好，世界\n第二行".encode("utf-8"))

    text, note = extract_text(path, "正文.txt")
    assert note is None
    assert text is not None
    assert "你好，世界" in text
    assert "第二行" in text


def test_extract_text_without_extension(tmp_path):
    path = tmp_path / "README"
    path.write_text("没有扩展名的普通文本", encoding="utf-8")

    text, note = extract_text(path, "README")
    assert note is None
    assert text is not None
    assert "没有扩展名的普通文本" in text


def test_extract_text_binary_returns_note(tmp_path):
    path = tmp_path / "data.bin"
    path.write_bytes(b"\x00\x01\x02\xff\xfe")

    text, note = extract_text(path, "data.bin")
    assert text is None
    assert note == "该文件是二进制格式，暂不支持直接读取内容"


def test_extract_text_docx(tmp_path):
    docx = pytest.importorskip("docx")
    document = docx.Document()
    document.add_paragraph("Word 文档测试内容")
    path = tmp_path / "测试.docx"
    document.save(str(path))

    text, note = extract_text(path, "测试.docx")
    assert note is None
    assert text is not None
    assert "Word 文档测试内容" in text


def test_extract_text_xlsx(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "数据"
    sheet.append(["姓名", "金额"])
    sheet.append(["小明", 100])
    path = tmp_path / "测试.xlsx"
    workbook.save(str(path))
    workbook.close()

    text, note = extract_text(path, "测试.xlsx")
    assert note is None
    assert text is not None
    assert "## 工作表：数据" in text
    assert "小明" in text


# ==================== 10. 审查修复回归 ====================

def test_extract_text_utf16_with_bom(tmp_path):
    path = tmp_path / "utf16.txt"
    path.write_bytes("UTF-16 中文内容".encode("utf-16"))

    text, note = extract_text(path, "utf16.txt")
    assert note is None
    assert text is not None
    assert "UTF-16 中文内容" in text


def test_extract_text_xlsx_keeps_empty_sheet_title(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    workbook = openpyxl.Workbook()
    workbook.active.title = "数据"
    workbook.active.append(["内容"])
    workbook.create_sheet("备注")
    path = tmp_path / "空表.xlsx"
    workbook.save(str(path))
    workbook.close()

    text, note = extract_text(path, "空表.xlsx")
    assert note is None
    assert text is not None
    assert "## 工作表：备注" in text


def test_prune_image_blocks_keeps_latest_image():
    first = HumanMessage(
        content=[
            {"type": "text", "text": "第一张图"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
        ]
    )
    second = HumanMessage(
        content=[
            {"type": "text", "text": "第二张图"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,BBBB"}},
        ]
    )
    messages = [first, AIMessage(content="好"), second, AIMessage(content="收到")]

    prune_image_blocks(messages)

    assert not any(
        isinstance(block, dict) and block.get("type") == "image_url"
        for block in first.content
    )
    assert any(
        isinstance(block, dict) and block.get("type") == "image_url"
        for block in second.content
    )
    assert content_to_text(first.content).endswith("历史图片已省略，避免重复传输】")


def test_last_user_message_prefers_user_text():
    message = HumanMessage(
        content="【文件附件：大文件.txt】\n" + ("附件正文" * 5000),
        additional_kwargs={"user_text": "我生日是哪天？"},
    )
    assert _last_user_message([message]) == "我生日是哪天？"


@pytest.mark.asyncio
async def test_session_store_is_isolated_by_account():
    store = chat_router_module.SessionStore(max_sessions=10)
    await store.create(1, "same-session")
    await store.update(1, "same-session", [HumanMessage(content="账号1的消息")])

    assert await store.get(2, "same-session") is None
    assert await store.list_ids(1) == ["same-session"]
    assert await store.list_ids(2) == []

    await store.delete(2, "same-session")
    assert await store.get(1, "same-session") is not None


@pytest.mark.asyncio
async def test_send_rejects_too_many_duplicate_attachment_ids(
    client: AsyncClient, auth_headers: dict
):
    response = await client.post(
        "/api/chat/send",
        headers=auth_headers,
        json={"message": "重复附件", "attachment_ids": [1] * 7},
    )
    assert response.status_code == 422
    assert "最多上传 6 个附件" in response.json()["detail"]


@pytest.mark.asyncio
async def test_delete_session_removes_conversation_rows(
    client: AsyncClient,
    auth_headers: dict,
    upload_settings,
    db_session,
    monkeypatch,
):
    upload = await _upload(
        client, auth_headers, "删除测试.txt", b"delete me", "text/plain"
    )
    assert upload.status_code == 200, upload.text

    fake_graph = _FakeGraph()
    monkeypatch.setattr(chat_router_module, "get_agent_graph", lambda: fake_graph)

    session_id = "session-to-delete"
    response = await client.post(
        "/api/chat/send",
        headers=auth_headers,
        json={
            "message": "发一条再删除",
            "session_id": session_id,
            "attachment_ids": [upload.json()["id"]],
        },
    )
    assert response.status_code == 200, response.text

    result = await db_session.execute(
        select(Conversation).where(Conversation.session_id == session_id)
    )
    assert len(result.scalars().all()) == 1

    deleted = await client.delete(
        f"/api/chat/sessions/{session_id}", headers=auth_headers
    )
    assert deleted.status_code == 200

    result = await db_session.execute(
        select(Conversation).where(Conversation.session_id == session_id)
    )
    assert len(result.scalars().all()) == 0


@pytest.mark.asyncio
async def test_image_description_respects_char_budget(monkeypatch):
    class _ImageAttachment:
        filename = "截图.png"
        kind = "image"
        mime_type = "image/png"
        size = 100
        extracted_text = None
        extraction_note = None
        description = "图片描述" * 100

    monkeypatch.setattr(
        chat_files_module, "main_model_supports_vision", lambda: False
    )

    content = await build_user_message_content(
        "看看这张图",
        [_ImageAttachment()],
        allow_vision=False,
        include_images=False,
        budget=CharBudget(10),
    )
    assert isinstance(content, str)
    assert "图片描述图片描述图片" in content
    assert "图片描述图片描述图片描" not in content
