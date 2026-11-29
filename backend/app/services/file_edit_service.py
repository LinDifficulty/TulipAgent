"""聊天附件的文件编辑与生成服务。

只操作当前账号上传的聊天附件，绝不接受任意路径；编辑结果始终另存为新文件，
放在 FILES_DIR/chat/generated/<uuid>/<原文件名> 下，通过 /files 静态目录下载。
"""
from __future__ import annotations

import csv
import io
import logging
import mimetypes
import shutil
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import select

from ..config import get_settings
from ..database import async_session_factory
from ..models.chat_attachment import ChatAttachment
from .file_extract import (
    TEXT_EXTENSIONS,
    check_zip_safety,
    decode_text_bytes,
    extract_text,
    file_extension,
)
from .file_names import sanitize_filename

logger = logging.getLogger(__name__)

OFFICE_EXTENSIONS = {".docx", ".xlsx", ".pptx"}
EDITABLE_EXTENSIONS = TEXT_EXTENSIONS | OFFICE_EXTENSIONS
MAX_GENERATED_BYTES = 20 * 1024 * 1024
MAX_CREATE_ROWS = 10000
MAX_CREATE_COLS = 200
MAX_CREATE_SLIDES = 100
MAX_READ_CHARS = 20000
GENERATED_DIR = ("chat", "generated")

_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


class FileEditError(Exception):
    """文件编辑失败；消息为可直接展示给用户的中文说明。"""


# ==================== 附件与生成文件路径 ====================

def _files_dir() -> Path:
    return Path(get_settings().FILES_DIR)


def attachment_path(att: ChatAttachment) -> Path:
    """解析附件的真实路径，并确保没有越出 FILES_DIR。"""
    root = _files_dir().resolve()
    raw = (att.stored_name or "").lstrip("/\\")
    path = (root / raw).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise FileEditError("附件文件不存在或已被删除")
    return path


def _safe_display_name(name: str, fallback_ext: str = "") -> str:
    """生成安全的展示/落盘文件名（去掉路径与控制字符）。"""
    cleaned = sanitize_filename(name)
    # 去掉末尾的点和空格（Windows 不允许），但保留 .env/.gitignore 这类点开头文件
    cleaned = cleaned.rstrip(". ").strip()
    if fallback_ext and not file_extension(cleaned):
        cleaned = f"{cleaned}{fallback_ext}"
    if not cleaned or cleaned in {".", ".."}:
        cleaned = f"文件{fallback_ext}"
    if cleaned.split(".")[0].lower() in _WINDOWS_RESERVED:
        cleaned = f"file_{cleaned}"
    # 截断超长文件名时保留扩展名，避免生成的文件无法识别类型
    if len(cleaned) > 200:
        ext = file_extension(cleaned)
        if ext and len(ext) < 20:
            cleaned = f"{cleaned[: 200 - len(ext)]}{ext}"
        else:
            cleaned = cleaned[:200]
    return cleaned


def save_generated_bytes(
    data: bytes,
    display_name: str,
    fallback_ext: str = "",
) -> dict[str, Any]:
    """把生成的文件写入 chat/generated/<uuid>/<文件名>，返回下载信息。"""
    if not data:
        raise FileEditError("生成的文件内容为空")
    if len(data) > MAX_GENERATED_BYTES:
        raise FileEditError("生成的文件超过 20MB，暂不支持")

    name = _safe_display_name(display_name, fallback_ext)
    root = _files_dir()
    folder = root.joinpath(*GENERATED_DIR, uuid.uuid4().hex)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    try:
        path.write_bytes(data)
    except OSError as exc:
        logger.exception("Failed to save generated file: %s", path)
        raise FileEditError("保存生成文件失败，请检查文件名（避免特殊字符）后重试") from exc

    from urllib.parse import quote

    url = "/files/" + "/".join(
        (*GENERATED_DIR, folder.name, quote(name, safe=""))
    )
    mime_type, _ = mimetypes.guess_type(name)
    return {
        "filename": name,
        "url": url,
        "size": len(data),
        "mime_type": mime_type or "application/octet-stream",
        "stored_name": str(path.relative_to(root)),
    }


async def load_attachment(attachment_id: int, account_id: int) -> ChatAttachment:
    """按 id 加载当前账号的附件；不存在或不属于该账号时抛错。"""
    async with async_session_factory() as session:
        att = await session.get(ChatAttachment, int(attachment_id))
        if att is None or att.account_id != int(account_id):
            raise FileEditError("没有找到这个附件，或它不属于当前账号")
        return att


async def list_recent_attachments(
    account_id: int,
    limit: int = 20,
) -> list[ChatAttachment]:
    """列出当前账号最近上传的附件。"""
    async with async_session_factory() as session:
        result = await session.execute(
            select(ChatAttachment)
            .where(ChatAttachment.account_id == int(account_id))
            .order_by(ChatAttachment.id.desc())
            .limit(max(1, min(int(limit or 20), 50)))
        )
        return list(result.scalars().all())


def describe_attachment(att: ChatAttachment) -> str:
    """附件清单中的一行描述。"""
    kind = "图片" if att.kind == "image" else "文件"
    size_kb = max(1, round((att.size or 0) / 1024))
    created = att.created_at.strftime("%Y-%m-%d %H:%M") if att.created_at else ""
    return (
        f"- id={att.id}｜{kind}｜{att.filename}｜"
        f"{att.mime_type or '未知类型'}｜{size_kb}KB｜{created}"
    )


# ==================== 读取 ====================

def read_attachment_text(att: ChatAttachment, max_chars: int = 8000) -> str:
    """读取附件文本；文本文件直接解码，Office/PDF 复用文本提取器。"""
    ext = file_extension(att.filename)
    path = attachment_path(att)

    if ext in TEXT_EXTENSIONS:
        text = decode_text_bytes(path.read_bytes())
        note = None
        if text is None:
            raise FileEditError("这个文件看起来不是文本文件，无法按文本读取")
    else:
        text, note = extract_text(path, att.filename)
    if not text or not text.strip():
        raise FileEditError(note or "没有读取到文件内容")

    limit = max(500, min(int(max_chars or 8000), MAX_READ_CHARS))
    if len(text) > limit:
        text = text[:limit] + f"\n\n……（已截断，完整内容共 {len(text)} 字符）"
    return text


# ==================== 编辑 ====================

@contextmanager
def _source_copy(path: Path, suffix: str) -> Iterator[Path]:
    """Office 库会按扩展名判断格式，复制一份带正确后缀的临时文件。"""
    with tempfile.TemporaryDirectory(prefix="tulip-edit-") as tmp:
        source = Path(tmp) / f"source{suffix}"
        shutil.copyfile(path, source)
        yield source


def _replace_in_paragraph(
    paragraph,
    old_text: str,
    new_text: str,
    replace_all: bool,
    state: dict | None = None,
) -> int:
    """在段落文本中替换；匹配可跨 run，整段重写会保留段落样式。

    replace_all=False 时，docx/pptx 的多段落遍历共用一个 state，
    保证整个文档只替换第一处（与文本/Excel 的行为一致）。
    """
    if state is not None and not replace_all and state.get("done"):
        return 0
    text = paragraph.text or ""
    if not text or old_text not in text:
        return 0
    count = text.count(old_text)
    replacement = text.replace(old_text, new_text, -1 if replace_all else 1)
    if paragraph.runs:
        paragraph.runs[0].text = replacement
        for run in paragraph.runs[1:]:
            run.text = ""
    else:
        paragraph.add_run(replacement)
    if state is not None and not replace_all:
        state["done"] = True
    return count if replace_all else 1


def _replace_in_text_frame(
    text_frame,
    old_text: str,
    new_text: str,
    replace_all: bool,
    state: dict | None = None,
) -> int:
    """pptx 文本框内的段落替换。"""
    if text_frame is None:
        return 0
    return sum(
        _replace_in_paragraph(paragraph, old_text, new_text, replace_all, state)
        for paragraph in text_frame.paragraphs
    )


def _iter_docx_paragraphs(doc) -> Iterator[Any]:
    """遍历正文、表格（含嵌套）、页眉页脚的段落。"""
    yield from doc.paragraphs
    for table in doc.tables:
        yield from _iter_docx_table(table)
    for section in doc.sections:
        for container in (section.header, section.footer):
            yield from container.paragraphs
            for table in container.tables:
                yield from _iter_docx_table(table)


def _iter_docx_table(table) -> Iterator[Any]:
    for row in table.rows:
        for cell in row.cells:
            yield from cell.paragraphs
            for nested in cell.tables:
                yield from _iter_docx_table(nested)


def _iter_pptx_shapes(shapes) -> Iterator[Any]:
    for shape in shapes:
        yield shape
        nested = getattr(shape, "shapes", None)
        if nested is not None:
            yield from _iter_pptx_shapes(nested)


def _coerce_cell_value(raw: str) -> Any:
    """CSV/单元格值尽量转成数字或布尔值，其余保持字符串。"""
    value = (raw or "").strip()
    if not value:
        return ""
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        pass
    if value.lower() in ("true", "false"):
        return value.lower() == "true"
    return value


def _edit_text_file(
    path: Path,
    old_text: str | None,
    new_text: str | None,
    replace_all: bool,
    content: str | None,
) -> tuple[bytes, int]:
    text = decode_text_bytes(path.read_bytes())
    if text is None:
        raise FileEditError("这个文件不是可编辑的文本文件")

    # 整篇重写：content 优先，old_text 留空
    if content is not None and not (old_text or ""):
        if not content.strip():
            raise FileEditError("新内容不能为空")
        return content.encode("utf-8"), 0

    if not (old_text or ""):
        raise FileEditError(
            "请提供 old_text（要替换的原文）；如果要整篇重写文本文件，"
            "请传 content 并留空 old_text"
        )
    if new_text is None:
        new_text = ""
    if old_text not in text:
        raise FileEditError(
            "文件里没有找到要替换的原文，请先用 file_tool(action=\"read\") "
            "确认内容（空格、换行、标点必须完全一致）"
        )
    count = text.count(old_text)
    replacement = text.replace(old_text, new_text, -1 if replace_all else 1)
    return replacement.encode("utf-8"), count if replace_all else 1


def _edit_docx(
    path: Path,
    old_text: str,
    new_text: str,
    replace_all: bool,
) -> tuple[bytes, int]:
    from docx import Document

    with _source_copy(path, ".docx") as source:
        document = Document(str(source))
        state = {"done": False}
        count = sum(
            _replace_in_paragraph(p, old_text, new_text, replace_all, state)
            for p in _iter_docx_paragraphs(document)
        )
        if count == 0:
            raise FileEditError(
                "Word 文档里没有找到要替换的原文，请先用 file_tool(action=\"read\") "
                "确认内容（空格、换行、标点必须完全一致）"
            )
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue(), count


def _edit_xlsx(
    path: Path,
    old_text: str | None,
    new_text: str | None,
    replace_all: bool,
    sheet: str | None,
    cell: str | None,
    value: str | None,
) -> tuple[bytes, int]:
    from openpyxl import load_workbook

    with _source_copy(path, ".xlsx") as source:
        workbook = load_workbook(str(source))

        if sheet or cell or value is not None:
            if not sheet or not cell or value is None:
                raise FileEditError(
                    "编辑 Excel 单元格需要同时提供 sheet、cell、value，"
                    "例如 sheet=\"Sheet1\", cell=\"B2\", value=\"新值\""
                )
            if sheet not in workbook.sheetnames:
                names = "、".join(workbook.sheetnames)
                raise FileEditError(f"找不到工作表「{sheet}」，可用工作表：{names}")
            worksheet = workbook[sheet]
            try:
                worksheet[cell] = _coerce_cell_value(value)
            except (KeyError, ValueError, TypeError) as exc:
                raise FileEditError(
                    f"单元格地址「{cell}」不正确，请使用 B2 这种格式"
                ) from exc
            count = 1
        else:
            if not (old_text or ""):
                raise FileEditError(
                    "请提供 old_text（要替换的原文），或用 sheet/cell/value 修改单元格"
                )
            new_text = new_text or ""
            count = 0
            first_done = False
            for worksheet in workbook.worksheets:
                for row in worksheet.iter_rows():
                    for cell_obj in row:
                        current = cell_obj.value
                        if not isinstance(current, str):
                            continue
                        # 不修改公式，避免把公式内容替换坏
                        if current.startswith("="):
                            continue
                        if old_text not in current:
                            continue
                        if replace_all:
                            count += current.count(old_text)
                            cell_obj.value = current.replace(old_text, new_text)
                        elif not first_done:
                            cell_obj.value = current.replace(old_text, new_text, 1)
                            count = 1
                            first_done = True
            if count == 0:
                raise FileEditError(
                    "Excel 里没有找到要替换的原文，请先用 file_tool(action=\"read\") "
                    "确认内容（空格、标点必须完全一致）"
                )

        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue(), count


def _edit_pptx(
    path: Path,
    old_text: str,
    new_text: str,
    replace_all: bool,
) -> tuple[bytes, int]:
    from pptx import Presentation

    with _source_copy(path, ".pptx") as source:
        presentation = Presentation(str(source))
        count = 0
        state = {"done": False}
        for slide in presentation.slides:
            for shape in _iter_pptx_shapes(slide.shapes):
                if getattr(shape, "has_text_frame", False):
                    count += _replace_in_text_frame(
                        shape.text_frame, old_text, new_text, replace_all, state
                    )
                if getattr(shape, "has_table", False):
                    for row in shape.table.rows:
                        for cell in row.cells:
                            count += _replace_in_text_frame(
                                cell.text_frame, old_text, new_text, replace_all, state
                            )
            if slide.has_notes_slide:
                notes_frame = slide.notes_slide.notes_text_frame
                count += _replace_in_text_frame(
                    notes_frame, old_text, new_text, replace_all, state
                )
        if count == 0:
            raise FileEditError(
                "PPT 里没有找到要替换的原文，请先用 file_tool(action=\"read\") "
                "确认内容（空格、换行、标点必须完全一致）"
            )
        buffer = io.BytesIO()
        presentation.save(buffer)
        return buffer.getvalue(), count


def edit_attachment(
    att: ChatAttachment,
    *,
    old_text: str | None = None,
    new_text: str | None = None,
    replace_all: bool = True,
    content: str | None = None,
    sheet: str | None = None,
    cell: str | None = None,
    value: str | None = None,
    output_name: str | None = None,
) -> dict[str, Any]:
    """编辑附件并另存为新文件，返回下载信息与替换次数。"""
    ext = file_extension(att.filename)
    if ext not in EDITABLE_EXTENSIONS:
        raise FileEditError(
            f"暂不支持编辑 {ext or '该类型'} 文件；目前支持文本/代码、"
            ".docx、.xlsx、.pptx"
        )

    path = attachment_path(att)
    if ext in OFFICE_EXTENSIONS:
        # 防止 zip 炸弹：Office 文件本质是 zip，先检查解压后大小/条目数
        safety_note = check_zip_safety(path)
        if safety_note:
            raise FileEditError(safety_note)
    stem = Path(att.filename).stem or "文件"
    out_name = output_name or f"{stem}_已修改{ext}"
    if not Path(out_name).suffix:
        out_name = f"{out_name}{ext}"
    elif file_extension(out_name) != ext:
        # 强制保持原文件类型，避免把 docx 另存成别的扩展名
        out_name = f"{Path(out_name).stem}{ext}"

    if ext in TEXT_EXTENSIONS:
        data, count = _edit_text_file(
            path, old_text, new_text, replace_all, content
        )
    elif ext == ".docx":
        if content is not None and not (old_text or ""):
            raise FileEditError(
                "Word 不支持整篇重写；请用 old_text/new_text 做替换，"
                "或改用 action=\"create\" 新建一个 .docx"
            )
        if not (old_text or ""):
            raise FileEditError("编辑 Word 需要提供 old_text 和 new_text")
        data, count = _edit_docx(path, old_text, new_text or "", replace_all)
    elif ext == ".xlsx":
        data, count = _edit_xlsx(
            path, old_text, new_text, replace_all, sheet, cell, value
        )
    else:  # .pptx
        if content is not None and not (old_text or ""):
            raise FileEditError(
                "PPT 不支持整篇重写；请用 old_text/new_text 做替换，"
                "或改用 action=\"create\" 新建一个 .pptx"
            )
        if not (old_text or ""):
            raise FileEditError("编辑 PPT 需要提供 old_text 和 new_text")
        data, count = _edit_pptx(path, old_text, new_text or "", replace_all)

    result = save_generated_bytes(data, out_name, ext)
    result["replacements"] = count
    result["source_filename"] = att.filename
    result["whole_rewrite"] = bool(content is not None and not (old_text or ""))
    return result


# ==================== 创建 ====================

def _add_docx_paragraph(document, text: str, style: str | None = None):
    try:
        return document.add_paragraph(text, style=style) if style else document.add_paragraph(text)
    except KeyError:
        return document.add_paragraph(text)


def _create_docx(content: str) -> bytes:
    from docx import Document

    document = Document()
    for raw_line in content.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("### "):
            document.add_heading(stripped[4:].strip(), level=3)
        elif stripped.startswith("## "):
            document.add_heading(stripped[3:].strip(), level=2)
        elif stripped.startswith("# "):
            document.add_heading(stripped[2:].strip(), level=1)
        elif stripped.startswith(("- ", "* ", "• ")):
            _add_docx_paragraph(document, stripped[2:].strip(), "List Bullet")
        elif len(stripped) > 3 and stripped[0].isdigit() and stripped[1] in ".、":
            _add_docx_paragraph(document, stripped[2:].strip(), "List Number")
        else:
            document.add_paragraph(line)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _create_xlsx(content: str) -> bytes:
    from openpyxl import Workbook

    text = content.lstrip("﻿")
    if not text.strip():
        raise FileEditError("表格内容不能为空")
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    delimiter = "\t" if "\t" in first_line else ","
    try:
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    except csv.Error as exc:
        raise FileEditError(f"CSV 内容解析失败：{exc}") from exc

    rows = [row for row in rows if row and any(str(c).strip() for c in row)]
    if not rows:
        raise FileEditError("表格内容不能为空")
    if len(rows) > MAX_CREATE_ROWS:
        raise FileEditError(f"表格最多支持 {MAX_CREATE_ROWS} 行")
    if any(len(row) > MAX_CREATE_COLS for row in rows):
        raise FileEditError(f"表格最多支持 {MAX_CREATE_COLS} 列")

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Sheet1"
    for row in rows:
        worksheet.append([_coerce_cell_value(cell) for cell in row])

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _create_pptx(content: str, filename: str) -> bytes:
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    layout = (
        presentation.slide_layouts[1]
        if len(presentation.slide_layouts) > 1
        else presentation.slide_layouts[0]
    )

    def new_slide(title: str):
        slide = presentation.slides.add_slide(layout)
        if slide.shapes.title is not None:
            slide.shapes.title.text = title
        return slide

    def body_shape(slide):
        for shape in slide.placeholders:
            if shape.placeholder_format.idx == 1:
                return shape
        return slide.shapes.add_textbox(
            Inches(1), Inches(2), Inches(8), Inches(4)
        )

    current = None
    slide_count = 0

    def add_bullet(slide, text: str) -> None:
        text_frame = body_shape(slide).text_frame
        first = text_frame.paragraphs[0] if text_frame.paragraphs else None
        if first is not None and not first.text and not first.runs:
            text_frame.text = text
        else:
            text_frame.add_paragraph().text = text

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("# "):
            if slide_count >= MAX_CREATE_SLIDES:
                raise FileEditError(f"PPT 最多支持 {MAX_CREATE_SLIDES} 页")
            current = new_slide(line[2:].strip() or f"第 {slide_count + 1} 页")
            slide_count += 1
            continue
        if current is None:
            if slide_count >= MAX_CREATE_SLIDES:
                raise FileEditError(f"PPT 最多支持 {MAX_CREATE_SLIDES} 页")
            current = new_slide(Path(filename).stem or "演示文稿")
            slide_count += 1
        add_bullet(current, line[2:].strip() if line.startswith(("- ", "* ")) else line)

    if slide_count == 0:
        raise FileEditError("PPT 内容不能为空")

    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def create_file(filename: str, content: str) -> dict[str, Any]:
    """按扩展名创建新的文本/Word/Excel/PPT 文件。"""
    name = _safe_display_name(filename)
    ext = file_extension(name)
    if ext not in EDITABLE_EXTENSIONS:
        raise FileEditError(
            "只能创建文本/代码、.docx、.xlsx、.pptx 文件；"
            "请在 filename 中写清楚扩展名"
        )
    if not (content or "").strip():
        raise FileEditError("文件内容不能为空")

    if ext in TEXT_EXTENSIONS:
        data = content.encode("utf-8")
    elif ext == ".docx":
        data = _create_docx(content)
    elif ext == ".xlsx":
        data = _create_xlsx(content)
    else:
        data = _create_pptx(content, name)

    result = save_generated_bytes(data, name, ext)
    result["replacements"] = 0
    result["source_filename"] = ""
    result["whole_rewrite"] = False
    return result
