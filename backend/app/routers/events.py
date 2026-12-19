"""日程事件 API 路由"""
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import Event
from ..models.account import Account
from ..auth import get_current_account
from ..sharing_utils import (
    build_access_filter,
    can_access_item,
    can_modify_item,
    creator_group_id,
    shared_with_to_json,
    shared_with_from_json,
)
from ..services.notification_service import notify_new_share, share_snapshot

router = APIRouter(prefix="/api/events", tags=["events"])

REPEAT_RULES = ("none", "daily", "weekly", "monthly", "yearly")


class EventCreate(BaseModel):
    """创建事件请求"""
    title: str
    description: Optional[str] = None
    start_time: str  # YYYY-MM-DD HH:MM
    end_time: Optional[str] = None
    all_day: bool = False
    remind_before: int = 30
    repeat_rule: str = "none"
    scope: str = "shared"  # personal/shared
    shared_with: Optional[list[str]] = None

    @field_validator("scope")
    @classmethod
    def check_scope(cls, v: str) -> str:
        if v not in ("personal", "shared"):
            raise ValueError("可见范围必须为 personal / shared")
        return v

    @field_validator("repeat_rule")
    @classmethod
    def check_repeat_rule(cls, v: str) -> str:
        if v not in REPEAT_RULES:
            raise ValueError(f"重复规则必须为 {' / '.join(REPEAT_RULES)}")
        return v

    @field_validator("remind_before")
    @classmethod
    def check_remind_before(cls, v: int) -> int:
        if v < 0:
            raise ValueError("提前提醒分钟数不能为负数")
        return v


class EventUpdate(BaseModel):
    """更新事件请求"""
    title: Optional[str] = None
    description: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    all_day: Optional[bool] = None
    remind_before: Optional[int] = None
    repeat_rule: Optional[str] = None
    scope: Optional[str] = None
    shared_with: Optional[list[str]] = None

    @field_validator("scope")
    @classmethod
    def check_scope(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in ("personal", "shared"):
            raise ValueError("可见范围必须为 personal / shared")
        return v

    @field_validator("repeat_rule")
    @classmethod
    def check_repeat_rule(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in REPEAT_RULES:
            raise ValueError(f"重复规则必须为 {' / '.join(REPEAT_RULES)}")
        return v

    @field_validator("remind_before")
    @classmethod
    def check_remind_before(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 0:
            raise ValueError("提前提醒分钟数不能为负数")
        return v


class EventResponse(BaseModel):
    """事件响应"""
    id: int
    title: str
    description: Optional[str]
    start_time: datetime
    end_time: Optional[datetime]
    all_day: bool
    remind_before: int
    repeat_rule: str
    scope: str
    shared_with: list[str] = Field(default_factory=list)
    created_by: str
    group_id: Optional[int] = None

    class Config:
        from_attributes = True

    @classmethod
    def from_orm_model(cls, event: Event) -> "EventResponse":
        return cls(
            id=event.id,
            title=event.title,
            description=event.description,
            start_time=event.start_time,
            end_time=event.end_time,
            all_day=event.all_day,
            remind_before=event.remind_before,
            repeat_rule=event.repeat_rule,
            scope=event.scope,
            shared_with=shared_with_from_json(event.shared_with),
            created_by=event.created_by,
            group_id=event.group_id,
        )


def _parse_datetime(value: str, label: str = "时间") -> datetime:
    for fmt in (
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    raise HTTPException(
        status_code=422, detail=f"{label}格式应为 YYYY-MM-DD HH:MM"
    )


def _parse_query_date(value: str, label: str = "日期") -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(
            status_code=422, detail=f"{label}格式应为 YYYY-MM-DD"
        )


@router.post("/", response_model=EventResponse)
async def create_event(
    event_data: EventCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """创建事件"""
    shared_with_json = (
        shared_with_to_json(event_data.shared_with)
        if event_data.scope == "shared" and event_data.shared_with
        else None
    )
    event = Event(
        title=event_data.title,
        description=event_data.description,
        start_time=_parse_datetime(event_data.start_time, "开始时间"),
        end_time=(
            _parse_datetime(event_data.end_time, "结束时间")
            if event_data.end_time
            else None
        ),
        all_day=event_data.all_day,
        remind_before=event_data.remind_before,
        repeat_rule=event_data.repeat_rule,
        scope=event_data.scope,
        shared_with=shared_with_json,
        created_by=str(account.id),
        group_id=(
            account.group_id
            if event_data.scope == "shared" and not shared_with_json
            else None
        ),
    )
    db.add(event)
    await db.flush()
    await notify_new_share(db, event, actor_id=account.id, domain="event")
    await db.commit()
    await db.refresh(event)
    return EventResponse.from_orm_model(event)


@router.get("/", response_model=list[EventResponse])
async def list_events(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取事件列表（同组共享 + 指定用户共享 + 个人）"""
    query = select(Event)

    # 可见：自己创建的 + 组内共享 + 指定共享给自己的
    query = query.where(build_access_filter(Event, str(account.id), account.group_id))

    start = None
    end = None
    if start_date:
        start = _parse_query_date(start_date, "开始日期")
    if end_date:
        # 将结束日期设为当天 23:59:59，确保包含该日全天的事件
        end = _parse_query_date(end_date, "结束日期").replace(
            hour=23, minute=59, second=59
        )

    # 构建日期过滤条件
    if start is not None and end is not None:
        if start > end:
            raise HTTPException(status_code=422, detail="开始日期不能晚于结束日期")
        # 匹配：事件开始时间在范围内 或 跨天事件（end_time 在范围内）
        query = query.where(or_(
            Event.start_time.between(start, end),
            Event.end_time.between(start, end),
        ))
    elif start is not None:
        query = query.where(Event.start_time >= start)
    elif end is not None:
        query = query.where(Event.start_time <= end)

    query = query.order_by(Event.start_time)
    result = await db.execute(query)
    return [EventResponse.from_orm_model(event) for event in result.scalars().all()]


@router.get("/{event_id}", response_model=EventResponse)
async def get_event(
    event_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取单个事件"""
    event = await db.get(Event, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="事件不存在")

    if not can_access_item(event, account.id, account.group_id):
        raise HTTPException(status_code=403, detail="无权访问此事件")

    return EventResponse.from_orm_model(event)


@router.put("/{event_id}", response_model=EventResponse)
async def update_event(
    event_id: int,
    event_data: EventUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """更新事件"""
    event = await db.get(Event, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="事件不存在")

    # 权限检查：仅创建者或管理员可修改
    if not can_modify_item(event, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权修改此事件")

    before_share = share_snapshot(event)
    fields = event_data.model_fields_set

    if "title" in fields:
        title = (event_data.title or "").strip()
        if not title:
            raise HTTPException(status_code=422, detail="事件标题不能为空")
        event.title = title
    if "description" in fields:
        event.description = event_data.description
    if "start_time" in fields and event_data.start_time is not None:
        event.start_time = _parse_datetime(event_data.start_time, "开始时间")
    if "end_time" in fields:
        event.end_time = (
            _parse_datetime(event_data.end_time, "结束时间")
            if event_data.end_time
            else None
        )
    if "all_day" in fields and event_data.all_day is not None:
        event.all_day = event_data.all_day
    if "remind_before" in fields and event_data.remind_before is not None:
        event.remind_before = event_data.remind_before
    if "repeat_rule" in fields and event_data.repeat_rule is not None:
        event.repeat_rule = event_data.repeat_rule

    if "scope" in fields or "shared_with" in fields:
        effective_scope = (
            event_data.scope
            if "scope" in fields and event_data.scope is not None
            else (
                "shared"
                if "shared_with" in fields and event_data.shared_with
                else event.scope
            )
        )
        if "shared_with" in fields:
            effective_shared = (
                shared_with_to_json(event_data.shared_with)
                if event_data.shared_with
                else None
            )
        else:
            effective_shared = event.shared_with

        if effective_scope == "personal":
            event.scope = "personal"
            event.shared_with = None
            event.group_id = None
        else:
            event.scope = "shared"
            event.shared_with = effective_shared
            event.group_id = (
                None
                if effective_shared
                else await creator_group_id(
                    db, event.created_by, str(account.id), account.group_id
                )
            )

    event.updated_at = datetime.now(timezone.utc)
    await notify_new_share(
        db, event, actor_id=account.id, domain="event", before=before_share
    )
    await db.commit()
    await db.refresh(event)
    return EventResponse.from_orm_model(event)


@router.delete("/{event_id}")
async def delete_event(
    event_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """删除事件"""
    event = await db.get(Event, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="事件不存在")

    # 权限检查：仅创建者或管理员可删除
    if not can_modify_item(event, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权删除此事件")

    await db.delete(event)
    await db.commit()
    return {"status": "ok", "message": f"已删除事件「{event.title}」"}
