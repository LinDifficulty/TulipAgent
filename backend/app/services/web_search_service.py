"""DeepSeek 联网搜索服务 — 封装官方 Search / Fetch API。

文档：https://api-docs.deepseek.com/zh-cn/guides/search/
- 搜索：POST {base}/v1/tools/search
- 读取网页：POST {base}/v1/tools/fetch

按官方计费规则，搜索只有在 HTTP 200 且 results 非空时才计费。
本模块负责参数校验、结果归一化、超时/限流重试和中文错误提示。
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx

from ..config import get_settings

logger = logging.getLogger(__name__)

SEARCH_PATH = "/v1/tools/search"
FETCH_PATH = "/v1/tools/fetch"

MAX_QUERY_CHARS = 128
MAX_COUNT = 50
MAX_URL_CHARS = 8192
# 官方建议重试 408 / 429 / 任意 5xx；5xx 的判断在 _post 里用 >=500 覆盖
RETRYABLE_STATUS = {408, 429}
MAX_ATTEMPTS = 3


class WebSearchError(Exception):
    """联网搜索失败；异常消息可直接展示给用户/模型。"""


@dataclass
class WebSearchResult:
    """单条搜索结果（字段与 DeepSeek Search API 对齐）"""

    title: str
    url: str
    snippet: str = ""
    summary: str = ""
    content: str = ""
    site_name: str = ""
    published_at: str = ""
    rerank_score: float = 0.0
    authority: int = -1


@dataclass
class WebPage:
    """Fetch API 返回的网页正文"""

    url: str
    title: str
    content: str


def is_configured() -> bool:
    """是否已配置 DeepSeek API Key（搜索与模型共用同一个 Key）"""
    return bool((get_settings().DEEPSEEK_API_KEY or "").strip())


def _ensure_ready() -> None:
    settings = get_settings()
    if not settings.WEB_SEARCH_ENABLED:
        raise WebSearchError("联网搜索已在配置中关闭（WEB_SEARCH_ENABLED=false）")
    if not is_configured():
        raise WebSearchError(
            "联网搜索需要 DeepSeek API Key，请先在 .env 中配置 DEEPSEEK_API_KEY"
        )


def _base_url() -> str:
    """搜索 API 的根地址；允许单独覆盖，默认沿用 DEEPSEEK_BASE_URL。

    DEEPSEEK_BASE_URL 常见写法带或不带 /v1，这里统一去掉尾部 /v1 后再拼路径。
    """
    settings = get_settings()
    raw = (
        (settings.DEEPSEEK_SEARCH_BASE_URL or "").strip()
        or (settings.DEEPSEEK_BASE_URL or "").strip()
        or "https://api.deepseek.com"
    ).rstrip("/")
    if raw.endswith("/v1"):
        raw = raw[: -len("/v1")].rstrip("/")
    return raw or "https://api.deepseek.com"


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _as_int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return -1


def _error_detail(response: httpx.Response) -> str:
    """尽量从错误响应里取出可读信息"""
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


def _status_message(response: httpx.Response, is_fetch: bool = False) -> str:
    status = response.status_code
    detail = _error_detail(response)
    if status == 400:
        return f"联网搜索请求有误：{detail}" if detail else "联网搜索请求有误，请换个关键词再试"
    if status == 401:
        return "DeepSeek API Key 无效或已过期，请检查 DEEPSEEK_API_KEY"
    if status == 402:
        return "DeepSeek 账户余额不足，无法使用联网搜索"
    if status == 403:
        if is_fetch:
            return "网页读取被安全策略拒绝，请换一个链接试试"
        return "联网搜索请求被拒绝" + (f"：{detail}" if detail else "")
    if status == 404:
        if is_fetch:
            return "未能读取该网页内容：链接不可用、被站点拦截或没有可提取的正文"
        return (
            "联网搜索接口不可用（HTTP 404），"
            "请检查 DEEPSEEK_SEARCH_BASE_URL 或代理是否支持 /v1/tools/search"
        )
    if status == 429:
        return "联网搜索请求过于频繁，请稍后再试"
    if status >= 500:
        return "联网搜索服务暂时不可用，请稍后再试"
    return f"联网搜索失败（HTTP {status}）" + (f"：{detail}" if detail else "")


def _retry_delay(response: Optional[httpx.Response], attempt: int) -> float:
    """重试等待时间：优先遵守 Retry-After，否则线性退避（最长 5 秒）"""
    if response is not None:
        retry_after = (response.headers.get("retry-after") or "").strip()
        if retry_after.isdigit():
            return min(float(retry_after), 5.0)
    return min(0.8 * (attempt + 1), 5.0)


async def _post(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    """调用 DeepSeek Search / Fetch API，带超时与限流重试"""
    _ensure_ready()
    settings = get_settings()
    api_key = (settings.DEEPSEEK_API_KEY or "").strip()
    url = f"{_base_url()}{path}"
    timeout_seconds = max(5, int(settings.WEB_SEARCH_TIMEOUT or 25))
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    last_error = ""
    timeout = httpx.Timeout(timeout_seconds, connect=min(10.0, float(timeout_seconds)))
    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(MAX_ATTEMPTS):
            response: Optional[httpx.Response] = None
            try:
                response = await client.post(url, json=payload, headers=headers)
            except httpx.TimeoutException:
                last_error = "联网搜索超时，请稍后再试"
                logger.warning("DeepSeek web API timeout (attempt %s)", attempt + 1)
            except httpx.HTTPError as exc:
                last_error = "联网搜索网络异常，请稍后再试"
                logger.warning("DeepSeek web API network error: %s", exc)
            else:
                if response.status_code == 200:
                    try:
                        data = response.json()
                    except ValueError as exc:
                        raise WebSearchError("联网搜索返回了无法解析的内容") from exc
                    if not isinstance(data, dict):
                        raise WebSearchError("联网搜索返回了无法解析的内容")
                    return data

                message = _status_message(response, is_fetch=path == FETCH_PATH)
                retryable = (
                    response.status_code in RETRYABLE_STATUS or response.status_code >= 500
                )
                if not retryable:
                    raise WebSearchError(message)
                last_error = message
                logger.warning(
                    "DeepSeek web API HTTP %s (attempt %s): %s",
                    response.status_code,
                    attempt + 1,
                    message,
                )

            if attempt < MAX_ATTEMPTS - 1:
                await asyncio.sleep(_retry_delay(response, attempt))

    raise WebSearchError(last_error or "联网搜索失败，请稍后再试")


async def search_web(
    query: str,
    count: Optional[int] = None,
    *,
    ori_question: Optional[str] = None,
    need_content: bool = False,
) -> list[WebSearchResult]:
    """调用 DeepSeek 搜索 API。

    Args:
        query: 搜索关键词（1-128 字符，支持 site:/lang:/after: 等运算符）
        count: 返回条数（1-50，同时受 WEB_SEARCH_MAX_COUNT 限制）；
            不传时使用 WEB_SEARCH_DEFAULT_COUNT
        ori_question: 用户原问题（≤128 字符），帮助搜索引擎理解意图
        need_content: 是否同时抓取网页正文（默认 false，只返回摘要）

    Returns:
        归一化后的搜索结果列表；无结果时为空列表。
    """
    _ensure_ready()
    keyword = (query or "").strip()
    if not keyword:
        raise WebSearchError("搜索关键词不能为空")
    if len(keyword) > MAX_QUERY_CHARS:
        raise WebSearchError(
            f"搜索关键词过长（最多 {MAX_QUERY_CHARS} 个字符），请精简后再试"
        )

    settings = get_settings()
    configured_max = max(1, min(int(settings.WEB_SEARCH_MAX_COUNT or 20), MAX_COUNT))
    if count is None:
        count_int = int(settings.WEB_SEARCH_DEFAULT_COUNT or 8)
    else:
        try:
            count_int = int(count)
        except (TypeError, ValueError):
            count_int = int(settings.WEB_SEARCH_DEFAULT_COUNT or 8)
    count_int = max(1, min(count_int, configured_max))

    payload: dict[str, Any] = {
        "query": keyword,
        "count": count_int,
        "need_content": bool(need_content),
    }
    question = (ori_question or "").strip()
    if question and len(question) <= MAX_QUERY_CHARS:
        payload["ori_question"] = question

    data = await _post(SEARCH_PATH, payload)
    raw_results = data.get("results")
    if not isinstance(raw_results, list):
        return []

    results: list[WebSearchResult] = []
    seen_urls: set[str] = set()
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        result_url = str(item.get("url") or "").strip()
        if not result_url or result_url in seen_urls:
            continue
        seen_urls.add(result_url)
        results.append(
            WebSearchResult(
                title=str(item.get("title") or "").strip() or result_url,
                url=result_url,
                snippet=str(item.get("snippet") or "").strip(),
                summary=str(item.get("summary") or "").strip(),
                content=str(item.get("content") or "").strip(),
                site_name=str(item.get("site_name") or "").strip(),
                published_at=str(item.get("date") or "").strip(),
                rerank_score=_as_float(item.get("rerank_score")),
                authority=_as_int(item.get("authority")),
            )
        )
    return results


def _validate_url(url: str) -> str:
    """校验 Fetch API 的目标地址（官方限制：≤8192 字符、http/https、无账号密码）"""
    target = (url or "").strip()
    if not target:
        raise WebSearchError("网页地址不能为空")
    if len(target) > MAX_URL_CHARS:
        raise WebSearchError(f"网页地址过长（最多 {MAX_URL_CHARS} 个字符）")
    try:
        parts = urlsplit(target)
        hostname = parts.hostname
    except ValueError as exc:
        raise WebSearchError("网页地址格式不正确") from exc
    if parts.scheme not in ("http", "https"):
        raise WebSearchError("只支持读取 http/https 网页地址")
    if not hostname:
        raise WebSearchError("网页地址缺少有效域名")
    if parts.username or parts.password:
        raise WebSearchError("网页地址不能包含用户名或密码")
    return target


async def fetch_page(url: str) -> WebPage:
    """调用 DeepSeek Fetch API 读取网页正文（Markdown）"""
    _ensure_ready()
    target = _validate_url(url)
    data = await _post(FETCH_PATH, {"url": target})
    return WebPage(
        url=target,
        title=str(data.get("title") or "").strip(),
        content=str(data.get("content") or "").strip(),
    )
