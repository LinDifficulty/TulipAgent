"""图片处理工具 — 拆分九宫格/拼图、裁剪聊天图片。

生成结果会：
1. 另存到 FILES_DIR/chat/generated/<uuid>/ 下（不覆盖原图）；
2. 登记为新的聊天附件（返回附件 id），可以直接喂给各领域的 scan 拍照录入；
3. 记入本轮生成文件列表，模型漏掉链接时由聊天路由自动补上。
"""
from __future__ import annotations

import logging
from typing import Literal, Optional

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ..database import async_session_factory
from ..models.chat_attachment import ChatAttachment
from ..services.file_edit_service import FileEditError, load_attachment
from ..services.image_edit_service import (
    MAX_AUTO_REGIONS,
    ImageEditError,
    auto_split_image,
    crop_image,
    image_info,
    split_image,
    trim_image,
)
from .context import (
    current_account_id,
    current_attachment_ids,
    current_generated_files,
)

logger = logging.getLogger(__name__)


class ImageToolInput(BaseModel):
    """image_tool 参数。action: split 固定网格拆分 / auto 自动识别画面 / trim 去留白 / crop 裁剪 / info 查看尺寸"""

    action: Literal["split", "auto", "trim", "crop", "info"] = Field(
        description=(
            "split=按固定网格拆（九宫格 3×3）；auto=自动识别拼图/留白里的每个画面并逐块裁出"
            "（不规则拼图、4×4、9×9 等密集宫格、截图卡片都用它，不需要知道行列数）；"
            "trim=自动去掉四周纯色留白；crop=裁剪任意区域；info=查看图片宽高"
        )
    )
    attachment_id: Optional[int] = Field(
        None,
        description="要处理的聊天图片附件 id（见消息里的【附件清单】）；不传时使用本条消息里唯一的一张图片",
    )
    rows: int = Field(3, description="split 的行数（1-10，默认 3）")
    cols: int = Field(3, description="split 的列数（1-10，默认 3）")
    max_regions: int = Field(
        MAX_AUTO_REGIONS,
        description=f"auto 最多返回几张画面（1-{MAX_AUTO_REGIONS}，默认 {MAX_AUTO_REGIONS}）",
    )
    unit: Literal["percent", "pixel"] = Field(
        "percent",
        description="crop 的坐标单位：percent=0-100 百分比；pixel=像素坐标（可先用 info 查宽高）",
    )
    left: float = Field(0, description="crop 的左边界（percent 时 0-100；pixel 时为像素）")
    top: float = Field(0, description="crop 的上边界")
    right: float = Field(
        100, description="crop 的右边界（unit=percent 时为 100；unit=pixel 时填图片宽度）"
    )
    bottom: float = Field(
        100, description="crop 的下边界（unit=percent 时为 100；unit=pixel 时填图片高度）"
    )


def _account_id() -> int:
    raw = current_account_id.get()
    if not raw:
        raise ImageEditError("无法确定当前用户，图片处理已取消")
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ImageEditError("当前用户信息异常，图片处理已取消") from exc


def _resolve_attachment_id(raw: Optional[int]) -> int:
    """优先使用显式附件 id；没传时取本条消息里唯一的一张图片。"""
    if raw is not None:
        try:
            return int(raw)
        except (TypeError, ValueError) as exc:
            raise ImageEditError("attachment_id 必须是数字") from exc

    ids = list(current_attachment_ids.get() or ())
    if not ids:
        raise ImageEditError("没有找到可处理的图片，请先上传照片")
    if len(ids) > 1:
        raise ImageEditError("本条消息有多张图片，请用 attachment_id 指定要处理的那一张")
    return ids[0]


def _is_image(att: ChatAttachment) -> bool:
    kind = (att.kind or "").strip().lower()
    if kind:
        return kind == "image"
    return (att.mime_type or "").strip().lower().startswith("image/")


def _human_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _record_generated(result: dict) -> None:
    """记入本轮生成文件列表，供回复末尾自动补链接。"""
    files = current_generated_files.get()
    if files is None:
        return
    entry = {
        key: result.get(key) for key in ("filename", "url", "size", "mime_type")
    }
    if entry not in files:
        files.append(entry)


async def _register_generated(
    account_id: int, results: list[dict]
) -> list[dict]:
    """把生成图片登记为新的聊天附件，返回带附件 id 的记录。"""
    records: list[dict] = []
    async with async_session_factory() as session:
        for item in results:
            row = ChatAttachment(
                account_id=account_id,
                filename=item["filename"],
                stored_name=item["stored_name"],
                url=item["url"],
                mime_type=item["mime_type"],
                size=int(item.get("size") or 0),
                kind="image",
            )
            session.add(row)
            await session.flush()
            records.append({**item, "id": row.id})
        await session.commit()
    return records


def _split_message(
    att: ChatAttachment, rows: int, cols: int, records: list[dict]
) -> str:
    filename = att.filename or "图片"
    lines = [
        f"✂️ 已把「{filename}」拆成 {rows}×{cols} 共 {len(records)} 张图片，"
        "并保存为新的聊天附件："
    ]
    if len(records) <= 12:
        for index, item in enumerate(records, start=1):
            lines.append(
                f"{index}. ![图片{index}]({item['url']}) "
                f"— 附件 id={item['id']}，{item['filename']}"
                f"（{_human_size(int(item.get('size') or 0))}）"
            )
        lines.append(
            "需要把其中某几张继续录入时，把这些附件 id 用 attachment_ids 传给对应领域的 scan。"
        )
        lines.append(
            "拆分图的内容以原图为准，不要凭空猜测或描述每张图里是什么。"
            "回复主人时请保留上面的图片和附件 id。"
        )
        return "\n".join(lines)

    ids = ",".join(str(item["id"]) for item in records)
    lines.append("画面太多，这里不逐张展开；附件 id 列表如下：")
    lines.append(ids)
    lines.append(
        "需要录入时把这一整串 id 作为 attachment_ids 传给对应领域的 scan；"
        "回复主人时只说明数量和已保存，不必逐张罗列图片。"
    )
    return "\n".join(lines)


def _auto_message(att: ChatAttachment, records: list[dict]) -> str:
    filename = att.filename or "图片"
    lines = [
        f"✂️ 已自动识别「{filename}」里的 {len(records)} 个画面，"
        "并逐块裁好、保存为新的聊天附件："
    ]
    if len(records) <= 12:
        for index, item in enumerate(records, start=1):
            region = item.get("region") or {}
            size = f"{region.get('width', '?')}×{region.get('height', '?')}"
            lines.append(
                f"{index}. ![图片{index}]({item['url']}) — 附件 id={item['id']}，"
                f"{item['filename']}（{size}）"
            )
        lines.append(
            "需要把其中某几张继续录入时，把这些附件 id 用 attachment_ids 传给对应领域的 scan"
            "（可以整批传，工具会逐张识别）。如果少裁或多裁了，可以用 crop（unit=pixel，先 info 看宽高）按坐标补裁。"
        )
        lines.append(
            "裁切区域以自动识别结果为准，不要凭空猜测或描述每张图里是什么。"
            "回复主人时请保留上面的图片和附件 id。"
        )
        return "\n".join(lines)

    ids = ",".join(str(item["id"]) for item in records)
    lines.append("画面太多，这里不逐张展开；附件 id 列表如下：")
    lines.append(ids)
    lines.append(
        "需要录入时把这一整串 id 作为 attachment_ids 传给对应领域的 scan"
        "（例如 menu_tool(action=\"scan\", attachment_ids=上面的整串 id)）。"
        "回复主人时只说明数量和已保存，不必逐张罗列图片或 id；"
        "如果少裁或多裁了，可以用 crop（unit=pixel，先 info 看宽高）按坐标补裁。"
    )
    return "\n".join(lines)


@tool("image_tool", args_schema=ImageToolInput)
async def image_tool(
    action: str,
    attachment_id: Optional[int] = None,
    rows: int = 3,
    cols: int = 3,
    max_regions: int = MAX_AUTO_REGIONS,
    unit: str = "percent",
    left: float = 0,
    top: float = 0,
    right: float = 100,
    bottom: float = 100,
) -> str:
    """图片处理（不影响原图，结果另存为新图片并登记为新的聊天附件）。
    action 可选值：
    split（按 rows×cols 固定网格拆分，九宫格用 3×3；知道行列数时用这个）
    auto（自动识别拼图/带留白照片里的每个画面并逐块裁出；不规则拼图、4×4/9×9 密集宫格、截图卡片用它，无需行列数）
    trim（自动去掉图片四周的纯色留白，只保留内容区域）
    crop（裁剪任意区域：unit=percent 用 0-100 百分比；unit=pixel 用像素坐标，可先 info 查宽高）
    info（查看图片宽高、格式和大小）
    拆分/裁剪生成的图片会返回新的附件 id，可以继续用各领域的 scan 录入。
    """
    try:
        account_id = _account_id()
        att = await load_attachment(
            _resolve_attachment_id(attachment_id), account_id
        )
        if not _is_image(att):
            return "❌ 这不是图片附件，image_tool 只能处理 JPG / PNG / WebP 等图片"

        if action == "info":
            info = image_info(att)
            filename = att.filename or "图片"
            return (
                f"🖼️「{filename}」：宽 {info['width']} × 高 {info['height']}，"
                f"格式 {info['format'] or '未知'}，大小 {_human_size(info['size'])}。"
            )

        if action == "split":
            results = split_image(att, rows=rows, cols=cols)
            records = await _register_generated(account_id, results)
            for record in records:
                _record_generated(record)
            return _split_message(att, rows, cols, records)

        if action == "auto":
            results = auto_split_image(att, max_regions=max_regions)
            records = await _register_generated(account_id, results)
            for record in records:
                _record_generated(record)
            return _auto_message(att, records)

        if action == "trim":
            result = trim_image(att)
            records = await _register_generated(account_id, [result])
            _record_generated(records[0])
            item = records[0]
            region = item.get("region") or {}
            size = f"{region.get('width', '?')}×{region.get('height', '?')}"
            filename = att.filename or "图片"
            return (
                f"✂️ 已去掉「{filename}」四周的纯色留白：\n"
                f"![{item['filename']}]({item['url']}) — 附件 id={item['id']}，"
                f"{item['filename']}（{size}）\n"
                "需要继续录入时，把这个附件 id 用 attachment_ids 传给对应领域的 scan。"
            )

        if action == "crop":
            result = crop_image(
                att,
                left=left,
                top=top,
                right=right,
                bottom=bottom,
                unit=unit,
            )
            records = await _register_generated(account_id, [result])
            _record_generated(records[0])
            filename = att.filename or "图片"
            item = records[0]
            return (
                f"✂️ 已裁剪「{filename}」并保存为新图片：\n"
                f"![{item['filename']}]({item['url']}) — 附件 id={item['id']}，"
                f"{item['filename']}（{_human_size(int(item.get('size') or 0))}）\n"
                "需要继续录入时，把这个附件 id 用 attachment_ids 传给对应领域的 scan。"
            )

        return f"❌ 未知操作: {action}，可选: split/auto/trim/crop/info"
    except (ImageEditError, FileEditError) as exc:
        return f"❌ {exc}"
    except Exception:  # noqa: BLE001 - 工具异常转成中文提示，避免中断整轮对话
        logger.exception("image_tool failed")
        return "❌ 图片处理失败，请稍后重试"
