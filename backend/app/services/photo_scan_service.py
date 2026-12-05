"""通用拍照录入 — 按领域 JSON 结构从照片中提取信息。

每个领域只需要提供一段 JSON 结构说明和补充规则；读图、调模型、JSON 解析
和跨图片合并都在这里完成。写入数据库仍由各领域工具负责。
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from ..models.chat_attachment import ChatAttachment
from .vision_utils import request_image_json

MAX_SCAN_IMAGES = 100
# 并发识别上限：九宫格/拼图拆出几十张图时，分批调用视觉模型，
# 避免一次性发出几十个请求被限流或拖垮接口
MAX_SCAN_CONCURRENCY = 5

SHANGHAI_TZ = timezone(timedelta(hours=8))


# ==================== 各领域 JSON 结构 ====================

PACKAGE_PHOTO_SCHEMA = """{
  "packages": [
    {
      "tracking_number": "快递运单号（去掉空格和连字符）",
      "item_name": "物品名称；看不清或没有填 null",
      "phone": "收件人手机号（仅当清晰可见，否则 null）",
      "carrier": "快递公司，如 顺丰/中通/圆通/韵达/京东/邮政，看不清填 null"
    }
  ]
}"""

PACKAGE_PHOTO_RULES = """- 快递面单上通常标有“运单号 / 快递单号 / 单号”，条形码上方或下方的长串数字通常就是运单号。
- 不要把订单号、手机号、取件码、条形码编号误当运单号。
- 一张照片里可能有多张面单，请分别提取。"""

TODO_PHOTO_SCHEMA = """{
  "todos": [
    {
      "title": "事项标题（简短，动词开头）",
      "description": "补充说明或原文细节，没有填 null",
      "due_date": "YYYY-MM-DD 或 null",
      "priority": "low | medium | high 或 null"
    }
  ]
}"""

TODO_PHOTO_RULES = """- 图片可能是手写清单、便签、聊天截图或任务列表，请逐条提取。
- 标题保持简短；数量、时间、地点等细节放到 description。
- 只有图片明确写了截止日期或优先级时才填对应字段。"""

SHOPPING_PHOTO_SCHEMA = """{
  "items": [
    {
      "name": "物品名称",
      "notes": "数量/规格/品牌/口味等，没有填 null",
      "category": "online | offline 或 null"
    }
  ]
}"""

SHOPPING_PHOTO_RULES = """- 图片可能是购物清单、冰箱便签、商品包装、购物车截图或聊天记录。
- 只提取需要购买的东西；已经买完或被划掉的项目不要提取。
- 图片是商品照片时提取商品名；包装上的规格、口味、数量写入 notes。
- 网购/外卖平台截图归为 online，其余归为 offline。"""

EVENT_PHOTO_SCHEMA = """{
  "events": [
    {
      "title": "事件标题",
      "date": "YYYY-MM-DD（图片上必须能确定日期，否则 null）",
      "start_time": "HH:MM 或 null",
      "end_time": "HH:MM 或 null",
      "all_day": true 或 false,
      "location": "地点，没有填 null",
      "description": "票号、座位、备注等其他信息，没有填 null"
    }
  ]
}"""

EVENT_PHOTO_RULES = """- 图片可能是门票、邀请函、预约单、课程表、考试通知或聊天截图。
- 如果图片只有“星期几”而没有具体日期，date 填 null，不要猜。
- 只有日期没有时间时 all_day=true；有时间时 all_day=false。
- 地点、座位、票号等细节放进 description。"""

WORK_LOG_PHOTO_SCHEMA = """{
  "entries": [
    {"content": "一条完成的工作内容"}
  ]
}"""

WORK_LOG_PHOTO_RULES = """- 图片可能是白板、会议记录、工作聊天截图、日报或周报。
- 按工作项分条提取，每条保留关键结果、数字和结论；不要把闲聊、表情、与工作无关的内容写进去。
- 如果图片是一整段总结，可以拆成 2-5 条要点。"""

TASK_PHOTO_SCHEMA = """{
  "tasks": [
    {
      "content": "任务内容",
      "start_date": "YYYY-MM-DD 或 null",
      "end_date": "YYYY-MM-DD 或 null",
      "priority": "low | medium | high 或 null"
    }
  ]
}"""

TASK_PHOTO_RULES = """- 图片可能是任务看板、工单、排期表、项目计划或聊天里的任务安排。
- 一张图片里有多个任务时逐条提取；每个任务只保留一个可执行的内容描述。
- 没有明确日期时 start_date/end_date 填 null（工具会默认使用今天）。"""

DISH_PHOTO_SCHEMA = """{
  "dish": {
    "name": "菜名；完全看不出时填 null",
    "category": "meat | veg | soup | cold | staple | dessert | drink | other",
    "description": "菜品介绍或口味特点，没有填 null",
    "ingredients": "食材，格式：名称:数量，多项用逗号分隔；看不清填 null",
    "tags": "标签，逗号分隔（如 下饭,微辣）；没有填 null"
  }
}"""

DISH_PHOTO_RULES = """- 图片可能是一道菜的照片、菜单截图、手写菜谱或外卖订单。
- 只提取图片里最主要的一道菜；如果完全看不出菜名，name 填 null。
- 食材只写图片或菜谱里明确出现的，不要凭菜名编造。
- category 按菜品类型判断：肉菜 meat、素菜 veg、汤羹 soup、凉菜 cold、主食 staple、甜点 dessert、饮品 drink、其他 other。"""

ANNIVERSARY_PHOTO_SCHEMA = """{
  "anniversaries": [
    {
      "title": "纪念日/生日/节日名称",
      "date": "YYYY-MM-DD（只提取公历日期；农历日期填 null）",
      "repeat_rule": "yearly | monthly | none 或 null",
      "description": "图片上的其他信息，没有填 null"
    }
  ]
}"""

ANNIVERSARY_PHOTO_RULES = """- 图片可能是生日邀请、纪念日卡片、日历截图或证件。
- 只有公历日期明确可见时才填 date；如果写的是“农历/阴历”，或只有月日无法确定年份，date 填 null，并把原文日期写进 description。
- 生日、结婚纪念日等通常 repeat_rule=yearly；一次性事件用 none。"""


# ==================== 批量识别 ====================

@dataclass
class PhotoScanBatch:
    """多张照片的合并识别结果"""

    records: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def build_photo_prompt(schema: str, rules: str = "") -> str:
    """生成通用拍照录入提示词（自动带上今天日期）"""
    today = datetime.now(SHANGHAI_TZ).strftime("%Y年%m月%d日")
    rules_block = f"\n补充规则：\n{rules}\n" if rules else ""
    return f"""你是一个信息录入助手，请从照片中提取结构化信息。

总规则：
1. 只提取照片中真实可见的信息；看不清、没有或不确定的字段填 null，不要猜测、不要编造。
2. 日期用 YYYY-MM-DD，时间用 HH:MM。图片只有月日时，结合今天日期（{today}）推断年份；如果该日期已过去超过 6 个月，视为明年。
3. 图片里可能有多条信息，请全部提取，分条列出。
4. 保留原文中的数量、规格、地点、备注等细节。
5. 如果图片内容和目标类型不符（例如给购物清单工具发了一张快递单），不要硬凑，返回空列表（`dish` 结构返回 null）。
6. 只输出严格 JSON（不要 markdown 代码块，不要解释）。

输出结构：
{schema}
{rules_block}"""


async def scan_photo_records(
    attachments: list[ChatAttachment],
    *,
    schema: str,
    rules: str = "",
    records_key: str,
) -> PhotoScanBatch:
    """并发识别多张照片，合并 records_key 下的记录。

    每条记录会附带 `_attachment_id` / `_filename` / `_url` 元数据，
    方便菜单等需要复用照片的业务使用。
    """
    images = list(attachments or [])[:MAX_SCAN_IMAGES]
    if not images:
        return PhotoScanBatch()

    prompt = build_photo_prompt(schema, rules)
    semaphore = asyncio.Semaphore(MAX_SCAN_CONCURRENCY)

    async def scan_one(att: ChatAttachment):
        async with semaphore:
            return await request_image_json(att, prompt)

    results = await asyncio.gather(
        *(scan_one(att) for att in images),
        return_exceptions=True,
    )

    batch = PhotoScanBatch()
    for att, result in zip(images, results):
        filename = getattr(att, "filename", None) or "照片"
        if isinstance(result, BaseException):
            batch.errors.append(f"照片「{filename}」未能识别：识图失败，请稍后重试")
            continue
        if result.error:
            batch.errors.append(f"照片「{filename}」未能识别：{result.error}")
            continue

        raw = (result.payload or {}).get(records_key)
        if isinstance(raw, dict):
            raw = [raw]
        if not isinstance(raw, list):
            continue

        for item in raw:
            if not isinstance(item, dict):
                continue
            batch.records.append(
                {
                    **item,
                    "_attachment_id": getattr(att, "id", None),
                    "_filename": filename,
                    "_url": getattr(att, "url", None),
                }
            )

    return batch
