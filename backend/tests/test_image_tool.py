"""image_tool（九宫格拆分 / 自动裁切 / 裁剪 / 尺寸查询）测试"""
import random
import re
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.agent.context import (
    current_account_id,
    current_attachment_ids,
    current_group_id,
    current_is_admin,
)
from backend.app.config import get_settings
from backend.app.models.account import Account
from backend.app.models.chat_attachment import ChatAttachment
from backend.app.models.dish import Dish
from backend.app.models.group import UserGroup
from backend.app.services import photo_scan_service
from backend.app.services.vision_utils import ImageJsonResult

TEST_DATABASE_URL = "sqlite+aiosqlite:///./data/sqlite/test.db"
test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)

GRID_COLORS = [
    (200, 30, 30), (30, 200, 30), (30, 30, 200),
    (200, 200, 30), (200, 30, 200), (30, 200, 200),
    (120, 60, 20), (60, 120, 20), (20, 60, 120),
]


@pytest.fixture
def files_dir(tmp_path, monkeypatch):
    """把 FILES_DIR 指到临时目录，避免污染 data/files"""
    monkeypatch.setattr(get_settings(), "FILES_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
async def image_context(db_session, files_dir, monkeypatch):
    """切到测试库、设置账户上下文，并把各模块的会话工厂指向测试库"""
    import backend.app.agent.image_tools as image_tools
    import backend.app.agent.tools as agent_tools
    import backend.app.services.file_edit_service as file_edit_service

    db_session.add(UserGroup(id=1, name="图片测试组"))
    db_session.add(
        Account(
            id=1,
            token="image_token",
            nickname="图片测试",
            role="admin",
            group_id=1,
        )
    )
    await db_session.commit()

    def test_session_factory():
        return AsyncSession(test_engine, expire_on_commit=False)

    monkeypatch.setattr(image_tools, "async_session_factory", test_session_factory)
    monkeypatch.setattr(agent_tools, "async_session_factory", test_session_factory)
    monkeypatch.setattr(
        file_edit_service, "async_session_factory", test_session_factory
    )

    current_account_id.set("1")
    current_group_id.set(1)
    current_is_admin.set(True)
    current_attachment_ids.set(())
    yield image_tools
    current_account_id.set(None)
    current_group_id.set(None)
    current_is_admin.set(False)
    current_attachment_ids.set(())


def _make_grid_photo(files_dir: Path, side: int = 600) -> Path:
    """生成一张 3×3 九宫格测试图片（每格颜色不同）"""
    path = files_dir / "chat" / "grid.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (side, side), "white")
    draw = ImageDraw.Draw(image)
    cell = side // 3
    for row in range(3):
        for col in range(3):
            draw.rectangle(
                [col * cell, row * cell, (col + 1) * cell - 1, (row + 1) * cell - 1],
                fill=GRID_COLORS[row * 3 + col],
            )
    image.save(path, "JPEG", quality=95)
    return path


async def _add_attachment(
    db_session,
    att_id: int,
    filename: str,
    stored_name: str,
    *,
    kind: str = "image",
    mime_type: str = "image/jpeg",
) -> None:
    db_session.add(
        ChatAttachment(
            id=att_id,
            account_id=1,
            filename=filename,
            stored_name=stored_name,
            url=f"/files/{stored_name}",
            mime_type=mime_type,
            size=1024,
            kind=kind,
        )
    )
    await db_session.commit()


async def _generated_rows() -> list[ChatAttachment]:
    async with AsyncSession(test_engine) as session:
        result = await session.execute(
            select(ChatAttachment).where(
                ChatAttachment.url.like("/files/chat/generated/%")
            )
        )
        return list(result.scalars().all())


def _tile_path(row: ChatAttachment) -> Path:
    return Path(get_settings().FILES_DIR) / row.stored_name


@pytest.mark.asyncio
async def test_split_nine_grid_into_nine_images(
    image_context, db_session, files_dir
):
    from backend.app.agent.image_tools import image_tool

    _make_grid_photo(files_dir)
    await _add_attachment(db_session, 201, "九宫格.jpg", "chat/grid.jpg")
    current_attachment_ids.set((201,))

    result = await image_tool.ainvoke({"action": "split"})

    assert "拆成 3×3 共 9 张图片" in result
    assert result.count("附件 id=") == 9

    rows = await _generated_rows()
    assert len(rows) == 9
    for row in rows:
        assert row.kind == "image"
        assert row.account_id == 1
        assert row.filename.startswith("九宫格_")
        assert row.url.startswith("/files/chat/generated/")
        tile_path = _tile_path(row)
        assert tile_path.is_file()
        with Image.open(tile_path) as tile:
            assert tile.size == (200, 200)


@pytest.mark.asyncio
async def test_split_custom_grid_and_original_untouched(
    image_context, db_session, files_dir
):
    from backend.app.agent.image_tools import image_tool

    original = _make_grid_photo(files_dir)
    original_bytes = original.read_bytes()
    await _add_attachment(db_session, 202, "拼图.png", "chat/grid.jpg")
    current_attachment_ids.set((202,))

    result = await image_tool.ainvoke(
        {"action": "split", "rows": 2, "cols": 2}
    )

    assert "拆成 2×2 共 4 张图片" in result
    rows = await _generated_rows()
    assert len(rows) == 4
    for row in rows:
        with Image.open(_tile_path(row)) as tile:
            assert tile.size == (300, 300)
    # 原图不覆盖
    assert original.read_bytes() == original_bytes


@pytest.mark.asyncio
async def test_crop_by_percent(image_context, db_session, files_dir):
    from backend.app.agent.image_tools import image_tool

    _make_grid_photo(files_dir)
    await _add_attachment(db_session, 203, "九宫格.jpg", "chat/grid.jpg")
    current_attachment_ids.set((203,))

    result = await image_tool.ainvoke(
        {
            "action": "crop",
            "left": 0,
            "top": 0,
            "right": 50,
            "bottom": 50,
        }
    )

    assert "已裁剪" in result
    rows = await _generated_rows()
    assert len(rows) == 1
    with Image.open(_tile_path(rows[0])) as tile:
        assert tile.size == (300, 300)


@pytest.mark.asyncio
async def test_info_reports_dimensions(image_context, db_session, files_dir):
    from backend.app.agent.image_tools import image_tool

    _make_grid_photo(files_dir)
    await _add_attachment(db_session, 204, "九宫格.jpg", "chat/grid.jpg")
    current_attachment_ids.set((204,))

    result = await image_tool.ainvoke({"action": "info"})

    assert "600 × 高 600" in result
    assert "JPEG" in result


@pytest.mark.asyncio
async def test_non_image_attachment_is_rejected(
    image_context, db_session, files_dir
):
    from backend.app.agent.image_tools import image_tool

    path = files_dir / "chat" / "doc.bin"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"hello")
    await _add_attachment(
        db_session,
        205,
        "说明.txt",
        "chat/doc.bin",
        kind="file",
        mime_type="text/plain",
    )
    current_attachment_ids.set((205,))

    result = await image_tool.ainvoke({"action": "split"})

    assert "不是图片附件" in result


@pytest.mark.asyncio
async def test_multiple_current_images_require_explicit_id(
    image_context, db_session, files_dir
):
    from backend.app.agent.image_tools import image_tool

    _make_grid_photo(files_dir)
    await _add_attachment(db_session, 206, "a.jpg", "chat/grid.jpg")
    await _add_attachment(db_session, 207, "b.jpg", "chat/grid.jpg")
    current_attachment_ids.set((206, 207))

    result = await image_tool.ainvoke({"action": "split"})

    assert "attachment_id" in result


@pytest.mark.asyncio
async def test_invalid_grid_is_rejected(image_context, db_session, files_dir):
    from backend.app.agent.image_tools import image_tool

    _make_grid_photo(files_dir)
    await _add_attachment(db_session, 208, "九宫格.jpg", "chat/grid.jpg")
    current_attachment_ids.set((208,))

    result = await image_tool.ainvoke({"action": "split", "rows": 1, "cols": 1})

    assert "不需要拆分" in result


@pytest.mark.asyncio
async def test_split_images_can_be_fed_to_menu_scan(
    image_context, db_session, files_dir, monkeypatch
):
    """拆分后的 9 张图片作为新附件，可以一次性交给 menu_tool 的 scan"""
    from backend.app.agent.image_tools import image_tool
    from backend.app.agent.tools import menu_tool

    _make_grid_photo(files_dir)
    await _add_attachment(db_session, 209, "九宫格菜单.jpg", "chat/grid.jpg")
    current_attachment_ids.set((209,))

    await image_tool.ainvoke({"action": "split"})
    rows = await _generated_rows()
    assert len(rows) == 9
    ids = ",".join(str(row.id) for row in rows)

    async def fake_request(att, prompt):
        return ImageJsonResult(payload={"dish": {"name": f"菜{att.id}", "category": "other"}})

    monkeypatch.setattr(
        photo_scan_service, "request_image_json", fake_request
    )

    result = await menu_tool.ainvoke({"action": "scan", "attachment_ids": ids})

    assert "已从照片加入菜单库 9 道菜" in result
    async with AsyncSession(test_engine) as session:
        dishes = (await session.execute(select(Dish))).scalars().all()
        assert len(dishes) == 9
        image_urls = {dish.image_url for dish in dishes}
    assert image_urls == {row.url for row in rows}


# ==================== 自动识别画面 / 去留白 ====================


def _make_collage(
    files_dir: Path,
    cells: list[tuple[int, int, int, int]],
    *,
    size: tuple[int, int] = (900, 900),
) -> Path:
    """白色背景 + 指定矩形画面，模拟拼图/九宫格照片"""
    path = files_dir / "chat" / "collage.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    colors = [
        (200, 60, 50), (60, 160, 80), (70, 90, 190),
        (210, 180, 60), (160, 80, 170), (60, 170, 170),
        (120, 80, 40), (90, 130, 60), (60, 80, 130),
    ]
    for index, (left, top, right, bottom) in enumerate(cells):
        base = colors[index % len(colors)]
        draw.rectangle([left, top, right - 1, bottom - 1], fill=base)
        # 加一点纹理，接近真实照片
        for k in range(10):
            x = left + 8 + (k * 37) % max(1, right - left - 30)
            y = top + 8 + (k * 53) % max(1, bottom - top - 30)
            draw.ellipse(
                [x, y, x + 18, y + 14],
                fill=(max(0, base[0] - 40), min(255, base[1] + 30), base[2]),
            )
    image.save(path, "JPEG", quality=95)
    return path


def _make_margined_photo(files_dir: Path) -> Path:
    """四周白边、中间一块内容的照片"""
    path = files_dir / "chat" / "margined.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (600, 400), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([100, 80, 499, 319], fill=(120, 160, 90))
    draw.rectangle([140, 120, 459, 279], fill=(180, 90, 70))
    image.save(path, "JPEG", quality=95)
    return path


def _make_noisy_photo(files_dir: Path) -> Path:
    """没有分隔线的普通照片，auto 不应拆开"""
    path = files_dir / "chat" / "photo.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (600, 400), "white")
    draw = ImageDraw.Draw(image)
    random.seed(5)
    for _ in range(500):
        x = random.randint(0, 590)
        y = random.randint(0, 390)
        width = random.randint(8, 50)
        height = random.randint(8, 40)
        draw.rectangle(
            [x, y, x + width, y + height],
            fill=(
                random.randint(0, 255),
                random.randint(0, 255),
                random.randint(0, 255),
            ),
        )
    image.save(path, "JPEG", quality=95)
    return path


@pytest.mark.asyncio
async def test_auto_split_regular_grid(
    image_context, db_session, files_dir
):
    """规则九宫格：auto 不需要行列数也能识别出 9 个画面"""
    from backend.app.agent.image_tools import image_tool

    cells = []
    for row in range(3):
        for col in range(3):
            left = 10 + col * 300
            top = 10 + row * 300
            cells.append((left, top, left + 290, top + 290))
    _make_collage(files_dir, cells)
    await _add_attachment(db_session, 210, "九宫格.jpg", "chat/collage.jpg")
    current_attachment_ids.set((210,))

    result = await image_tool.ainvoke({"action": "auto"})

    assert "9 个画面" in result
    rows = await _generated_rows()
    assert len(rows) == 9
    for row in rows:
        with Image.open(_tile_path(row)) as tile:
            width, height = tile.size
        assert abs(width - 290) <= 3
        assert abs(height - 290) <= 3


@pytest.mark.asyncio
async def test_auto_split_irregular_collage(
    image_context, db_session, files_dir
):
    """不规则拼图：左列两张、右列一张，auto 识别出 3 个画面"""
    from backend.app.agent.image_tools import image_tool

    _make_collage(
        files_dir,
        [(10, 10, 310, 300), (10, 310, 310, 600), (320, 10, 890, 600)],
        size=(900, 620),
    )
    await _add_attachment(db_session, 211, "拼图.jpg", "chat/collage.jpg")
    current_attachment_ids.set((211,))

    result = await image_tool.ainvoke({"action": "auto"})

    assert "3 个画面" in result
    rows = await _generated_rows()
    assert len(rows) == 3
    sizes = []
    for row in rows:
        with Image.open(_tile_path(row)) as tile:
            sizes.append(tile.size)
    assert sorted(sizes) == [(300, 290), (300, 290), (570, 590)]


@pytest.mark.asyncio
async def test_auto_does_not_split_plain_photo(
    image_context, db_session, files_dir
):
    """普通照片没有分隔线时不应硬拆"""
    from backend.app.agent.image_tools import image_tool

    _make_noisy_photo(files_dir)
    await _add_attachment(db_session, 212, "照片.jpg", "chat/photo.jpg")
    current_attachment_ids.set((212,))

    result = await image_tool.ainvoke({"action": "auto"})

    assert "没有检测到可以拆分的多个画面" in result
    assert await _generated_rows() == []


@pytest.mark.asyncio
async def test_auto_with_single_margined_photo_is_trimmed(
    image_context, db_session, files_dir
):
    """只有一块内容 + 留白时，auto 按内容边界输出一张"""
    from backend.app.agent.image_tools import image_tool

    _make_margined_photo(files_dir)
    await _add_attachment(db_session, 213, "带白边.jpg", "chat/margined.jpg")
    current_attachment_ids.set((213,))

    result = await image_tool.ainvoke({"action": "auto"})

    assert "1 个画面" in result
    rows = await _generated_rows()
    assert len(rows) == 1
    with Image.open(_tile_path(rows[0])) as tile:
        width, height = tile.size
    assert abs(width - 400) <= 3
    assert abs(height - 240) <= 3


@pytest.mark.asyncio
async def test_trim_removes_uniform_margins(
    image_context, db_session, files_dir
):
    from backend.app.agent.image_tools import image_tool

    _make_margined_photo(files_dir)
    await _add_attachment(db_session, 214, "带白边.jpg", "chat/margined.jpg")
    current_attachment_ids.set((214,))

    result = await image_tool.ainvoke({"action": "trim"})

    assert "已去掉" in result
    rows = await _generated_rows()
    assert len(rows) == 1
    with Image.open(_tile_path(rows[0])) as tile:
        width, height = tile.size
    assert abs(width - 400) <= 3
    assert abs(height - 240) <= 3


@pytest.mark.asyncio
async def test_crop_by_pixel(image_context, db_session, files_dir):
    from backend.app.agent.image_tools import image_tool

    _make_grid_photo(files_dir)
    await _add_attachment(db_session, 215, "九宫格.jpg", "chat/grid.jpg")
    current_attachment_ids.set((215,))

    result = await image_tool.ainvoke(
        {
            "action": "crop",
            "unit": "pixel",
            "left": 100,
            "top": 50,
            "right": 400,
            "bottom": 300,
        }
    )

    assert "已裁剪" in result
    rows = await _generated_rows()
    assert len(rows) == 1
    with Image.open(_tile_path(rows[0])) as tile:
        assert tile.size == (300, 250)


@pytest.mark.asyncio
async def test_crop_pixel_out_of_range_is_rejected(
    image_context, db_session, files_dir
):
    from backend.app.agent.image_tools import image_tool

    _make_grid_photo(files_dir)
    await _add_attachment(db_session, 216, "九宫格.jpg", "chat/grid.jpg")
    current_attachment_ids.set((216,))

    result = await image_tool.ainvoke(
        {
            "action": "crop",
            "unit": "pixel",
            "left": 100,
            "top": 50,
            "right": 9999,
            "bottom": 300,
        }
    )

    assert "超出图片范围" in result


@pytest.mark.asyncio
async def test_auto_split_4x4_grid(image_context, db_session, files_dir):
    """4×4 宫格：逐格识别位置，裁出 16 张"""
    from backend.app.agent.image_tools import image_tool

    cells = []
    for row in range(4):
        for col in range(4):
            left = 10 + col * 210
            top = 10 + row * 210
            cells.append((left, top, left + 200, top + 200))
    _make_collage(files_dir, cells, size=(850, 850))
    await _add_attachment(db_session, 217, "4x4.jpg", "chat/collage.jpg")
    current_attachment_ids.set((217,))

    result = await image_tool.ainvoke({"action": "auto"})

    assert "16 个画面" in result
    rows = await _generated_rows()
    assert len(rows) == 16
    for row in rows:
        with Image.open(_tile_path(row)) as tile:
            width, height = tile.size
        assert abs(width - 200) <= 3
        assert abs(height - 200) <= 3


@pytest.mark.asyncio
async def test_auto_split_9x9_grid(image_context, db_session, files_dir):
    """9×9 宫格：81 格全部识别；数量很多时输出压缩成 id 列表"""
    from backend.app.agent.image_tools import image_tool

    cells = []
    for row in range(9):
        for col in range(9):
            left = 10 + col * 100
            top = 10 + row * 100
            cells.append((left, top, left + 90, top + 90))
    _make_collage(files_dir, cells, size=(910, 910))
    await _add_attachment(db_session, 218, "9x9.jpg", "chat/collage.jpg")
    current_attachment_ids.set((218,))

    result = await image_tool.ainvoke({"action": "auto"})

    assert "81 个画面" in result
    # 数量很多时不再逐张内嵌图片，改为一行 id，避免回复过长
    assert "![图片" not in result
    assert "附件 id 列表" in result
    ids_line = next(
        line for line in result.splitlines() if re.fullmatch(r"\d+(,\d+)*", line)
    )
    assert len(ids_line.split(",")) == 81
    rows = await _generated_rows()
    assert len(rows) == 81
    for row in rows:
        with Image.open(_tile_path(row)) as tile:
            width, height = tile.size
        assert abs(width - 90) <= 3
        assert abs(height - 90) <= 3


@pytest.mark.asyncio
async def test_auto_split_non_square_grid(image_context, db_session, files_dir):
    """非正方形宫格（6 列 × 3 行、每格 150×190）也能逐格识别"""
    from backend.app.agent.image_tools import image_tool

    cols, rows = 6, 3
    cell_w, cell_h, gap, margin = 150, 190, 12, 10
    cells = []
    for row in range(rows):
        for col in range(cols):
            left = margin + col * (cell_w + gap)
            top = margin + row * (cell_h + gap)
            cells.append((left, top, left + cell_w, top + cell_h))
    _make_collage(
        files_dir,
        cells,
        size=(
            margin * 2 + cols * cell_w + (cols - 1) * gap,
            margin * 2 + rows * cell_h + (rows - 1) * gap,
        ),
    )
    await _add_attachment(db_session, 221, "6x3.jpg", "chat/collage.jpg")
    current_attachment_ids.set((221,))

    result = await image_tool.ainvoke({"action": "auto"})

    assert "18 个画面" in result
    rows_out = await _generated_rows()
    assert len(rows_out) == 18
    for row in rows_out:
        with Image.open(_tile_path(row)) as tile:
            width, height = tile.size
        assert abs(width - cell_w) <= 3
        assert abs(height - cell_h) <= 3


@pytest.mark.asyncio
async def test_auto_regions_feed_menu_scan_at_scale(
    image_context, db_session, files_dir, monkeypatch
):
    """4×4 菜品拼图：自动裁出的 16 张可以整批交给 menu_tool 识别入库"""
    from backend.app.agent.image_tools import image_tool
    from backend.app.agent.tools import menu_tool

    cells = []
    for row in range(4):
        for col in range(4):
            left = 10 + col * 210
            top = 10 + row * 210
            cells.append((left, top, left + 200, top + 200))
    _make_collage(files_dir, cells, size=(850, 850))
    await _add_attachment(db_session, 219, "菜品拼图.jpg", "chat/collage.jpg")
    current_attachment_ids.set((219,))

    await image_tool.ainvoke({"action": "auto"})
    rows = await _generated_rows()
    assert len(rows) == 16
    ids = ",".join(str(row.id) for row in rows)

    async def fake_request(att, prompt):
        return ImageJsonResult(
            payload={"dish": {"name": f"菜{att.id}", "category": "other"}}
        )

    monkeypatch.setattr(photo_scan_service, "request_image_json", fake_request)

    result = await menu_tool.ainvoke({"action": "scan", "attachment_ids": ids})

    assert "已从照片加入菜单库 16 道菜" in result
    async with AsyncSession(test_engine) as session:
        dishes = (await session.execute(select(Dish))).scalars().all()
        assert len(dishes) == 16
        assert {dish.image_url for dish in dishes} == {row.url for row in rows}


@pytest.mark.asyncio
async def test_auto_crop_keeps_content_on_near_white_background(
    image_context, db_session, files_dir
):
    """接近白色的底色上，底部的菜名/说明不能被当成留白裁掉"""
    from backend.app.agent.image_tools import image_tool

    path = files_dir / "chat" / "labeled.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (900, 900), "white")
    draw = ImageDraw.Draw(image)
    colors = [(200, 80, 60), (70, 150, 80), (80, 100, 190), (210, 170, 70)]
    index = 0
    for row in range(2):
        for col in range(2):
            left, top = 20 + col * 440, 20 + row * 440
            draw.rectangle([left, top, left + 399, top + 399], fill=(247, 245, 239))
            draw.ellipse([left + 70, top + 50, left + 330, top + 280], fill=colors[index])
            # 底部的“菜名”条：只占一行的一小部分，但绝不能被裁掉
            draw.rectangle(
                [left + 40, top + 340, left + 240, top + 365], fill=(30, 30, 30)
            )
            index += 1
    image.save(path, "JPEG", quality=95)
    await _add_attachment(db_session, 220, "带菜名.jpg", "chat/labeled.jpg")
    current_attachment_ids.set((220,))

    result = await image_tool.ainvoke({"action": "auto"})

    assert "4 个画面" in result
    rows = await _generated_rows()
    assert len(rows) == 4
    for row in rows:
        with Image.open(_tile_path(row)) as tile:
            width, height = tile.size
            gray = tile.convert("L")
        # 每块都覆盖碟子 + 菜名条的主体区域
        assert width >= 280
        assert height >= 300
        # 底部区域必须保留深色文字（而不是整块留白）
        bottom = gray.crop((0, height - 40, width, height))
        assert bottom.getextrema()[0] < 100
