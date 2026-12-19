"""离线快照 API 路由 — 供移动端离线查看的只读数据摘要

移动端（Android 本地兜底页 / 鸿蒙后台任务）与 Web 离线模式共用：
一次请求返回当前账号可见的近期日程、未完成待办、纪念日倒计时、
进行中的任务、未购买购物清单、愿望清单、可点菜品、未读通知和长期记忆。
数据只读，所有写操作（尤其是共享功能）仍必须在线。
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_account
from ..database import get_db
from ..models.account import Account
from ..models.anniversary import Anniversary
from ..models.dish import Dish
from ..models.event import Event
from ..models.memory import Memory
from ..models.notification import Notification
from ..models.shopping import ShoppingItem
from ..models.task import Task
from ..models.todo import Todo
from ..models.wish import WishItem
from ..services.notification_service import link_from_json
from ..sharing_utils import build_access_filter, build_group_only_filter
from ..utils.lunar import anniversary_countdown

router = APIRouter(prefix="/api/offline", tags=["offline"])

SHANGHAI_TZ = timezone(timedelta(hours=8))
SNAPSHOT_DAYS = 30

WISH_STATUS_LABELS = {"wanted": "想要", "planned": "已准备", "received": "已实现"}


class OfflineEvent(BaseModel):
    id: int
    title: str
    start_time: str
    end_time: Optional[str] = None
    all_day: bool = False


class OfflineTodo(BaseModel):
    id: int
    title: str
    due_date: Optional[str] = None
    priority: str = "medium"


class OfflineAnniversary(BaseModel):
    id: int
    title: str
    date: str
    days_until: int
    countdown_label: str
    label: Optional[str] = None


class OfflineTask(BaseModel):
    id: int
    content: str
    priority: str
    progress: int
    end_date: Optional[str] = None


class OfflineShopping(BaseModel):
    id: int
    name: str
    category: str


class OfflineWish(BaseModel):
    id: int
    title: str
    category: str
    status: str
    price: Optional[float] = None


class OfflineDish(BaseModel):
    id: int
    name: str
    category: str


class OfflineNotification(BaseModel):
    id: int
    kind: str
    title: str
    body: Optional[str] = None
    link: Optional[dict[str, Any]] = None
    created_at: Optional[str] = None


class OfflineMemory(BaseModel):
    id: int
    content: str
    category: str


class OfflineSnapshot(BaseModel):
    generated_at: str
    account_nickname: str
    events: list[OfflineEvent] = []
    todos: list[OfflineTodo] = []
    anniversaries: list[OfflineAnniversary] = []
    tasks: list[OfflineTask] = []
    shopping: list[OfflineShopping] = []
    wishes: list[OfflineWish] = []
    dishes: list[OfflineDish] = []
    notifications: list[OfflineNotification] = []
    memories: list[OfflineMemory] = []


def _upcoming_occurrences(
    events: list[Event],
    start_dt: datetime,
    end_dt: datetime,
) -> list[tuple[datetime, Event]]:
    """把未来窗口内的日程（含重复规则展开）按时间排序"""
    occurrences: list[tuple[datetime, Event]] = []
    start_date = start_dt.date()
    end_date = end_dt.date()
    for event in events:
        if event.start_time is None:
            continue
        rule = (event.repeat_rule or "none").lower()
        if rule == "none":
            if start_dt <= event.start_time <= end_dt:
                occurrences.append((event.start_time, event))
            continue

        original = event.start_time
        day = max(start_date, original.date())
        while day <= end_date:
            matched = False
            if rule == "daily":
                matched = True
            elif rule == "weekly":
                matched = original.weekday() == day.weekday()
            elif rule == "monthly":
                last_day = calendar.monthrange(day.year, day.month)[1]
                matched = day.day == min(original.day, last_day)
            elif rule == "yearly":
                last_day = calendar.monthrange(day.year, original.month)[1]
                matched = (
                    day.month == original.month
                    and day.day == min(original.day, last_day)
                )
            if matched:
                occurrence = datetime.combine(day, original.time())
                if start_dt <= occurrence <= end_dt and occurrence >= original:
                    occurrences.append((occurrence, event))
            day += timedelta(days=1)
    occurrences.sort(key=lambda pair: (pair[0], pair[1].id))
    return occurrences


@router.get("/snapshot", response_model=OfflineSnapshot)
async def get_offline_snapshot(
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """返回当前账号的只读离线快照"""
    now_local = datetime.now(SHANGHAI_TZ)
    now_naive = now_local.replace(tzinfo=None)
    today: date = now_local.date()
    end_dt = now_naive + timedelta(days=SNAPSHOT_DAYS)

    # 日程：到今天起 30 天内（含重复事件展开）
    event_rows = list(
        (
            await db.execute(
                select(Event).where(
                    build_access_filter(Event, account.id, account.group_id)
                )
            )
        ).scalars().all()
    )
    window_start = datetime.combine(today, datetime.min.time())
    events = [
        OfflineEvent(
            id=event.id,
            title=event.title,
            start_time=occurrence.strftime("%Y-%m-%d %H:%M"),
            end_time=(
                occurrence + (event.end_time - event.start_time)
            ).strftime("%Y-%m-%d %H:%M")
            if event.end_time and event.start_time
            else None,
            all_day=bool(event.all_day),
        )
        for occurrence, event in _upcoming_occurrences(event_rows, window_start, end_dt)[:30]
    ]

    # 待办
    todo_rows = list(
        (
            await db.execute(
                select(Todo)
                .where(
                    build_access_filter(Todo, account.id, account.group_id),
                    Todo.completed == False,  # noqa: E712
                    Todo.deleted == False,  # noqa: E712
                )
                .order_by(Todo.due_date.asc(), Todo.id.desc())
                .limit(30)
            )
        ).scalars().all()
    )
    todos = [
        OfflineTodo(
            id=todo.id,
            title=todo.title,
            due_date=todo.due_date.isoformat() if todo.due_date else None,
            priority=todo.priority,
        )
        for todo in todo_rows
    ]

    # 纪念日
    anniversary_rows = list(
        (
            await db.execute(
                select(Anniversary).where(
                    build_access_filter(Anniversary, account.id, account.group_id)
                )
            )
        ).scalars().all()
    )
    anniversaries: list[OfflineAnniversary] = []
    for anniversary in anniversary_rows:
        try:
            countdown = anniversary_countdown(
                anniversary.date,
                anniversary.calendar_type or "solar",
                anniversary.repeat_rule or "yearly",
                today=today,
            )
        except Exception:
            continue
        if countdown.days < 0:
            continue
        anniversaries.append(
            OfflineAnniversary(
                id=anniversary.id,
                title=anniversary.title,
                date=countdown.next_date.isoformat(),
                days_until=countdown.days,
                countdown_label=countdown.label,
                label=countdown.lunar_label,
            )
        )
    anniversaries.sort(key=lambda item: item.days_until)

    # 工作任务
    task_rows = list(
        (
            await db.execute(
                select(Task)
                .where(
                    build_access_filter(Task, account.id, account.group_id),
                    Task.archived == False,  # noqa: E712
                    Task.progress < 100,
                )
                .order_by(Task.end_date.asc(), Task.id.desc())
                .limit(20)
            )
        ).scalars().all()
    )
    tasks = [
        OfflineTask(
            id=task.id,
            content=task.content,
            priority=task.priority,
            progress=task.progress,
            end_date=task.end_date.isoformat() if task.end_date else None,
        )
        for task in task_rows
    ]

    # 购物清单（未购买）
    shopping_rows = list(
        (
            await db.execute(
                select(ShoppingItem)
                .where(
                    build_access_filter(ShoppingItem, account.id, account.group_id),
                    ShoppingItem.purchased == False,  # noqa: E712
                )
                .order_by(ShoppingItem.created_at.desc())
                .limit(50)
            )
        ).scalars().all()
    )
    shopping = [
        OfflineShopping(id=item.id, name=item.name, category=item.category)
        for item in shopping_rows
    ]

    # 愿望清单
    wish_rows = list(
        (
            await db.execute(
                select(WishItem)
                .where(build_access_filter(WishItem, account.id, account.group_id))
                .order_by(WishItem.created_at.desc(), WishItem.id.desc())
                .limit(30)
            )
        ).scalars().all()
    )
    wishes = [
        OfflineWish(
            id=wish.id,
            title=wish.title,
            category=wish.category,
            status=WISH_STATUS_LABELS.get(wish.status, wish.status),
            price=wish.price,
        )
        for wish in wish_rows
    ]

    # 家庭小馆可点菜品（家庭组共享）
    dish_rows = list(
        (
            await db.execute(
                select(Dish).where(
                    build_group_only_filter(Dish, account.group_id),
                    Dish.available == True,  # noqa: E712
                )
            )
        ).scalars().all()
    )
    dishes = [
        OfflineDish(id=dish.id, name=dish.name, category=dish.category)
        for dish in sorted(dish_rows, key=lambda d: d.id)[:60]
    ]

    # 未读通知（最新 10 条）
    notification_rows = list(
        (
            await db.execute(
                select(Notification)
                .where(
                    Notification.account_id == account.id,
                    Notification.read_at.is_(None),
                )
                .order_by(Notification.created_at.desc(), Notification.id.desc())
                .limit(10)
            )
        ).scalars().all()
    )
    notifications = [
        OfflineNotification(
            id=item.id,
            kind=item.kind,
            title=item.title,
            body=item.body,
            link=link_from_json(item.link),
            created_at=(
                item.created_at.replace(tzinfo=timezone.utc).isoformat()
                if item.created_at
                else None
            ),
        )
        for item in notification_rows
    ]

    # 长期记忆（与记忆页面相同的可见范围）
    memory_query = select(Memory)
    if account.group_id is not None:
        memory_query = memory_query.where(
            (Memory.group_id == account.group_id) | (Memory.account_id == account.id)
        )
    else:
        memory_query = memory_query.where(Memory.account_id == account.id)
    memory_rows = list(
        (
            await db.execute(
                memory_query.order_by(Memory.created_at.desc()).limit(20)
            )
        ).scalars().all()
    )
    memories = [
        OfflineMemory(id=m.id, content=m.content, category=m.category)
        for m in memory_rows
    ]

    return OfflineSnapshot(
        generated_at=datetime.now(timezone.utc).isoformat(),
        account_nickname=account.nickname,
        events=events,
        todos=todos,
        anniversaries=anniversaries,
        tasks=tasks,
        shopping=shopping,
        wishes=wishes,
        dishes=dishes,
        notifications=notifications,
        memories=memories,
    )
