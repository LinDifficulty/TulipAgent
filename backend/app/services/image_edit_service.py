"""图片处理服务 — 拆分九宫格 / 拼图，裁剪聊天附件图片。

只处理当前账号上传的聊天附件；结果统一另存为 JPEG，放在
FILES_DIR/chat/generated/<uuid>/ 下，通过 /files 静态目录访问。
工具层会把生成的文件登记成新的聊天附件，这样拆分出来的图片可以继续
交给各领域的 scan 拍照录入（例如九宫格菜单拆成 9 张后逐张加入菜单库）。
"""
from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from .file_edit_service import FileEditError, attachment_path, save_generated_bytes
from .file_names import sanitize_filename

logger = logging.getLogger(__name__)

# 网格上限：10×10，避免一次生成过多图片把会话和磁盘撑爆
MAX_GRID_SIDE = 10
MAX_TILES = 100
# 单块最小像素；太小说明用户把行/列数填得过分，直接报错比生成一堆碎图更好
MIN_TILE_PIXELS = 16
JPEG_QUALITY = 90
# 文件名里给「_99.jpg」等后缀预留长度
MAX_BASE_NAME_CHARS = 60

# ==================== 自动裁切参数 ====================
# 分析时把长边缩到这个尺寸：足够认清 9×9、10×10 这种密集宫格的细缝，
# 又能把整图检测控制在几十毫秒内
AUTO_ANALYSIS_MAX_SIDE = 1600
# 判为分隔带（宫格缝隙）的背景色容差。必须比裁边用的 BACKGROUND_TOLERANCE 更严格：
# 米白/浅灰的格子底色和纯白缝隙只差几个灰度，宽松容差会把格子内部也当成缝隙，
# 把一张图切成碎片。
SEPARATOR_BG_TOLERANCE = 5.0
# 背景色不是白色时，整行/列接近纯白或纯黑也视为分隔带（严格版，避免误伤浅色格子）
NEAR_WHITE_MEAN = 250.0
NEAR_BLACK_MEAN = 5.0
NEAR_UNIFORM_STD = 3.0
# 分隔带最短占比；太短的多半是文字行间距，不当作画面分隔
MIN_SEPARATOR_RATIO = 0.002
MIN_SEPARATOR_PIXELS = 2
# 分隔带最长占比；比这更宽的纯色区域更可能是照片自身的背景（天空、桌面），不拆
MAX_SEPARATOR_RATIO = 0.15
# 自动拆分最多返回的画面数（10×10；再多就不像拼图了）
MAX_AUTO_REGIONS = 100
# 递归层级上限，防止异常图片反复细分（9×9 需要约 16 层）
MAX_SPLIT_DEPTH = 32
# 判为背景/留白的灰度容差
BACKGROUND_TOLERANCE = 14.0
# 区域过滤：面积至少占整图 0.4%，边长不小于绝对像素，也不小于对应方向的 3%
# （后者用来过滤截图里的单行文字，避免把一张截图拆成很多行）
MIN_REGION_AREA_RATIO = 0.004
MIN_REGION_SIDE = 24
MIN_REGION_SIDE_RATIO = 0.03


class ImageEditError(Exception):
    """图片处理失败；消息为可直接展示给用户的中文说明。"""


# ==================== 读图与编码 ====================

def _open_rgb(path: Path) -> Image.Image:
    """按 EXIF 方向打开图片，并转成白底 RGB（JPEG 不支持透明）。"""
    try:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode in ("RGBA", "LA", "P"):
                rgba = image.convert("RGBA")
                background = Image.new("RGB", rgba.size, "white")
                background.paste(rgba, mask=rgba.split()[-1])
                return background
            return image.convert("RGB")
    except FileEditError:
        raise
    except Exception as exc:  # noqa: BLE001 - 统一转成中文提示
        logger.warning("Failed to open image: %s", path, exc_info=True)
        raise ImageEditError(
            "无法读取这张图片，请确认是 JPG / PNG / WebP 等常见图片格式"
        ) from exc


def _to_jpeg_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    try:
        image.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to encode JPEG tile", exc_info=True)
        raise ImageEditError("生成图片失败，请换一张图片重试") from exc
    return buffer.getvalue()


def _base_name(att) -> str:
    """取附件的文件名主体，安全化后作为生成图片的前缀。"""
    filename = str(getattr(att, "filename", "") or "")
    stem = Path(filename.replace("\\", "/")).stem
    cleaned = sanitize_filename(stem).strip(" .")
    if not cleaned or cleaned == "file":
        cleaned = "图片"
    return cleaned[:MAX_BASE_NAME_CHARS]


# ==================== 自动识别画面 ====================

def _analysis_array(image: Image.Image) -> tuple[np.ndarray, float]:
    """缩小到分析尺寸并转灰度数组，返回 (数组, 缩放比例)。"""
    width, height = image.size
    scale = min(1.0, AUTO_ANALYSIS_MAX_SIDE / max(width, height))
    if scale < 1.0:
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        image = image.resize(size, Image.Resampling.BILINEAR)
    return np.asarray(image.convert("L"), dtype=np.float32), scale


def _border_background(arr: np.ndarray) -> float:
    """用四条边像素的中位数估计背景/留白颜色。"""
    border = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]])
    return float(np.median(border))


def _is_background_line(line: np.ndarray, background: float) -> bool:
    """整行/整列几乎都是背景色才认定为留白。

    这里要求 99.5% 的像素都接近背景色：哪怕一行里只有一小段菜名文字、
    图标或描边，也不能当作留白裁掉（照片底色接近白色时尤其容易被误裁）。
    """
    if line.size == 0:
        return True
    close = np.abs(line - background) <= BACKGROUND_TOLERANCE
    return float(close.mean()) >= 0.995


def _trim_background_box(
    arr: np.ndarray,
    box: tuple[int, int, int, int],
    background: float,
) -> tuple[int, int, int, int] | None:
    """裁掉区域四周的纯色留白；整块都是背景时返回 None。"""
    left, top, right, bottom = box
    while top < bottom and _is_background_line(arr[top, left:right], background):
        top += 1
    while bottom > top and _is_background_line(
        arr[bottom - 1, left:right], background
    ):
        bottom -= 1
    while left < right and _is_background_line(
        arr[top:bottom, left], background
    ):
        left += 1
    while right > left and _is_background_line(
        arr[top:bottom, right - 1], background
    ):
        right -= 1
    if right - left <= 0 or bottom - top <= 0:
        return None
    return (left, top, right, bottom)


def _separator_lines(
    block: np.ndarray, axis: int, background: float
) -> np.ndarray:
    """标记哪些行/列像宫格缝隙（或接近纯白/纯黑的分隔线）。

    用「这一整行/列有多少像素接近背景色」判断，比只看方差可靠：
    纯色画面（比如整块蓝色的海报）方差也很低，但它的颜色不是背景色。

    这里用更严格的背景色容差：浅灰/米白的格子底色不能被当成缝隙，
    否则格子内部会被反复切开，菜名等文字也会和菜品图分离。
    """
    close = np.abs(block - background) <= SEPARATOR_BG_TOLERANCE
    if axis == 0:
        bg_fraction = close.mean(axis=1)
        means = block.mean(axis=1)
        stds = block.std(axis=1)
    else:
        bg_fraction = close.mean(axis=0)
        means = block.mean(axis=0)
        stds = block.std(axis=0)
    near_white = (means >= NEAR_WHITE_MEAN) & (stds <= NEAR_UNIFORM_STD)
    near_black = (means <= NEAR_BLACK_MEAN) & (stds <= NEAR_UNIFORM_STD)
    return (bg_fraction >= 0.995) | near_white | near_black


def _band_runs(
    mask: np.ndarray, *, dimension: int
) -> list[tuple[int, int]]:
    """把连续的分隔行/列切成候选带，过滤掉太短（文字行距）和太宽（照片背景）的。"""
    min_len = max(MIN_SEPARATOR_PIXELS, round(dimension * MIN_SEPARATOR_RATIO))
    max_len = max(min_len, round(dimension * MAX_SEPARATOR_RATIO))
    bands: list[tuple[int, int]] = []
    start = -1
    for index, separator in enumerate(mask):
        if separator and start < 0:
            start = index
        elif not separator and start >= 0:
            length = index - start
            if min_len <= length <= max_len:
                bands.append((start, index))
            start = -1
    if start >= 0:
        length = len(mask) - start
        if min_len <= length <= max_len:
            bands.append((start, len(mask)))
    return bands


def _segment_regions(arr: np.ndarray) -> list[tuple[int, int, int, int]]:
    """递归寻找分隔缝隙，把图片切成若干画面（分析坐标）。

    只在分析坐标里切，不做提前裁边：提前裁边会把接近白色的格子底色
    连带当成留白，整张拼图会塌成一个内容外接框。裁边留到最后，
    对每个已经切出来的画面各做一次。
    """
    height, width = arr.shape
    background = _border_background(arr)
    leaves: list[tuple[int, int, int, int]] = []

    def recurse(box: tuple[int, int, int, int], depth: int) -> None:
        left, top, right, bottom = box
        if right - left < 8 or bottom - top < 8:
            return
        if depth >= MAX_SPLIT_DEPTH:
            leaves.append(box)
            return

        block = arr[top:bottom, left:right]
        candidates = [
            (end - start, 0, start, end)
            for start, end in _band_runs(
                _separator_lines(block, 0, background),
                dimension=bottom - top,
            )
        ] + [
            (end - start, 1, start, end)
            for start, end in _band_runs(
                _separator_lines(block, 1, background),
                dimension=right - left,
            )
        ]
        if not candidates:
            leaves.append(box)
            return

        # 优先在更宽的分隔带上切开；同等宽度时先横后竖。
        # 按缝隙边界切，缝隙本身不留在任何一块里。
        _, axis, start, end = max(candidates, key=lambda item: (item[0], -item[1]))
        if axis == 0:
            recurse((left, top, right, top + start), depth + 1)
            recurse((left, top + end, right, bottom), depth + 1)
        else:
            recurse((left, top, left + start, bottom), depth + 1)
            recurse((left + end, top, right, bottom), depth + 1)

    recurse((0, 0, width, height), 0)

    # 先把过小的碎片（菜名条、标签）并回相邻画面，再逐块裁掉纯色留白，
    # 这样裁出的每张图既包含完整内容，也不带大片空白。
    regions: list[tuple[int, int, int, int]] = []
    for box in _merge_small_regions(leaves, width, height):
        trimmed = _trim_background_box(arr, box, background)
        if trimmed is not None:
            regions.append(trimmed)
    return regions


def _box_gap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> int:
    """两个矩形之间的最大间隙（重叠/相邻为 0）。"""
    dx = max(a[0] - b[2], b[0] - a[2], 0)
    dy = max(a[1] - b[3], b[1] - a[3], 0)
    return max(dx, dy)


def _box_union(
    a: tuple[int, int, int, int], b: tuple[int, int, int, int]
) -> tuple[int, int, int, int]:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _boxes_aligned(
    a: tuple[int, int, int, int], b: tuple[int, int, int, int]
) -> bool:
    """两个矩形在横向或纵向上有重叠（用于判断碎片是否属于同一格）。"""
    x_overlap = min(a[2], b[2]) - max(a[0], b[0])
    y_overlap = min(a[3], b[3]) - max(a[1], b[1])
    return x_overlap > 0 or y_overlap > 0


def _merge_small_regions(
    regions: list[tuple[int, int, int, int]], width: int, height: int
) -> list[tuple[int, int, int, int]]:
    """把过小的碎片并回相邻画面。

    菜品照片下面常贴着菜名、标签，如果被当成独立“画面”裁出来，会因为太小
    被丢掉，导致裁出的图缺少文字。这里把小碎片并入最近的、方向对齐的相邻
    区域，只有孤立的小碎片才会被丢弃。
    """
    min_width = width * MIN_REGION_SIDE_RATIO
    min_height = height * MIN_REGION_SIDE_RATIO
    min_area = width * height * MIN_REGION_AREA_RATIO
    max_gap = max(4, round(max(width, height) * 0.08))

    boxes = [
        box for box in regions if box[2] > box[0] and box[3] > box[1]
    ]
    changed = True
    while changed:
        changed = False
        for index, box in enumerate(boxes):
            box_width = box[2] - box[0]
            box_height = box[3] - box[1]
            if (
                box_width >= min_width
                and box_height >= min_height
                and box_width * box_height >= min_area
            ):
                continue

            target_index = -1
            target_gap = max_gap + 1
            for other_index, other in enumerate(boxes):
                if other_index == index:
                    continue
                if not _boxes_aligned(box, other):
                    continue
                gap = _box_gap(box, other)
                if gap <= max_gap and gap < target_gap:
                    target_index = other_index
                    target_gap = gap
            if target_index < 0:
                continue

            other = boxes[target_index]
            union = _box_union(box, other)
            big_area = max(
                (other[2] - other[0]) * (other[3] - other[1]),
                box_width * box_height,
            )
            union_area = (union[2] - union[0]) * (union[3] - union[1])
            if union_area > big_area * 2:
                continue

            boxes[target_index] = union
            boxes.pop(index)
            changed = True
            break
    return boxes


def detect_regions(image: Image.Image) -> list[dict[str, int]]:
    """自动识别拼图/九宫格里的每个画面，返回原图像素坐标。"""
    arr, scale = _analysis_array(image)
    raw_boxes = _merge_small_regions(
        _segment_regions(arr), arr.shape[1], arr.shape[0]
    )

    image_width, image_height = image.size
    min_area = image_width * image_height * MIN_REGION_AREA_RATIO
    boxes: list[tuple[int, int, int, int]] = []
    for left, top, right, bottom in raw_boxes:
        box = (
            max(0, min(image_width, round(left / scale))),
            max(0, min(image_height, round(top / scale))),
            max(0, min(image_width, round(right / scale))),
            max(0, min(image_height, round(bottom / scale))),
        )
        width = box[2] - box[0]
        height = box[3] - box[1]
        if width < MIN_REGION_SIDE or height < MIN_REGION_SIDE:
            continue
        if (
            width < image_width * MIN_REGION_SIDE_RATIO
            or height < image_height * MIN_REGION_SIDE_RATIO
        ):
            continue
        if width * height < min_area:
            continue
        boxes.append(box)

    # 去掉几乎相同的区域（不同递归分支可能重复覆盖）
    unique: list[tuple[int, int, int, int]] = []
    for box in sorted(boxes, key=lambda item: (item[1], item[0])):
        duplicate = any(
            abs(box[0] - other[0]) <= 4
            and abs(box[1] - other[1]) <= 4
            and abs(box[2] - other[2]) <= 4
            and abs(box[3] - other[3]) <= 4
            for other in unique
        )
        if not duplicate:
            unique.append(box)

    if len(unique) > MAX_AUTO_REGIONS:
        largest = sorted(
            unique,
            key=lambda item: (item[2] - item[0]) * (item[3] - item[1]),
            reverse=True,
        )[:MAX_AUTO_REGIONS]
        unique = sorted(largest, key=lambda item: (item[1], item[0]))

    return [
        {
            "left": left,
            "top": top,
            "right": right,
            "bottom": bottom,
            "width": right - left,
            "height": bottom - top,
        }
        for left, top, right, bottom in unique
    ]


def detect_content_box(image: Image.Image) -> dict[str, int] | None:
    """识别图片内容的外接矩形（用于去掉四周留白）；没有明显留白返回 None。"""
    arr, scale = _analysis_array(image)
    background = _border_background(arr)
    mask = np.abs(arr - background) > BACKGROUND_TOLERANCE
    rows = np.where(mask.any(axis=1))[0]
    cols = np.where(mask.any(axis=0))[0]
    if rows.size == 0 or cols.size == 0:
        return None

    image_width, image_height = image.size
    left = max(0, min(image_width, round(int(cols[0]) / scale)))
    top = max(0, min(image_height, round(int(rows[0]) / scale)))
    right = max(0, min(image_width, round((int(cols[-1]) + 1) / scale)))
    bottom = max(0, min(image_height, round((int(rows[-1]) + 1) / scale)))
    width = right - left
    height = bottom - top
    if width <= 0 or height <= 0:
        return None

    kept_ratio = (width * height) / float(image_width * image_height)
    # 只裁掉几个像素不算“去留白”，避免生成几乎一样的图片
    if kept_ratio > 0.98:
        return None
    return {
        "left": left,
        "top": top,
        "right": right,
        "bottom": bottom,
        "width": width,
        "height": height,
    }


# ==================== 网格拆分 ====================

def _validate_grid(rows: int, cols: int) -> None:
    if not isinstance(rows, int) or not isinstance(cols, int):
        raise ImageEditError("行数和列数必须是整数")
    if not (1 <= rows <= MAX_GRID_SIDE and 1 <= cols <= MAX_GRID_SIDE):
        raise ImageEditError(
            f"行数和列数需在 1-{MAX_GRID_SIDE} 之间"
        )
    if rows == 1 and cols == 1:
        raise ImageEditError("1×1 不需要拆分，直接用原图即可")
    if rows * cols > MAX_TILES:
        raise ImageEditError(f"一次最多拆成 {MAX_TILES} 张图片")


def image_info(att) -> dict[str, Any]:
    """返回图片宽高、格式和文件大小（宽高按 EXIF 方向修正）。"""
    path = attachment_path(att)
    try:
        with Image.open(path) as image:
            width, height = ImageOps.exif_transpose(image).size
            image_format = (image.format or "").upper()
            mode = image.mode
    except ImageEditError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to read image info: %s", path, exc_info=True)
        raise ImageEditError("无法读取这张图片的信息") from exc
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    return {
        "width": width,
        "height": height,
        "format": image_format,
        "mode": mode,
        "size": size,
    }


def split_image(att, rows: int = 3, cols: int = 3) -> list[dict[str, Any]]:
    """把附件图片按 rows×cols 等分，返回每张新图片的下载信息。"""
    _validate_grid(rows, cols)
    path = attachment_path(att)
    image = _open_rgb(path)
    width, height = image.size
    if width // cols < MIN_TILE_PIXELS or height // rows < MIN_TILE_PIXELS:
        raise ImageEditError(
            f"图片太小（{width}×{height}），无法拆成 {rows}×{cols}"
        )

    base = _base_name(att)
    results: list[dict[str, Any]] = []
    for row in range(rows):
        top = round(row * height / rows)
        bottom = round((row + 1) * height / rows)
        for col in range(cols):
            left = round(col * width / cols)
            right = round((col + 1) * width / cols)
            tile = image.crop((left, top, right, bottom))
            index = row * cols + col + 1
            results.append(
                save_generated_bytes(
                    _to_jpeg_bytes(tile),
                    f"{base}_{index}.jpg",
                    ".jpg",
                )
            )
    return results


# ==================== 自动拆分 / 去留白 ====================

def auto_split_image(
    att, max_regions: int = MAX_AUTO_REGIONS
) -> list[dict[str, Any]]:
    """自动识别画面边界并逐块裁剪，返回每张新图片的下载信息。"""
    if not isinstance(max_regions, int) or not (1 <= max_regions <= MAX_AUTO_REGIONS):
        max_regions = MAX_AUTO_REGIONS

    path = attachment_path(att)
    image = _open_rgb(path)
    regions = detect_regions(image)
    if not regions:
        raise ImageEditError(
            "没有检测到可以拆分的多个画面（没有找到纯色分隔带）。"
            "规则的九宫格可以用 split 指定行列；只想裁某一块可以用 crop。"
        )

    if len(regions) == 1:
        region = regions[0]
        image_width, image_height = image.size
        kept_ratio = (region["width"] * region["height"]) / float(
            image_width * image_height
        )
        if kept_ratio > 0.98:
            raise ImageEditError(
                "没有检测到可以拆分的多个画面。"
                "规则的九宫格可以用 split 指定行列；只想裁某一块可以用 crop。"
            )

    regions = regions[:max_regions]

    base = _base_name(att)
    results: list[dict[str, Any]] = []
    for index, region in enumerate(regions, start=1):
        tile = image.crop(
            (region["left"], region["top"], region["right"], region["bottom"])
        )
        result = save_generated_bytes(
            _to_jpeg_bytes(tile), f"{base}_自动{index}.jpg", ".jpg"
        )
        result["region"] = region
        results.append(result)
    return results


def trim_image(att) -> dict[str, Any]:
    """去掉图片四周的纯色留白，返回新图片的下载信息。"""
    path = attachment_path(att)
    image = _open_rgb(path)
    box = detect_content_box(image)
    if box is None:
        raise ImageEditError("图片四周没有可裁掉的纯色留白")

    base = _base_name(att)
    result = save_generated_bytes(
        _to_jpeg_bytes(
            image.crop((box["left"], box["top"], box["right"], box["bottom"]))
        ),
        f"{base}_去边.jpg",
        ".jpg",
    )
    result["region"] = box
    return result


# ==================== 裁剪 ====================

def _validate_percent(value: float, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ImageEditError(f"{label}必须是 0-100 的数字") from exc
    if not (0 <= number <= 100):
        raise ImageEditError(f"{label}必须在 0-100 之间")
    return number


def _validate_pixel(value: float, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ImageEditError(f"{label}必须是像素数值") from exc
    if not np.isfinite(number) or number < 0:
        raise ImageEditError(f"{label}必须是非负像素值")
    return number


def crop_image(
    att,
    left: float = 0,
    top: float = 0,
    right: float = 100,
    bottom: float = 100,
    unit: str = "percent",
) -> dict[str, Any]:
    """按百分比或像素坐标裁剪附件图片，返回新图片的下载信息。"""
    unit = (unit or "percent").strip().lower()
    if unit not in ("percent", "pixel"):
        raise ImageEditError("unit 只能是 percent（百分比）或 pixel（像素）")

    path = attachment_path(att)
    image = _open_rgb(path)
    width, height = image.size

    if unit == "percent":
        left = _validate_percent(left, "左边界")
        top = _validate_percent(top, "上边界")
        right = _validate_percent(right, "右边界")
        bottom = _validate_percent(bottom, "下边界")
        if right <= left:
            raise ImageEditError("右边界必须大于左边界")
        if bottom <= top:
            raise ImageEditError("下边界必须大于上边界")
        box = (
            round(width * left / 100),
            round(height * top / 100),
            round(width * right / 100),
            round(height * bottom / 100),
        )
    else:
        left = round(_validate_pixel(left, "左边界"))
        top = round(_validate_pixel(top, "上边界"))
        right = round(_validate_pixel(right, "右边界"))
        bottom = round(_validate_pixel(bottom, "下边界"))
        if not (0 <= left < right <= width and 0 <= top < bottom <= height):
            raise ImageEditError(
                f"裁剪坐标超出图片范围（图片宽 {width}、高 {height}）"
            )
        box = (left, top, right, bottom)

    if box[2] - box[0] < MIN_TILE_PIXELS or box[3] - box[1] < MIN_TILE_PIXELS:
        raise ImageEditError("裁剪区域太小，请放宽范围后重试")

    base = _base_name(att)
    return save_generated_bytes(
        _to_jpeg_bytes(image.crop(box)),
        f"{base}_裁剪.jpg",
        ".jpg",
    )
