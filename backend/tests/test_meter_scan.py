"""rental_tool 水电表照片识别（scan_meter）测试"""
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.agent.context import (
    current_account_id,
    current_attachment_ids,
    current_group_id,
    current_is_admin,
)
from backend.app.models.account import Account
from backend.app.models.chat_attachment import ChatAttachment
from backend.app.models.group import UserGroup
from backend.app.models.rental import MeterReading
from backend.app.services.meter_scan_service import (
    AttachmentScan,
    MeterCandidate,
    extract_json_object,
    parse_meter_scan_payload,
)

TEST_DATABASE_URL = "sqlite+aiosqlite:///./data/sqlite/test.db"
test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)


@pytest.fixture
async def scan_context(db_session, monkeypatch):
    """把租户工具切到测试库，并提供管理员账户上下文"""
    import backend.app.agent.tools as agent_tools

    db_session.add(UserGroup(id=1, name="水电测试组"))
    db_session.add(
        Account(
            id=1,
            token="scan_token",
            nickname="水电测试",
            role="admin",
            group_id=1,
        )
    )
    await db_session.commit()

    def test_session_factory():
        return AsyncSession(test_engine, expire_on_commit=False)

    monkeypatch.setattr(agent_tools, "async_session_factory", test_session_factory)
    current_account_id.set("1")
    current_group_id.set(1)
    current_is_admin.set(True)
    current_attachment_ids.set(())
    yield agent_tools
    current_account_id.set(None)
    current_group_id.set(None)
    current_is_admin.set(False)
    current_attachment_ids.set(())


async def _add_photo(db_session, attachment_id: int, filename: str) -> None:
    db_session.add(
        ChatAttachment(
            id=attachment_id,
            account_id=1,
            filename=filename,
            stored_name=f"chat/{attachment_id}.jpg",
            url=f"/files/chat/{attachment_id}.jpg",
            mime_type="image/jpeg",
            size=1024,
            kind="image",
        )
    )
    await db_session.commit()


def _fake_scan(mapping: dict[int, dict[str, float]]):
    """按附件 id 返回预设读数，替代真实视觉模型"""

    async def fake_scan_meter_images(images):
        scans = []
        for att in images:
            readings = mapping.get(att.id, {})
            scans.append(
                AttachmentScan(
                    attachment_id=att.id,
                    filename=att.filename,
                    meters=[
                        MeterCandidate(
                            meter_type=meter_type,
                            value=value,
                            confidence=0.92,
                            attachment_id=att.id,
                            filename=att.filename,
                        )
                        for meter_type, value in readings.items()
                    ],
                )
            )
        return scans

    return fake_scan_meter_images


@pytest.mark.asyncio
async def test_scan_meter_records_readings_from_message_images(
    scan_context, db_session, monkeypatch
):
    """直接上传三张表照片（不指定附件 id）即可一次记录三条读数"""
    from backend.app.agent.tools import rental_tool

    await _add_photo(db_session, 11, "凉水表.jpg")
    await _add_photo(db_session, 12, "热水表.jpg")
    await _add_photo(db_session, 13, "电表.jpg")
    current_attachment_ids.set((11, 12, 13))
    monkeypatch.setattr(
        scan_context,
        "scan_meter_images",
        _fake_scan(
            {
                11: {"cold_water": 88.6},
                12: {"hot_water": 33.2},
                13: {"electricity": 1200.5},
            }
        ),
    )

    result = await rental_tool.ainvoke(
        {"action": "scan_meter", "reading_date": "2026-12-05"}
    )

    assert "已记录" in result
    assert "电表: 1200.5 度" in result
    assert "凉水表: 88.6 吨" in result
    assert "热水表: 33.2 吨" in result

    async with AsyncSession(test_engine) as session:
        reading = await session.scalar(
            select(MeterReading).where(MeterReading.reading_date == _date("2026-12-05"))
        )
        assert reading is not None
        assert reading.electricity_reading == 1200.5
        assert reading.cold_water_reading == 88.6
        assert reading.hot_water_reading == 33.2
        assert "照片识别" in (reading.notes or "")


@pytest.mark.asyncio
async def test_scan_meter_carries_forward_missing_meter(
    scan_context, db_session, monkeypatch
):
    """只拍凉水表时，未拍到的表沿用上次读数并标注出来"""
    from backend.app.agent.tools import rental_tool

    db_session.add(
        MeterReading(
            reading_date=_date("2026-11-05"),
            electricity_reading=1000,
            cold_water_reading=100,
            hot_water_reading=50,
            created_by="1",
            group_id=1,
        )
    )
    await db_session.commit()
    await _add_photo(db_session, 21, "凉水表.jpg")
    current_attachment_ids.set((21,))
    monkeypatch.setattr(
        scan_context,
        "scan_meter_images",
        _fake_scan({21: {"cold_water": 120}}),
    )

    result = await rental_tool.ainvoke(
        {"action": "scan_meter", "reading_date": "2026-12-05"}
    )

    assert "已记录" in result
    assert "沿用上次读数" in result

    async with AsyncSession(test_engine) as session:
        reading = await session.scalar(
            select(MeterReading).where(MeterReading.reading_date == _date("2026-12-05"))
        )
        assert reading.cold_water_reading == 120
        assert reading.electricity_reading == 1000
        assert reading.hot_water_reading == 50
        assert "沿用上次读数" in (reading.notes or "")


@pytest.mark.asyncio
async def test_scan_meter_rejects_reading_lower_than_last(
    scan_context, db_session, monkeypatch
):
    """读数小于上次记录时视为误读，不写库"""
    from backend.app.agent.tools import rental_tool

    db_session.add(
        MeterReading(
            reading_date=_date("2026-11-05"),
            electricity_reading=1000,
            cold_water_reading=100,
            hot_water_reading=50,
            created_by="1",
            group_id=1,
        )
    )
    await db_session.commit()
    await _add_photo(db_session, 31, "电表.jpg")
    current_attachment_ids.set((31,))
    monkeypatch.setattr(
        scan_context,
        "scan_meter_images",
        _fake_scan({31: {"electricity": 900}}),
    )

    result = await rental_tool.ainvoke(
        {"action": "scan_meter", "reading_date": "2026-12-05"}
    )

    assert "小于上次读数" in result
    assert "未采用" in result

    async with AsyncSession(test_engine) as session:
        readings = (
            await session.execute(select(MeterReading))
        ).scalars().all()
        assert len(readings) == 1
        assert readings[0].reading_date == _date("2026-11-05")


@pytest.mark.asyncio
async def test_scan_meter_updates_same_day_record(
    scan_context, db_session, monkeypatch
):
    """同一天已有记录时只更新拍到的表，其余保持原值"""
    from backend.app.agent.tools import rental_tool

    today_reading = MeterReading(
        reading_date=_date("2026-12-05"),
        electricity_reading=1000,
        cold_water_reading=100,
        hot_water_reading=50,
        created_by="1",
        group_id=1,
    )
    db_session.add(today_reading)
    await db_session.commit()
    await _add_photo(db_session, 41, "热水表.jpg")
    current_attachment_ids.set((41,))
    monkeypatch.setattr(
        scan_context,
        "scan_meter_images",
        _fake_scan({41: {"hot_water": 55}}),
    )

    result = await rental_tool.ainvoke(
        {"action": "scan_meter", "reading_date": "2026-12-05"}
    )

    assert "已更新" in result
    assert "保留原记录" in result

    async with AsyncSession(test_engine) as session:
        reading = await session.scalar(
            select(MeterReading).where(MeterReading.reading_date == _date("2026-12-05"))
        )
        assert reading.hot_water_reading == 55
        assert reading.electricity_reading == 1000
        assert reading.cold_water_reading == 100


def test_parse_meter_scan_payload_handles_code_fence_and_percent():
    """模型输出带代码块/百分比置信度时也能正确解析"""
    text = """```json
    {
      "meters": [
        {"type": "cold_water", "value": "123.4 m³", "confidence": 90, "evidence": "蓝色表盘"},
        {"type": "电表", "value": 1200.5, "confidence": 0.88, "evidence": "数字屏 kWh"},
        {"type": "unknown", "value": 1, "confidence": 0.9}
      ],
      "notes": "只看到凉水表"
    }
    ```"""
    payload = extract_json_object(text)
    assert payload is not None

    meters, note = parse_meter_scan_payload(payload, attachment_id=1, filename="a.jpg")
    assert len(meters) == 2
    assert meters[0].meter_type == "cold_water"
    assert meters[0].value == 123.4
    assert meters[0].confidence == pytest.approx(0.9)
    assert meters[1].meter_type == "electricity"
    assert meters[1].value == 1200.5
    assert note == "只看到凉水表"


def _date(value: str):
    from datetime import datetime

    return datetime.strptime(value, "%Y-%m-%d").date()
