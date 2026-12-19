"""语音 API 路由 — DeepSeek ASR（语音转文字）与 TTS（文字转语音 / 流式合成）"""
import asyncio
import json
import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from websockets import connect as ws_connect

from ..auth import get_current_account
from ..database import get_db
from ..models.account import Account
from ..services import voice_service
from ..services.voice_service import VoiceError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/voice", tags=["voice"])


class TTSRequest(BaseModel):
    text: str
    voice_id: Optional[str] = None


@router.get("/status")
async def get_voice_status(account: Account = Depends(get_current_account)):
    """语音能力是否可用（前端据此显示/隐藏麦克风与播报按钮）"""
    return voice_service.status()


@router.post("/transcribe")
async def transcribe_voice(
    file: UploadFile = File(...),
    account: Account = Depends(get_current_account),
):
    """上传录音（WAV / Ogg Opus，≤8MB）并转成文字"""
    contents = await file.read(voice_service.MAX_AUDIO_BYTES + 1)
    try:
        result = await voice_service.transcribe_audio(
            contents,
            filename=file.filename or "voice.wav",
            content_type=file.content_type or "audio/wav",
        )
    except VoiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return result


@router.post("/tts")
async def synthesize_voice(
    data: TTSRequest,
    account: Account = Depends(get_current_account),
):
    """把回复文字合成语音（返回 audio/wav 原始字节）"""
    if not (data.text or "").strip():
        raise HTTPException(status_code=422, detail="播报内容不能为空")
    try:
        audio = await voice_service.synthesize_speech(data.text, data.voice_id)
    except VoiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return Response(
        content=audio,
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )


async def _send_ws_error(websocket: WebSocket, message: str) -> None:
    try:
        await websocket.send_json({"event": "error", "message": message})
    except Exception:
        pass


async def _close_ws_quietly(websocket: WebSocket, code: int = 1000) -> None:
    try:
        await websocket.close(code=code)
    except Exception:
        pass


async def _pump_client_to_tts(websocket: WebSocket, upstream: Any) -> str:
    """浏览器 → DeepSeek：转发文字分段与结束标记。

    返回结束原因："finish_text"（等待上游收尾）/ "cancel" / "disconnect"。
    """
    while True:
        try:
            payload = await websocket.receive_json()
        except WebSocketDisconnect:
            return "disconnect"
        except (ValueError, KeyError, TypeError):
            continue
        if not isinstance(payload, dict):
            continue
        event = payload.get("event")
        if event == "text":
            text = payload.get("text")
            if isinstance(text, str) and text:
                await upstream.send(
                    json.dumps({"event": "text", "text": text}, ensure_ascii=False)
                )
        elif event == "finish_text":
            await upstream.send(json.dumps({"event": "finish_text"}))
            return "finish_text"
        elif event == "cancel":
            return "cancel"


async def _pump_tts_to_client(websocket: WebSocket, upstream: Any) -> None:
    """DeepSeek → 浏览器：转发 PCM 音频二进制帧与最终 finish 事件。"""
    async for message in upstream:
        if isinstance(message, (bytes, bytearray)):
            await websocket.send_bytes(bytes(message))
            continue
        if isinstance(message, str):
            try:
                data = json.loads(message)
            except (TypeError, ValueError):
                continue
            if isinstance(data, dict) and data.get("event") == "finish":
                await websocket.send_json(
                    {
                        "event": "finish",
                        "code": str(data.get("code") or "success"),
                        "message": str(data.get("message") or ""),
                    }
                )
                return
    raise RuntimeError("upstream_closed")


async def _cancel_task(task: asyncio.Task) -> None:
    if not task.done():
        task.cancel()
    try:
        await task
    except BaseException:  # noqa: BLE001 - 清理阶段忽略取消/异常
        pass


@router.websocket("/tts/ws")
async def stream_tts_websocket(
    websocket: WebSocket,
    db: AsyncSession = Depends(get_db),
):
    """电话模式流式 TTS 代理（浏览器 ↔ 本服务 ↔ DeepSeek TTS WebSocket）。

    浏览器 WebSocket 无法携带 Authorization 请求头，因此第一条 JSON 消息用于鉴权：
    ``{"token": "<登录 token>", "voice_id": "stella"}``。
    之后客户端发送 ``{"event": "text", "text": "..."}`` 分段送入回复文字，
    ``{"event": "finish_text"}`` 表示本轮文字结束；服务端把 DeepSeek 下发的
    24kHz/16-bit/单声道 PCM 音频以二进制帧实时转发，最后发送
    ``{"event": "finish", "code": "success", "message": "..."}``。
    鉴权失败或上游出错时发送 ``{"event": "error", "message": "..."}`` 后关闭。
    """
    await websocket.accept()

    try:
        start_payload = await asyncio.wait_for(websocket.receive_json(), timeout=10)
    except Exception:
        await _close_ws_quietly(websocket)
        return

    token = ""
    requested_voice: Optional[str] = None
    if isinstance(start_payload, dict):
        token = str(start_payload.get("token") or "").strip()
        requested_voice = start_payload.get("voice_id")

    account = None
    if token:
        result = await db.execute(select(Account).where(Account.token == token))
        account = result.scalar_one_or_none()
    if account is None or not account.is_active:
        await _send_ws_error(websocket, "认证已过期，请重新登录")
        await _close_ws_quietly(websocket, 4401)
        return

    try:
        api_key = voice_service.get_api_key_or_raise("语音合成")
    except VoiceError as exc:
        await _send_ws_error(websocket, exc.message)
        await _close_ws_quietly(websocket, 1011)
        return

    url = voice_service.tts_websocket_url(
        requested_voice if isinstance(requested_voice, str) else None
    )
    try:
        upstream = await ws_connect(
            url,
            additional_headers={"Authorization": f"Bearer {api_key}"},
            open_timeout=10,
            close_timeout=2,
            max_size=2 ** 22,
        )
    except Exception:
        logger.warning("DeepSeek TTS WebSocket 连接失败", exc_info=True)
        await _send_ws_error(websocket, "语音合成服务连接失败，请稍后再试")
        await _close_ws_quietly(websocket, 1011)
        return

    client_task = asyncio.create_task(_pump_client_to_tts(websocket, upstream))
    server_task = asyncio.create_task(_pump_tts_to_client(websocket, upstream))
    try:
        done, _pending = await asyncio.wait(
            {client_task, server_task}, return_when=asyncio.FIRST_COMPLETED
        )
        if server_task in done:
            exc = server_task.exception() if not server_task.cancelled() else None
            if exc is not None and not isinstance(exc, (WebSocketDisconnect, RuntimeError)):
                logger.warning("DeepSeek TTS 流式转发失败: %s", exc)
                await _send_ws_error(websocket, "语音合成失败，请稍后再试")
            elif isinstance(exc, RuntimeError):
                await _send_ws_error(websocket, "语音合成中断，请稍后再试")
        else:
            exc = client_task.exception() if not client_task.cancelled() else None
            reason = None if exc is not None else client_task.result()
            if reason == "finish_text":
                # 文字已全部送入，等待上游合成完并下发 finish 事件
                try:
                    await server_task
                except Exception as exc2:  # noqa: BLE001
                    if not isinstance(exc2, WebSocketDisconnect):
                        logger.warning("DeepSeek TTS 流式转发失败: %s", exc2)
                        if not isinstance(exc2, asyncio.CancelledError):
                            await _send_ws_error(websocket, "语音合成失败，请稍后再试")
    except asyncio.CancelledError:
        raise
    finally:
        await _cancel_task(client_task)
        await _cancel_task(server_task)
        try:
            await upstream.close()
        except Exception:
            pass
        await _close_ws_quietly(websocket)
