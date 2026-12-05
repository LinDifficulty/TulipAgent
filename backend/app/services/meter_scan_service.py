"""水电表照片识别服务

调用视觉模型从聊天附件照片中读取电表 / 凉水表 / 热水表读数。
只负责「看图读数」，不写数据库；是否记录、如何补全由 rental_tool 决定，
这样识别逻辑可以独立测试和替换。
"""
from __future__ import annotations

import asyncio
import math
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from ..models.chat_attachment import ChatAttachment
from .vision_utils import extract_json_object, request_image_json

# 读数类型与 MeterReading 字段一一对应
METER_LABELS = {
    "electricity": "电表",
    "cold_water": "凉水表",
    "hot_water": "热水表",
}
METER_UNITS = {
    "electricity": "度",
    "cold_water": "吨",
    "hot_water": "吨",
}
METER_TYPES = tuple(METER_LABELS)

# 兼容模型返回中文/英文别名的情况
_METER_TYPE_ALIASES = {
    "electricity": "electricity",
    "electric": "electricity",
    "kwh": "electricity",
    "电表": "electricity",
    "电": "electricity",
    "cold_water": "cold_water",
    "cold": "cold_water",
    "coldwater": "cold_water",
    "冷水表": "cold_water",
    "凉水表": "cold_water",
    "冷水": "cold_water",
    "凉水": "cold_water",
    "hot_water": "hot_water",
    "hot": "hot_water",
    "hotwater": "hot_water",
    "热水表": "hot_water",
    "热水": "hot_water",
}

# 低于该置信度的识别结果不自动入库
MIN_SAVE_CONFIDENCE = 0.5

METER_SCAN_PROMPT = """你是水电表读数识别助手。请从这张照片中找出所有水电表，读出当前累计读数。

识别要点：
1. 凉水表（冷水表）：表壳/表盘通常是蓝色，单位 m³。机械表黑色字轮是整数、红色字轮是小数；以黑色整数部分为准，红色小数清晰时可保留一位。
2. 热水表：表壳/表盘通常是红色，单位 m³，读法同凉水表。
3. 电表：外观与两个水表明显不同，通常是白色/灰色数字屏或转盘，单位 kWh，可能标有 220V、5(60)A 等。读取「总电量 / 正向有功总」，不要把余额、功率、电流、日期、时间、单价当成读数。
4. 一张照片里可能同时拍到多个表，请逐个识别；不要因为颜色看不清就随意归类。
5. 只输出你真正看清的数字。反光、模糊、数字滚动或只能看到部分位数时，把 value 设为 null，并降低 confidence。
6. 水表读数通常只取整数部分；电表读数按屏幕显示的完整数字读取。

只输出严格 JSON（不要 markdown 代码块，不要解释）：
{
  "meters": [
    {
      "type": "cold_water",
      "value": 123.4,
      "unit": "m³",
      "confidence": 0.9,
      "evidence": "蓝色表盘，黑色字轮显示 123，红色字轮显示 4"
    }
  ],
  "notes": "没有识别到表时的原因或其他说明"
}

type 只能是 electricity / cold_water / hot_water。没有识别到任何表时返回 {"meters": [], "notes": "..."}。"""


@dataclass
class MeterCandidate:
    """单张照片中识别到的一块表"""

    meter_type: str
    value: float
    confidence: float
    evidence: str = ""
    attachment_id: int | None = None
    filename: str = ""


@dataclass
class AttachmentScan:
    """单张照片的识别结果"""

    attachment_id: int
    filename: str
    meters: list[MeterCandidate] = field(default_factory=list)
    note: str = ""
    error: str | None = None


_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _to_float(value: Any) -> Optional[float]:
    """把模型返回的数值（可能是 "123.4 m³"）转成非负浮点数"""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        result = float(value)
    elif isinstance(value, str):
        cleaned = value.strip().replace(",", "").replace("，", "")
        match = _NUMBER_RE.search(cleaned)
        if not match:
            return None
        result = float(match.group(0))
    else:
        return None

    if not math.isfinite(result) or result < 0:
        return None
    return result


def _normalize_confidence(value: Any) -> Optional[float]:
    """置信度归一化到 0~1，兼容 90 这种百分比写法；无效返回 None"""
    result = _to_float(value)
    if result is None:
        return None
    if result > 1.0:
        result = result / 100.0 if result <= 100.0 else 1.0
    return max(0.0, min(1.0, result))


def parse_meter_scan_payload(
    payload: dict,
    *,
    attachment_id: int | None = None,
    filename: str = "",
) -> tuple[list[MeterCandidate], str]:
    """解析视觉模型返回的 JSON，过滤非法类型/读数"""
    if not isinstance(payload, dict):
        return [], ""

    meters_raw = payload.get("meters")
    candidates: list[MeterCandidate] = []
    if isinstance(meters_raw, list):
        for item in meters_raw:
            if not isinstance(item, dict):
                continue
            raw_type = str(item.get("type") or "").strip().lower()
            meter_type = _METER_TYPE_ALIASES.get(raw_type)
            if meter_type is None:
                continue
            value = _to_float(item.get("value"))
            if value is None:
                continue
            confidence = _normalize_confidence(item.get("confidence"))
            if confidence is None:
                # 模型没给置信度时按中等可信处理，仍会被上限/单调性校验兜底
                confidence = 0.6
            evidence = str(item.get("evidence") or "").strip()[:200]
            candidates.append(
                MeterCandidate(
                    meter_type=meter_type,
                    value=round(value, 2),
                    confidence=confidence,
                    evidence=evidence,
                    attachment_id=attachment_id,
                    filename=filename,
                )
            )

    note = str(payload.get("notes") or "").strip()[:300]
    return candidates, note


async def scan_attachment(att: ChatAttachment) -> AttachmentScan:
    """识别单张照片；任何失败都折叠成 error 字段，不向上抛异常"""
    attachment_id = int(getattr(att, "id", 0) or 0)
    filename = getattr(att, "filename", None) or "照片"

    kind = (getattr(att, "kind", None) or "").strip().lower()
    mime = (getattr(att, "mime_type", None) or "").strip().lower()
    if kind and kind != "image" and not mime.startswith("image/"):
        return AttachmentScan(
            attachment_id=attachment_id,
            filename=filename,
            error="不是图片附件",
        )

    result = await request_image_json(att, METER_SCAN_PROMPT)
    if result.error:
        return AttachmentScan(
            attachment_id=attachment_id,
            filename=filename,
            error=result.error,
            note=(result.raw_text or "")[:200],
        )

    meters, note = parse_meter_scan_payload(
        result.payload or {}, attachment_id=attachment_id, filename=filename
    )
    return AttachmentScan(
        attachment_id=attachment_id,
        filename=filename,
        meters=meters,
        note=note,
    )


async def scan_meter_images(attachments: list[ChatAttachment]) -> list[AttachmentScan]:
    """并发识别多张照片，返回顺序与输入一致"""
    if not attachments:
        return []

    results = await asyncio.gather(
        *(scan_attachment(att) for att in attachments),
        return_exceptions=True,
    )

    scans: list[AttachmentScan] = []
    for att, result in zip(attachments, results):
        if isinstance(result, BaseException):
            scans.append(
                AttachmentScan(
                    attachment_id=int(getattr(att, "id", 0) or 0),
                    filename=getattr(att, "filename", None) or "照片",
                    error="识图失败，请稍后重试",
                )
            )
        else:
            scans.append(result)
    return scans
