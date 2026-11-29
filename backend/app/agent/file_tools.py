"""文件编辑工具 — 读取、编辑、创建聊天附件文件。

工具只操作当前账号上传的附件（按 id 校验归属），编辑结果始终另存为新文件，
不会覆盖原附件；生成的文件通过 /files 静态目录下载。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Literal, Optional

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ..services.file_edit_service import (
    FileEditError,
    create_file,
    describe_attachment,
    edit_attachment,
    list_recent_attachments,
    load_attachment,
    read_attachment_text,
)
from .context import current_account_id, current_generated_files

logger = logging.getLogger(__name__)


class FileToolInput(BaseModel):
    """file_tool 参数"""

    action: Literal["list", "read", "edit", "create"] = Field(
        description=(
            "list=列出最近上传的附件；read=读取附件文本；"
            "edit=编辑附件并另存新文件；create=新建文件"
        )
    )
    attachment_id: Optional[int] = Field(
        default=None, description="附件 id（list/read/edit 使用，见消息里的【附件清单】）"
    )
    old_text: Optional[str] = Field(
        default=None,
        description="要替换的原文（edit 使用）；必须与文件中的文本完全一致，包括空格和换行",
    )
    new_text: Optional[str] = Field(
        default=None, description="替换后的文本（edit 使用）；删除内容时传空字符串"
    )
    replace_all: bool = Field(
        default=True, description="是否替换全部匹配；false 表示只替换第一处"
    )
    content: Optional[str] = Field(
        default=None,
        description=(
            "edit 文本文件时表示整篇新内容（此时 old_text 留空）；"
            "create 时表示文件内容"
        ),
    )
    filename: Optional[str] = Field(
        default=None,
        description=(
            "create 的文件名，必须带扩展名；edit 时作为另存文件名，"
            "不传则自动生成「原名_已修改.扩展名」"
        ),
    )
    sheet: Optional[str] = Field(
        default=None, description="Excel 工作表名（修改单元格时使用）"
    )
    cell: Optional[str] = Field(
        default=None, description="Excel 单元格地址，如 B2（修改单元格时使用）"
    )
    value: Optional[str] = Field(
        default=None, description="Excel 单元格的新值（修改单元格时使用）"
    )
    max_chars: int = Field(
        default=8000, description="read 最多返回的字符数（500-20000）"
    )


def _account_id() -> int:
    raw = current_account_id.get()
    if not raw:
        raise FileEditError("无法确定当前用户，文件操作已取消")
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise FileEditError("当前用户信息异常，文件操作已取消") from exc


def _record_generated(result: dict) -> None:
    """把生成的文件记录到本轮上下文，供回复末尾自动补下载链接。"""
    files = current_generated_files.get()
    if files is None:
        return
    entry = {
        key: result.get(key)
        for key in ("filename", "url", "size", "mime_type")
    }
    if entry not in files:
        files.append(entry)


def _success_message(result: dict, *, action: str, cell_label: str | None = None) -> str:
    lines = [
        f"✅ 已{'创建' if action == 'create' else '生成'}新文件：{result['filename']}",
        f"下载链接：[{result['filename']}]({result['url']})",
    ]
    if action == "edit":
        lines.append(f"原文件「{result['source_filename']}」保持不变。")
        if cell_label:
            lines.append(f"已更新单元格 {cell_label}。")
        elif result.get("whole_rewrite"):
            lines.append("已按新内容整篇重写。")
        elif result.get("replacements"):
            lines.append(f"共替换 {result['replacements']} 处。")
    lines.append("（回复主人时请把上面的下载链接原样带上，方便直接下载。）")
    return "\n".join(lines)


@tool("file_tool", args_schema=FileToolInput)
async def file_tool(
    action: str,
    attachment_id: Optional[int] = None,
    old_text: Optional[str] = None,
    new_text: Optional[str] = None,
    replace_all: bool = True,
    content: Optional[str] = None,
    filename: Optional[str] = None,
    sheet: Optional[str] = None,
    cell: Optional[str] = None,
    value: Optional[str] = None,
    max_chars: int = 8000,
) -> str:
    """读取、编辑或创建聊天里收到的文件。

    使用流程：
    1. 用户消息里的【附件清单】会列出附件 id；不确定时先用 action="list" 查最近附件。
    2. 修改前建议先用 action="read" 确认原文（尤其空格、换行、标点）。
    3. 修改附件用 action="edit"，提供 attachment_id + old_text + new_text；
       文本/代码文件也可以用 content 整篇重写（此时 old_text 留空）。
    4. 新建文件用 action="create"，提供 filename（必须带扩展名）+ content。
    5. edit/create 都会生成新文件并返回下载链接，不覆盖原附件；
       回复用户时必须带上该下载链接。

    支持格式：.txt/.md/.csv/.json/.py/.js/.ts 等文本与代码文件、.docx、.xlsx、.pptx。
    Excel 单元格修改：sheet + cell + value（如 Sheet1、B2）。
    创建文件的内容写法：
    - .docx：支持 "# 一级标题"、"## 二级标题"、"- 列表项"，其余行按正文段落；
    - .xlsx：content 按 CSV/TSV 解析（首行通常是表头）；
    - .pptx：用 "# 页标题" 分页，"- " 开头写要点。
    暂不支持：PDF 正文编辑、图片编辑。复杂 Word/PPT 排版在替换文字后可能被简化。
    """
    try:
        account_id = _account_id()

        if action == "list":
            attachments = await list_recent_attachments(account_id, 20)
            if not attachments:
                return "当前账号还没有上传过文件。"
            lines = ["最近上传的附件（可以用 id 读取或编辑）："]
            lines.extend(describe_attachment(att) for att in attachments)
            return "\n".join(lines)

        if action == "read":
            if attachment_id is None:
                return "❌ 请提供 attachment_id（附件 id 见消息里的【附件清单】）"
            att = await load_attachment(attachment_id, account_id)
            text = await asyncio.to_thread(
                read_attachment_text, att, max_chars
            )
            return f"【{att.filename}｜id={att.id}】\n{text}"

        if action == "edit":
            if attachment_id is None:
                return "❌ 请提供 attachment_id（附件 id 见消息里的【附件清单】）"
            att = await load_attachment(attachment_id, account_id)
            result = await asyncio.to_thread(
                edit_attachment,
                att,
                old_text=old_text,
                new_text=new_text,
                replace_all=replace_all,
                content=content,
                sheet=sheet,
                cell=cell,
                value=value,
                output_name=filename,
            )
            _record_generated(result)
            cell_label = f"{sheet}!{cell}" if sheet and cell else None
            return _success_message(
                result, action="edit", cell_label=cell_label
            )

        if action == "create":
            if not filename:
                return "❌ 请提供 filename（例如 周报.docx、数据.xlsx、提纲.md）"
            if content is None:
                return "❌ 请提供 content 作为文件内容"
            result = await asyncio.to_thread(create_file, filename, content)
            _record_generated(result)
            return _success_message(result, action="create")

        return "❌ 未知操作，可选 list/read/edit/create"

    except FileEditError as exc:
        return f"❌ {exc}"
    except Exception:
        logger.exception("file_tool failed (action=%s)", action)
        return "❌ 文件操作失败，请稍后重试；如果文件较大或格式复杂，可以换一种方式再试"
