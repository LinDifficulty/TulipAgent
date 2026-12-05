"""视觉识别公共工具 — 读图、调用视觉模型、从回复中提取 JSON。

各领域（水电表、快递面单、待办清单、购物清单、日程票据、工作记录、任务、
菜品、纪念日）共用这一层，只需要提供自己的提示词和 JSON 结构。
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Optional

from langchain_core.messages import HumanMessage

from ..agent.llm_factory import get_llm, get_vision_llm, main_model_supports_vision
from ..agent.message_utils import content_to_text
from .chat_files import image_data_url

logger = logging.getLogger(__name__)

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)


def extract_json_object(text: str) -> Optional[dict]:
    """从模型回复中提取 JSON 对象，兼容代码块与前后说明文字"""
    if not text:
        return None

    candidates: list[str] = []
    fenced = _FENCED_JSON_RE.search(text)
    if fenced:
        candidates.append(fenced.group(1))
    candidates.append(text)

    for candidate in candidates:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start == -1 or end <= start:
            continue
        try:
            payload = json.loads(candidate[start : end + 1])
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(payload, dict):
            return payload
    return None


def get_scan_llm():
    """优先用独立视觉模型；没有配置时退回支持视觉的主模型"""
    llm = get_vision_llm()
    if llm is None and main_model_supports_vision():
        llm = get_llm()
    return llm


@dataclass
class ImageJsonResult:
    """单张图片的 JSON 识别结果"""

    payload: Optional[dict] = None
    raw_text: str = ""
    error: Optional[str] = None


async def request_image_json(att, prompt: str) -> ImageJsonResult:
    """把一张附件图片和提示词发给视觉模型，返回解析后的 JSON。

    任何失败都折叠成 error 字段，不向上抛异常，便于批量识别时逐张降级。
    """
    filename = getattr(att, "filename", None) or "照片"

    data_url = await image_data_url(att)
    if not data_url:
        return ImageJsonResult(error="图片无法读取或超过 5MB")

    llm = get_scan_llm()
    if llm is None:
        return ImageJsonResult(error="未配置可用的识图模型")

    try:
        message = HumanMessage(
            content=[
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]
        )
        response = await llm.ainvoke([message])
        text = content_to_text(getattr(response, "content", None)).strip()
        payload = extract_json_object(text)
        if payload is None:
            logger.warning(
                "Vision scan returned non-JSON for %s: %s", filename, text[:200]
            )
            return ImageJsonResult(
                raw_text=text,
                error="没有返回可解析的识别结果",
            )
        return ImageJsonResult(payload=payload, raw_text=text)
    except Exception:
        logger.warning("Vision scan failed for %s", filename, exc_info=True)
        return ImageJsonResult(error="识图失败，请稍后重试")
