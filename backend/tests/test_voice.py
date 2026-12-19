"""语音 API（DeepSeek ASR / TTS）测试"""
import asyncio
import json

import httpx
import pytest
from httpx import AsyncClient

from backend.app.config import get_settings
from backend.app.routers import voice as voice_router
from backend.app.services import voice_service
from backend.app.services.voice_service import VoiceError


def auth(token: str = "test_token") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def voice_settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setattr(settings, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setattr(settings, "DEEPSEEK_VOICE_BASE_URL", "")
    monkeypatch.setattr(settings, "VOICE_ENABLED", True)
    monkeypatch.setattr(settings, "VOICE_TIMEOUT", 10)
    monkeypatch.setattr(settings, "VOICE_TTS_MAX_CHARS", 1000)
    monkeypatch.setattr(settings, "DEEPSEEK_TTS_VOICE", "stella")
    return settings


class _FakeResponse:
    def __init__(self, status_code: int, payload=None, content: bytes = b"", headers=None):
        self.status_code = status_code
        self._payload = payload
        self.content = content
        self.headers = headers or {}

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _FakeAsyncClient:
    responses: list = []
    calls: list = []

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, **kwargs):
        type(self).calls.append((url, kwargs))
        response = type(self).responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


WAV_BYTES = b"RIFF" + (40).to_bytes(4, "little") + b"WAVEfmt " + b"\x00" * 32


def test_clean_text_for_tts_strips_markdown_and_limits(voice_settings):
    text = (
        "## 今日提醒\n"
        "- **日程**：14:00 周会\n"
        "1. 记得看 [链接](https://example.com/a)\n"
        "```python\nprint('hello')\n```\n"
        "📎 已生成文件：/files/chat/generated/a.docx\n"
        "🎉 好的呀～"
    )
    cleaned = voice_service.clean_text_for_tts(text)
    assert "今日提醒" in cleaned
    assert "日程" in cleaned
    assert "14:00 周会" in cleaned
    assert "链接" in cleaned
    assert "https://" not in cleaned
    assert "/files/" not in cleaned
    assert "print" not in cleaned
    assert "#" not in cleaned
    assert "*" not in cleaned
    assert "🎉" not in cleaned
    assert "好的呀～" in cleaned

    assert voice_service.clean_text_for_tts("一二三四五六七八九十", max_chars=4) == "一二三四"
    assert voice_service.clean_text_for_tts("###\n```\ncode\n```", max_chars=100) == ""


def test_validate_audio_accepts_wav_and_ogg(voice_settings):
    voice_service.validate_audio(WAV_BYTES)
    voice_service.validate_audio(b"OggS" + b"\x00" * 32)

    with pytest.raises(VoiceError) as exc:
        voice_service.validate_audio(b"\xff\xfb\x90\x00" + b"\x00" * 32)  # MP3
    assert exc.value.status_code == 415

    with pytest.raises(VoiceError) as exc:
        voice_service.validate_audio(b"")
    assert exc.value.status_code == 400

    with pytest.raises(VoiceError) as exc:
        voice_service.validate_audio(WAV_BYTES + b"\x00" * voice_service.MAX_AUDIO_BYTES)
    assert exc.value.status_code == 413


@pytest.mark.asyncio
async def test_transcribe_audio_calls_deepseek_asr(voice_settings, monkeypatch):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.responses = [
        _FakeResponse(200, {"request_id": "req-1", "text": "今天天气怎么样", "duration_ms": 2100})
    ]
    monkeypatch.setattr(voice_service.httpx, "AsyncClient", _FakeAsyncClient)

    result = await voice_service.transcribe_audio(WAV_BYTES, filename="voice.wav")
    assert result == {"text": "今天天气怎么样", "duration_ms": 2100}

    url, kwargs = _FakeAsyncClient.calls[0]
    assert url == "https://api.deepseek.com/v1/tools/asr"
    assert kwargs["headers"] == {"Authorization": "Bearer test-key"}
    assert "file" in kwargs["files"]
    assert kwargs["files"]["file"][0] == "voice.wav"
    assert kwargs["files"]["file"][1] == WAV_BYTES


@pytest.mark.asyncio
async def test_transcribe_audio_maps_errors_and_retries(voice_settings, monkeypatch):
    monkeypatch.setattr(voice_service.asyncio, "sleep", lambda *_args, **_kwargs: _noop())
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.responses = [
        _FakeResponse(503),
        _FakeResponse(200, {"text": "重试成功", "duration_ms": 800}),
    ]
    monkeypatch.setattr(voice_service.httpx, "AsyncClient", _FakeAsyncClient)
    result = await voice_service.transcribe_audio(WAV_BYTES)
    assert result["text"] == "重试成功"
    assert len(_FakeAsyncClient.calls) == 2

    _FakeAsyncClient.responses = [_FakeResponse(404)]
    with pytest.raises(VoiceError) as exc:
        await voice_service.transcribe_audio(WAV_BYTES)
    assert "语音接口不可用" in exc.value.message
    assert exc.value.status_code == 404

    _FakeAsyncClient.responses = [_FakeResponse(200, {"text": "  "})]
    with pytest.raises(VoiceError) as exc:
        await voice_service.transcribe_audio(WAV_BYTES)
    assert exc.value.status_code == 422

    # 非可重试错误不重试
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.responses = [_FakeResponse(402)]
    with pytest.raises(VoiceError) as exc:
        await voice_service.transcribe_audio(WAV_BYTES)
    assert "余额不足" in exc.value.message
    assert len(_FakeAsyncClient.calls) == 1


async def _noop():
    return None


@pytest.mark.asyncio
async def test_synthesize_speech_returns_audio_bytes(voice_settings, monkeypatch):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.responses = [
        _FakeResponse(200, content=WAV_BYTES, headers={"content-type": "audio/wav"})
    ]
    monkeypatch.setattr(voice_service.httpx, "AsyncClient", _FakeAsyncClient)

    audio = await voice_service.synthesize_speech("**你好**，主人 🌷")
    assert audio == WAV_BYTES

    url, kwargs = _FakeAsyncClient.calls[0]
    assert url == "https://api.deepseek.com/v1/tools/tts"
    assert kwargs["headers"]["Authorization"] == "Bearer test-key"
    assert kwargs["json"] == {
        "text": "你好，主人",
        "voice_id": "stella",
        "format": "wav",
        "filter_markdown": True,
    }

    with pytest.raises(VoiceError) as exc:
        await voice_service.synthesize_speech("   ")
    assert exc.value.status_code == 400

    with pytest.raises(VoiceError) as exc:
        await voice_service.synthesize_speech("你好", voice_id="unknown")
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_voice_router_status_and_errors(
    client: AsyncClient, auth_headers, voice_settings, monkeypatch
):
    """路由：状态、上传校验、错误透传、TTS 返回音频"""
    resp = await client.get("/api/voice/status", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["enabled"] is True
    assert resp.json()["asr"] is True
    assert resp.json()["tts"] is True
    assert resp.json()["voice_id"] == "stella"

    # 未配置 Key 时不启用
    monkeypatch.setattr(get_settings(), "DEEPSEEK_API_KEY", "")
    resp = await client.get("/api/voice/status", headers=auth_headers)
    assert resp.json()["enabled"] is False
    monkeypatch.setattr(get_settings(), "DEEPSEEK_API_KEY", "test-key")

    # 上传非 WAV / Ogg 音频 → 415
    resp = await client.post(
        "/api/voice/transcribe",
        files={"file": ("voice.webm", b"\x1aE\xdf\xa3webm", "audio/webm")},
        headers=auth_headers,
    )
    assert resp.status_code == 415
    assert "WAV" in resp.json()["detail"]

    # 正常识别（替换掉上游调用）
    async def fake_transcribe(contents, filename="voice.wav", content_type="audio/wav"):
        assert contents == WAV_BYTES
        return {"text": "明天几点开会", "duration_ms": 1500}

    monkeypatch.setattr(voice_service, "transcribe_audio", fake_transcribe)
    resp = await client.post(
        "/api/voice/transcribe",
        files={"file": ("voice.wav", WAV_BYTES, "audio/wav")},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json() == {"text": "明天几点开会", "duration_ms": 1500}

    # 上游错误转成 HTTP 错误
    async def failing_transcribe(*args, **kwargs):
        raise VoiceError("语音识别超时，请稍后再试", 504)

    monkeypatch.setattr(voice_service, "transcribe_audio", failing_transcribe)
    resp = await client.post(
        "/api/voice/transcribe",
        files={"file": ("voice.wav", WAV_BYTES, "audio/wav")},
        headers=auth_headers,
    )
    assert resp.status_code == 504
    assert "超时" in resp.json()["detail"]

    # TTS
    async def fake_synthesize(text, voice_id=None):
        assert "你好" in text
        return WAV_BYTES

    monkeypatch.setattr(voice_service, "synthesize_speech", fake_synthesize)
    resp = await client.post(
        "/api/voice/tts", json={"text": "你好呀"}, headers=auth_headers
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("audio/wav")
    assert resp.content == WAV_BYTES

    resp = await client.post("/api/voice/tts", json={"text": "  "}, headers=auth_headers)
    assert resp.status_code == 422

    # 未登录
    resp = await client.post("/api/voice/tts", json={"text": "你好"})
    assert resp.status_code in (401, 403)


def test_tts_websocket_url_and_voice_resolution(voice_settings, monkeypatch):
    assert voice_service.tts_websocket_url("stella") == (
        "wss://api.deepseek.com/v1/tools/tts"
        "?voice_id=stella&format=pcm&filter_markdown=true"
    )
    assert "voice_id=tide" in voice_service.tts_websocket_url("tide")
    # 非法音色回退到配置的默认音色
    assert "voice_id=stella" in voice_service.tts_websocket_url("unknown")
    assert voice_service.resolve_stream_voice("TIDE") == "stella"
    assert voice_service.resolve_stream_voice(None) == "stella"

    monkeypatch.setattr(get_settings(), "DEEPSEEK_BASE_URL", "http://127.0.0.1:9000/v1")
    assert voice_service.tts_websocket_url("stella").startswith(
        "ws://127.0.0.1:9000/v1/tools/tts?"
    )

    monkeypatch.setattr(
        get_settings(), "DEEPSEEK_VOICE_BASE_URL", "https://voice.example.com"
    )
    assert voice_service.tts_websocket_url("stella").startswith(
        "wss://voice.example.com/v1/tools/tts?"
    )


class _FakeAccount:
    def __init__(self, active: bool = True):
        self.is_active = active


class _FakeResult:
    def __init__(self, account):
        self.account = account

    def scalar_one_or_none(self):
        return self.account


class _FakeDb:
    def __init__(self, account):
        self.account = account

    async def execute(self, stmt):
        return _FakeResult(self.account)


class _FakeWebSocket:
    def __init__(self, incoming):
        self.incoming = asyncio.Queue()
        for item in incoming:
            self.incoming.put_nowait(item)
        self.accepted = False
        self.sent_bytes: list[bytes] = []
        self.sent_json: list[dict] = []
        self.close_code = None

    async def accept(self):
        self.accepted = True

    async def receive_json(self):
        return await self.incoming.get()

    async def send_bytes(self, data: bytes):
        self.sent_bytes.append(data)

    async def send_json(self, data):
        self.sent_json.append(data)

    async def close(self, code: int = 1000):
        self.close_code = code


class _FakeUpstream:
    """模拟 DeepSeek TTS WebSocket：收到 text 后下发音频，收到 finish_text 后下发 finish"""

    def __init__(self, audio_frames: list[bytes]):
        self.audio_frames = audio_frames
        self.sent: list[str] = []
        self.queue: asyncio.Queue = asyncio.Queue()
        self.closed = False
        self._audio_sent = False

    async def send(self, message: str):
        self.sent.append(message)
        data = json.loads(message)
        if data.get("event") == "text" and not self._audio_sent:
            self._audio_sent = True
            for frame in self.audio_frames:
                self.queue.put_nowait(frame)
        elif data.get("event") == "finish_text":
            self.queue.put_nowait(
                json.dumps({"event": "finish", "code": "success", "message": ""})
            )

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self.queue.get()
        if item is None:
            raise StopAsyncIteration
        return item

    async def close(self):
        self.closed = True


@pytest.mark.asyncio
async def test_tts_websocket_proxy_relays_text_audio_and_finish(
    voice_settings, monkeypatch
):
    frames = [b"\x01\x02\x03\x04", b"\x05\x06"]
    upstream = _FakeUpstream(frames)
    captured: dict = {}

    async def fake_connect(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return upstream

    monkeypatch.setattr(voice_router, "ws_connect", fake_connect)

    ws = _FakeWebSocket(
        [
            {"token": "test_token", "voice_id": "tide"},
            {"event": "text", "text": "你好"},
            {"event": "text", "text": "呀"},
            {"event": "finish_text"},
        ]
    )
    await voice_router.stream_tts_websocket(ws, db=_FakeDb(_FakeAccount()))

    assert ws.accepted is True
    assert captured["url"] == (
        "wss://api.deepseek.com/v1/tools/tts"
        "?voice_id=tide&format=pcm&filter_markdown=true"
    )
    assert captured["kwargs"]["additional_headers"] == {
        "Authorization": "Bearer test-key"
    }
    assert [json.loads(msg) for msg in upstream.sent] == [
        {"event": "text", "text": "你好"},
        {"event": "text", "text": "呀"},
        {"event": "finish_text"},
    ]
    assert ws.sent_bytes == frames
    assert ws.sent_json == [{"event": "finish", "code": "success", "message": ""}]
    assert upstream.closed is True
    assert ws.close_code == 1000


@pytest.mark.asyncio
async def test_tts_websocket_rejects_bad_token_and_disabled_voice(
    voice_settings, monkeypatch
):
    async def fail_connect(*args, **kwargs):
        raise AssertionError("不应连接上游")

    monkeypatch.setattr(voice_router, "ws_connect", fail_connect)

    ws = _FakeWebSocket([{"token": "bad-token"}])
    await voice_router.stream_tts_websocket(ws, db=_FakeDb(None))
    assert ws.sent_json[0]["event"] == "error"
    assert "认证" in ws.sent_json[0]["message"]
    assert ws.close_code == 4401

    monkeypatch.setattr(get_settings(), "VOICE_ENABLED", False)
    ws = _FakeWebSocket([{"token": "test_token"}])
    await voice_router.stream_tts_websocket(ws, db=_FakeDb(_FakeAccount()))
    assert ws.sent_json[0]["event"] == "error"
    assert "关闭" in ws.sent_json[0]["message"]
    assert ws.close_code == 1011
