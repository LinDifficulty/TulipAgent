"""聊天附件文本提取 — 纯文本 / PDF / Word / Excel / PPT

第三方解析库全部在函数内部延迟 import，避免缺少可选依赖时影响应用启动。
所有解析异常都会转换为 (None, 中文说明)，不会抛到路由层。
"""
import logging
import time
import zipfile
from pathlib import Path

from ..config import get_settings

logger = logging.getLogger(__name__)

# 可直接按文本解码的扩展名（小写）
TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".xml",
    ".yaml", ".yml", ".ini", ".cfg", ".conf", ".log", ".toml", ".env",
    ".py", ".js", ".jsx", ".ts", ".tsx", ".vue", ".html", ".htm", ".css",
    ".scss", ".less", ".sql", ".sh", ".bash", ".bat", ".ps1", ".java", ".kt",
    ".go", ".rs", ".c", ".cpp", ".cc", ".h", ".hpp", ".cs", ".php", ".rb",
    ".swift", ".m", ".mm", ".r", ".lua", ".pl", ".gitignore", ".dockerfile",
    ".text", ".rst", ".properties", ".gradle", ".groovy", ".dart", ".scala",
}

SNIFF_BYTES = 8192
# Office 文档解压后的总大小上限
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
# 解压后条目数上限，避免恶意压缩包拖慢遍历
MAX_ZIP_ENTRIES = 10000
# PDF / Office 解析的硬上限：页数、行数与总耗时
MAX_PDF_PAGES = 300
MAX_SPREADSHEET_ROWS = 5000
MAX_EXTRACT_SECONDS = 20


def _char_limit() -> int:
    """单文件提取字符上限（配置为 0 时使用默认 20000）"""
    try:
        limit = int(get_settings().CHAT_MAX_EXTRACT_CHARS)
    except (TypeError, ValueError):
        limit = 20000
    return limit if limit > 0 else 20000


def _max_read_bytes() -> int:
    """按字符上限换算最多读取的字节数（UTF-8 单字符最多 4 字节）"""
    return max(4096, _char_limit() * 4 + 4)


def extract_text(path: Path, filename: str) -> tuple[str | None, str | None]:
    """提取文件文本，返回 (text, note)。text 已截断；note 用于说明无法提取或已截断。"""
    try:
        path = Path(path)
        ext = _extension(filename)
        if ext in TEXT_EXTENSIONS:
            return _extract_plain(path)
        if ext == ".pdf":
            return _extract_pdf(path)
        if ext == ".docx":
            return _extract_docx(path)
        if ext == ".xlsx":
            return _extract_xlsx(path)
        if ext == ".pptx":
            return _extract_pptx(path)
        return _extract_unknown(path)
    except ImportError:
        logger.warning("Missing parser dependency for file: %s", filename, exc_info=True)
        return None, "服务器缺少解析该类型文件的组件"
    except Exception:
        logger.warning("Failed to extract text from file: %s", filename, exc_info=True)
        return None, "文件解析失败，无法读取内容"


# ==================== 扩展名与文本工具 ====================

def _extension(filename: str) -> str:
    """取小写扩展名；兼容 .env/.gitignore 这类点开头的文件和 Dockerfile"""
    name = Path(filename or "").name.lower()
    suffix = Path(name).suffix
    if suffix:
        return suffix
    if name.startswith(".") and name.count(".") == 1:
        return name
    if name == "dockerfile":
        return ".dockerfile"
    return ""


def _decode_text(data: bytes) -> str | None:
    """按 BOM / UTF-8 / GB18030 依次解码；含 NUL 的内容视为二进制"""
    if not data:
        return None

    # UTF-32 的 BOM 也以 ff fe 开头，必须先于 UTF-16 判断
    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        for encoding in ("utf-32", "utf-32-le", "utf-32-be"):
            try:
                text = data.decode(encoding)
            except UnicodeDecodeError:
                continue
            if "\x00" not in text:
                return text
        return None

    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = data.decode("utf-16")
        except UnicodeDecodeError:
            text = None
        if text is not None and "\x00" not in text:
            return text
        return None

    for encoding in ("utf-8-sig", "gb18030"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        # 不带 BOM 的 UTF-16 常被前两种编码“成功”解成含 NUL 的乱码
        if "\x00" in text:
            return None
        return text
    return None


def file_extension(filename: str) -> str:
    """公开的扩展名解析入口（文件编辑工具复用）"""
    return _extension(filename)


def decode_text_bytes(data: bytes) -> str | None:
    """公开的文本解码入口（文件编辑工具复用）"""
    return _decode_text(data)


def check_zip_safety(path: Path) -> str | None:
    """公开的 Office zip 安全检查（文件编辑工具复用）"""
    return _check_zip_size(path)


def _finalize(
    text: str,
    *,
    force_truncated: bool = False,
) -> tuple[str | None, str | None]:
    """统一处理空内容与单文件字符上限截断"""
    if not text or not text.strip():
        return None, "未提取到文本内容"

    limit = _char_limit()
    if len(text) > limit:
        truncated = (
            text[:limit]
            + f"\n\n……（内容已截断，原文共 {len(text)} 个字符）"
        )
        return truncated, "内容过长，已截断"
    if force_truncated:
        return text + "\n\n……（内容已截断）", "内容过长，已截断"
    return text, None


def _check_zip_size(path: Path) -> str | None:
    """检查 docx/xlsx/pptx 解压后的总大小与条目数，超限返回中文说明"""
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                return "文件包含过多条目，暂不支持解析"
            total = sum(info.file_size for info in infos)
    except zipfile.BadZipFile:
        logger.warning("Invalid zip archive: %s", path.name, exc_info=True)
        return "文件已损坏或内容与扩展名不符"
    if total > MAX_UNCOMPRESSED_BYTES:
        return "文件解压后过大，暂不支持解析"
    return None


# ==================== 各格式解析 ====================

def _extract_plain(path: Path) -> tuple[str | None, str | None]:
    max_bytes = _max_read_bytes()
    with path.open("rb") as handle:
        data = handle.read(max_bytes + 1)
    if not data:
        return None, "文件内容为空"

    truncated = len(data) > max_bytes
    if truncated:
        data = data[:max_bytes]

    text = _decode_text(data)
    if text is None and truncated:
        # 截断可能切在多字节字符中间，导致严格解码失败；仅对非二进制内容做宽松解码
        if b"\x00" in data[:SNIFF_BYTES] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
            return None, "该文件是二进制格式，暂不支持直接读取内容"
        for encoding in ("utf-8", "gb18030"):
            try:
                text = data.decode(encoding, errors="ignore")
                break
            except Exception:
                continue
    if text is None:
        return None, "无法解码文件文本，可能不是纯文本格式"
    return _finalize(text, force_truncated=truncated)


def _extract_pdf(path: Path) -> tuple[str | None, str | None]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
    except Exception:
        logger.warning("Failed to parse PDF file: %s", path.name, exc_info=True)
        return None, "PDF 解析失败，文件可能已加密或损坏"

    pages: list[str] = []
    total_chars = 0
    truncated = False
    limit = _char_limit()
    started = time.monotonic()

    try:
        for index, page in enumerate(reader.pages):
            if index >= MAX_PDF_PAGES or time.monotonic() - started > MAX_EXTRACT_SECONDS:
                truncated = True
                break
            try:
                page_text = page.extract_text() or ""
            except Exception:
                logger.warning(
                    "Failed to extract text from a PDF page: %s",
                    path.name,
                    exc_info=True,
                )
                page_text = ""
            if page_text.strip():
                pages.append(page_text)
                total_chars += len(page_text)
                # 达到字符上限立即停止，避免继续解压后面的页面
                if total_chars >= limit:
                    truncated = True
                    break
    except Exception:
        logger.warning("Failed to iterate PDF pages: %s", path.name, exc_info=True)
        if not pages:
            return None, "PDF 解析失败，文件可能已加密或损坏"
        truncated = True

    if not pages:
        return None, "PDF 未提取到文本，可能是扫描件或加密文档"
    return _finalize("\n\n".join(pages), force_truncated=truncated)


def _extract_docx(path: Path) -> tuple[str | None, str | None]:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    size_note = _check_zip_size(path)
    if size_note:
        return None, size_note

    document = Document(str(path))
    parts: list[str] = []
    total_chars = 0
    truncated = False
    limit = _char_limit()

    def append(text: str) -> bool:
        """追加一段文本；达到上限返回 True"""
        nonlocal total_chars, truncated
        if not text.strip():
            return False
        parts.append(text)
        total_chars += len(text) + 1
        if total_chars >= limit:
            truncated = True
            return True
        return False

    # 按文档正文顺序收集段落和表格
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            if append(Paragraph(child, document).text):
                break
        elif child.tag == qn("w:tbl"):
            table = Table(child, document)
            rows: list[str] = []
            for row in table.rows:
                cells = [(cell.text or "").strip() for cell in row.cells]
                if any(cells):
                    row_text = " | ".join(cells)
                    rows.append(row_text)
                    total_chars += len(row_text) + 1
                    if total_chars >= limit:
                        truncated = True
                        break
            if rows:
                if append("[表格]"):
                    break
                if append("\n".join(rows)):
                    break
            if truncated:
                break

    # 页眉/页脚也属于用户可见内容，且 file_tool 的 edit 能修改它们，
    # 读取时一并提取，避免出现「read 说没有、edit 却能改」的不一致。
    seen_header_footer: set[str] = set()
    for section in document.sections:
        for label, container in (("页眉", section.header), ("页脚", section.footer)):
            texts: list[str] = []
            for paragraph in container.paragraphs:
                text = (paragraph.text or "").strip()
                if text:
                    texts.append(text)
            for table in container.tables:
                for row in table.rows:
                    cells = [(cell.text or "").strip() for cell in row.cells]
                    if any(cells):
                        texts.append(" | ".join(cells))
            block = "\n".join(texts).strip()
            if not block or block in seen_header_footer:
                continue
            seen_header_footer.add(block)
            if append(f"[{label}]"):
                break
            if append(block):
                break
            if truncated:
                break
        if truncated:
            break

    if not parts:
        return None, "Word 文档未提取到文本内容"
    return _finalize("\n".join(parts), force_truncated=truncated)


def _extract_xlsx(path: Path) -> tuple[str | None, str | None]:
    from openpyxl import load_workbook

    size_note = _check_zip_size(path)
    if size_note:
        return None, size_note

    limit = _char_limit()
    started = time.monotonic()
    total_rows = 0
    total_chars = 0
    truncated = False
    sheets: list[str] = []

    workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        for sheet in workbook.worksheets:
            lines = [f"## 工作表：{sheet.title}"]
            for row_index, row in enumerate(sheet.iter_rows(values_only=True)):
                if row_index >= 2000:
                    truncated = True
                    break
                if total_rows >= MAX_SPREADSHEET_ROWS:
                    truncated = True
                    break
                if time.monotonic() - started > MAX_EXTRACT_SECONDS:
                    truncated = True
                    break
                values = ["" if value is None else str(value) for value in row]
                if not any(value.strip() for value in values):
                    continue
                line = "\t".join(values)
                lines.append(line)
                total_rows += 1
                total_chars += len(line) + 1
                if total_chars >= limit:
                    truncated = True
                    break
            # 即使工作表为空也保留标题，便于模型回答「有哪些工作表」
            sheets.append("\n".join(lines))
            if truncated:
                break
    finally:
        workbook.close()

    if not sheets:
        return None, "Excel 表格中未读取到内容"
    return _finalize("\n\n".join(sheets), force_truncated=truncated)


def _extract_pptx(path: Path) -> tuple[str | None, str | None]:
    from pptx import Presentation

    size_note = _check_zip_size(path)
    if size_note:
        return None, size_note

    presentation = Presentation(str(path))
    slides: list[str] = []
    total_chars = 0
    truncated = False
    limit = _char_limit()
    started = time.monotonic()

    def iter_shapes(shapes):
        """递归遍历组合形状，避免组合里的文字被漏掉。"""
        for shape in shapes:
            yield shape
            nested = getattr(shape, "shapes", None)
            if nested is not None:
                yield from iter_shapes(nested)

    for index, slide in enumerate(presentation.slides, start=1):
        if time.monotonic() - started > MAX_EXTRACT_SECONDS:
            truncated = True
            break
        lines = [f"## 第 {index} 页"]
        for shape in iter_shapes(slide.shapes):
            if getattr(shape, "has_text_frame", False):
                text = (shape.text or "").strip()
                if text:
                    lines.append(text)
                    total_chars += len(text) + 1
            if getattr(shape, "has_table", False):
                rows: list[str] = []
                for row in shape.table.rows:
                    cells = [(cell.text or "").strip() for cell in row.cells]
                    if any(cells):
                        row_text = " | ".join(cells)
                        rows.append(row_text)
                        total_chars += len(row_text) + 1
                if rows:
                    lines.append("[表格]")
                    lines.extend(rows)
            if total_chars >= limit:
                truncated = True
                break
        if not truncated and getattr(slide, "has_notes_slide", False):
            notes_text = (slide.notes_slide.notes_text_frame.text or "").strip()
            if notes_text:
                lines.append("[备注]")
                lines.append(notes_text)
                total_chars += len(notes_text)
                if total_chars >= limit:
                    truncated = True
        # 即使空白页也保留页码，便于模型回答「PPT 有几页」
        slides.append("\n".join(lines))
        if truncated:
            break

    if not slides:
        return None, "演示文稿中未提取到文本内容"
    return _finalize("\n\n".join(slides), force_truncated=truncated)


def _extract_unknown(path: Path) -> tuple[str | None, str | None]:
    """未知扩展名：先嗅探是否二进制，否则按文本解码"""
    with path.open("rb") as handle:
        head = handle.read(SNIFF_BYTES)
    if b"\x00" in head:
        return None, "该文件是二进制格式，暂不支持直接读取内容"

    max_bytes = _max_read_bytes()
    with path.open("rb") as handle:
        data = handle.read(max_bytes + 1)
    if not data:
        return None, "文件内容为空"
    truncated = len(data) > max_bytes
    if truncated:
        data = data[:max_bytes]

    text = _decode_text(data)
    if text is None and truncated:
        for encoding in ("utf-8", "gb18030"):
            try:
                text = data.decode(encoding, errors="ignore")
                break
            except Exception:
                continue
    if text is None:
        return None, "无法解码文件文本，可能不是纯文本格式"
    return _finalize(text, force_truncated=truncated)
