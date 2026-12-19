"""聊天 API 路由"""
import asyncio
import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from langchain_core.messages import HumanMessage, AIMessage
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..agent.graph import get_agent_graph
from ..agent.message_utils import content_to_text, prune_image_blocks
from ..agent.prompts import WELCOME_MESSAGE, resolve_call_scenario
from ..agent.context import (
    current_account_id,
    current_attachment_ids,
    current_call_scenario,
    current_generated_files,
    current_group_id,
    current_is_admin,
)
from ..config import get_settings
from ..models.account import Account
from ..models.chat_attachment import ChatAttachment
from ..models.conversation import Conversation
from ..database import async_session_factory, get_db
from ..auth import get_current_account
from ..services.chat_files import (
    MAX_ATTACHMENTS_PER_MESSAGE,
    CharBudget,
    attachment_to_snapshot,
    build_user_message_content,
    describe_image,
    save_chat_upload,
)
from ..services.chat_stream import (
    AgentStreamRunner,
    FALLBACK_RESPONSE,
    sse_event,
    with_heartbeats,
)
from ..services.file_extract import extract_text

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])

# 文件解析是纯 CPU/IO 操作，放到固定大小的线程池里，避免阻塞事件循环，
# 同时限制同时解析的文件数，防止大文件把内存和 CPU 打满。
_extract_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="chat-extract")
EXTRACT_TIMEOUT_SECONDS = 60


class ChatRequest(BaseModel):
    """聊天请求"""
    message: str = ""
    session_id: str | None = None
    attachment_ids: list[int] = Field(default_factory=list)
    # 电话模式：回复会被实时语音播报，要求模型用口语化短句回答
    call_mode: bool = False
    call_scenario: str | None = None


class ChatResponse(BaseModel):
    """聊天响应"""
    response: str
    session_id: str
    tool_calls: list = []


class ChatAttachmentResponse(BaseModel):
    """聊天附件响应"""
    id: int
    filename: str
    url: str
    mime_type: str
    size: int
    kind: str


def _attachment_response(att: ChatAttachment) -> ChatAttachmentResponse:
    """把附件模型转成接口响应"""
    return ChatAttachmentResponse(
        id=att.id,
        filename=att.filename,
        url=att.url,
        mime_type=att.mime_type,
        size=att.size,
        kind=att.kind,
    )


def _attachment_snapshots(raw) -> list[dict]:
    """把 Conversation.attachments 归一化为快照列表（兼容历史字符串存储）"""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return []
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    return []


def _attachment_preview(snapshots: list[dict]) -> str:
    """纯附件消息的会话预览文案（最多展示 2 个文件名）"""
    names = [str(item.get("filename") or "附件") for item in snapshots]
    if not names:
        return ""
    preview = "[附件] " + "、".join(names[:2])
    if len(names) > 2:
        preview += "等"
    return preview


def _generated_files_suffix(
    response_text: str,
    generated: list[dict] | None,
) -> str:
    """模型忘记给下载链接时，自动补一段生成文件清单（含 Markdown 链接）。"""
    if not generated:
        return ""
    missing: list[dict] = []
    seen: set[str] = set()
    for item in generated:
        url = str(item.get("url") or "")
        if not url or url in seen:
            continue
        seen.add(url)
        # 模型已经原样给出链接就不重复追加
        if url in response_text:
            continue
        missing.append(item)
    if not missing:
        return ""
    lines = ["", "", "📎 已生成文件："]
    for item in missing:
        name = str(item.get("filename") or "文件")
        lines.append(f"- [{name}]({item['url']})")
    return "\n".join(lines)


async def _prepare_chat_input(
    request: ChatRequest,
    account: Account,
    db: AsyncSession,
) -> tuple[str, list[ChatAttachment], str | list]:
    """校验附件并构建用户消息内容（/send 与 /stream 共用）。"""
    # 先按原始数量校验，避免重复 id 绕过上限
    raw_ids = list(request.attachment_ids or [])
    if len(raw_ids) > MAX_ATTACHMENTS_PER_MESSAGE:
        raise HTTPException(
            status_code=422,
            detail=f"最多上传 {MAX_ATTACHMENTS_PER_MESSAGE} 个附件",
        )
    requested_ids = list(dict.fromkeys(raw_ids))

    message = request.message.strip()
    if not message and not requested_ids:
        raise HTTPException(status_code=422, detail="请输入消息或上传附件")

    attachments: list[ChatAttachment] = []
    if requested_ids:
        result = await db.execute(
            select(ChatAttachment).where(
                ChatAttachment.id.in_(requested_ids),
                ChatAttachment.account_id == account.id,
            )
        )
        attachment_map = {att.id: att for att in result.scalars().all()}
        if len(attachment_map) != len(requested_ids):
            raise HTTPException(
                status_code=422,
                detail="附件不存在或已失效，请重新上传",
            )
        # 保持 attachment_ids 的顺序
        attachments = [attachment_map[att_id] for att_id in requested_ids]
        # 结束只读事务：下面可能调用视觉模型（数十秒），不要在此期间持有 SQLite 读锁
        await db.commit()

    # 构建用户消息内容（文本 + 附件文本/图片描述或图片本身）
    content = await build_user_message_content(message, attachments)
    # 结束读事务，避免流式回复期间继续持有 SQLite 连接/锁
    await db.commit()
    return message, attachments, content


class SessionStore:
    """带 TTL 过期和数量上限的会话存储，防止内存无限增长。

    - 以 (account_id, session_id) 为键，账号之间完全隔离
    - 每次访问会刷新该会话的最后活跃时间
    - 超过 TTL（默认 2 小时）未访问的会话会被清理
    - 超过最大数量（默认 100）时，淘汰最久未访问的会话
    """

    def __init__(self, max_sessions: int = 100, ttl_seconds: int = 7200):
        self._store: dict[str, list] = {}
        self._access_times: dict[str, float] = {}
        self._max_sessions = max_sessions
        self._ttl_seconds = ttl_seconds
        self._lock = asyncio.Lock()

    @staticmethod
    def _key(account_id: int | str, session_id: str) -> str:
        """账号 + 会话 ID 组成内部键，避免跨账号读写同名会话"""
        return f"{account_id}:{session_id}"

    def _evict_expired(self):
        """清理过期会话（调用方需持有锁）"""
        now = time.monotonic()
        expired = [
            sid for sid, ts in self._access_times.items()
            if now - ts > self._ttl_seconds
        ]
        for sid in expired:
            self._store.pop(sid, None)
            self._access_times.pop(sid, None)

    def _evict_oldest(self):
        """淘汰最久未访问的会话（调用前应已确保有会话可淘汰，调用方需持有锁）"""
        if not self._access_times:
            return
        oldest_sid = min(self._access_times, key=self._access_times.get)
        self._store.pop(oldest_sid, None)
        self._access_times.pop(oldest_sid, None)

    async def get(self, account_id: int | str, session_id: str) -> list | None:
        """获取当前账号的会话历史，不存在返回 None"""
        key = self._key(account_id, session_id)
        async with self._lock:
            self._evict_expired()
            if key in self._store:
                self._access_times[key] = time.monotonic()
                return self._store[key]
            return None

    async def create(self, account_id: int | str, session_id: str) -> list:
        """创建新会话并返回引用，超出上限时自动淘汰最旧会话"""
        key = self._key(account_id, session_id)
        async with self._lock:
            self._evict_expired()
            while len(self._store) >= self._max_sessions:
                self._evict_oldest()
            self._store[key] = []
            self._access_times[key] = time.monotonic()
            return self._store[key]

    async def update(self, account_id: int | str, session_id: str, messages: list):
        """更新当前账号的会话历史"""
        key = self._key(account_id, session_id)
        async with self._lock:
            self._store[key] = messages
            self._access_times[key] = time.monotonic()

    async def delete(self, account_id: int | str, session_id: str) -> bool:
        """删除当前账号的会话，返回是否存在"""
        key = self._key(account_id, session_id)
        async with self._lock:
            existed = key in self._store
            self._store.pop(key, None)
            self._access_times.pop(key, None)
            return existed

    async def list_ids(self, account_id: int | str) -> list[str]:
        """列出当前账号的所有会话 ID（不含内部账号前缀）"""
        prefix = f"{account_id}:"
        async with self._lock:
            self._evict_expired()
            return [
                key[len(prefix):]
                for key in self._store
                if key.startswith(prefix)
            ]


# 会话存储（最多 100 个，2 小时未访问自动过期）
sessions = SessionStore(max_sessions=100, ttl_seconds=7200)


@router.post("/send", response_model=ChatResponse)
async def send_message(
    request: ChatRequest,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """发送消息"""
    message, attachments, content = await _prepare_chat_input(request, account, db)

    # 生成会话ID
    session_id = request.session_id or str(uuid.uuid4())

    # 获取或创建会话历史（按账号隔离）
    history = await sessions.get(account.id, session_id)
    if history is None:
        history = await sessions.create(account.id, session_id)

    # 添加用户消息；user_text 只保留用户实际输入的文字，供记忆相关性评分使用
    history.append(
        HumanMessage(content=content, additional_kwargs={"user_text": message})
    )

    # 获取 Agent
    agent = get_agent_graph()

    # 设置上下文变量（工具通过 contextvars 获取账户信息）
    current_account_id.set(str(account.id))
    current_group_id.set(account.group_id)
    current_is_admin.set(account.role == "admin")
    current_generated_files.set([])
    current_attachment_ids.set(tuple(att.id for att in attachments))
    current_call_scenario.set(
        resolve_call_scenario(request.call_mode, request.call_scenario)
    )

    # 调用 Agent（传递账户信息用于组过滤）
    try:
        result = await agent.ainvoke({
            "messages": history,
            "user_id": str(account.id),
            "account_id": str(account.id),
            "group_id": account.group_id,
        })
    except Exception:
        # 失败时回滚刚追加的用户消息，避免污染会话历史
        logger.exception(f"Agent 调用失败 (account_id={account.id})")
        history.pop()
        return ChatResponse(
            response="抱歉主人，我刚才开小差了 😵 可能是网络波动或服务繁忙，请稍后再试一次~",
            session_id=session_id,
            tool_calls=[],
        )

    # 提取响应
    response_message = result["messages"][-1]
    response_text = content_to_text(response_message.content)
    # 文件编辑工具生成的文件：模型漏掉下载链接时自动补上
    response_text += _generated_files_suffix(
        response_text, current_generated_files.get()
    )

    # 提取工具调用
    tool_calls = []
    if hasattr(response_message, "tool_calls"):
        for tc in response_message.tool_calls:
            tool_calls.append({
                "name": tc["name"],
                "args": tc["args"],
            })

    # 只保留最近一轮图片，历史图片改成文本占位，避免 base64 在会话里无限累积
    prune_image_blocks(result["messages"])
    await sessions.update(account.id, session_id, result["messages"])

    # 持久化到数据库（附上附件快照，重开历史会话仍可展示）
    conv = Conversation(
        user_id=str(account.id),
        message=message,
        response=response_text,
        tool_calls=tool_calls if tool_calls else None,
        session_id=session_id,
        attachments=[attachment_to_snapshot(att) for att in attachments] or None,
    )
    db.add(conv)
    await db.commit()

    return ChatResponse(
        response=response_text,
        session_id=session_id,
        tool_calls=tool_calls,
    )


@router.post("/stream")
async def stream_message(
    request: ChatRequest,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """发送消息并以 SSE 流式返回思考过程与最终回复。

    事件序列：meta → (trace | delta | demote)* → done / error
    - trace: 灰色思考内容（模型 reasoning_content、工具调用与结果）
    - delta: 最终回复的增量文本
    - demote: 当前轮已输出的文本其实是工具调用前的中间推理，前端移入思考面板
    """
    message, attachments, content = await _prepare_chat_input(request, account, db)

    session_id = request.session_id or str(uuid.uuid4())
    history = await sessions.get(account.id, session_id)
    if history is None:
        history = await sessions.create(account.id, session_id)

    user_message = HumanMessage(
        content=content, additional_kwargs={"user_text": message}
    )
    history.append(user_message)

    agent = get_agent_graph()
    attachment_snapshots = (
        [attachment_to_snapshot(att) for att in attachments] or None
    )
    call_scenario = resolve_call_scenario(request.call_mode, request.call_scenario)

    async def event_stream():
        # 工具通过 contextvars 读取账户信息；在生成器自己的上下文里设置
        current_account_id.set(str(account.id))
        current_group_id.set(account.group_id)
        current_is_admin.set(account.role == "admin")
        current_generated_files.set([])
        current_attachment_ids.set(tuple(att.id for att in attachments))
        current_call_scenario.set(call_scenario)

        yield sse_event({"type": "meta", "session_id": session_id})

        def rollback_user_message():
            """Agent 失败/连接中断时撤回用户消息，避免污染会话历史"""
            if history and history[-1] is user_message:
                history.pop()

        runner = AgentStreamRunner(
            agent,
            {
                "messages": history,
                "user_id": str(account.id),
                "account_id": str(account.id),
                "group_id": account.group_id,
            },
        )

        try:
            async for event in with_heartbeats(runner.events()):
                if event is None:
                    yield ": ping\n\n"
                else:
                    yield sse_event(event)
        except (asyncio.CancelledError, GeneratorExit):
            # 客户端断开：撤回本轮用户消息，避免留下没有回复的半轮对话
            rollback_user_message()
            raise
        except Exception:
            logger.exception(f"Agent 流式调用失败 (account_id={account.id})")
            rollback_user_message()
            yield sse_event({
                "type": "error",
                "message": "抱歉主人，我刚才开小差了 😵 可能是网络波动或服务繁忙，请稍后再试一次~",
            })
            return

        outcome = runner.outcome
        response_text = outcome.response.strip()
        if not response_text:
            response_text = FALLBACK_RESPONSE
            outcome.messages.append(AIMessage(content=response_text))

        # 文件编辑工具生成的文件：模型漏掉下载链接时自动补上
        suffix = _generated_files_suffix(
            response_text, current_generated_files.get()
        )
        if suffix:
            yield sse_event({"type": "delta", "text": suffix})
            response_text += suffix

        # 更新内存会话：只保留最近一轮图片，历史图片改成文本占位
        all_messages = list(history) + list(outcome.messages)
        prune_image_blocks(all_messages)
        await sessions.update(account.id, session_id, all_messages)

        # 持久化到数据库（附上附件快照与推理过程，重开历史会话仍可展示）
        try:
            async with async_session_factory() as db_session:
                db_session.add(Conversation(
                    user_id=str(account.id),
                    message=message,
                    response=response_text,
                    tool_calls=outcome.tool_calls or None,
                    reasoning=outcome.reasoning or None,
                    reasoning_ms=outcome.reasoning_ms,
                    session_id=session_id,
                    attachments=attachment_snapshots,
                ))
                await db_session.commit()
        except Exception:
            logger.exception(f"保存会话记录失败 (session_id={session_id})")

        yield sse_event({
            "type": "done",
            "response": response_text,
            "session_id": session_id,
            "reasoning": outcome.reasoning,
            "reasoning_ms": outcome.reasoning_ms,
            "tool_calls": outcome.tool_calls,
        })

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            # 关闭 Nginx 缓冲，保证 token 实时到达浏览器
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/upload", response_model=ChatAttachmentResponse)
async def upload_attachment(
    file: UploadFile = File(...),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """上传聊天附件（图片或普通文件）"""
    settings = get_settings()
    max_mb = settings.CHAT_UPLOAD_MAX_MB
    limit = max_mb * 1024 * 1024

    contents = await file.read(limit + 1)
    if not contents:
        raise HTTPException(status_code=422, detail="文件内容不能为空")
    if len(contents) > limit:
        raise HTTPException(status_code=413, detail=f"文件不能超过 {max_mb}MB")

    # 落盘是同步 I/O，放线程池执行，避免阻塞事件循环
    saved = await run_in_threadpool(
        save_chat_upload,
        contents,
        file.filename or "",
        file.content_type,
    )

    # 普通文件在上传时就提取文本，发送时直接注入
    extracted_text = None
    extraction_note = None
    if saved["kind"] != "image":
        loop = asyncio.get_running_loop()
        try:
            extracted_text, extraction_note = await asyncio.wait_for(
                loop.run_in_executor(
                    _extract_executor,
                    extract_text,
                    Path(settings.FILES_DIR) / saved["stored_name"],
                    saved["filename"],
                ),
                timeout=EXTRACT_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.warning("File extraction timed out: %s", saved["filename"])
            extracted_text, extraction_note = None, "文件解析超时，未能读取内容"
        except Exception:
            logger.warning(
                "File extraction failed: %s", saved["filename"], exc_info=True
            )
            extracted_text, extraction_note = None, "文件解析失败，无法读取内容"

    row = ChatAttachment(
        account_id=account.id,
        filename=saved["filename"],
        stored_name=saved["stored_name"],
        url=saved["url"],
        mime_type=saved["mime_type"],
        size=saved["size"],
        kind=saved["kind"],
        extracted_text=extracted_text,
        extraction_note=extraction_note,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)

    # 图片上传时就生成并保存文字描述：即使主模型支持视觉，
    # 旧图被降级为占位符或服务重启后，仍能靠描述回答图片内容。
    if row.kind == "image":
        try:
            description = await asyncio.wait_for(describe_image(row), timeout=12)
            if description:
                row.description = description
                await db.commit()
                await db.refresh(row)
        except asyncio.TimeoutError:
            logger.warning("Image description timed out: %s", row.filename)
        except Exception:
            logger.warning("Failed to describe uploaded image", exc_info=True)

    return _attachment_response(row)


@router.get("/welcome")
async def get_welcome_message():
    """获取欢迎消息"""
    return {"message": WELCOME_MESSAGE}


@router.get("/sessions")
async def list_sessions(
    account: Account = Depends(get_current_account),
):
    """获取当前账号的会话列表"""
    return {"sessions": await sessions.list_ids(account.id)}


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """删除当前账号的会话（内存历史 + 数据库消息；不删除磁盘附件文件）"""
    await sessions.delete(account.id, session_id)
    await db.execute(
        delete(Conversation).where(
            Conversation.user_id == str(account.id),
            Conversation.session_id == session_id,
        )
    )
    await db.commit()
    return {"status": "ok"}


@router.get("/conversations")
async def list_conversations(
    account: Account = Depends(get_current_account),
):
    """获取用户的会话历史列表"""
    async with async_session_factory() as db:
        result = await db.execute(
            select(Conversation)
            .where(Conversation.user_id == str(account.id))
            .order_by(Conversation.created_at.desc())
        )
        all_convs = result.scalars().all()

    # 按 session_id 分组，取每个会话的预览信息
    sessions_map: dict[str, dict] = {}
    for conv in all_convs:
        if conv.session_id not in sessions_map:
            preview = conv.message or ""
            if not preview:
                # 纯附件消息没有文字，用附件名兜底
                preview = _attachment_preview(_attachment_snapshots(conv.attachments))
            sessions_map[conv.session_id] = {
                "session_id": conv.session_id,
                "last_active": conv.created_at,
                "message_count": 0,
                "preview": preview,
                "started_at": conv.created_at,
            }
        sessions_map[conv.session_id]["message_count"] += 1
        # 由于按 created_at desc 排序，第一条记录是最新消息（已设为 preview），
        # 最后遍历到的是最早的消息，用于覆盖 started_at
        sessions_map[conv.session_id]["started_at"] = conv.created_at

    conversations = sorted(
        sessions_map.values(),
        key=lambda x: x["last_active"],
        reverse=True,
    )

    return {
        "conversations": [
            {
                "session_id": c["session_id"],
                "started_at": c["started_at"].isoformat(),
                "last_active": c["last_active"].isoformat(),
                "message_count": c["message_count"],
                "preview": c["preview"][:80] if c["preview"] else "",
            }
            for c in conversations
        ]
    }


@router.get("/conversations/{session_id}")
async def get_conversation(
    session_id: str,
    account: Account = Depends(get_current_account),
):
    """获取指定会话的所有消息"""
    async with async_session_factory() as db:
        result = await db.execute(
            select(Conversation)
            .where(
                Conversation.user_id == str(account.id),
                Conversation.session_id == session_id,
            )
            .order_by(Conversation.created_at)
        )
        rows = list(result.scalars().all())

        # 收集历史附件快照引用的附件，供冷会话重建时注入文本
        attachment_ids = [
            snap["id"]
            for row in rows
            for snap in _attachment_snapshots(row.attachments)
            if isinstance(snap.get("id"), int)
        ]
        attachment_map: dict[int, ChatAttachment] = {}
        if attachment_ids:
            att_result = await db.execute(
                select(ChatAttachment).where(ChatAttachment.id.in_(attachment_ids))
            )
            attachment_map = {att.id: att for att in att_result.scalars().all()}

    if not rows:
        return {"session_id": session_id, "messages": []}

    # 重建内存中的会话（如果已过期），便于继续对话
    if await sessions.get(account.id, session_id) is None:
        # 从最新消息往最旧分配附件文本预算，保证最近一轮优先带上附件内容
        budget = CharBudget(get_settings().CHAT_MAX_TOTAL_EXTRACT_CHARS)
        content_by_row_id: dict[int, str | list] = {}
        for row in reversed(rows):
            row_attachments = [
                attachment_map[snap["id"]]
                for snap in _attachment_snapshots(row.attachments)
                if isinstance(snap.get("id"), int) and snap["id"] in attachment_map
            ]
            if row_attachments:
                content_by_row_id[row.id] = await build_user_message_content(
                    row.message or "",
                    row_attachments,
                    allow_vision=False,
                    include_images=False,
                    budget=budget,
                )

        history = []
        for row in rows:
            history.append(
                HumanMessage(
                    content=content_by_row_id.get(row.id, row.message),
                    additional_kwargs={"user_text": row.message or ""},
                )
            )
            history.append(AIMessage(content=row.response))
        await sessions.create(account.id, session_id)
        await sessions.update(account.id, session_id, history)

    return {
        "session_id": session_id,
        "messages": [
            {
                "id": row.id,
                "message": row.message,
                "response": row.response,
                "tool_calls": row.tool_calls,
                "reasoning": row.reasoning,
                "reasoning_ms": row.reasoning_ms,
                "created_at": row.created_at.isoformat(),
                "attachments": _attachment_snapshots(row.attachments),
            }
            for row in rows
        ],
    }
