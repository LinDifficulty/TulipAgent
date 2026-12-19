"""全局搜索 API 路由 — 跨模块搜索当前账号可见的数据

覆盖：日程、待办、纪念日、工作日志、工作任务、购物清单、租房水电、
家庭小馆（菜品 / 菜单）、愿望清单、长期记忆、聊天记录。
所有查询都复用 sharing_utils 的可见性过滤，不会搜到无权查看的数据。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_account
from ..database import get_db
from ..models.account import Account
from ..models.anniversary import Anniversary
from ..models.conversation import Conversation
from ..models.dish import Dish
from ..models.dish_order import DishOrder
from ..models.event import Event
from ..models.memory import Memory
from ..models.rental import MeterReading
from ..models.shopping import ShoppingItem
from ..models.task import Task
from ..models.todo import Todo
from ..models.wish import WishItem
from ..models.work_log import WorkLog
from ..services import menu_service
from ..sharing_utils import build_access_filter, build_group_only_filter
from ..utils.lunar import anniversary_countdown

router = APIRouter(prefix="/api/search", tags=["search"])

SHANGHAI_TZ = timezone(timedelta(hours=8))

MEMORY_CATEGORY_LABELS = {
    "user_fact": "用户信息",
    "important_date": "重要日期",
    "decision": "决定",
    "habit": "习惯",
}

PRIORITY_LABELS = {"high": "高优先级", "medium": "中优先级", "low": "低优先级"}

WISH_CATEGORY_LABELS = {"wish": "心愿", "gift": "礼物"}
WISH_STATUS_LABELS = {"wanted": "想要", "planned": "已准备", "received": "已实现"}


class SearchItem(BaseModel):
    id: int
    title: str
    subtitle: Optional[str] = None
    snippet: Optional[str] = None
    link: Optional[dict[str, Any]] = None


class SearchGroup(BaseModel):
    domain: str
    label: str
    items: list[SearchItem] = Field(default_factory=list)
    has_more: bool = False


class SearchResponse(BaseModel):
    query: str
    groups: list[SearchGroup] = Field(default_factory=list)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snippet(text: Optional[str], keyword: str, width: int = 80) -> str:
    """截取关键词附近的文本片段，便于在结果里展示上下文"""
    compact = " ".join((text or "").split())
    if not compact:
        return ""
    if len(compact) <= width:
        return compact
    index = compact.lower().find(keyword.lower())
    if index < 0:
        return compact[:width] + "…"
    start = max(0, index - width // 3)
    end = min(len(compact), start + width)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(compact) else ""
    return f"{prefix}{compact[start:end]}{suffix}"


def _fmt_datetime(value: Optional[datetime]) -> Optional[str]:
    """数据库 UTC 时间 → 上海时间字符串"""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(SHANGHAI_TZ).strftime("%Y-%m-%d %H:%M")


def _fmt_local(value: Optional[datetime]) -> Optional[str]:
    """已按上海本地时间存储的无时区 datetime → 字符串"""
    if value is None:
        return None
    return value.strftime("%Y-%m-%d %H:%M")


def _work_log_text(raw: Optional[str]) -> str:
    """工作日志 content 是 JSON 数组，取出所有条目的文本"""
    if not raw:
        return ""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return raw
    if isinstance(data, list):
        parts = []
        for item in data:
            if isinstance(item, dict):
                text = item.get("content") or item.get("text") or ""
                if text:
                    parts.append(str(text))
            elif item:
                parts.append(str(item))
        return "\n".join(parts)
    return raw


def _pack(rows: list[Any], mapper: Callable[[Any], SearchItem], limit: int) -> tuple[list[SearchItem], bool]:
    has_more = len(rows) > limit
    return [mapper(row) for row in rows[:limit]], has_more


@router.get("", response_model=SearchResponse)
@router.get("/", response_model=SearchResponse, include_in_schema=False)
async def global_search(
    q: str = Query(..., min_length=1, max_length=100, description="搜索关键词"),
    limit: int = Query(5, ge=1, le=20, description="每个模块最多返回几条"),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """跨模块全局搜索"""
    keyword = q.strip()
    if not keyword:
        return SearchResponse(query=q, groups=[])
    pattern = f"%{_escape_like(keyword)}%"
    fetch_limit = limit + 1
    uid = str(account.id)
    groups: list[SearchGroup] = []

    def add_group(domain: str, label: str, items: list[SearchItem], has_more: bool) -> None:
        if items:
            groups.append(SearchGroup(domain=domain, label=label, items=items, has_more=has_more))

    # ---------- 日程 ----------
    rows = list(
        (
            await db.execute(
                select(Event)
                .where(
                    build_access_filter(Event, account.id, account.group_id),
                    or_(
                        Event.title.ilike(pattern, escape="\\"),
                        Event.description.ilike(pattern, escape="\\"),
                    ),
                )
                .order_by(Event.start_time.desc())
                .limit(fetch_limit)
            )
        ).scalars().all()
    )
    items, more = _pack(
        rows,
        lambda e: SearchItem(
            id=e.id,
            title=e.title,
            subtitle=_fmt_local(e.start_time),
            snippet=_snippet(e.description, keyword),
            link={"tab": "work", "module": "events"},
        ),
        limit,
    )
    add_group("events", "日程", items, more)

    # ---------- 待办 ----------
    rows = list(
        (
            await db.execute(
                select(Todo)
                .where(
                    build_access_filter(Todo, account.id, account.group_id),
                    Todo.deleted == False,  # noqa: E712
                    or_(
                        Todo.title.ilike(pattern, escape="\\"),
                        Todo.description.ilike(pattern, escape="\\"),
                    ),
                )
                .order_by(Todo.completed.asc(), Todo.due_date.asc(), Todo.id.desc())
                .limit(fetch_limit)
            )
        ).scalars().all()
    )
    items, more = _pack(
        rows,
        lambda t: SearchItem(
            id=t.id,
            title=t.title + ("（已完成）" if t.completed else ""),
            subtitle=" · ".join(
                part
                for part in (
                    f"截止 {t.due_date.isoformat()}" if t.due_date else None,
                    PRIORITY_LABELS.get(t.priority, t.priority),
                )
                if part
            ),
            snippet=_snippet(t.description, keyword),
            link={"tab": "work", "module": "todos"},
        ),
        limit,
    )
    add_group("todos", "待办事项", items, more)

    # ---------- 纪念日 ----------
    rows = list(
        (
            await db.execute(
                select(Anniversary)
                .where(
                    build_access_filter(Anniversary, account.id, account.group_id),
                    or_(
                        Anniversary.title.ilike(pattern, escape="\\"),
                        Anniversary.description.ilike(pattern, escape="\\"),
                    ),
                )
                .order_by(Anniversary.date.desc())
                .limit(fetch_limit)
            )
        ).scalars().all()
    )

    def _anniversary_item(a: Anniversary) -> SearchItem:
        subtitle = a.date.isoformat()
        try:
            countdown = anniversary_countdown(a.date, a.calendar_type, a.repeat_rule)
            subtitle = f"{subtitle} · {countdown.label}"
        except Exception:
            pass
        return SearchItem(
            id=a.id,
            title=a.title,
            subtitle=subtitle,
            snippet=_snippet(a.description, keyword),
            link={"tab": "work", "module": "anniversaries"},
        )

    items, more = _pack(rows, _anniversary_item, limit)
    add_group("anniversaries", "纪念日", items, more)

    # ---------- 工作日志（个人独占） ----------
    rows = list(
        (
            await db.execute(
                select(WorkLog)
                .where(
                    WorkLog.created_by == uid,
                    or_(
                        WorkLog.content.ilike(pattern, escape="\\"),
                        WorkLog.summary.ilike(pattern, escape="\\"),
                    ),
                )
                .order_by(WorkLog.log_date.desc())
                .limit(fetch_limit)
            )
        ).scalars().all()
    )
    items, more = _pack(
        rows,
        lambda log: SearchItem(
            id=log.id,
            title=f"{log.log_date.isoformat()} 工作日志",
            subtitle=log.summary[:40] if log.summary else None,
            snippet=_snippet(
                _work_log_text(log.content) or log.summary, keyword
            ),
            link={"tab": "work", "module": "worklogs"},
        ),
        limit,
    )
    add_group("worklogs", "工作日志", items, more)

    # ---------- 工作任务 ----------
    rows = list(
        (
            await db.execute(
                select(Task)
                .where(
                    build_access_filter(Task, account.id, account.group_id),
                    Task.content.ilike(pattern, escape="\\"),
                )
                .order_by(Task.archived.asc(), Task.end_date.asc(), Task.id.desc())
                .limit(fetch_limit)
            )
        ).scalars().all()
    )
    items, more = _pack(
        rows,
        lambda task: SearchItem(
            id=task.id,
            title=_snippet(task.content, keyword, 60) or task.content[:60],
            subtitle=" · ".join(
                part
                for part in (
                    f"进度 {task.progress}%",
                    f"截止 {task.end_date.isoformat()}" if task.end_date else None,
                    "已归档" if task.archived else None,
                )
                if part
            ),
            link={"tab": "work", "module": "tasks"},
        ),
        limit,
    )
    add_group("tasks", "工作任务", items, more)

    # ---------- 购物清单 ----------
    rows = list(
        (
            await db.execute(
                select(ShoppingItem)
                .where(
                    build_access_filter(ShoppingItem, account.id, account.group_id),
                    or_(
                        ShoppingItem.name.ilike(pattern, escape="\\"),
                        ShoppingItem.notes.ilike(pattern, escape="\\"),
                    ),
                )
                .order_by(ShoppingItem.purchased.asc(), ShoppingItem.created_at.desc())
                .limit(fetch_limit)
            )
        ).scalars().all()
    )
    items, more = _pack(
        rows,
        lambda s: SearchItem(
            id=s.id,
            title=s.name,
            subtitle=" · ".join(
                part
                for part in (
                    "网购" if s.category == "online" else "线下",
                    "已购买" if s.purchased else None,
                )
                if part
            ),
            snippet=_snippet(s.notes, keyword),
            link={"tab": "work", "module": "shopping"},
        ),
        limit,
    )
    add_group("shopping", "购物清单", items, more)

    # ---------- 租房水电 ----------
    rows = list(
        (
            await db.execute(
                select(MeterReading)
                .where(
                    build_access_filter(MeterReading, account.id, account.group_id),
                    MeterReading.notes.ilike(pattern, escape="\\"),
                )
                .order_by(MeterReading.reading_date.desc())
                .limit(fetch_limit)
            )
        ).scalars().all()
    )
    items, more = _pack(
        rows,
        lambda r: SearchItem(
            id=r.id,
            title=f"{r.reading_date.isoformat()} 水电读数",
            subtitle=f"电 {r.electricity_reading} 度 · 凉水 {r.cold_water_reading} 吨 · 热水 {r.hot_water_reading} 吨",
            snippet=_snippet(r.notes, keyword),
            link={"tab": "work", "module": "rentals"},
        ),
        limit,
    )
    add_group("rentals", "租房水电", items, more)

    # ---------- 家庭小馆：菜品（家庭组共享） ----------
    rows = list(
        (
            await db.execute(
                select(Dish)
                .where(
                    build_group_only_filter(Dish, account.group_id),
                    or_(
                        Dish.name.ilike(pattern, escape="\\"),
                        Dish.description.ilike(pattern, escape="\\"),
                        Dish.tags.ilike(pattern, escape="\\"),
                    ),
                )
                .order_by(Dish.created_at.desc())
                .limit(fetch_limit)
            )
        ).scalars().all()
    )
    items, more = _pack(
        rows,
        lambda d: SearchItem(
            id=d.id,
            title=d.name,
            subtitle=" · ".join(
                part
                for part in (
                    menu_service.CATEGORY_LABELS.get(d.category, "其他"),
                    None if d.available else "已下架",
                )
                if part
            ),
            snippet=_snippet(d.description, keyword),
            link={"tab": "work", "module": "menu"},
        ),
        limit,
    )
    add_group("dishes", "家庭小馆 · 菜品", items, more)

    # ---------- 家庭小馆：菜单 ----------
    rows = list(
        (
            await db.execute(
                select(DishOrder)
                .where(
                    build_access_filter(DishOrder, account.id, account.group_id),
                    or_(
                        DishOrder.title.ilike(pattern, escape="\\"),
                        DishOrder.notes.ilike(pattern, escape="\\"),
                    ),
                )
                .order_by(DishOrder.created_at.desc(), DishOrder.id.desc())
                .limit(fetch_limit)
            )
        ).scalars().all()
    )
    items, more = _pack(
        rows,
        lambda o: SearchItem(
            id=o.id,
            title=o.title,
            subtitle=_fmt_datetime(o.created_at),
            snippet=_snippet(o.notes, keyword),
            link={"tab": "work", "module": "menu"},
        ),
        limit,
    )
    add_group("menu_orders", "家庭小馆 · 菜单", items, more)

    # ---------- 愿望 / 礼物清单 ----------
    rows = list(
        (
            await db.execute(
                select(WishItem)
                .where(
                    build_access_filter(WishItem, account.id, account.group_id),
                    or_(
                        WishItem.title.ilike(pattern, escape="\\"),
                        WishItem.description.ilike(pattern, escape="\\"),
                    ),
                )
                .order_by(WishItem.created_at.desc(), WishItem.id.desc())
                .limit(fetch_limit)
            )
        ).scalars().all()
    )
    items, more = _pack(
        rows,
        lambda w: SearchItem(
            id=w.id,
            title=w.title,
            subtitle=" · ".join(
                part
                for part in (
                    WISH_CATEGORY_LABELS.get(w.category, w.category),
                    WISH_STATUS_LABELS.get(w.status, w.status),
                    f"¥{w.price:g}" if w.price is not None else None,
                )
                if part
            ),
            snippet=_snippet(w.description, keyword),
            link={"tab": "work", "module": "wishes"},
        ),
        limit,
    )
    add_group("wishes", "愿望清单", items, more)

    # ---------- 长期记忆（家庭组可见 + 自己的） ----------
    memory_query = select(Memory).where(
        or_(
            Memory.content.ilike(pattern, escape="\\"),
            Memory.keywords.ilike(pattern, escape="\\"),
        )
    )
    if account.group_id is not None:
        memory_query = memory_query.where(
            or_(
                Memory.group_id == account.group_id,
                Memory.account_id == account.id,
            )
        )
    else:
        memory_query = memory_query.where(Memory.account_id == account.id)
    rows = list(
        (
            await db.execute(
                memory_query.order_by(Memory.created_at.desc()).limit(fetch_limit)
            )
        ).scalars().all()
    )
    items, more = _pack(
        rows,
        lambda m: SearchItem(
            id=m.id,
            title=_snippet(m.content, keyword, 60) or m.content[:60],
            subtitle=MEMORY_CATEGORY_LABELS.get(m.category, m.category),
            snippet=_snippet(m.content, keyword),
            link={"dialog": "memory"},
        ),
        limit,
    )
    add_group("memories", "长期记忆", items, more)

    # ---------- 聊天记录（个人独占） ----------
    rows = list(
        (
            await db.execute(
                select(Conversation)
                .where(
                    Conversation.user_id == uid,
                    or_(
                        Conversation.message.ilike(pattern, escape="\\"),
                        Conversation.response.ilike(pattern, escape="\\"),
                    ),
                )
                .order_by(Conversation.created_at.desc(), Conversation.id.desc())
                .limit(fetch_limit)
            )
        ).scalars().all()
    )
    items, more = _pack(
        rows,
        lambda c: SearchItem(
            id=c.id,
            title=_snippet(c.message or c.response, keyword, 60) or "聊天记录",
            subtitle=_fmt_datetime(c.created_at),
            snippet=_snippet(
                c.message if keyword.lower() in (c.message or "").lower() else c.response,
                keyword,
            ),
            link={"tab": "chat", "session_id": c.session_id},
        ),
        limit,
    )
    add_group("conversations", "聊天记录", items, more)

    return SearchResponse(query=keyword, groups=groups)
