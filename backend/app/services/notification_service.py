"""消息通知服务 — 站内通知写入、定时提醒扫描与共享提醒。

提醒来源：
- 日程（Event）：在 ``remind_before`` 分钟前提醒，支持 daily/weekly/monthly/yearly 重复规则；
- 待办（Todo）：到期当天 9:00 后提醒（去重键含日期，每天只提醒一次）；
- 纪念日（Anniversary）：提前 3 天 / 1 天 / 当天 9:00 后提醒，支持公历与农历；
- 工作任务（Task）：截止当天 / 截止前一天 9:00 后提醒（未归档且进度 < 100）。

通知按接收人逐条写入，创建者 + 共享成员 / 同组成员都会收到；
同一条提醒用 ``dedupe_key`` 去重，调度器每分钟扫描也不会重复通知。

此外，当数据被新建或修改共享范围、从而**新共享给某些成员**时，
由各写入入口调用 ``notify_new_share`` 立即写入一条 ``kind="share"`` 的站内通知
（标题含共享人昵称，点击跳转到对应工作台模块）。
"""
from __future__ import annotations

import calendar
import json
import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.account import Account
from ..models.anniversary import Anniversary
from ..models.event import Event
from ..models.notification import Notification
from ..models.task import Task
from ..models.todo import Todo
from ..sharing_utils import shared_with_from_json
from ..utils.lunar import anniversary_countdown

logger = logging.getLogger(__name__)

SHANGHAI_TZ = timezone(timedelta(hours=8))

# 待办 / 纪念日 / 工作任务在当日几点之后开始提醒（上海时间）
DAILY_REMINDER_HOUR = 9
# 纪念日提前几天提醒（0 = 当天，1 = 明天，3 = 还有 3 天）
ANNIVERSARY_REMIND_DAYS = (0, 1, 3)
# 工作任务提前几天提醒（0 = 截止当天，1 = 截止前一天）
TASK_REMIND_DAYS = (0, 1)
# 日程提醒的容错窗口：即使调度器延迟，事件开始后 1 分钟内仍可补发
EVENT_GRACE = timedelta(minutes=1)

# 共享通知（kind="share"）的领域映射：domain -> (中文名称, 工作台模块 key)
SHARE_DOMAIN_META: dict[str, tuple[str, str]] = {
    "event": ("日程", "events"),
    "todo": ("待办", "todos"),
    "anniversary": ("纪念日", "anniversaries"),
    "task": ("工作任务", "tasks"),
    "rental": ("水电抄表", "rentals"),
    "shopping": ("购物清单", "shopping"),
    "wish": ("愿望", "wishes"),
    "menu_order": ("菜单", "menu"),
}


def link_to_json(link: Optional[dict[str, Any]]) -> Optional[str]:
    if not link:
        return None
    return json.dumps(link, ensure_ascii=False)


def link_from_json(raw: Optional[str]) -> Optional[dict[str, Any]]:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _now_shanghai(now: Optional[datetime] = None) -> datetime:
    """统一成上海时区的 aware datetime；无时区的输入按上海本地时间理解"""
    if now is None:
        return datetime.now(SHANGHAI_TZ)
    if now.tzinfo is None:
        return now.replace(tzinfo=SHANGHAI_TZ)
    return now.astimezone(SHANGHAI_TZ)


async def create_notification(
    session: AsyncSession,
    account_id: int,
    *,
    kind: str,
    title: str,
    body: Optional[str] = None,
    link: Optional[dict[str, Any]] = None,
    dedupe_key: Optional[str] = None,
) -> Optional[Notification]:
    """写入一条通知；带 dedupe_key 且已存在时跳过并返回 None。"""
    if dedupe_key:
        existing = await session.scalar(
            select(Notification.id).where(
                Notification.account_id == account_id,
                Notification.dedupe_key == dedupe_key,
            )
        )
        if existing is not None:
            return None

    notification = Notification(
        account_id=account_id,
        kind=kind,
        title=title[:200],
        body=body,
        link=link_to_json(link),
        dedupe_key=dedupe_key,
    )
    session.add(notification)
    await session.flush()
    return notification


async def resolve_recipients(session: AsyncSession, item: Any) -> set[int]:
    """计算某条共享数据的提醒接收人：创建者 + 指定共享成员 / 同组活跃成员。"""
    recipients: set[int] = set()
    created_by = getattr(item, "created_by", None)
    try:
        recipients.add(int(str(created_by)))
    except (TypeError, ValueError):
        pass

    if getattr(item, "scope", "shared") == "shared":
        shared = shared_with_from_json(getattr(item, "shared_with", None))
        if shared:
            for value in shared:
                try:
                    recipients.add(int(str(value)))
                except (TypeError, ValueError):
                    continue
        elif getattr(item, "group_id", None) is not None:
            result = await session.execute(
                select(Account.id).where(
                    Account.group_id == item.group_id,
                    Account.is_active == True,  # noqa: E712
                )
            )
            recipients.update(result.scalars().all())

    return recipients


# ==================== 新增共享通知 ====================

@dataclass(frozen=True)
class ShareSnapshot:
    """数据修改前的共享范围快照，用于计算本次新增可见的成员。"""

    created_by: str
    shared_with: tuple[str, ...]
    group_id: Optional[int]


def _to_account_id(value: Any) -> Optional[int]:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _item_shared_ids(item: Any) -> tuple[str, ...]:
    raw = shared_with_from_json(getattr(item, "shared_with", None))
    if not isinstance(raw, list):
        return ()
    return tuple(str(value) for value in raw)


def share_snapshot(item: Any) -> ShareSnapshot:
    """记录数据当前的共享范围；更新共享字段前调用，修改后传给 ``notify_new_share``。"""
    return ShareSnapshot(
        created_by=str(getattr(item, "created_by", "") or ""),
        shared_with=_item_shared_ids(item),
        group_id=getattr(item, "group_id", None),
    )


async def _share_audience(session: AsyncSession, snap: ShareSnapshot) -> set[int]:
    """按 ``can_access_item`` / ``build_access_filter`` 的可见规则计算可见账号集合。

    可见 = 创建者 + 指定共享成员 + 所属家庭组活跃成员（group_id 非空时）。
    """
    ids: set[int] = set()
    creator_id = _to_account_id(snap.created_by)
    if creator_id is not None:
        ids.add(creator_id)
    for raw in snap.shared_with:
        raw_text = str(raw).strip()
        account_id = _to_account_id(raw_text)
        # 与 can_access_item / build_access_filter 的字符串精确匹配保持一致，
        # 忽略 "02" 这类不会真正授予可见性的非规范 ID
        if account_id is not None and str(account_id) == raw_text:
            ids.add(account_id)
    if snap.group_id is not None:
        result = await session.execute(
            select(Account.id).where(
                Account.group_id == snap.group_id,
                Account.is_active == True,  # noqa: E712
            )
        )
        ids.update(int(account_id) for account_id in result.scalars().all())
    return ids


async def _account_nickname(session: AsyncSession, account_id: Optional[int]) -> Optional[str]:
    if account_id is None:
        return None
    account = await session.get(Account, account_id)
    if account is None:
        return None
    nickname = (account.nickname or "").strip()
    return nickname or None


def _share_item_text(item: Any, domain: str, fallback: str) -> str:
    """通知正文：取数据的标题/内容/名称，没有时退回领域名称。"""
    for attr in ("title", "content", "name"):
        value = getattr(item, attr, None)
        if isinstance(value, str) and value.strip():
            return value.strip().replace("\n", " ")[:200]
    if domain == "rental":
        reading_date = getattr(item, "reading_date", None)
        if reading_date is not None:
            return f"{reading_date} 水电抄表"
    return fallback


async def _new_share_candidates(
    session: AsyncSession,
    item: Any,
    *,
    actor_account_id: Optional[int],
    before: Optional[ShareSnapshot],
) -> set[int]:
    """计算本次新增可见、需要通知的账号 ID（尚未过滤账号是否存在/启用）。"""
    creator_id = _to_account_id(getattr(item, "created_by", None))

    after_ids = await _share_audience(session, share_snapshot(item))
    if before is not None:
        before_ids = await _share_audience(session, before)
    else:
        before_ids = {creator_id} if creator_id is not None else set()

    candidates = after_ids - before_ids
    if actor_account_id is not None:
        candidates.discard(actor_account_id)
    if creator_id is not None:
        candidates.discard(creator_id)
    return candidates


def _share_notification_payload(
    items: Sequence[Any],
    *,
    domain: str,
    nickname: str,
) -> tuple[str, str, dict[str, Any]]:
    """生成共享通知的标题 / 正文 / 跳转。多条时合并成一条汇总通知。"""
    label, module = SHARE_DOMAIN_META[domain]
    texts = [_share_item_text(item, domain, label) for item in items]
    if len(texts) == 1:
        title = f"共享提醒：{nickname}与你共享了{label}"
        body = texts[0]
    else:
        title = f"共享提醒：{nickname}与你共享了 {len(texts)} 个{label}"
        body = "、".join(texts)
        if len(body) > 300:
            body = body[:299] + "…"
    return title, body, {"tab": "work", "module": module}


async def _active_account_ids(session: AsyncSession, candidates: set[int]) -> list[int]:
    if not candidates:
        return []
    result = await session.execute(
        select(Account.id).where(
            Account.id.in_(sorted(candidates)),
            Account.is_active == True,  # noqa: E712
        )
    )
    return sorted(int(account_id) for account_id in result.scalars().all())


async def notify_new_share(
    session: AsyncSession,
    item: Any,
    *,
    actor_id: str | int,
    domain: str,
    before: Optional[ShareSnapshot] = None,
) -> int:
    """数据新共享给某些账号时，给每个新增可见成员写一条站内通知。

    - 创建场景不传 ``before``（创建者自己不会被通知）；
    - 更新场景在修改共享字段前调用 ``share_snapshot(item)``，修改后传入 ``before``；
    - 只通知「修改前不可见、修改后可见」的启用账号，不通知操作者/创建者；
    - 通知写入放在 SAVEPOINT 中，失败时只记录日志，不影响主数据保存。
    """
    if domain not in SHARE_DOMAIN_META:
        raise ValueError(f"未知的共享通知类型: {domain}")

    actor_account_id = _to_account_id(actor_id)
    candidates = await _new_share_candidates(
        session, item, actor_account_id=actor_account_id, before=before
    )
    if not candidates:
        return 0

    try:
        async with session.begin_nested():
            recipient_ids = await _active_account_ids(session, candidates)
            if not recipient_ids:
                return 0

            nickname = await _account_nickname(session, actor_account_id) or "有人"
            title, body, link = _share_notification_payload(
                [item], domain=domain, nickname=nickname
            )
            created = 0
            for recipient_id in recipient_ids:
                notification = await create_notification(
                    session,
                    recipient_id,
                    kind="share",
                    title=title,
                    body=body,
                    link=link,
                )
                if notification is not None:
                    created += 1
            return created
    except Exception:  # pragma: no cover - 通知失败不影响主流程
        logger.exception("写入共享通知失败 (domain=%s)", domain)
        return 0


async def notify_new_shares(
    session: AsyncSession,
    items: Sequence[Any],
    *,
    actor_id: str | int,
    domain: str,
) -> int:
    """批量新建共享数据（如拍照录入）时，按接收人合并成一条汇总通知。

    这样一次录入几十条数据也只产生一条“与你共享了 N 个…”通知，
    不会被移动端每次最多展示 3 条的上限悄悄吞掉。
    """
    if domain not in SHARE_DOMAIN_META:
        raise ValueError(f"未知的共享通知类型: {domain}")
    if not items:
        return 0

    actor_account_id = _to_account_id(actor_id)
    plans: dict[int, list[Any]] = {}
    for item in items:
        candidates = await _new_share_candidates(
            session, item, actor_account_id=actor_account_id, before=None
        )
        for recipient_id in candidates:
            plans.setdefault(recipient_id, []).append(item)
    if not plans:
        return 0

    try:
        async with session.begin_nested():
            recipient_ids = await _active_account_ids(session, set(plans))
            if not recipient_ids:
                return 0

            nickname = await _account_nickname(session, actor_account_id) or "有人"
            created = 0
            for recipient_id in recipient_ids:
                title, body, link = _share_notification_payload(
                    plans[recipient_id], domain=domain, nickname=nickname
                )
                notification = await create_notification(
                    session,
                    recipient_id,
                    kind="share",
                    title=title,
                    body=body,
                    link=link,
                )
                if notification is not None:
                    created += 1
            return created
    except Exception:  # pragma: no cover - 通知失败不影响主流程
        logger.exception("写入批量共享通知失败 (domain=%s)", domain)
        return 0


def _event_occurrence_today(event: Event, now_local: datetime) -> Optional[datetime]:
    """返回事件今天这一场的开始时间（naive，上海本地时间）；今天没有则返回 None。"""
    start = event.start_time
    if start is None:
        return None
    rule = (event.repeat_rule or "none").lower()
    today = now_local.date()

    if rule == "none":
        return start
    if rule == "daily":
        occ_date = today
    elif rule == "weekly":
        if start.weekday() != today.weekday():
            return None
        occ_date = today
    elif rule == "monthly":
        last_day = calendar.monthrange(today.year, today.month)[1]
        if today.day != min(start.day, last_day):
            return None
        occ_date = today
    elif rule == "yearly":
        last_day = calendar.monthrange(today.year, start.month)[1]
        if today.month != start.month or today.day != min(start.day, last_day):
            return None
        occ_date = today
    else:
        return None

    occurrence = datetime.combine(occ_date, start.time())
    if occurrence < start:
        return None
    return occurrence


def _event_meta(event: Event, occurrence: datetime, now_local: datetime) -> tuple[str, str]:
    """日程提醒的标题与正文。"""
    title = f"日程提醒：{event.title}"
    time_label = "全天" if event.all_day else occurrence.strftime("%H:%M")
    minutes_left = int((occurrence - now_local).total_seconds() // 60)
    if minutes_left > 0:
        if minutes_left >= 60:
            hours, minutes = divmod(minutes_left, 60)
            left_text = f"还有 {hours} 小时" + (f" {minutes} 分钟" if minutes else "")
        else:
            left_text = f"还有 {minutes_left} 分钟"
        body = f"{time_label} 开始（{left_text}）"
    elif minutes_left == 0:
        body = f"{time_label} 开始"
    else:
        body = f"已于 {time_label} 开始"
    if event.description and event.description.strip():
        body += f"\n{event.description.strip()[:200]}"
    return title, body


async def _scan_events(session: AsyncSession, now_local: datetime) -> int:
    created = 0
    events = (await session.execute(select(Event))).scalars().all()
    link = {"tab": "work", "module": "events"}
    for event in events:
        occurrence = _event_occurrence_today(event, now_local)
        if occurrence is None:
            continue
        # 数据库里的日程时间是上海本地无时区时间，补上时区后与 now_local 比较
        occurrence_local = occurrence.replace(tzinfo=SHANGHAI_TZ)
        remind_before = max(0, int(event.remind_before or 0))
        remind_at = occurrence_local - timedelta(minutes=remind_before)
        if not (remind_at <= now_local <= occurrence_local + EVENT_GRACE):
            continue

        title, body = _event_meta(event, occurrence_local, now_local)
        dedupe_key = f"event:{event.id}:{occurrence.strftime('%Y%m%d%H%M')}"
        for account_id in await resolve_recipients(session, event):
            if await create_notification(
                session,
                account_id,
                kind="event",
                title=title,
                body=body,
                link=link,
                dedupe_key=dedupe_key,
            ):
                created += 1
    return created


async def _scan_todos(session: AsyncSession, now_local: datetime, today) -> int:
    if now_local.hour < DAILY_REMINDER_HOUR:
        return 0
    created = 0
    todos = (
        await session.execute(
            select(Todo).where(
                Todo.completed == False,  # noqa: E712
                Todo.deleted == False,  # noqa: E712
                Todo.due_date.is_not(None),
                Todo.due_date == today,
            )
        )
    ).scalars().all()
    link = {"tab": "work", "module": "todos"}
    for todo in todos:
        title = "待办今日到期"
        body = todo.title
        if todo.priority == "high":
            body += "（高优先级）"
        if todo.description and todo.description.strip():
            body += f"\n{todo.description.strip()[:200]}"
        dedupe_key = f"todo:{todo.id}:{todo.due_date.isoformat()}"
        for account_id in await resolve_recipients(session, todo):
            if await create_notification(
                session,
                account_id,
                kind="todo",
                title=title,
                body=body,
                link=link,
                dedupe_key=dedupe_key,
            ):
                created += 1
    return created


async def _scan_anniversaries(session: AsyncSession, now_local: datetime, today) -> int:
    if now_local.hour < DAILY_REMINDER_HOUR:
        return 0
    created = 0
    anniversaries = (await session.execute(select(Anniversary))).scalars().all()
    link = {"tab": "work", "module": "anniversaries"}
    for anniversary in anniversaries:
        try:
            countdown = anniversary_countdown(
                anniversary.date,
                anniversary.calendar_type or "solar",
                anniversary.repeat_rule or "yearly",
                today=today,
            )
        except Exception:  # pragma: no cover - 防御异常历法数据
            logger.warning("纪念日倒计时计算失败 (id=%s)", anniversary.id, exc_info=True)
            continue
        if countdown.days not in ANNIVERSARY_REMIND_DAYS:
            continue

        title = f"纪念日提醒：{anniversary.title}"
        date_label = f"{countdown.next_date.month}月{countdown.next_date.day}日"
        if countdown.days == 0:
            body = f"就是今天 🎉（{date_label}）"
        elif countdown.days == 1:
            body = f"明天就到了（{date_label}）"
        else:
            body = f"还有 {countdown.days} 天（{date_label}）"
        if countdown.lunar_label:
            body += f" · 农历{countdown.lunar_label}"
        if anniversary.description and anniversary.description.strip():
            body += f"\n{anniversary.description.strip()[:200]}"

        dedupe_key = (
            f"anniversary:{anniversary.id}:"
            f"{countdown.next_date.isoformat()}:{countdown.days}"
        )
        for account_id in await resolve_recipients(session, anniversary):
            if await create_notification(
                session,
                account_id,
                kind="anniversary",
                title=title,
                body=body,
                link=link,
                dedupe_key=dedupe_key,
            ):
                created += 1
    return created


async def _scan_tasks(session: AsyncSession, now_local: datetime, today) -> int:
    if now_local.hour < DAILY_REMINDER_HOUR:
        return 0
    created = 0
    tasks = (
        await session.execute(
            select(Task).where(
                Task.archived == False,  # noqa: E712
                Task.progress < 100,
                Task.end_date.is_not(None),
            )
        )
    ).scalars().all()
    link = {"tab": "work", "module": "tasks"}
    for task in tasks:
        if task.end_date is None:
            continue
        days_left = (task.end_date - today).days
        if days_left not in TASK_REMIND_DAYS:
            continue
        title = "工作任务今天到期" if days_left == 0 else "工作任务明天到期"
        content = (task.content or "").strip().replace("\n", " ")
        body = content[:120] + ("…" if len(content) > 120 else "")
        body += f"（进度 {task.progress}%）"
        dedupe_key = f"task:{task.id}:{task.end_date.isoformat()}:{days_left}"
        for account_id in await resolve_recipients(session, task):
            if await create_notification(
                session,
                account_id,
                kind="task",
                title=title,
                body=body,
                link=link,
                dedupe_key=dedupe_key,
            ):
                created += 1
    return created


async def scan_reminders(
    session: AsyncSession,
    now: Optional[datetime] = None,
) -> dict[str, int]:
    """扫描所有到期提醒并写入通知，返回各类型新增条数。"""
    now_local = _now_shanghai(now)
    today = now_local.date()
    counts = {
        "event": await _scan_events(session, now_local),
        "todo": await _scan_todos(session, now_local, today),
        "anniversary": await _scan_anniversaries(session, now_local, today),
        "task": await _scan_tasks(session, now_local, today),
    }
    if any(counts.values()):
        await session.commit()
    return counts
