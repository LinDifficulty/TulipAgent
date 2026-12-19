"""DeepSeek 语音服务 — ASR（/v1/tools/asr）与 TTS（/v1/tools/tts）。

与联网搜索（web_search_service）同属 DeepSeek「全家桶应用 API」的 /v1/tools/* 接口，
共用 DEEPSEEK_API_KEY。注意：
- ASR：multipart/form-data，字段名 ``file``；仅接受 16-bit PCM WAV 或 Ogg Opus，
  单文件 ≤ 8 MiB、≤ 120 秒；返回 ``{request_id, text, duration_ms}``。
- TTS：application/json，返回原始音频字节（``audio/wav`` 或 ``audio/pcm``）。
本模块负责参数校验、中文错误提示、重试和 TTS 文本清洗（去掉 Markdown / 链接 / emoji）。
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Optional
from urllib.parse import urlencode

import httpx

from ..config import get_settings

logger = logging.getLogger(__name__)

ASR_PATH = "/v1/tools/asr"
TTS_PATH = "/v1/tools/tts"
# 流式 TTS（WebSocket）输出 24kHz 16-bit 单声道 PCM 原始字节
TTS_STREAM_FORMAT = "pcm"
TTS_STREAM_SAMPLE_RATE = 24000

MAX_AUDIO_BYTES = 8 * 1024 * 1024
MAX_AUDIO_SECONDS = 120
VALID_TTS_VOICES = ("stella", "tide")
# 与 web_search_service 一致：408 / 429 / 5xx 可重试
RETRYABLE_STATUS = {408, 429}
MAX_ASR_ATTEMPTS = 2
MAX_TTS_ATTEMPTS = 3
MAX_TTS_INPUT_CHARS = 20000


class VoiceError(Exception):
    """语音接口失败；异常消息可直接展示给用户。"""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _api_key() -> str:
    return (get_settings().DEEPSEEK_API_KEY or "").strip()


def _voice_enabled() -> bool:
    return bool(get_settings().VOICE_ENABLED and _api_key())


def status() -> dict[str, Any]:
    """供前端决定是否显示语音按钮。"""
    enabled = _voice_enabled()
    return {
        "enabled": enabled,
        "asr": enabled,
        "tts": enabled,
        "voice_id": (get_settings().DEEPSEEK_TTS_VOICE or "stella").strip() or "stella",
        "max_audio_seconds": MAX_AUDIO_SECONDS,
    }


def _ensure_ready(feature: str) -> None:
    settings = get_settings()
    if not settings.VOICE_ENABLED:
        raise VoiceError("语音功能已在配置中关闭（VOICE_ENABLED=false）", 503)
    if not _api_key():
        raise VoiceError(
            f"{feature}需要 DeepSeek API Key，请先在 .env 中配置 DEEPSEEK_API_KEY", 503
        )


def get_api_key_or_raise(feature: str = "语音合成") -> str:
    """校验语音功能可用并返回 DeepSeek API Key（流式代理建立上游连接前调用）。"""
    _ensure_ready(feature)
    return _api_key()


def resolve_stream_voice(voice_id: Optional[str]) -> str:
    """流式 TTS 音色：非法/缺省时回退到配置的默认音色（再不行用 stella）。"""
    voice = (voice_id or "").strip()
    if voice in VALID_TTS_VOICES:
        return voice
    default = (get_settings().DEEPSEEK_TTS_VOICE or "").strip()
    return default if default in VALID_TTS_VOICES else "stella"


def _base_url() -> str:
    """语音 API 的根地址；允许单独覆盖，默认沿用 DEEPSEEK_BASE_URL。"""
    settings = get_settings()
    raw = (
        (settings.DEEPSEEK_VOICE_BASE_URL or "").strip()
        or (settings.DEEPSEEK_BASE_URL or "").strip()
        or "https://api.deepseek.com"
    ).rstrip("/")
    if raw.endswith("/v1"):
        raw = raw[: -len("/v1")].rstrip("/")
    return raw or "https://api.deepseek.com"


def _ws_base_url() -> str:
    """把 HTTP(S) 根地址转换为 WebSocket 根地址（ws:// / wss://）。"""
    base = _base_url()
    if base.startswith("https://"):
        return "wss://" + base[len("https://"):]
    if base.startswith("http://"):
        return "ws://" + base[len("http://"):]
    if base.startswith(("ws://", "wss://")):
        return base
    return f"wss://{base}" if base else "wss://api.deepseek.com"


def tts_websocket_url(voice_id: Optional[str] = None) -> str:
    """DeepSeek 流式 TTS WebSocket 地址（PCM 24kHz 16-bit 单声道，过滤 Markdown）。"""
    voice = resolve_stream_voice(voice_id)
    query = urlencode(
        {
            "voice_id": voice,
            "format": TTS_STREAM_FORMAT,
            "filter_markdown": "true",
        }
    )
    return f"{_ws_base_url()}{TTS_PATH}?{query}"


def _error_detail(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    error = data.get("error")
    if isinstance(error, dict):
        message = error.get("message") or error.get("msg")
        if isinstance(message, str) and message.strip():
            return message.strip()
    message = data.get("message") or data.get("msg")
    if isinstance(message, str) and message.strip():
        return message.strip()
    return ""


def _status_message(response: httpx.Response, path: str) -> str:
    status_code = response.status_code
    detail = _error_detail(response)
    if status_code == 400:
        return f"语音请求有误：{detail}" if detail else "语音请求有误，请稍后再试"
    if status_code == 401:
        return "DeepSeek API Key 无效或已过期，请检查 DEEPSEEK_API_KEY"
    if status_code == 402:
        return "DeepSeek 账户余额不足，无法使用语音服务"
    if status_code == 404:
        return (
            "语音接口不可用（HTTP 404），请检查 DEEPSEEK_VOICE_BASE_URL "
            f"或代理是否支持 {path}"
        )
    if status_code == 413:
        return "语音文件过大（最多 8MB），请缩短录音时间"
    if status_code == 429:
        return "语音请求过于频繁，请稍后再试"
    if status_code >= 500:
        return "语音服务暂时不可用，请稍后再试"
    return f"语音服务失败（HTTP {status_code}）" + (f"：{detail}" if detail else "")


def _retry_delay(response: Optional[httpx.Response], attempt: int) -> float:
    if response is not None:
        retry_after = (response.headers.get("retry-after") or "").strip()
        if retry_after.isdigit():
            return min(float(retry_after), 5.0)
    return min(0.8 * (attempt + 1), 5.0)


def validate_audio(contents: bytes) -> None:
    """校验 ASR 输入音频：大小 + 文件头（只接受 16-bit PCM WAV / Ogg Opus）。"""
    if not contents:
        raise VoiceError("音频内容为空", 400)
    if len(contents) > MAX_AUDIO_BYTES:
        raise VoiceError("语音文件过大（最多 8MB），请缩短录音时间", 413)
    is_wav = contents[:4] == b"RIFF" and len(contents) >= 12 and contents[8:12] == b"WAVE"
    is_ogg = contents[:4] == b"OggS"
    if not (is_wav or is_ogg):
        raise VoiceError(
            "仅支持 WAV 或 Ogg Opus 格式的音频，请在浏览器中重新录制", 415
        )


# 清洗 TTS 文本：去代码块 / Markdown 标记 / 链接 / emoji，避免把格式符号念出来
_FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
_MARKDOWN_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_INLINE_CODE_RE = re.compile(r"`([^`]*)`")
_BARE_URL_RE = re.compile(r"(?:https?://|/files/)\S+", re.IGNORECASE)
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+•]|\d+[.)、])\s+", re.MULTILINE)
_QUOTE_RE = re.compile(r"^\s*>\s?", re.MULTILINE)
_EMPHASIS_RE = re.compile(r"(\*\*|__|~~|\*|_)")
_TABLE_PIPE_RE = re.compile(r"\|")
_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF️‍⃣]"
)
_SPACE_RE = re.compile(r"[ \t]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def clean_text_for_tts(text: str, max_chars: Optional[int] = None) -> str:
    """把助手回复清洗成适合语音播报的纯文本。"""
    if not text:
        return ""
    cleaned = _FENCED_CODE_RE.sub(" ", text)
    cleaned = _MARKDOWN_IMAGE_RE.sub(" ", cleaned)
    cleaned = _MARKDOWN_LINK_RE.sub(r"\1", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _BARE_URL_RE.sub(" ", cleaned)
    cleaned = _HEADING_RE.sub("", cleaned)
    cleaned = _LIST_MARKER_RE.sub("", cleaned)
    cleaned = _QUOTE_RE.sub("", cleaned)
    cleaned = _EMPHASIS_RE.sub("", cleaned)
    cleaned = _TABLE_PIPE_RE.sub(" ", cleaned)
    cleaned = _EMOJI_RE.sub("", cleaned)
    cleaned = _SPACE_RE.sub(" ", cleaned)
    cleaned = "\n".join(line.strip() for line in cleaned.splitlines())
    cleaned = _BLANK_LINES_RE.sub("\n\n", cleaned).strip()

    limit = max_chars
    if limit is None:
        limit = max(1, int(get_settings().VOICE_TTS_MAX_CHARS or 1000))
    if len(cleaned) > limit:
        cleaned = cleaned[:limit].rstrip()
    return cleaned


async def transcribe_audio(
    contents: bytes,
    filename: str = "voice.wav",
    content_type: str = "audio/wav",
) -> dict[str, Any]:
    """调用 DeepSeek ASR，返回 ``{"text": ..., "duration_ms": ...}``。"""
    _ensure_ready("语音识别")
    validate_audio(contents)

    settings = get_settings()
    url = f"{_base_url()}{ASR_PATH}"
    headers = {"Authorization": f"Bearer {_api_key()}"}
    timeout_seconds = max(5, int(settings.VOICE_TIMEOUT or 60))
    timeout = httpx.Timeout(timeout_seconds, connect=min(10.0, float(timeout_seconds)))

    last_error = ""
    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(MAX_ASR_ATTEMPTS):
            response: Optional[httpx.Response] = None
            try:
                response = await client.post(
                    url,
                    files={
                        "file": (
                            filename or "voice.wav",
                            contents,
                            content_type or "audio/wav",
                        )
                    },
                    headers=headers,
                )
            except httpx.TimeoutException:
                last_error = "语音识别超时，请稍后再试"
                logger.warning("DeepSeek ASR timeout (attempt %s)", attempt + 1)
            except httpx.HTTPError as exc:
                last_error = "语音识别网络异常，请稍后再试"
                logger.warning("DeepSeek ASR network error: %s", exc)
            else:
                if response.status_code == 200:
                    try:
                        data = response.json()
                    except ValueError as exc:
                        raise VoiceError("语音识别返回了无法解析的内容") from exc
                    if not isinstance(data, dict):
                        raise VoiceError("语音识别返回了无法解析的内容")
                    text = str(data.get("text") or "").strip()
                    if not text:
                        raise VoiceError(
                            "没有识别到语音内容，请靠近麦克风再说一次", 422
                        )
                    try:
                        duration_ms = int(data.get("duration_ms") or 0)
                    except (TypeError, ValueError):
                        duration_ms = 0
                    return {"text": text, "duration_ms": duration_ms}

                message = _status_message(response, ASR_PATH)
                retryable = (
                    response.status_code in RETRYABLE_STATUS
                    or response.status_code >= 500
                )
                if not retryable:
                    raise VoiceError(message, response.status_code)
                last_error = message
                logger.warning(
                    "DeepSeek ASR HTTP %s (attempt %s): %s",
                    response.status_code,
                    attempt + 1,
                    message,
                )

            if attempt < MAX_ASR_ATTEMPTS - 1:
                await asyncio.sleep(_retry_delay(response, attempt))

    raise VoiceError(last_error or "语音识别失败，请稍后再试")


async def synthesize_speech(
    text: str,
    voice_id: Optional[str] = None,
) -> bytes:
    """调用 DeepSeek TTS，返回 WAV 音频字节。"""
    _ensure_ready("语音合成")
    if len(text or "") > MAX_TTS_INPUT_CHARS:
        raise VoiceError("播报内容过长，请分段播报", 413)

    cleaned = clean_text_for_tts(text or "")
    if not cleaned:
        raise VoiceError("没有可播报的文字", 400)

    voice = (voice_id or get_settings().DEEPSEEK_TTS_VOICE or "stella").strip()
    if voice not in VALID_TTS_VOICES:
        raise VoiceError("不支持的音色，可选 stella / tide", 400)

    settings = get_settings()
    url = f"{_base_url()}{TTS_PATH}"
    headers = {
        "Authorization": f"Bearer {_api_key()}",
        "Content-Type": "application/json",
    }
    payload = {
        "text": cleaned,
        "voice_id": voice,
        "format": "wav",
        "filter_markdown": True,
    }
    timeout_seconds = max(5, int(settings.VOICE_TIMEOUT or 60))
    timeout = httpx.Timeout(timeout_seconds, connect=min(10.0, float(timeout_seconds)))

    last_error = ""
    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(MAX_TTS_ATTEMPTS):
            response: Optional[httpx.Response] = None
            try:
                response = await client.post(url, json=payload, headers=headers)
            except httpx.TimeoutException:
                last_error = "语音合成超时，请稍后再试"
                logger.warning("DeepSeek TTS timeout (attempt %s)", attempt + 1)
            except httpx.HTTPError as exc:
                last_error = "语音合成网络异常，请稍后再试"
                logger.warning("DeepSeek TTS network error: %s", exc)
            else:
                if response.status_code == 200:
                    content_type = (response.headers.get("content-type") or "").lower()
                    if content_type.startswith("audio/") and response.content:
                        return response.content
                    detail = _error_detail(response)
                    raise VoiceError(
                        f"语音合成失败：{detail}" if detail else "语音合成返回了无效的音频",
                        502,
                    )

                message = _status_message(response, TTS_PATH)
                retryable = (
                    response.status_code in RETRYABLE_STATUS
                    or response.status_code >= 500
                )
                if not retryable:
                    raise VoiceError(message, response.status_code)
                last_error = message
                logger.warning(
                    "DeepSeek TTS HTTP %s (attempt %s): %s",
                    response.status_code,
                    attempt + 1,
                    message,
                )

            if attempt < MAX_TTS_ATTEMPTS - 1:
                await asyncio.sleep(_retry_delay(response, attempt))

    raise VoiceError(last_error or "语音合成失败，请稍后再试")
