"""Agent 工具定义 — 领域分发器模式

每个业务领域合并为一个 dispatcher 工具，通过 action 参数区分操作，
避免每次 LLM 调用发送 40+ 个工具 schema，减少 token 开销并降低误选率。

统一权限策略（与 sharing_utils 对齐）：
- 修改/删除: 创建者或管理员 (_can_modify)
- 完成/标记/刷新: 创建者、管理员或共享成员 (_can_act)
- 家庭小馆菜品是例外: 只按家庭组共享，同组任何人都能修改 (_can_manage_dish)

所有工具都经过 _guard_tool：参数/日期格式错误会返回中文提示，
不会因为一次坏参数让整轮对话失败。
"""
import functools
import json
from datetime import datetime, date, time, timedelta, timezone
from typing import Literal, Optional

from langchain_core.tools import tool
from pydantic import BaseModel, Field
from sqlalchemy import select, or_, case, delete, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import async_session_factory
from ..models import Event, Todo, Package, Anniversary, WorkLog, Memory, Dish, DishOrder, DishOrderItem, WishItem
from ..models.rental import MeterReading
from ..models.task import Task
from ..models.shopping import ShoppingItem
from ..models.account import Account
from ..models.chat_attachment import ChatAttachment
from ..services.package_service import detect_carrier, refresh_package_status
from ..services.rental_service import compute_monthly_breakdown
from ..services.meter_scan_service import (
    METER_LABELS,
    METER_TYPES,
    METER_UNITS,
    MIN_SAVE_CONFIDENCE,
    MeterCandidate,
    scan_meter_images,
)
from ..services import menu_service, notification_service, photo_scan_service, wish_service
from ..services.menu_service import (
    CATEGORY_LABELS,
    creator_group_id,
    ingredients_to_json,
    parse_ingredients_input,
    parse_tags_input,
    tags_to_json,
    validate_category,
    validate_image_url,
)
from ..sharing_utils import (
    build_access_filter,
    build_group_only_filter,
    can_access_item,
    can_modify_group_item,
    can_modify_item,
    shared_with_from_json,
    shared_with_to_json,
)
from ..utils.lunar import (
    Countdown,
    anniversary_countdown,
    lunar_date_info,
    lunar_month_day_label,
    lunar_to_solar,
)
from .context import (
    current_account_id,
    current_attachment_ids,
    current_group_id,
    current_is_admin,
)
from .file_tools import file_tool
from .image_tools import image_tool
from .web_tools import web_tool
from .memory_utils import (
    FALLBACK_MEMORY_COUNT,
    MAX_MEMORY_CONTEXT,
    MIN_RELEVANCE_SCORE,
    score_memory_relevance,
)

# 上海时区 (UTC+8)
SHANGHAI_TZ = timezone(timedelta(hours=8))


def _now_shanghai() -> datetime:
    """获取上海时区当前时间"""
    return datetime.now(SHANGHAI_TZ)


def _today_shanghai() -> date:
    """获取上海时区当前日期"""
    return datetime.now(SHANGHAI_TZ).date()


def _account_id() -> str:
    """当前账户 ID（工具通过 contextvars 获取）"""
    return current_account_id.get() or "system"


def _group_id() -> Optional[int]:
    return current_group_id.get()


def _can_act(item, account_id: str, group_id: Optional[int]) -> bool:
    """是否可操作共享数据（完成/标记/刷新）：创建者、管理员或共享成员"""
    return bool(current_is_admin.get()) or can_access_item(item, account_id, group_id)


def _can_modify(item, account_id: str) -> bool:
    """是否可修改/删除：创建者或管理员"""
    return can_modify_item(item, account_id, bool(current_is_admin.get()))


def _can_manage_dish(dish: Dish) -> bool:
    """菜品只按家庭组共享：同组任何成员都能修改/删除，管理员可跨组处理"""
    return can_modify_group_item(
        dish, _group_id(), bool(current_is_admin.get())
    )


ALLOWED_SCOPES = ("personal", "shared")
PRIORITIES = ("low", "medium", "high")
MEMORY_CATEGORIES = ("user_fact", "important_date", "decision", "habit")


def _guard_tool(func):
    """把参数/数据库异常转成中文提示，避免一次坏参数让整个聊天请求失败。"""

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        try:
            return await func(*args, **kwargs)
        except ValueError as exc:
            return f"❌ {exc}"
        except IntegrityError:
            return "❌ 操作与现有数据冲突（可能已存在同日期/同单号的记录），请先检查后重试"

    return wrapper


def _check_scope(scope: Optional[str]) -> Optional[str]:
    if scope is not None and scope not in ALLOWED_SCOPES:
        raise ValueError("可见范围必须为 personal 或 shared")
    return scope


def _check_choice(value: Optional[str], allowed: tuple[str, ...], label: str) -> Optional[str]:
    if value is not None and value not in allowed:
        raise ValueError(f"{label}必须为 {' / '.join(allowed)}")
    return value


def _parse_date(value: str, label: str = "日期") -> date:
    """解析日期，兼容 YYYY-MM-DD / YYYY/MM/DD。"""
    text = (value or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"{label}格式应为 YYYY-MM-DD，收到：{value}")


def _parse_datetime(value: str, label: str = "时间") -> datetime:
    """解析时间，兼容空格/T 分隔以及可选的秒。"""
    text = (value or "").strip()
    for fmt in (
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d",
        "%Y/%m/%d",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"{label}格式应为 YYYY-MM-DD HH:MM，收到：{value}")


def _normalize_limit(limit: Optional[int], default: int, maximum: int = 200) -> int:
    if limit is None:
        return default
    return max(1, min(int(limit), maximum))


# ==================== 拍照录入公共逻辑 ====================

MAX_PHOTO_ATTACHMENTS = 100


def _photo_text(value) -> Optional[str]:
    """视觉模型返回的字段转成非空字符串"""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if text.lower() in {"null", "none", "n/a", "na", "无"}:
        return None
    return text or None


def _photo_date(value) -> Optional[date]:
    """解析视觉模型返回的日期，兼容中文日期和只有月日的情况"""
    text = _photo_text(value)
    if not text:
        return None

    normalized = (
        text.replace("年", "-")
        .replace("月", "-")
        .replace("日", "")
        .replace("/", "-")
        .replace(".", "-")
        .replace("T", " ")
    )
    normalized = " ".join(normalized.split())

    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%m-%d",
    ):
        try:
            parsed = datetime.strptime(normalized, fmt)
        except ValueError:
            continue
        if fmt == "%m-%d":
            today = _today_shanghai()
            candidate = date(today.year, parsed.month, parsed.day)
            # 只有月日且已过去超过半年时，按明年处理
            if (candidate - today).days < -180:
                candidate = date(today.year + 1, parsed.month, parsed.day)
            return candidate
        return parsed.date()
    return None


def _photo_time(value) -> Optional[time]:
    """解析视觉模型返回的时间（HH:MM），也兼容完整的日期时间字符串"""
    text = _photo_text(value)
    if not text:
        return None
    text = text.replace("：", ":").replace("点", ":").replace("分", "").strip()
    if "T" in text:
        text = text.split("T")[-1]
    elif " " in text:
        text = text.split(" ")[-1]
    for fmt in ("%H:%M:%S", "%H:%M", "%H"):
        try:
            return datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    return None


def _photo_priority(value) -> str:
    """把识别出的优先级归一化，无法识别时用 medium"""
    text = (_photo_text(value) or "").lower()
    mapping = {
        "high": "high",
        "高": "high",
        "medium": "medium",
        "中": "medium",
        "low": "low",
        "低": "low",
    }
    return mapping.get(text, "medium")


async def _load_photo_images(
    account_id: str,
    attachment_ids: Optional[str],
) -> tuple[list[ChatAttachment], list[str], bool, Optional[str]]:
    """加载并校验照片附件。

    返回 (图片附件, 被忽略的非图片文件名, 是否因超限被截断, 错误信息)。
    不传 attachment_ids 时使用本条消息上传的全部附件。
    """
    if not str(account_id).isdigit():
        return [], [], False, "无法确定当前用户，照片识别已取消"

    ids = _parse_attachment_id_list(attachment_ids)
    if not ids:
        ids = list(current_attachment_ids.get() or ())
    if not ids:
        return [], [], False, "没有找到可识别的照片。请先上传照片，再让我记录。"

    too_many = len(ids) > MAX_PHOTO_ATTACHMENTS
    ids = ids[:MAX_PHOTO_ATTACHMENTS]

    async with async_session_factory() as session:
        result = await session.execute(
            select(ChatAttachment).where(
                ChatAttachment.id.in_(ids),
                ChatAttachment.account_id == int(account_id),
            )
        )
        found = {att.id: att for att in result.scalars().all()}

    attachments = [found[i] for i in ids if i in found]
    if not attachments:
        return [], [], too_many, "没有找到这些照片，或照片不属于当前账号"

    images = [
        att
        for att in attachments
        if (att.kind or "").strip().lower() == "image"
        or (att.mime_type or "").strip().lower().startswith("image/")
    ]
    ignored = [att.filename for att in attachments if att not in images]
    if not images:
        return [], ignored, too_many, "上传的附件不是图片，请上传清晰的照片"
    return images, ignored, too_many, None


async def _scan_domain_photos_with_images(
    account_id: str,
    attachment_ids: Optional[str],
    *,
    schema: str,
    rules: str,
    records_key: str,
) -> tuple[list[dict], list[str], Optional[str], list[ChatAttachment]]:
    """加载照片并按领域结构识别，返回 (记录, 警告, 错误, 图片附件)。

    菜单拍照录入需要图片本身（把聊天照片作为菜品图片），因此单独暴露图片列表。
    """
    images, ignored, too_many, error = await _load_photo_images(
        account_id, attachment_ids
    )

    warnings: list[str] = []
    if ignored:
        warnings.append("已忽略非图片附件：" + "、".join(ignored))
    if too_many:
        warnings.append(
            f"一次最多识别 {MAX_PHOTO_ATTACHMENTS} 张照片，多余的照片已忽略"
        )
    if error:
        return [], warnings, error, images

    batch = await photo_scan_service.scan_photo_records(
        images,
        schema=schema,
        rules=rules,
        records_key=records_key,
    )
    warnings.extend(batch.errors)
    return batch.records, warnings, None, images


async def _scan_domain_photos(
    account_id: str,
    attachment_ids: Optional[str],
    *,
    schema: str,
    rules: str,
    records_key: str,
) -> tuple[list[dict], list[str], Optional[str]]:
    """加载照片并按领域结构识别，返回 (记录, 警告, 错误)"""
    records, warnings, error, _ = await _scan_domain_photos_with_images(
        account_id,
        attachment_ids,
        schema=schema,
        rules=rules,
        records_key=records_key,
    )
    return records, warnings, error


def _apply_user_dish_name(
    records: list[dict],
    user_name: str,
    images: list[ChatAttachment],
) -> None:
    """把主人说出的菜名套用到菜品识别结果上。

    菜品照片通常只是菜的样子、没有可识别的文字，视觉模型会返回 name=null。
    主人既然说了菜名，就以主人的说法为准，照片只作为菜品图片：

    - 一条识别结果：直接用主人的菜名（视觉模型认错时也能纠正）；
    - 多条识别结果：只补全第一条没有菜名的记录，不覆盖照片里明确写出的菜名；
    - 视觉模型一条都没识别出来：用主人的菜名 + 第一张照片创建菜品。
    """
    if not records:
        if not images:
            return
        first = images[0]
        records.append(
            {
                "name": user_name,
                "_attachment_id": getattr(first, "id", None),
                "_filename": getattr(first, "filename", None) or "照片",
                "_url": getattr(first, "url", None),
            }
        )
        return

    if len(records) == 1:
        records[0]["name"] = user_name
        return

    for record in records:
        if not _photo_text(record.get("name")):
            record["name"] = user_name
            return


def _check_readings(electricity: Optional[float], cold: Optional[float], hot: Optional[float]) -> None:
    for label, value in (("电表", electricity), ("凉水表", cold), ("热水表", hot)):
        if value is not None and value < 0:
            raise ValueError(f"{label}读数不能为负数")


async def _apply_sharing_update(
    session: AsyncSession,
    item,
    scope: Optional[str],
    shared_with: Optional[str],
    group_id: Optional[int],
    account_id: str,
) -> None:
    """统一处理可见范围修改，保证 scope / shared_with / group_id 始终互斥。

    - personal：清空 shared_with 和 group_id
    - shared + 指定成员：只设置 shared_with
    - shared 且未指定成员：挂到创建者当前所在家庭组
    """
    _check_scope(scope)
    if scope is None and shared_with is None:
        return

    if scope is not None:
        effective_scope = scope
    elif shared_with:
        # 只传了共享成员，视为要共享给这些人
        effective_scope = "shared"
    else:
        effective_scope = item.scope or "shared"

    if effective_scope == "personal":
        item.scope = "personal"
        item.shared_with = None
        item.group_id = None
        return

    if shared_with is None:
        effective_shared = item.shared_with
    else:
        effective_shared = await _resolve_shared_with(
            session, shared_with, "shared", group_id
        )

    item.scope = "shared"
    if effective_shared:
        item.shared_with = effective_shared
        item.group_id = None
    else:
        item.shared_with = None
        item.group_id = await creator_group_id(
            session, item.created_by, account_id, group_id
        )


async def _resolve_shared_with(
    session: AsyncSession,
    shared_with: Optional[str],
    scope: Optional[str],
    group_id: Optional[int],
) -> Optional[str]:
    """将 shared_with 输入解析为 JSON 字符串。

    支持逗号分隔的账号ID或昵称（昵称仅在同组内查找）。
    仅当 scope 为 "shared" 时生效（未传 scope 视为默认的 shared），否则返回 None。
    """
    if (scope or "shared") != "shared" or not shared_with:
        return None
    parts = [p.strip() for p in shared_with.split(",") if p.strip()]
    if not parts:
        return None

    ids: list[str] = []
    nicknames: list[str] = []
    for part in parts:
        if part.isdigit():
            ids.append(part)
        else:
            nicknames.append(part)

    if nicknames:
        if group_id is None:
            raise ValueError(
                "当前账号没有家庭组，无法按昵称指定共享成员，请改用账号ID"
            )
        result = await session.execute(
            select(Account).where(
                Account.group_id == group_id,
                Account.nickname.in_(nicknames),
            )
        )
        found = {account.nickname: str(account.id) for account in result.scalars().all()}
        missing = [nickname for nickname in nicknames if nickname not in found]
        if missing:
            raise ValueError(
                f"未找到共享成员：{'、'.join(missing)}（请确认昵称，或改用账号ID）"
            )
        ids.extend(found[nickname] for nickname in nicknames)

    # 去重，保持顺序
    unique: list[str] = []
    for i in ids:
        if i not in unique:
            unique.append(i)
    return shared_with_to_json(unique)


def _sharing_label(item) -> str:
    """列表里的共享范围简述（个人 / 家庭组 / 指定共享）。"""
    scope = getattr(item, "scope", None)
    if scope == "personal":
        return "个人"
    shared = shared_with_from_json(getattr(item, "shared_with", None))
    if shared:
        return f"共享给 {','.join(shared)}"
    if getattr(item, "group_id", None):
        return "家庭组"
    return "共享"


# ==================== 日程 ====================

class ScheduleToolInput(BaseModel):
    """日程管理参数。action: scan 拍照录入 / create 创建 / list 查询 / update 编辑 / delete 删除"""
    action: Literal["scan", "create", "list", "update", "delete"] = Field(description="操作类型")
    attachment_ids: Optional[str] = Field(None, description="照片附件 id，逗号分隔（scan 用；不传则使用本条消息上传的所有图片）")
    event_id: Optional[int] = Field(None, description="事件ID（update/delete 时必填）")
    title: Optional[str] = Field(None, description="事件标题（create 时必填）")
    start_time: Optional[str] = Field(None, description="开始时间，格式：YYYY-MM-DD HH:MM（create 时必填）")
    end_time: Optional[str] = Field(None, description="结束时间，格式：YYYY-MM-DD HH:MM（可选，update 时传空字符串可清除）")
    description: Optional[str] = Field(None, description="事件描述（可选）")
    all_day: Optional[bool] = Field(None, description="是否全天事件（可选，默认False）")
    remind_before: Optional[int] = Field(None, description="提前提醒分钟数，默认30（仅保存，当前版本不会主动推送提醒）")
    repeat_rule: Optional[str] = Field(None, description="重复规则（none/daily/weekly/monthly/yearly；仅保存，当前版本不会自动展开重复日程）")
    scope: Optional[str] = Field(None, description="可见范围（personal: 仅自己可见, shared: 共享，默认shared）")
    shared_with: Optional[str] = Field(None, description="指定共享成员，账号ID或昵称，逗号分隔（可选，仅scope=shared时生效）")
    start_date: Optional[str] = Field(None, description="查询开始日期，格式：YYYY-MM-DD（list 用，不传则不限；只传一端时可查全部后续日程）")
    end_date: Optional[str] = Field(None, description="查询结束日期，格式：YYYY-MM-DD（list 用，不传则不限；与 start_date 同时传时查询该区间）")


@tool("schedule_tool", args_schema=ScheduleToolInput)
@_guard_tool
async def schedule_tool(
    action: str,
    attachment_ids: Optional[str] = None,
    event_id: Optional[int] = None,
    title: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    description: Optional[str] = None,
    all_day: Optional[bool] = None,
    remind_before: Optional[int] = None,
    repeat_rule: Optional[str] = None,
    scope: Optional[str] = None,
    shared_with: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> str:
    """日程事件管理。action 可选值：scan（从门票/邀请函/预约单/课程表照片识别并创建）/ create（创建）/ list（查询）/ update（编辑）/ delete（删除）。"""
    account_id = _account_id()
    group_id = _group_id()
    _check_choice(
        repeat_rule, ("none", "daily", "weekly", "monthly", "yearly"), "重复规则"
    )

    if action == "scan":
        _check_scope(scope)
        records, warnings, error = await _scan_domain_photos(
            account_id,
            attachment_ids,
            schema=photo_scan_service.EVENT_PHOTO_SCHEMA,
            rules=photo_scan_service.EVENT_PHOTO_RULES,
            records_key="events",
        )
        if error:
            return f"❌ {error}"
        if not records:
            return "\n".join(["📷 没有识别到日程信息。", *warnings])

        added: list[str] = []
        skipped = 0
        created_events: list[Event] = []
        async with async_session_factory() as session:
            shared_with_json = await _resolve_shared_with(
                session, shared_with, scope, group_id
            )
            for rec in records:
                title = _photo_text(rec.get("title"))
                event_date = _photo_date(rec.get("date"))
                if not title or not event_date:
                    skipped += 1
                    continue

                start_time_value = _photo_time(rec.get("start_time"))
                all_day_flag = start_time_value is None
                if start_time_value is not None:
                    parsed_start = datetime.combine(event_date, start_time_value)
                else:
                    parsed_start = datetime.combine(event_date, time.min)

                parsed_end = None
                end_time_value = _photo_time(rec.get("end_time"))
                if end_time_value is not None:
                    candidate_end = datetime.combine(event_date, end_time_value)
                    if candidate_end >= parsed_start:
                        parsed_end = candidate_end

                existing = await session.execute(
                    select(Event.id).where(
                        Event.title == title,
                        Event.start_time == parsed_start,
                        build_access_filter(Event, account_id, group_id),
                    )
                )
                if existing.first() is not None:
                    warnings.append(f"⚠️ 日程「{title}」已存在，已跳过")
                    skipped += 1
                    continue

                location = _photo_text(rec.get("location"))
                description = _photo_text(rec.get("description"))
                if location:
                    description = (
                        f"地点：{location}"
                        + (f"\n{description}" if description else "")
                    )

                event = Event(
                    title=title[:200],
                    description=description,
                    start_time=parsed_start,
                    end_time=parsed_end,
                    all_day=all_day_flag,
                    remind_before=30,
                    repeat_rule="none",
                    scope=scope if scope is not None else "shared",
                    shared_with=shared_with_json,
                    created_by=account_id,
                    group_id=(
                        group_id
                        if (scope in (None, "shared") and not shared_with_json)
                        else None
                    ),
                )
                session.add(event)
                await session.flush()
                created_events.append(event)
                added.append(
                    f"  📅 [{event.id}] {title} — "
                    f"{parsed_start.strftime('%Y-%m-%d %H:%M')}"
                    f"{'（全天）' if all_day_flag else ''}"
                )
            await notification_service.notify_new_shares(
                session, created_events, actor_id=account_id, domain="event"
            )
            await session.commit()

        if not added:
            lines = ["📷 没有识别到可录入的日程。", *warnings]
            if skipped:
                lines.append("照片里的日期或标题不完整，可以让主人确认后手动添加。")
            return "\n".join(lines)

        lines = [f"📷 已从照片录入 {len(added)} 个日程：", *added, *warnings]
        if skipped:
            lines.append(f"另有 {skipped} 条信息不完整，已跳过。")
        lines.append("如需修改，可用 schedule_tool 的 update。")
        return "\n".join(lines)

    if action == "create":
        if not title or not start_time:
            return "❌ 创建日程需要 title 和 start_time 参数"
        cleaned_title = title.strip()
        if not cleaned_title:
            return "❌ 事件标题不能为空"
        _check_scope(scope)
        if remind_before is not None and remind_before < 0:
            raise ValueError("提前提醒分钟数不能为负数")
        parsed_start = _parse_datetime(start_time, "开始时间")
        parsed_end = _parse_datetime(end_time, "结束时间") if end_time else None
        if parsed_end and parsed_end < parsed_start:
            raise ValueError("结束时间不能早于开始时间")
        async with async_session_factory() as session:
            shared_with_json = await _resolve_shared_with(session, shared_with, scope, group_id)
            event = Event(
                title=cleaned_title,
                description=description,
                start_time=parsed_start,
                end_time=parsed_end,
                all_day=all_day if all_day is not None else False,
                remind_before=remind_before if remind_before is not None else 30,
                repeat_rule=repeat_rule if repeat_rule is not None else "none",
                scope=scope if scope is not None else "shared",
                shared_with=shared_with_json,
                created_by=account_id,
                group_id=group_id if (scope in (None, "shared") and not shared_with_json) else None,
            )
            session.add(event)
            await session.flush()
            await notification_service.notify_new_share(
                session, event, actor_id=account_id, domain="event"
            )
            await session.commit()
            caveats = []
            if repeat_rule not in (None, "none"):
                caveats.append("重复规则已保存，但当前版本不会自动展开重复日程")
            if remind_before is not None:
                caveats.append("提前提醒已保存，但当前版本不会主动推送提醒")
            warning = f"\n⚠️ {'；'.join(caveats)}" if caveats else ""
            return (
                f"✅ 已创建事件「{cleaned_title}」[{event.id}]，时间：{start_time}"
                f"{warning}"
            )

    if action == "list":
        async with async_session_factory() as session:
            query = select(Event)
            # 可见：自己创建的 + 组内共享 + 指定共享给自己的
            query = query.where(build_access_filter(Event, account_id, group_id))

            start = (
                _parse_datetime(f"{start_date.strip()} 00:00", "查询开始日期")
                if start_date
                else None
            )
            end = (
                _parse_datetime(f"{end_date.strip()} 23:59:59", "查询结束日期")
                if end_date
                else None
            )
            if start is not None and end is not None and start > end:
                raise ValueError("查询开始日期不能晚于结束日期")

            # 与 router 保持一致：只在显式传入时加边界；
            # 两边都传时匹配事件开始或结束落在区间内的跨天事件。
            if start is not None and end is not None:
                query = query.where(or_(
                    Event.start_time.between(start, end),
                    Event.end_time.between(start, end),
                ))
            elif start is not None:
                query = query.where(Event.start_time >= start)
            elif end is not None:
                query = query.where(Event.start_time <= end)

            query = query.order_by(Event.start_time)
            result = await session.execute(query)
            events = result.scalars().all()

            if not events:
                return "📅 该范围内暂无日程" if (start or end) else "📅 暂无日程安排"

            repeat_labels = {
                "daily": "每天",
                "weekly": "每周",
                "monthly": "每月",
                "yearly": "每年",
            }
            lines = ["📅 日程列表："]
            for e in events:
                if e.all_day:
                    time_str = f"{e.start_time.strftime('%m-%d')} 全天"
                else:
                    time_str = e.start_time.strftime("%m-%d %H:%M")
                    if e.end_time:
                        if e.end_time.date() == e.start_time.date():
                            time_str += e.end_time.strftime("~%H:%M")
                        else:
                            time_str += e.end_time.strftime("~%m-%d %H:%M")
                meta = []
                repeat = repeat_labels.get(e.repeat_rule)
                if repeat:
                    meta.append(repeat)
                meta.append(_sharing_label(e))
                if e.description:
                    desc = e.description.strip().replace("\n", " ")
                    if len(desc) > 60:
                        desc = desc[:60] + "…"
                    meta.append(desc)
                suffix = f"（{'，'.join(meta)}）" if meta else ""
                lines.append(f"  • [{e.id}] {time_str} - {e.title}{suffix}")
            return "\n".join(lines)

    if action == "update":
        if event_id is None:
            return "❌ update 操作需要 event_id 参数"
        if remind_before is not None and remind_before < 0:
            raise ValueError("提前提醒分钟数不能为负数")
        async with async_session_factory() as session:
            event = await session.get(Event, event_id)
            if not event:
                return f"❌ 未找到事件 ID: {event_id}"

            if not _can_modify(event, account_id):
                return "❌ 无权编辑此事件"

            before_share = notification_service.share_snapshot(event)

            if title is not None:
                cleaned_title = title.strip()
                if not cleaned_title:
                    return "❌ 事件标题不能为空"
                event.title = cleaned_title
            if start_time is not None:
                event.start_time = _parse_datetime(start_time, "开始时间")
            if end_time and end_time.strip():
                event.end_time = _parse_datetime(end_time.strip(), "结束时间")
            elif end_time is not None:
                event.end_time = None  # 明确清除 end_time
            if event.end_time and event.end_time < event.start_time:
                raise ValueError("结束时间不能早于开始时间")
            if description is not None:
                event.description = description
            if all_day is not None:
                event.all_day = all_day
            if remind_before is not None:
                event.remind_before = remind_before
            if repeat_rule is not None:
                event.repeat_rule = repeat_rule
            await _apply_sharing_update(
                session, event, scope, shared_with, group_id, account_id
            )

            event.updated_at = datetime.now(timezone.utc)
            await notification_service.notify_new_share(
                session, event, actor_id=account_id, domain="event", before=before_share
            )
            await session.commit()
            caveats = []
            if repeat_rule not in (None, "none"):
                caveats.append("重复规则已保存，但当前版本不会自动展开重复日程")
            if remind_before is not None:
                caveats.append("提前提醒已保存，但当前版本不会主动推送提醒")
            warning = f"\n⚠️ {'；'.join(caveats)}" if caveats else ""
            return f"✅ 已更新事件「{event.title}」[{event.id}]{warning}"

    if action == "delete":
        if event_id is None:
            return "❌ delete 操作需要 event_id 参数"
        async with async_session_factory() as session:
            event = await session.get(Event, event_id)
            if not event:
                return f"❌ 未找到事件 ID: {event_id}"

            if not _can_modify(event, account_id):
                return "❌ 无权删除此事件"

            await session.delete(event)
            await session.commit()
            return f"✅ 已删除事件「{event.title}」[{event_id}]"

    return f"❌ 未知操作: {action}，可选: create/list/update/delete"


# ==================== 待办 ====================

class TodoToolInput(BaseModel):
    """待办管理参数。action: scan 拍照录入 / add 添加 / list 查询 / update 编辑 / complete 完成 / restore 恢复 / delete 删除"""
    action: Literal["scan", "add", "list", "update", "complete", "restore", "delete"] = Field(description="操作类型")
    attachment_ids: Optional[str] = Field(None, description="照片附件 id，逗号分隔（scan 用；不传则使用本条消息上传的所有图片）")
    todo_id: Optional[int] = Field(None, description="待办ID（update/complete/restore/delete 时必填）")
    title: Optional[str] = Field(None, description="事项标题（add 时必填）")
    description: Optional[str] = Field(None, description="描述（可选）")
    due_date: Optional[str] = Field(None, description="截止日期，格式：YYYY-MM-DD（可选）")
    priority: Optional[str] = Field(None, description="优先级（low/medium/high）")
    completed: Optional[bool] = Field(None, description="是否查询已完成的事项（list 用，默认False）")
    scope: Optional[str] = Field(None, description="可见范围（personal: 仅自己可见, shared: 共享，默认shared）")
    shared_with: Optional[str] = Field(None, description="指定共享成员，账号ID或昵称，逗号分隔（可选，仅scope=shared时生效）")


@tool("todo_tool", args_schema=TodoToolInput)
@_guard_tool
async def todo_tool(
    action: str,
    attachment_ids: Optional[str] = None,
    todo_id: Optional[int] = None,
    title: Optional[str] = None,
    description: Optional[str] = None,
    due_date: Optional[str] = None,
    priority: Optional[str] = None,
    completed: Optional[bool] = None,
    scope: Optional[str] = None,
    shared_with: Optional[str] = None,
) -> str:
    """待办事项管理。action 可选值：scan（从待办清单/便签照片识别并添加）/ add（添加）/ list（查询）/ update（编辑）/ complete（完成）/ restore（恢复未完成）/ delete（删除）。"""
    account_id = _account_id()
    group_id = _group_id()
    _check_choice(priority, PRIORITIES, "优先级")
    _check_scope(scope)

    if action == "scan":
        records, warnings, error = await _scan_domain_photos(
            account_id,
            attachment_ids,
            schema=photo_scan_service.TODO_PHOTO_SCHEMA,
            rules=photo_scan_service.TODO_PHOTO_RULES,
            records_key="todos",
        )
        if error:
            return f"❌ {error}"
        if not records:
            return "\n".join(["📷 没有识别到待办事项。", *warnings])

        added: list[str] = []
        skipped = 0
        created_todos: list[Todo] = []
        async with async_session_factory() as session:
            existing_result = await session.execute(
                select(Todo.title).where(
                    Todo.completed == False,
                    Todo.deleted == False,
                    build_access_filter(Todo, account_id, group_id),
                )
            )
            existing_titles = {
                (title or "").strip().lower()
                for title in existing_result.scalars().all()
            }
            shared_with_json = await _resolve_shared_with(
                session, shared_with, scope, group_id
            )
            for rec in records:
                title = _photo_text(rec.get("title"))
                if not title:
                    skipped += 1
                    continue
                key = title.strip().lower()
                if key in existing_titles:
                    warnings.append(f"⚠️ 待办「{title}」已在清单中，已跳过")
                    skipped += 1
                    continue

                todo = Todo(
                    title=title[:200],
                    description=_photo_text(rec.get("description")),
                    due_date=_photo_date(rec.get("due_date")),
                    priority=_photo_priority(rec.get("priority")),
                    scope=scope if scope is not None else "shared",
                    shared_with=shared_with_json,
                    created_by=account_id,
                    group_id=(
                        group_id
                        if (scope in (None, "shared") and not shared_with_json)
                        else None
                    ),
                )
                session.add(todo)
                await session.flush()
                created_todos.append(todo)
                existing_titles.add(key)
                due = f"（截止 {todo.due_date}）" if todo.due_date else ""
                added.append(f"  ✅ [{todo.id}] {todo.title}{due}")
            await notification_service.notify_new_shares(
                session, created_todos, actor_id=account_id, domain="todo"
            )
            await session.commit()

        if not added:
            lines = ["📷 没有识别到可添加的待办。", *warnings]
            return "\n".join(lines)

        lines = [f"📷 已从照片添加 {len(added)} 个待办：", *added, *warnings]
        if skipped:
            lines.append(f"另有 {skipped} 条重复或信息不完整，已跳过。")
        return "\n".join(lines)

    if action == "add":
        if not title:
            return "❌ 添加待办需要 title 参数"
        async with async_session_factory() as session:
            shared_with_json = await _resolve_shared_with(session, shared_with, scope, group_id)
            todo = Todo(
                title=title,
                description=description,
                due_date=_parse_date(due_date, "截止日期") if due_date else None,
                priority=priority if priority is not None else "medium",
                scope=scope if scope is not None else "shared",
                shared_with=shared_with_json,
                created_by=account_id,
                group_id=group_id if (scope in (None, "shared") and not shared_with_json) else None,
            )
            session.add(todo)
            await session.flush()
            await notification_service.notify_new_share(
                session, todo, actor_id=account_id, domain="todo"
            )
            await session.commit()
            return f"✅ 已添加待办「{title}」[{todo.id}]"

    if action == "list":
        show_completed = bool(completed)
        async with async_session_factory() as session:
            # 可见：自己创建的 + 组内共享 + 指定共享给自己的
            query = select(Todo).where(build_access_filter(Todo, account_id, group_id))

            # 始终过滤已删除的待办
            query = query.where(Todo.deleted == False)

            if show_completed:
                query = query.where(Todo.completed == True)
            else:
                query = query.where(Todo.completed == False)

            priority_order = case(
                (Todo.priority == "high", 1),
                (Todo.priority == "medium", 2),
                (Todo.priority == "low", 3),
                else_=4,
            )
            query = query.order_by(priority_order, Todo.due_date)
            result = await session.execute(query)
            todos = result.scalars().all()

            if not todos:
                return "📝 暂无待办事项"

            lines = ["📝 待办事项："]
            for t in todos:
                status = "✅" if t.completed else "⬜"
                p_emoji = {"high": "🔴", "medium": "🟡", "low": "🟢"}.get(t.priority, "⚪")
                due = f" (截止: {t.due_date})" if t.due_date else ""
                desc = ""
                if t.description:
                    text = t.description.strip().replace("\n", " ")
                    if len(text) > 60:
                        text = text[:60] + "…"
                    desc = f" — {text}"
                completed_at = ""
                if t.completed and t.completed_at:
                    local = _to_shanghai(t.completed_at)
                    completed_at = f" (完成于 {local.strftime('%m-%d %H:%M')})"
                lines.append(
                    f"  {status} {p_emoji} [{t.id}] {t.title}{due}{desc}{completed_at}"
                    f" · {_sharing_label(t)}"
                )
            return "\n".join(lines)

    if action == "update":
        if todo_id is None:
            return "❌ update 操作需要 todo_id 参数"
        async with async_session_factory() as session:
            todo = await session.get(Todo, todo_id)
            if not todo:
                return f"❌ 未找到待办 ID: {todo_id}"

            if not _can_modify(todo, account_id):
                return "❌ 无权编辑此待办"

            before_share = notification_service.share_snapshot(todo)

            if title is not None:
                todo.title = title
            if description is not None:
                todo.description = description
            if due_date is not None:
                todo.due_date = (
                    _parse_date(due_date, "截止日期")
                    if due_date.strip()
                    else None
                )
            if priority is not None:
                todo.priority = priority
            await _apply_sharing_update(
                session, todo, scope, shared_with, group_id, account_id
            )
            await notification_service.notify_new_share(
                session, todo, actor_id=account_id, domain="todo", before=before_share
            )

            await session.commit()
            return f"✅ 已更新待办「{todo.title}」"

    if action == "complete":
        if todo_id is None:
            return "❌ complete 操作需要 todo_id 参数"
        async with async_session_factory() as session:
            todo = await session.get(Todo, todo_id)
            if not todo:
                return f"❌ 未找到待办 ID: {todo_id}"

            if not _can_act(todo, account_id, group_id):
                return "❌ 无权操作此待办"

            todo.completed = True
            todo.completed_at = datetime.now(timezone.utc)
            await session.commit()
            return f"✅ 已完成「{todo.title}」"

    if action == "restore":
        if todo_id is None:
            return "❌ restore 操作需要 todo_id 参数"
        async with async_session_factory() as session:
            todo = await session.get(Todo, todo_id)
            if not todo:
                return f"❌ 未找到待办 ID: {todo_id}"

            if not _can_act(todo, account_id, group_id):
                return "❌ 无权操作此待办"

            todo.completed = False
            todo.completed_at = None
            await session.commit()
            return f"🔄 已恢复「{todo.title}」为未完成"

    if action == "delete":
        if todo_id is None:
            return "❌ delete 操作需要 todo_id 参数"
        async with async_session_factory() as session:
            todo = await session.get(Todo, todo_id)
            if not todo:
                return f"❌ 未找到待办 ID: {todo_id}"

            if not _can_modify(todo, account_id):
                return "❌ 无权删除此待办"

            todo.deleted = True
            await session.commit()
            return f"✅ 已删除待办「{todo.title}」"

    return f"❌ 未知操作: {action}，可选: add/list/update/complete/restore/delete"


# ==================== 快递 ====================

class PackageToolInput(BaseModel):
    """快递管理参数。action: scan 拍照录入 / add 添加 / list 查询 / detail 详情 / refresh 刷新 / update 修改 / delete 删除"""
    action: Literal["scan", "add", "list", "detail", "refresh", "update", "delete"] = Field(description="操作类型")
    attachment_ids: Optional[str] = Field(None, description="照片附件 id，逗号分隔（scan 用；不传则使用本条消息上传的所有图片）")
    package_id: Optional[int] = Field(None, description="快递ID（detail/refresh/update/delete 时必填）")
    tracking_number: Optional[str] = Field(None, description="快递单号（add 时必填）")
    item_name: Optional[str] = Field(None, description="物品名称/描述（add 时必填）")
    phone: Optional[str] = Field(None, description="手机号（可选；目前仅记录，不会传入快递100查询接口，暂不支持短信验证码流程）")
    show_all: Optional[bool] = Field(None, description="是否显示所有快递包括已签收（list 用，默认只显示未签收）")
    scope: Optional[str] = Field(None, description="可见范围（personal: 仅自己可见, shared: 共享，默认shared）")
    shared_with: Optional[str] = Field(None, description="指定共享成员，账号ID或昵称，逗号分隔（可选，仅scope=shared时生效）")


@tool("package_tool", args_schema=PackageToolInput)
@_guard_tool
async def package_tool(
    action: str,
    attachment_ids: Optional[str] = None,
    package_id: Optional[int] = None,
    tracking_number: Optional[str] = None,
    item_name: Optional[str] = None,
    phone: Optional[str] = None,
    show_all: Optional[bool] = None,
    scope: Optional[str] = None,
    shared_with: Optional[str] = None,
) -> str:
    """快递包裹管理。action 可选值：scan（从快递面单/取件通知照片识别并添加）/ add（添加并自动识别快递公司、查询状态）/ list（查询）/ detail（查看详情和物流轨迹）/ refresh（手动刷新状态）/ update（修改记录）/ delete（删除）。"""
    account_id = _account_id()
    group_id = _group_id()
    _check_scope(scope)

    if action == "scan":
        records, warnings, error = await _scan_domain_photos(
            account_id,
            attachment_ids,
            schema=photo_scan_service.PACKAGE_PHOTO_SCHEMA,
            rules=photo_scan_service.PACKAGE_PHOTO_RULES,
            records_key="packages",
        )
        if error:
            return f"❌ {error}"
        if not records:
            return "\n".join(["📷 没有识别到快递面单信息。", *warnings])

        added: list[str] = []
        skipped = 0
        defaulted_names = 0
        async with async_session_factory() as session:
            shared_with_json = await _resolve_shared_with(
                session, shared_with, scope, group_id
            )
            for rec in records:
                raw_number = _photo_text(rec.get("tracking_number"))
                if not raw_number:
                    skipped += 1
                    continue
                tracking_number = "".join(
                    ch for ch in raw_number if ch.isascii() and ch.isalnum()
                )
                if not (6 <= len(tracking_number) <= 40):
                    warnings.append(
                        f"⚠️ 单号「{raw_number}」格式不完整，已跳过"
                    )
                    skipped += 1
                    continue

                existing = await session.execute(
                    select(Package).where(
                        Package.tracking_number == tracking_number
                    )
                )
                if existing.scalar_one_or_none():
                    warnings.append(
                        f"⚠️ 快递单号 {tracking_number} 已存在，已跳过"
                    )
                    skipped += 1
                    continue

                item_name = _photo_text(rec.get("item_name"))
                if not item_name:
                    item_name = "快递"
                    defaulted_names += 1
                item_name = item_name[:200]

                phone = _photo_text(rec.get("phone"))
                if phone:
                    phone = phone.replace(" ", "").replace("-", "")
                if not phone or len(phone) != 11 or not phone.isdigit() or not phone.startswith("1"):
                    phone = None
                if not phone and account_id.isdigit():
                    account = await session.get(Account, int(account_id))
                    if account and account.phone:
                        phone = account.phone

                carrier_code, carrier_name = await detect_carrier(tracking_number)
                carrier_hint = _photo_text(rec.get("carrier"))
                if carrier_hint and carrier_code in (None, "", "unknown"):
                    carrier_name = carrier_hint
                tracking_data = await refresh_package_status(
                    carrier_code, tracking_number, phone
                )
                package = Package(
                    tracking_number=tracking_number,
                    item_name=item_name,
                    phone=phone,
                    carrier_code=carrier_code,
                    carrier_name=carrier_name,
                    status=tracking_data["status"],
                    last_update=tracking_data["last_update"],
                    tracking_info=json.dumps(
                        tracking_data["tracking_info"], ensure_ascii=False
                    ),
                    scope=scope if scope is not None else "shared",
                    shared_with=shared_with_json,
                    created_by=account_id,
                    group_id=(
                        group_id
                        if (scope in (None, "shared") and not shared_with_json)
                        else None
                    ),
                )
                session.add(package)
                await session.flush()
                added.append(
                    f"  📦 [{package.id}] {item_name} - {tracking_number}"
                    f"（{carrier_name}，{tracking_data['status']}）"
                )
            await session.commit()

        if not added:
            lines = ["📷 没有识别到可添加的快递。", *warnings]
            return "\n".join(lines)

        lines = [f"📷 已从照片录入 {len(added)} 个快递：", *added, *warnings]
        if skipped:
            lines.append(f"另有 {skipped} 个重复或信息不完整，已跳过。")
        if defaulted_names:
            lines.append(
                f"其中 {defaulted_names} 个没识别出物品名，已用「快递」占位，可用 update 补充。"
            )
        return "\n".join(lines)

    if action == "add":
        if not tracking_number or not item_name:
            return "❌ 添加快递需要 tracking_number 和 item_name 参数"
        async with async_session_factory() as session:
            # 检查是否已存在
            existing = await session.execute(
                select(Package).where(Package.tracking_number == tracking_number)
            )
            if existing.scalar_one_or_none():
                return f"❌ 快递单号 {tracking_number} 已存在"

            # 确定手机号：优先使用传入值，否则从账户获取完整手机号
            resolved_phone = phone
            if not resolved_phone and account_id.isdigit():
                account = await session.get(Account, int(account_id))
                if account and account.phone:
                    resolved_phone = account.phone

            # 识别快递公司
            carrier_code, carrier_name = await detect_carrier(tracking_number)

            # 查询初始状态
            tracking_data = await refresh_package_status(carrier_code, tracking_number, resolved_phone)

            shared_with_json = await _resolve_shared_with(session, shared_with, scope, group_id)
            package = Package(
                tracking_number=tracking_number,
                item_name=item_name,
                phone=resolved_phone,
                carrier_code=carrier_code,
                carrier_name=carrier_name,
                status=tracking_data["status"],
                last_update=tracking_data["last_update"],
                tracking_info=json.dumps(tracking_data["tracking_info"], ensure_ascii=False),
                scope=scope if scope is not None else "shared",
                shared_with=shared_with_json,
                created_by=account_id,
                group_id=group_id if (scope in (None, "shared") and not shared_with_json) else None,
            )
            session.add(package)
            await session.commit()
            return f"📦 已添加快递「{item_name}」[{package.id}]\n  单号：{tracking_number}\n  快递公司：{carrier_name}\n  当前状态：{tracking_data['status']}"

    if action == "list":
        async with async_session_factory() as session:
            # 可见：自己创建的 + 组内共享 + 指定共享给自己的
            query = select(Package).where(build_access_filter(Package, account_id, group_id))

            if not show_all:
                query = query.where(Package.status.notin_(["已签收"]))
            query = query.order_by(Package.created_at.desc())
            result = await session.execute(query)
            packages = result.scalars().all()

            if not packages:
                if not show_all:
                    return "📦 暂无未签收快递（如需查看已签收记录，请传 show_all=true）"
                return "📦 暂无快递"

            status_emoji = {
                "未发货": "📤",
                "运输中": "🚚",
                "派送中": "📬",
                "已签收": "✅",
                "查询失败": "⚠️",
            }

            lines = ["📦 快递列表："]
            for p in packages:
                emoji = status_emoji.get(p.status, "📦")
                carrier = f" ({p.carrier_name})" if p.carrier_name else ""
                latest = f" · {p.last_update}" if p.last_update else ""
                lines.append(
                    f"  {emoji} [{p.id}] {p.item_name} - {p.tracking_number}"
                    f"{carrier} - {p.status}{latest}"
                )
            return "\n".join(lines)

    if action == "detail":
        if package_id is None:
            return "❌ detail 操作需要 package_id 参数"
        async with async_session_factory() as session:
            package = await session.get(Package, package_id)
            if not package:
                return f"❌ 未找到快递 ID: {package_id}"
            if not _can_act(package, account_id, group_id):
                return "❌ 无权查看此快递"

            if package.scope == "personal":
                share_label = "仅自己可见"
            elif package.shared_with:
                shared_ids = shared_with_from_json(package.shared_with)
                share_label = f"指定共享给 {', '.join(shared_ids)}"
            else:
                share_label = "家庭组共享"

            lines = [
                f"📦 [{package.id}] {package.item_name}",
                f"单号：{package.tracking_number}",
                f"快递公司：{package.carrier_name or '未知'}",
                f"状态：{package.status}",
            ]
            if package.phone:
                lines.append(f"手机号：{package.phone}")
            lines.append(f"共享范围：{share_label}")
            lines.append(f"创建者ID：{package.created_by}")
            if package.last_update:
                lines.append(f"最新信息：{package.last_update}")

            tracking: list = []
            if package.tracking_info:
                try:
                    tracking = json.loads(package.tracking_info)
                except (json.JSONDecodeError, TypeError):
                    tracking = []
            if not isinstance(tracking, list):
                tracking = []
            if tracking:
                lines.append("物流轨迹：")
                for entry in tracking[:10]:
                    time_text = entry.get("time", "") if isinstance(entry, dict) else ""
                    context_text = entry.get("context", "") if isinstance(entry, dict) else str(entry)
                    lines.append(f"  • {time_text} {context_text}".rstrip())
                if len(tracking) > 10:
                    lines.append(f"  ……共 {len(tracking)} 条，仅显示最近 10 条")
            else:
                lines.append("暂无物流轨迹")
            return "\n".join(lines)

    if action == "refresh":
        if package_id is None:
            return "❌ refresh 操作需要 package_id 参数"
        async with async_session_factory() as session:
            package = await session.get(Package, package_id)
            if not package:
                return f"❌ 未找到快递 ID: {package_id}"

            # 同组成员均可刷新共享快递
            if not _can_act(package, account_id, group_id):
                return "❌ 无权操作此快递"

            data = await refresh_package_status(package.carrier_code or "unknown", package.tracking_number, package.phone)
            package.status = data["status"]
            package.last_update = data["last_update"]
            package.tracking_info = json.dumps(data["tracking_info"], ensure_ascii=False)
            if data.get("carrier_code") and package.carrier_code in (None, "", "unknown"):
                package.carrier_code = data["carrier_code"]
                package.carrier_name = data.get("carrier_name")
            package.updated_at = datetime.now(timezone.utc)
            await session.commit()

            return f"📦 已刷新「{package.item_name}」\n  当前状态：{data['status']}\n  最新信息：{data['last_update']}"

    if action == "update":
        if package_id is None:
            return "❌ update 操作需要 package_id 参数"
        async with async_session_factory() as session:
            package = await session.get(Package, package_id)
            if not package:
                return f"❌ 未找到快递 ID: {package_id}"

            if not _can_modify(package, account_id):
                return "❌ 无权修改此快递"

            old_name = package.item_name
            old_number = package.tracking_number
            old_phone = package.phone
            old_sharing = (package.scope, package.shared_with, package.group_id)

            if phone is not None:
                package.phone = phone or None

            if tracking_number and tracking_number != package.tracking_number:
                # 检查新单号是否已存在
                existing = await session.execute(
                    select(Package).where(
                        Package.tracking_number == tracking_number,
                        Package.id != package_id,
                    )
                )
                if existing.scalar_one_or_none():
                    return f"❌ 快递单号 {tracking_number} 已存在"
                package.tracking_number = tracking_number
                # 重新识别快递公司并刷新状态
                carrier_code, carrier_name = await detect_carrier(tracking_number)
                package.carrier_code = carrier_code
                package.carrier_name = carrier_name
                tracking_data = await refresh_package_status(carrier_code, tracking_number, package.phone)
                package.status = tracking_data["status"]
                package.last_update = tracking_data["last_update"]
                package.tracking_info = json.dumps(tracking_data["tracking_info"], ensure_ascii=False)

            if item_name is not None:
                package.item_name = item_name
            await _apply_sharing_update(
                session, package, scope, shared_with, group_id, account_id
            )

            package.updated_at = datetime.now(timezone.utc)
            await session.commit()

            changes = []
            if old_name != package.item_name:
                changes.append(f"名称: {old_name} → {package.item_name}")
            if old_number != package.tracking_number:
                changes.append(f"单号: {old_number} → {package.tracking_number}")
            if old_phone != package.phone:
                changes.append(f"手机号: {old_phone or '无'} → {package.phone or '无'}")

            if old_sharing != (package.scope, package.shared_with, package.group_id):
                def _share_text(scope, shared, group):
                    if scope == "personal":
                        return "仅自己可见"
                    if shared:
                        return f"指定共享给 {', '.join(shared_with_from_json(shared))}"
                    return "家庭组共享" if group else "共享"
                changes.append(
                    f"共享范围: {_share_text(*old_sharing)} → "
                    f"{_share_text(package.scope, package.shared_with, package.group_id)}"
                )

            if not changes:
                return f"✅ 快递「{package.item_name}」无变更"
            return f"✅ 已修改快递「{package.item_name}」\n  " + "\n  ".join(changes)

    if action == "delete":
        if package_id is None:
            return "❌ delete 操作需要 package_id 参数"
        async with async_session_factory() as session:
            package = await session.get(Package, package_id)
            if not package:
                return f"❌ 未找到快递 ID: {package_id}"

            if not _can_modify(package, account_id):
                return "❌ 无权删除此快递"

            name = package.item_name
            number = package.tracking_number
            await session.delete(package)
            await session.commit()
            return f"✅ 已删除快递「{name}」({number})"

    return f"❌ 未知操作: {action}，可选: add/list/detail/refresh/update/delete"


# ==================== 纪念日 ====================

class AnniversaryToolInput(BaseModel):
    """纪念日管理参数。action: scan 拍照录入 / add 添加 / list 查询 / update 编辑 / delete 删除"""
    action: Literal["scan", "add", "list", "update", "delete"] = Field(description="操作类型")
    attachment_ids: Optional[str] = Field(None, description="照片附件 id，逗号分隔（scan 用；不传则使用本条消息上传的所有图片）")
    anniversary_id: Optional[int] = Field(None, description="纪念日ID（update/delete 时必填）")
    title: Optional[str] = Field(None, description="纪念日名称（add 时必填）")
    date: Optional[str] = Field(None, description="公历日期，格式 YYYY-MM-DD（add 时可用 lunar_year/lunar_month/lunar_day 代替）")
    description: Optional[str] = Field(None, description="描述（可选）")
    repeat_rule: Optional[str] = Field(None, description="重复规则（yearly 每年 / monthly 每月 / none 不重复，默认yearly）")
    calendar_type: Optional[str] = Field(None, description="日历类型（solar 公历 / lunar 农历，默认solar；提供 lunar_month 时自动按农历处理）")
    lunar_year: Optional[int] = Field(None, description="农历年份（可选）。不填时取 date 所在农历年；不重复的农历纪念日建议填写")
    lunar_month: Optional[int] = Field(None, description="农历月份 1-12，闰月用负数（如 -6 表示闰六月）。与 lunar_day 同时提供时由工具换算公历，无需自行换算")
    lunar_day: Optional[int] = Field(None, description="农历日 1-30，需与 lunar_month 同时提供")
    scope: Optional[str] = Field(None, description="可见范围（personal: 仅自己可见, shared: 共享，默认shared）")
    shared_with: Optional[str] = Field(None, description="指定共享成员，账号ID或昵称，逗号分隔（可选，仅scope=shared时生效）")


def _resolve_anniversary_date(
    *,
    date_value: Optional[str],
    calendar_type: str,
    lunar_year: Optional[int],
    lunar_month: Optional[int],
    lunar_day: Optional[int],
    anchor_date: Optional[date] = None,
) -> tuple[date, str]:
    """把公历 date 或农历年月日解析成数据库里统一存储的公历日期。

    Returns:
        (公历日期, 需要附在回复里的提示；无提示时为空字符串)
    """
    has_month = lunar_month is not None
    has_day = lunar_day is not None
    if has_month != has_day:
        raise ValueError("lunar_month 和 lunar_day 需要同时提供")
    if lunar_year is not None and not has_month:
        raise ValueError("lunar_year 需要与 lunar_month/lunar_day 一起使用")

    if not has_month:
        if not date_value:
            raise ValueError("需要提供 date，或提供 lunar_year/lunar_month/lunar_day")
        return _parse_date(date_value, "纪念日日期"), ""

    if calendar_type != "lunar":
        raise ValueError("lunar_month/lunar_day 仅用于农历纪念日，请同时传 calendar_type='lunar'")
    if not 1 <= abs(lunar_month) <= 12:
        raise ValueError("农历月份应为 1-12，闰月用负数表示（如 -6 表示闰六月）")
    if not 1 <= lunar_day <= 30:
        raise ValueError("农历日应在 1-30 之间")

    target_year = lunar_year
    if target_year is None:
        if date_value:
            anchor = _parse_date(date_value, "纪念日日期")
        else:
            anchor = anchor_date or _today_shanghai()
        target_year = lunar_date_info(anchor).year

    stored_date, actual, fallback = lunar_to_solar(target_year, lunar_month, lunar_day)
    notes: list[str] = []
    if fallback:
        notes.append(
            f"{target_year}年没有{lunar_month_day_label(lunar_month, lunar_day)}，"
            f"已按{actual.label}计算"
        )
    if actual.day != lunar_day:
        notes.append(
            f"{target_year}年该农历月只有{actual.day}天，已按月末计算"
        )
    note = f"（{'；'.join(notes)}）" if notes else ""
    return stored_date, note


def _format_anniversary_date(stored_date: date, calendar_type: str) -> str:
    """纪念日存储日期的展示文案。"""
    if calendar_type == "lunar":
        return (
            f"农历{lunar_date_info(stored_date).label}"
            f"（对应公历 {stored_date.isoformat()}）"
        )
    return stored_date.isoformat()


def _format_anniversary_next(
    countdown: Countdown,
    calendar_type: str,
    repeat_rule: str,
) -> str:
    """倒计时展示文案。"""
    if repeat_rule == "none":
        return countdown.label
    text = f"下次 {countdown.next_date.isoformat()}，{countdown.label}"
    if calendar_type == "lunar" and countdown.lunar_label:
        fallback = "，该年无闰月" if countdown.leap_fallback else ""
        text += f"（农历{countdown.lunar_label}{fallback}）"
    return text


@tool("anniversary_tool", args_schema=AnniversaryToolInput)
@_guard_tool
async def anniversary_tool(
    action: str,
    attachment_ids: Optional[str] = None,
    anniversary_id: Optional[int] = None,
    title: Optional[str] = None,
    date: Optional[str] = None,
    description: Optional[str] = None,
    repeat_rule: Optional[str] = None,
    calendar_type: Optional[str] = None,
    lunar_year: Optional[int] = None,
    lunar_month: Optional[int] = None,
    lunar_day: Optional[int] = None,
    scope: Optional[str] = None,
    shared_with: Optional[str] = None,
) -> str:
    """纪念日管理。action 可选值：scan（从生日邀请/纪念日卡片照片识别并添加，只接受公历日期）/ add（添加）/ list（查询，含农历日期和倒计时）/ update（编辑）/ delete（删除）。"""
    account_id = _account_id()
    group_id = _group_id()
    _check_choice(repeat_rule, ("yearly", "monthly", "none"), "重复规则")
    _check_choice(calendar_type, ("solar", "lunar"), "日历类型")
    _check_scope(scope)

    if action == "scan":
        records, warnings, error = await _scan_domain_photos(
            account_id,
            attachment_ids,
            schema=photo_scan_service.ANNIVERSARY_PHOTO_SCHEMA,
            rules=photo_scan_service.ANNIVERSARY_PHOTO_RULES,
            records_key="anniversaries",
        )
        if error:
            return f"❌ {error}"
        if not records:
            return "\n".join(["📷 没有识别到纪念日信息。", *warnings])

        added: list[str] = []
        skipped = 0
        created_anniversaries: list[Anniversary] = []
        async with async_session_factory() as session:
            shared_with_json = await _resolve_shared_with(
                session, shared_with, scope, group_id
            )
            for rec in records:
                title = _photo_text(rec.get("title"))
                parsed_date = _photo_date(rec.get("date"))
                if not title:
                    skipped += 1
                    continue
                if parsed_date is None:
                    detail = _photo_text(rec.get("description"))
                    notes = f"（图片信息：{detail}）" if detail else ""
                    warnings.append(
                        f"⚠️ 「{title}」没有明确的公历日期{notes}，未添加，请确认日期"
                    )
                    skipped += 1
                    continue

                repeat = (_photo_text(rec.get("repeat_rule")) or "yearly").lower()
                if repeat not in ("yearly", "monthly", "none"):
                    repeat = "yearly"

                existing = await session.execute(
                    select(Anniversary.id).where(
                        Anniversary.title == title,
                        Anniversary.date == parsed_date,
                        build_access_filter(Anniversary, account_id, group_id),
                    )
                )
                if existing.first() is not None:
                    warnings.append(f"⚠️ 纪念日「{title}」已存在，已跳过")
                    skipped += 1
                    continue

                anniversary = Anniversary(
                    title=title[:200],
                    description=_photo_text(rec.get("description")),
                    date=parsed_date,
                    repeat_rule=repeat,
                    calendar_type="solar",
                    scope=scope if scope is not None else "shared",
                    shared_with=shared_with_json,
                    created_by=account_id,
                    group_id=(
                        group_id
                        if (scope in (None, "shared") and not shared_with_json)
                        else None
                    ),
                )
                session.add(anniversary)
                await session.flush()
                created_anniversaries.append(anniversary)
                repeat_label = {"yearly": "每年", "monthly": "每月"}.get(repeat, "")
                added.append(
                    f"  🎂 [{anniversary.id}] {title} — {parsed_date}"
                    f"{'（' + repeat_label + '）' if repeat_label else ''}"
                )
            await notification_service.notify_new_shares(
                session, created_anniversaries, actor_id=account_id, domain="anniversary"
            )
            await session.commit()

        if not added:
            lines = ["📷 没有识别到可添加的纪念日。", *warnings]
            return "\n".join(lines)

        lines = [f"📷 已从照片录入 {len(added)} 个纪念日：", *added, *warnings]
        if skipped:
            lines.append(f"另有 {skipped} 条日期不明确或重复，已跳过。")
        lines.append("如果图片上是农历日期，请告诉我对应的公历日期，我再用 add 记录。")
        return "\n".join(lines)

    if action == "add":
        if not title:
            return "❌ 添加纪念日需要 title 参数"
        effective_calendar = (
            calendar_type
            if calendar_type is not None
            else ("lunar" if lunar_month is not None else "solar")
        )
        effective_repeat = repeat_rule if repeat_rule is not None else "yearly"
        stored_date, lunar_note = _resolve_anniversary_date(
            date_value=date,
            calendar_type=effective_calendar,
            lunar_year=lunar_year,
            lunar_month=lunar_month,
            lunar_day=lunar_day,
        )
        async with async_session_factory() as session:
            shared_with_json = await _resolve_shared_with(session, shared_with, scope, group_id)
            anniversary = Anniversary(
                title=title,
                description=description,
                date=stored_date,
                repeat_rule=effective_repeat,
                calendar_type=effective_calendar,
                scope=scope if scope is not None else "shared",
                shared_with=shared_with_json,
                created_by=account_id,
                group_id=group_id if (scope in (None, "shared") and not shared_with_json) else None,
            )
            session.add(anniversary)
            await session.flush()
            await notification_service.notify_new_share(
                session, anniversary, actor_id=account_id, domain="anniversary"
            )
            await session.commit()
            countdown = anniversary_countdown(
                stored_date, effective_calendar, effective_repeat, _today_shanghai()
            )
            return (
                f"✅ 已添加纪念日「{anniversary.title}」[{anniversary.id}]，"
                f"日期：{_format_anniversary_date(stored_date, effective_calendar)}，"
                f"{_format_anniversary_next(countdown, effective_calendar, effective_repeat)}"
                f"{lunar_note}"
            )

    if action == "list":
        async with async_session_factory() as session:
            # 可见：自己创建的 + 组内共享 + 指定共享给自己的
            query = select(Anniversary).where(
                build_access_filter(Anniversary, account_id, group_id)
            )

            query = query.order_by(Anniversary.date)
            result = await session.execute(query)
            anniversaries = result.scalars().all()

            if not anniversaries:
                return "🎂 暂无纪念日"

            today = _today_shanghai()
            rows = [
                (
                    a,
                    anniversary_countdown(
                        a.date, a.calendar_type, a.repeat_rule, today
                    ),
                )
                for a in anniversaries
            ]
            # 最近要发生的排前面；已过且不再重复的排最后
            rows.sort(
                key=lambda row: (
                    row[1].days < 0,
                    max(row[1].days, 0),
                    row[0].date,
                )
            )

            lines = ["🎂 纪念日列表："]
            for a, countdown in rows:
                repeat = {"yearly": "每年", "monthly": "每月"}.get(a.repeat_rule, "")
                calendar_label = "农历" if a.calendar_type == "lunar" else ""
                meta = " ".join(part for part in (calendar_label, repeat) if part)
                meta_str = f" ({meta})" if meta else ""
                date_label = _format_anniversary_date(a.date, a.calendar_type)
                desc = ""
                if a.description:
                    text = a.description.strip().replace("\n", " ")
                    if len(text) > 60:
                        text = text[:60] + "…"
                    desc = f" — {text}"
                lines.append(
                    f"  🎉 [{a.id}] {a.title} - {date_label}{meta_str} "
                    f"{_format_anniversary_next(countdown, a.calendar_type, a.repeat_rule)}"
                    f" · {_sharing_label(a)}{desc}"
                )
            return "\n".join(lines)

    if action == "update":
        if anniversary_id is None:
            return "❌ update 操作需要 anniversary_id 参数"
        async with async_session_factory() as session:
            anniversary = await session.get(Anniversary, anniversary_id)
            if not anniversary:
                return f"❌ 未找到纪念日 ID: {anniversary_id}"

            if not _can_modify(anniversary, account_id):
                return "❌ 无权编辑此纪念日"

            before_share = notification_service.share_snapshot(anniversary)

            effective_calendar = (
                calendar_type
                if calendar_type is not None
                else ("lunar" if lunar_month is not None else anniversary.calendar_type)
            )
            lunar_note = ""
            if date is not None or lunar_month is not None or lunar_day is not None:
                anniversary.date, lunar_note = _resolve_anniversary_date(
                    date_value=date,
                    calendar_type=effective_calendar,
                    lunar_year=lunar_year,
                    lunar_month=lunar_month,
                    lunar_day=lunar_day,
                    anchor_date=anniversary.date,
                )
            if title is not None:
                anniversary.title = title
            if description is not None:
                anniversary.description = description
            if repeat_rule is not None:
                anniversary.repeat_rule = repeat_rule
            if (
                calendar_type is not None
                or lunar_month is not None
                or lunar_day is not None
            ):
                anniversary.calendar_type = effective_calendar
            await _apply_sharing_update(
                session, anniversary, scope, shared_with, group_id, account_id
            )

            anniversary.updated_at = datetime.now(timezone.utc)
            await notification_service.notify_new_share(
                session,
                anniversary,
                actor_id=account_id,
                domain="anniversary",
                before=before_share,
            )
            await session.commit()
            countdown = anniversary_countdown(
                anniversary.date,
                anniversary.calendar_type,
                anniversary.repeat_rule,
                _today_shanghai(),
            )
            return (
                f"✅ 已更新纪念日「{anniversary.title}」，"
                f"日期：{_format_anniversary_date(anniversary.date, anniversary.calendar_type)}，"
                f"{_format_anniversary_next(countdown, anniversary.calendar_type, anniversary.repeat_rule)}"
                f"{lunar_note}"
            )

    if action == "delete":
        if anniversary_id is None:
            return "❌ delete 操作需要 anniversary_id 参数"
        async with async_session_factory() as session:
            anniversary = await session.get(Anniversary, anniversary_id)
            if not anniversary:
                return f"❌ 未找到纪念日 ID: {anniversary_id}"

            if not _can_modify(anniversary, account_id):
                return "❌ 无权删除此纪念日"

            await session.delete(anniversary)
            await session.commit()
            return f"✅ 已删除纪念日「{anniversary.title}」"

    return f"❌ 未知操作: {action}，可选: add/list/update/delete"


# ==================== 工作日志 ====================

def _parse_work_log_contents(raw: str) -> list[dict]:
    """把库里的 content 解析为内容数组，兼容旧版纯文本。"""
    try:
        contents = json.loads(raw)
        if isinstance(contents, list):
            return [
                item if isinstance(item, dict) else {"content": str(item)}
                for item in contents
            ]
    except (json.JSONDecodeError, TypeError):
        pass
    return [{"content": raw or ""}]


async def _append_work_log_entry(
    session: AsyncSession,
    account_id: str,
    target_date: date,
    content: str,
) -> tuple[WorkLog, int]:
    """向指定日期的日志追加一条内容（同一天自动合并），返回 (日志, 内容序号)。"""
    result = await session.execute(
        select(WorkLog).where(
            WorkLog.created_by == account_id,
            WorkLog.log_date == target_date,
        )
    )
    work_log = result.scalar_one_or_none()
    now = datetime.now(timezone.utc)

    if work_log:
        contents = _parse_work_log_contents(work_log.content)
        contents.append({"content": content, "added_at": now.isoformat()})
        work_log.content = json.dumps(contents, ensure_ascii=False)
        work_log.updated_at = now
        return work_log, len(contents) - 1

    contents = [{"content": content, "added_at": now.isoformat()}]
    work_log = WorkLog(
        content=json.dumps(contents, ensure_ascii=False),
        log_date=target_date,
        created_by=account_id,
        group_id=None,
    )
    session.add(work_log)
    return work_log, 0


class WorkLogToolInput(BaseModel):
    """工作日志参数。action: scan 拍照录入 / add 记录 / list 查询 / update 修改 / delete 删除 / summarize 汇总"""
    action: Literal["scan", "add", "list", "update", "delete", "summarize"] = Field(description="操作类型")
    attachment_ids: Optional[str] = Field(None, description="照片附件 id，逗号分隔（scan 用；不传则使用本条消息上传的所有图片）")
    content: Optional[str] = Field(None, description="工作内容描述（add 时新增；update 配合 content_index 修改某一条）")
    log_date: Optional[str] = Field(None, description="日志日期，格式：YYYY-MM-DD（add 用，默认今天；update 可改日期）")
    log_id: Optional[int] = Field(None, description="日志ID（update/delete 时必填，可从 list 获取）")
    content_index: Optional[int] = Field(None, description="日志内某条内容的序号，从 0 开始（update/delete 用；delete 不传则删除整条日志）")
    summary: Optional[str] = Field(None, description="日志总结（update 用，可选）")
    tags: Optional[str] = Field(None, description="日志标签（update 用，逗号分隔，可选）")
    start_date: Optional[str] = Field(None, description="开始日期，格式：YYYY-MM-DD（list 不传则不限；summarize 不传则按 period，单边传参会自动补齐）")
    end_date: Optional[str] = Field(None, description="结束日期，格式：YYYY-MM-DD（list 不传则不限；summarize 不传则按 period，单边传参会自动补齐）")
    limit: Optional[int] = Field(None, description="返回条数（list 用，默认50）")
    period: Optional[str] = Field(None, description="总结周期（summarize 用）：week（本周）或 month（本月）")
    week_offset: Optional[int] = Field(None, description="周偏移（summarize + period=week 用）：0 本周，-1 上周，1 下周")
    year: Optional[int] = Field(None, description="年份（summarize + period=month 用，默认当前年）")
    month: Optional[int] = Field(None, description="月份 1-12（summarize + period=month 用，默认当前月）")


@tool("work_log_tool", args_schema=WorkLogToolInput)
@_guard_tool
async def work_log_tool(
    action: str,
    attachment_ids: Optional[str] = None,
    content: Optional[str] = None,
    log_date: Optional[str] = None,
    log_id: Optional[int] = None,
    content_index: Optional[int] = None,
    summary: Optional[str] = None,
    tags: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    limit: Optional[int] = None,
    period: Optional[str] = None,
    week_offset: Optional[int] = None,
    year: Optional[int] = None,
    month: Optional[int] = None,
) -> str:
    """工作日志管理（个人专属）。action 可选值：scan（从白板/会议记录/日报照片识别并记录）/ add（记录，同一天自动合并）/ list（查询，输出日志ID和内容序号）/ update（修改单条内容、总结、标签或日期）/ delete（删除单条内容或整条日志）/ summarize（周/月工作总结）。"""
    account_id = _account_id()
    _check_choice(period, ("week", "month"), "总结周期")

    if action == "scan":
        target_date = _parse_date(log_date, "日志日期") if log_date else _today_shanghai()
        records, warnings, error = await _scan_domain_photos(
            account_id,
            attachment_ids,
            schema=photo_scan_service.WORK_LOG_PHOTO_SCHEMA,
            rules=photo_scan_service.WORK_LOG_PHOTO_RULES,
            records_key="entries",
        )
        if error:
            return f"❌ {error}"
        if not records:
            return "\n".join(["📷 没有识别到工作内容。", *warnings])

        added: list[str] = []
        skipped = 0
        work_log = None
        async with async_session_factory() as session:
            query = select(WorkLog).where(
                WorkLog.created_by == account_id,
                WorkLog.log_date == target_date,
            )
            existing_log = (await session.execute(query)).scalar_one_or_none()
            existing_contents = set()
            if existing_log:
                existing_contents = {
                    (item.get("content") or "").strip()
                    for item in _parse_work_log_contents(existing_log.content)
                }

            for rec in records:
                entry = _photo_text(rec.get("content"))
                if not entry:
                    skipped += 1
                    continue
                if entry in existing_contents:
                    warnings.append(
                        f"⚠️ 内容「{entry[:20]}」已在当天日志中，已跳过"
                    )
                    skipped += 1
                    continue
                work_log, _ = await _append_work_log_entry(
                    session, account_id, target_date, entry
                )
                existing_contents.add(entry)
                added.append(f"  • {entry[:80]}")
            await session.commit()
            work_log_id = work_log.id if (added and work_log) else None

        if not added:
            return "\n".join(["📷 没有识别到可记录的工作内容。", *warnings])

        lines = [
            f"📷 已从照片记录 {len(added)} 条工作内容到 {target_date}"
            f"（日志ID {work_log_id}）：",
            *added,
            *warnings,
        ]
        if skipped:
            lines.append(f"另有 {skipped} 条重复或信息不完整，已跳过。")
        return "\n".join(lines)

    if action == "add":
        if not content:
            return "❌ add 操作需要 content 参数"
        target_date = _parse_date(log_date, "日志日期") if log_date else _today_shanghai()

        async with async_session_factory() as session:
            work_log, new_index = await _append_work_log_entry(
                session, account_id, target_date, content
            )
            await session.commit()
            await session.refresh(work_log)
            return (
                f"✅ 已记录工作日志「{content[:30]}...」到 {target_date}"
                f"（日志ID {work_log.id}，第 {new_index + 1} 条）"
            )

    if action == "list":
        async with async_session_factory() as session:
            query = select(WorkLog).where(WorkLog.created_by == account_id)

            start = _parse_date(start_date, "开始日期") if start_date else None
            end = _parse_date(end_date, "结束日期") if end_date else None
            if start is not None and end is not None and start > end:
                raise ValueError("开始日期不能晚于结束日期")
            if start is not None:
                query = query.where(WorkLog.log_date >= start)
            if end is not None:
                query = query.where(WorkLog.log_date <= end)

            query = query.order_by(WorkLog.log_date.desc()).limit(
                _normalize_limit(limit, 50)
            )
            result = await session.execute(query)
            logs = result.scalars().all()

            if not logs:
                return "📋 暂无工作日志"

            lines = [f"📋 工作日志（最近 {len(logs)} 条）："]
            for log in logs:
                try:
                    contents = json.loads(log.content)
                    if not isinstance(contents, list):
                        contents = [{"content": str(contents)}]
                except (json.JSONDecodeError, TypeError):
                    contents = [{"content": log.content}]
                lines.append(f"  [{log.id}] {log.log_date}（{len(contents)}条）")
                for idx, item in enumerate(contents):
                    text = (
                        item.get("content", "")
                        if isinstance(item, dict)
                        else str(item)
                    ).replace("\n", " ")
                    if len(text) > 100:
                        text = text[:100] + "…"
                    lines.append(f"    #{idx} {text}")
                if log.summary:
                    lines.append(f"    总结：{log.summary}")
                if log.tags:
                    lines.append(f"    标签：{log.tags}")
            return "\n".join(lines)

    if action == "summarize":
        if period is not None:
            summary_period = period
        elif year is not None or month is not None:
            summary_period = "month"
        else:
            summary_period = "week"
        async with async_session_factory() as session:
            today = _today_shanghai()

            if start_date or end_date:
                # 任意区间优先：只传一端时自动补齐
                end = _parse_date(end_date, "结束日期") if end_date else today
                start = (
                    _parse_date(start_date, "开始日期")
                    if start_date
                    else end - timedelta(days=6)
                )
                if start > end:
                    raise ValueError("开始日期不能晚于结束日期")
                period_name = f"{start} ~ {end}"
            elif summary_period == "week":
                # 本周（周一到周日，可用 week_offset 偏移）
                weekday = today.weekday()
                start = today - timedelta(days=weekday) + timedelta(weeks=week_offset or 0)
                end = start + timedelta(days=6)
                period_name = "本周" if not week_offset else f"周偏移 {week_offset:+d}"
            else:
                # 本月（可用 year/month 指定历史月份）
                target_year = year or today.year
                target_month = month or today.month
                if target_year < 2000 or target_year > 2100:
                    raise ValueError("年份必须在 2000-2100 之间")
                if target_month < 1 or target_month > 12:
                    raise ValueError("月份必须在 1-12 之间")
                start = date(target_year, target_month, 1)
                if target_month == 12:
                    end = date(target_year + 1, 1, 1) - timedelta(days=1)
                else:
                    end = date(target_year, target_month + 1, 1) - timedelta(days=1)
                period_name = f"{target_year}年{target_month}月"

            query = select(WorkLog).where(
                WorkLog.created_by == account_id,
                WorkLog.log_date >= start,
                WorkLog.log_date <= end,
            ).order_by(WorkLog.log_date)

            result = await session.execute(query)
            logs = result.scalars().all()

            if not logs:
                return f"📋 {period_name}暂无工作日志"

            # 按日期分组
            logs_by_date = {}
            total_items = 0
            for log in logs:
                date_str = f"{log.log_date.strftime('%m月%d日')}（#{log.id}）"
                if date_str not in logs_by_date:
                    logs_by_date[date_str] = []
                try:
                    contents = json.loads(log.content)
                    for item in contents:
                        logs_by_date[date_str].append(item["content"])
                        total_items += 1
                except (json.JSONDecodeError, TypeError):
                    logs_by_date[date_str].append(log.content)
                    total_items += 1

            lines = [f"📋 {period_name}工作总结 ({start} ~ {end})：", ""]
            for date_str, items in logs_by_date.items():
                lines.append(f"【{date_str}】")
                for item in items:
                    lines.append(f"  • {item}")
                lines.append("")

            lines.append(f"共记录 {total_items} 条工作内容，分布在 {len(logs)} 天")
            return "\n".join(lines)

    if action == "update":
        if log_id is None:
            return "❌ update 操作需要 log_id 参数（可从 list 获取）"
        if (
            content_index is None
            and content is None
            and summary is None
            and tags is None
            and log_date is None
        ):
            return "❌ 请提供要修改的内容：content_index + content，或 summary/tags/log_date"
        if content is not None and content_index is None:
            return "❌ 修改单条内容需要同时提供 content_index；追加内容请使用 add"

        async with async_session_factory() as session:
            work_log = await session.get(WorkLog, log_id)
            if not work_log:
                return f"❌ 未找到工作日志 ID: {log_id}"
            # 工作日志是个人独占数据，管理员也不能代改
            if work_log.created_by != account_id:
                return "❌ 无权修改此工作日志"

            if content_index is not None:
                if content is None:
                    return "❌ 修改单条内容需要同时提供 content"
                contents = _parse_work_log_contents(work_log.content)
                if content_index < 0 or content_index >= len(contents):
                    return f"❌ 内容序号超出范围（0 ~ {len(contents) - 1}）"
                contents[content_index]["content"] = content
                work_log.content = json.dumps(contents, ensure_ascii=False)

            if summary is not None:
                work_log.summary = summary
            if tags is not None:
                work_log.tags = tags
            if log_date is not None:
                new_date = _parse_date(log_date, "日志日期")
                existing = await session.execute(
                    select(WorkLog).where(
                        WorkLog.created_by == account_id,
                        WorkLog.log_date == new_date,
                        WorkLog.id != log_id,
                    )
                )
                if existing.scalar_one_or_none():
                    return f"❌ 日期 {new_date} 已有工作日志，请先合并或删除那一条"
                work_log.log_date = new_date

            work_log.updated_at = datetime.now(timezone.utc)
            await session.commit()
            return f"✅ 已更新工作日志 [{work_log.id}]（{work_log.log_date}）"

    if action == "delete":
        if log_id is None:
            return "❌ delete 操作需要 log_id 参数（可从 list 获取）"

        async with async_session_factory() as session:
            work_log = await session.get(WorkLog, log_id)
            if not work_log:
                return f"❌ 未找到工作日志 ID: {log_id}"
            if work_log.created_by != account_id:
                return "❌ 无权删除此工作日志"

            if content_index is None:
                await session.delete(work_log)
                await session.commit()
                return f"🗑️ 已删除工作日志 [{log_id}]"

            contents = _parse_work_log_contents(work_log.content)
            if content_index < 0 or content_index >= len(contents):
                return f"❌ 内容序号超出范围（0 ~ {len(contents) - 1}）"
            contents.pop(content_index)

            if not contents:
                await session.delete(work_log)
                await session.commit()
                return f"🗑️ 已删除工作日志 [{log_id}] 的最后一条内容，整条日志已删除"

            work_log.content = json.dumps(contents, ensure_ascii=False)
            work_log.updated_at = datetime.now(timezone.utc)
            await session.commit()
            return f"🗑️ 已删除工作日志 [{log_id}] 的第 {content_index + 1} 条内容"

    return f"❌ 未知操作: {action}，可选: add/list/update/delete/summarize"


# ==================== 工作任务 ====================

class TaskToolInput(BaseModel):
    """工作任务参数。action: scan 拍照录入 / create 创建 / list 查询 / get 详情 / update 编辑 / delete 删除 / archive 归档 / restore 恢复"""
    action: Literal["scan", "create", "list", "get", "update", "delete", "archive", "restore"] = Field(description="操作类型")
    attachment_ids: Optional[str] = Field(None, description="照片附件 id，逗号分隔（scan 用；不传则使用本条消息上传的所有图片）")
    task_id: Optional[int] = Field(None, description="任务ID（get/update/delete/archive/restore 时必填）")
    content: Optional[str] = Field(None, description="任务内容描述（create 时必填）")
    start_date: Optional[str] = Field(None, description="开始日期，格式：YYYY-MM-DD（create/update 用，create 默认今天）")
    end_date: Optional[str] = Field(None, description="结束日期，格式：YYYY-MM-DD（可选，update 时传空字符串可清除）")
    priority: Optional[str] = Field(None, description="优先级（low/medium/high，默认medium）")
    progress: Optional[int] = Field(None, description="进度 0-100（默认0）")
    archived: Optional[bool] = Field(None, description="是否查询已归档任务（list 用，默认False仅显示进行中）")
    limit: Optional[int] = Field(None, description="返回条数（list 用，默认200，最多500）")
    scope: Optional[str] = Field(None, description="可见范围（personal: 仅自己可见, shared: 共享，默认shared）")
    shared_with: Optional[str] = Field(None, description="指定共享成员，账号ID或昵称，逗号分隔（可选，仅scope=shared时生效）")


@tool("task_tool", args_schema=TaskToolInput)
@_guard_tool
async def task_tool(
    action: str,
    attachment_ids: Optional[str] = None,
    task_id: Optional[int] = None,
    content: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    priority: Optional[str] = None,
    progress: Optional[int] = None,
    archived: Optional[bool] = None,
    limit: Optional[int] = None,
    scope: Optional[str] = None,
    shared_with: Optional[str] = None,
) -> str:
    """工作任务管理，跟踪工作项的起止时间和进度。action 可选值：scan（从任务看板/工单/排期表照片识别并创建）/ create（创建）/ list（查询）/ get（查看详情）/ update（编辑）/ delete（删除）/ archive（归档）/ restore（恢复）。"""
    account_id = _account_id()
    group_id = _group_id()
    _check_choice(priority, PRIORITIES, "优先级")
    _check_scope(scope)
    if progress is not None and (progress < 0 or progress > 100):
        raise ValueError("进度必须在 0-100 之间")

    if action == "scan":
        records, warnings, error = await _scan_domain_photos(
            account_id,
            attachment_ids,
            schema=photo_scan_service.TASK_PHOTO_SCHEMA,
            rules=photo_scan_service.TASK_PHOTO_RULES,
            records_key="tasks",
        )
        if error:
            return f"❌ {error}"
        if not records:
            return "\n".join(["📷 没有识别到工作任务。", *warnings])

        added: list[str] = []
        skipped = 0
        created_tasks: list[Task] = []
        async with async_session_factory() as session:
            existing_result = await session.execute(
                select(Task.content).where(
                    Task.archived == False,
                    build_access_filter(Task, account_id, group_id),
                )
            )
            existing_contents = {
                (text or "").strip().lower()
                for text in existing_result.scalars().all()
            }
            shared_with_json = await _resolve_shared_with(
                session, shared_with, scope, group_id
            )
            for rec in records:
                task_content = _photo_text(rec.get("content"))
                if not task_content:
                    skipped += 1
                    continue
                key = task_content.strip().lower()
                if key in existing_contents:
                    warnings.append(
                        f"⚠️ 工作任务「{task_content[:20]}」已存在，已跳过"
                    )
                    skipped += 1
                    continue

                start = _photo_date(rec.get("start_date")) or _today_shanghai()
                end = _photo_date(rec.get("end_date"))
                if end and end < start:
                    warnings.append(
                        f"⚠️ 任务「{task_content[:20]}」结束日期早于开始日期，已忽略结束日期"
                    )
                    end = None

                task = Task(
                    content=task_content,
                    start_date=start,
                    end_date=end,
                    priority=_photo_priority(rec.get("priority")),
                    progress=0,
                    scope=scope if scope is not None else "shared",
                    shared_with=shared_with_json,
                    created_by=account_id,
                    group_id=(
                        group_id
                        if (scope in (None, "shared") and not shared_with_json)
                        else None
                    ),
                )
                session.add(task)
                await session.flush()
                created_tasks.append(task)
                existing_contents.add(key)
                date_label = f"{start} ~ {end}" if end else f"{start} 起"
                added.append(
                    f"  📋 [{task.id}] {task_content[:50]}（{date_label}，{task.priority}）"
                )
            await notification_service.notify_new_shares(
                session, created_tasks, actor_id=account_id, domain="task"
            )
            await session.commit()

        if not added:
            return "\n".join(["📷 没有识别到可创建的工作任务。", *warnings])

        lines = [f"📷 已从照片创建 {len(added)} 个工作任务：", *added, *warnings]
        if skipped:
            lines.append(f"另有 {skipped} 条重复或信息不完整，已跳过。")
        return "\n".join(lines)

    if action == "create":
        if not content:
            return "❌ 创建任务需要 content 参数"
        parsed_start = _parse_date(start_date, "开始日期") if start_date else _today_shanghai()
        parsed_end = _parse_date(end_date, "结束日期") if end_date else None
        if parsed_end and parsed_end < parsed_start:
            raise ValueError("结束日期不能早于开始日期")
        async with async_session_factory() as session:
            shared_with_json = await _resolve_shared_with(session, shared_with, scope, group_id)
            task = Task(
                content=content,
                start_date=parsed_start,
                end_date=parsed_end,
                priority=priority if priority is not None else "medium",
                progress=progress if progress is not None else 0,
                scope=scope if scope is not None else "shared",
                shared_with=shared_with_json,
                created_by=account_id,
                group_id=group_id if (scope in (None, "shared") and not shared_with_json) else None,
            )
            session.add(task)
            await session.flush()
            await notification_service.notify_new_share(
                session, task, actor_id=account_id, domain="task"
            )
            await session.commit()
            return f"✅ 已创建工作任务「{content}」，优先级：{task.priority}，进度：{task.progress}%"

    if action == "list":
        show_archived = bool(archived)
        async with async_session_factory() as session:
            # 可见：自己创建的 + 组内共享 + 指定共享给自己的
            query = select(Task).where(build_access_filter(Task, account_id, group_id))

            query = query.where(Task.archived == show_archived)

            if priority:
                query = query.where(Task.priority == priority)

            priority_order = case(
                (Task.priority == "high", 1),
                (Task.priority == "medium", 2),
                (Task.priority == "low", 3),
                else_=4,
            )
            query = query.order_by(priority_order, Task.start_date.desc()).limit(
                _normalize_limit(limit, 200, 500)
            )
            result = await session.execute(query)
            tasks = result.scalars().all()

            if not tasks:
                return "📋 暂无工作任务" if not show_archived else "📦 暂无已归档任务"

            label = "📋 工作任务" if not show_archived else "📦 已归档任务"
            lines = [f"{label}："]
            for t in tasks:
                p_emoji = {"high": "🔴", "medium": "🟡", "low": "🟢"}.get(t.priority, "⚪")
                start = t.start_date.strftime("%m-%d") if t.start_date else "?"
                end = f"~{t.end_date.strftime('%m-%d')}" if t.end_date else ""
                prog_bar = "█" * (t.progress // 10) + "░" * (10 - t.progress // 10)
                lines.append(
                    f"  {p_emoji} [{t.id}] {t.content} | {start}{end} | "
                    f"{prog_bar} {t.progress}% | {_sharing_label(t)}"
                )
            return "\n".join(lines)

    if action == "get":
        if task_id is None:
            return "❌ get 操作需要 task_id 参数"
        async with async_session_factory() as session:
            task = await session.get(Task, task_id)
            if not task:
                return f"❌ 未找到工作任务 ID: {task_id}"
            if not _can_act(task, account_id, group_id):
                return "❌ 无权查看此工作任务"

            if task.scope == "personal":
                share_label = "仅自己可见"
            elif task.shared_with:
                share_label = f"指定共享给 {', '.join(shared_with_from_json(task.shared_with))}"
            else:
                share_label = "家庭组共享" if task.group_id else "共享"
            created = _to_shanghai(task.created_at)
            updated = _to_shanghai(task.updated_at)
            lines = [
                f"📋 工作任务 [{task.id}] {task.content}",
                f"状态：{'已归档' if task.archived else '进行中'}",
                f"优先级：{task.priority} · 进度：{task.progress}%",
                f"开始日期：{task.start_date}",
                f"结束日期：{task.end_date or '未设置'}",
                f"共享范围：{share_label}",
                f"创建者ID：{task.created_by}",
                f"创建时间：{created.strftime('%Y-%m-%d %H:%M') if created else '未知'}",
            ]
            if updated:
                lines.append(f"更新时间：{updated.strftime('%Y-%m-%d %H:%M')}")
            return "\n".join(lines)

    if action == "update":
        if task_id is None:
            return "❌ update 操作需要 task_id 参数"
        async with async_session_factory() as session:
            task = await session.get(Task, task_id)
            if not task:
                return f"❌ 未找到工作任务 ID: {task_id}"

            if not _can_modify(task, account_id):
                return "❌ 无权编辑此工作任务"

            before_share = notification_service.share_snapshot(task)

            if content is not None:
                cleaned_content = content.strip()
                if not cleaned_content:
                    return "❌ 任务内容不能为空"
                task.content = cleaned_content
            if start_date is not None:
                task.start_date = _parse_date(start_date, "开始日期")
            if end_date and end_date.strip():
                task.end_date = _parse_date(end_date.strip(), "结束日期")
            elif end_date is not None:
                task.end_date = None
            if task.end_date and task.end_date < task.start_date:
                raise ValueError("结束日期不能早于开始日期")
            if priority is not None:
                task.priority = priority
            if progress is not None:
                task.progress = progress
            await _apply_sharing_update(
                session, task, scope, shared_with, group_id, account_id
            )

            task.updated_at = datetime.now(timezone.utc)
            await notification_service.notify_new_share(
                session, task, actor_id=account_id, domain="task", before=before_share
            )
            await session.commit()
            return f"✅ 已更新工作任务「{task.content[:30]}」"

    if action == "delete":
        if task_id is None:
            return "❌ delete 操作需要 task_id 参数"
        async with async_session_factory() as session:
            task = await session.get(Task, task_id)
            if not task:
                return f"❌ 未找到工作任务 ID: {task_id}"

            if not _can_modify(task, account_id):
                return "❌ 无权删除此工作任务"

            content = task.content
            await session.delete(task)
            await session.commit()
            return f"✅ 已删除工作任务「{content[:30]}」"

    if action == "archive":
        if task_id is None:
            return "❌ archive 操作需要 task_id 参数"
        async with async_session_factory() as session:
            task = await session.get(Task, task_id)
            if not task:
                return f"❌ 未找到工作任务 ID: {task_id}"

            if not _can_modify(task, account_id):
                return "❌ 无权操作此工作任务"

            task.archived = True
            task.updated_at = datetime.now(timezone.utc)
            await session.commit()
            return f"📦 已归档工作任务「{task.content[:30]}」"

    if action == "restore":
        if task_id is None:
            return "❌ restore 操作需要 task_id 参数"
        async with async_session_factory() as session:
            task = await session.get(Task, task_id)
            if not task:
                return f"❌ 未找到工作任务 ID: {task_id}"

            if not _can_modify(task, account_id):
                return "❌ 无权操作此工作任务"

            task.archived = False
            task.updated_at = datetime.now(timezone.utc)
            await session.commit()
            return f"🔄 已恢复工作任务「{task.content[:30]}」"

    return f"❌ 未知操作: {action}，可选: create/list/get/update/delete/archive/restore"


# ==================== 租房水电 ====================

_RENTAL_READING_FIELDS = {
    "electricity": "electricity_reading",
    "cold_water": "cold_water_reading",
    "hot_water": "hot_water_reading",
}


def _meter_value(reading: Optional[MeterReading], meter_type: str) -> Optional[float]:
    """取一条抄表记录中某块表的读数"""
    if reading is None:
        return None
    value = getattr(reading, _RENTAL_READING_FIELDS[meter_type], None)
    return None if value is None else float(value)


def _parse_attachment_id_list(raw: Optional[str]) -> list[int]:
    """解析逗号/空格分隔的附件 id"""
    if not raw:
        return []
    ids: list[int] = []
    normalized = (
        str(raw)
        .replace("，", ",")
        .replace(";", ",")
        .replace("；", ",")
        .replace(" ", ",")
    )
    for part in normalized.split(","):
        text = part.strip()
        if not text.isdigit():
            continue
        value = int(text)
        if value not in ids:
            ids.append(value)
    return ids


def _append_note(existing: Optional[str], extra: str, limit: int = 500) -> str:
    """追加备注，避免重复内容并限制长度"""
    text = (existing or "").strip()
    extra = (extra or "").strip()
    if not extra:
        return text[:limit]
    if not text:
        return extra[:limit]
    if extra in text:
        return text[:limit]
    return f"{text}；{extra}"[:limit]


def _scan_note(
    accepted: dict[str, MeterCandidate],
    user_notes: Optional[str],
    carried: Optional[dict[str, float]] = None,
) -> Optional[str]:
    """生成抄表记录的自动备注（来源照片 + 沿用说明）"""
    bits: list[str] = []
    if accepted:
        sources = "、".join(
            f"{METER_LABELS[t]} {cand.value:g}（{cand.filename}）"
            for t, cand in accepted.items()
        )
        bits.append(f"📷 照片识别：{sources}")
    if carried:
        bits.append(
            "未识别："
            + "、".join(
                f"{METER_LABELS[t]}沿用上次读数 {value:g}"
                for t, value in carried.items()
            )
        )
    if user_notes and user_notes.strip():
        bits.append(user_notes.strip())
    return "；".join(bits)[:500] or None


async def _find_scan_baseline(
    session: AsyncSession,
    account_id: str,
    group_id: Optional[int],
    target_date: date,
) -> tuple[Optional[MeterReading], bool]:
    """查找抄表基准：同日自己的记录优先，否则取此前最近一条可见记录。

    返回 (基准记录, 是否为同日已有记录)。
    """
    same_day = await session.execute(
        select(MeterReading).where(
            MeterReading.created_by == account_id,
            MeterReading.reading_date == target_date,
        )
    )
    existing = same_day.scalar_one_or_none()
    if existing is not None:
        return existing, True

    previous = await session.execute(
        select(MeterReading)
        .where(build_access_filter(MeterReading, account_id, group_id))
        .where(MeterReading.reading_date < target_date)
        .order_by(MeterReading.reading_date.desc())
        .limit(1)
    )
    return previous.scalar_one_or_none(), False


async def _handle_rental_scan(
    *,
    account_id: str,
    group_id: Optional[int],
    reading_date: Optional[str],
    attachment_ids: Optional[str],
    notes: Optional[str],
    scope: Optional[str],
    shared_with: Optional[str],
    save_scanned: bool,
) -> str:
    """读照片 → 汇总读数 → 校验 → 直接写入抄表记录"""
    target_date = (
        _parse_date(reading_date, "抄表日期")
        if reading_date
        else _today_shanghai()
    )

    images, ignored, too_many, load_error = await _load_photo_images(
        account_id, attachment_ids
    )
    if load_error:
        return f"❌ {load_error}"

    async with async_session_factory() as session:
        scans = await scan_meter_images(images)

        # 按表类型汇总候选读数（一张照片可能拍到多个表）
        candidates: dict[str, list[MeterCandidate]] = {t: [] for t in METER_TYPES}
        for scan in scans:
            for cand in scan.meters:
                if cand.meter_type in candidates:
                    candidates[cand.meter_type].append(cand)

        accepted: dict[str, MeterCandidate] = {}
        warnings: list[str] = []
        for meter_type in METER_TYPES:
            items = candidates[meter_type]
            if not items:
                continue
            label = METER_LABELS[meter_type]
            confident = [c for c in items if c.confidence >= MIN_SAVE_CONFIDENCE]
            if not confident:
                best = max(items, key=lambda c: c.confidence)
                warnings.append(
                    f"⚠️ {label}照片不够清晰：识别到 {best.value:g}，"
                    f"但置信度仅 {best.confidence:.0%}，未自动记录"
                )
                continue

            values = {round(c.value, 2) for c in confident}
            if len(values) > 1:
                detail = "、".join(
                    f"{c.value:g}（{c.filename}）" for c in confident
                )
                warnings.append(
                    f"⚠️ {label}多张照片读数不一致：{detail}，请确认后手动记录"
                )
                continue

            accepted[meter_type] = max(confident, key=lambda c: c.confidence)

        for scan in scans:
            if scan.error:
                warnings.append(
                    f"⚠️ 照片「{scan.filename}」未能识别：{scan.error}"
                )
        if too_many:
            warnings.append(
                f"⚠️ 一次最多识别 {MAX_PHOTO_ATTACHMENTS} 张照片，多余的照片已忽略"
            )

        if not accepted:
            lines = [f"📷 未能从照片中记录 {target_date.isoformat()} 的读数。"]
            if ignored:
                lines.append("（已忽略非图片附件：" + "、".join(ignored) + "）")
            if warnings:
                lines.extend(warnings)
                lines.append("可以让主人补拍清晰的照片，或直接告诉我读数，我用 add_reading 记录。")
            else:
                lines.append(
                    "没有识别到电表/凉水表/热水表，请确认照片是否清晰、"
                    "是否拍到了表盘读数。"
                )
            return "\n".join(lines)

        baseline, is_same_day = await _find_scan_baseline(
            session, account_id, group_id, target_date
        )

        # 表只会越走越大：读数低于上次记录时拒绝采用
        for meter_type in list(accepted):
            previous = _meter_value(baseline, meter_type)
            if previous is not None and accepted[meter_type].value < previous - 1e-6:
                warnings.append(
                    f"⚠️ {METER_LABELS[meter_type]}识别为 "
                    f"{accepted[meter_type].value:g}，小于上次读数 {previous:g}，"
                    "疑似看错位数，未采用"
                )
                accepted.pop(meter_type)

        missing = [t for t in METER_TYPES if t not in accepted]
        carried: dict[str, float] = {}
        if not is_same_day and baseline is not None:
            for meter_type in missing:
                previous = _meter_value(baseline, meter_type)
                if previous is not None:
                    carried[meter_type] = previous
        missing_without_baseline = [t for t in missing if t not in carried]

        saved: Optional[MeterReading] = None
        if save_scanned and accepted:
            if is_same_day and baseline is not None:
                before_share = notification_service.share_snapshot(baseline)
                # 同日已有记录：只更新这次拍到的表，其余保持原值
                for meter_type, cand in accepted.items():
                    setattr(
                        baseline,
                        _RENTAL_READING_FIELDS[meter_type],
                        cand.value,
                    )
                if notes:
                    baseline.notes = _append_note(baseline.notes, notes)
                baseline.updated_at = datetime.now(timezone.utc)
                await _apply_sharing_update(
                    session, baseline, scope, shared_with, group_id, account_id
                )
                await notification_service.notify_new_share(
                    session,
                    baseline,
                    actor_id=account_id,
                    domain="rental",
                    before=before_share,
                )
                await session.commit()
                saved = baseline
            elif not missing_without_baseline:
                shared_with_json = await _resolve_shared_with(
                    session, shared_with, scope, group_id
                )
                values = {
                    t: accepted[t].value if t in accepted else carried[t]
                    for t in METER_TYPES
                }
                reading = MeterReading(
                    reading_date=target_date,
                    electricity_reading=round(values["electricity"], 2),
                    cold_water_reading=round(values["cold_water"], 2),
                    hot_water_reading=round(values["hot_water"], 2),
                    notes=_scan_note(accepted, notes, carried),
                    scope=scope if scope is not None else "shared",
                    shared_with=shared_with_json,
                    created_by=account_id,
                    group_id=(
                        group_id
                        if (scope in (None, "shared") and not shared_with_json)
                        else None
                    ),
                )
                session.add(reading)
                await session.flush()
                await notification_service.notify_new_share(
                    session, reading, actor_id=account_id, domain="rental"
                )
                await session.commit()
                await session.refresh(reading)
                saved = reading

        lines: list[str] = []
        if saved is not None:
            verb = "已更新" if is_same_day else "已记录"
            lines.append(
                f"📷 {verb} {target_date.isoformat()} 的抄表数据 [{saved.id}]："
            )
        elif accepted:
            lines.append(
                f"📷 已识别照片，但暂未完整记录 {target_date.isoformat()} 的抄表数据："
            )
        else:
            lines.append(f"📷 未能从照片中记录 {target_date.isoformat()} 的读数。")

        for meter_type in METER_TYPES:
            label = METER_LABELS[meter_type]
            unit = METER_UNITS[meter_type]
            if meter_type in accepted:
                cand = accepted[meter_type]
                lines.append(
                    f"  {label}: {cand.value:g} {unit}"
                    f"（照片：{cand.filename}，置信度 {cand.confidence:.0%}）"
                )
            elif saved is not None and is_same_day and baseline is not None:
                previous = _meter_value(baseline, meter_type)
                lines.append(
                    f"  {label}: {previous:g} {unit}（未重拍，保留原记录）"
                )
            elif saved is not None and meter_type in carried:
                lines.append(
                    f"  {label}: {carried[meter_type]:g} {unit}"
                    "（未识别到，沿用上次读数）"
                )
            else:
                lines.append(f"  {label}: 未识别")

        if ignored:
            lines.append("（已忽略非图片附件：" + "、".join(ignored) + "）")
        lines.extend(warnings)

        if saved is None and accepted and not save_scanned:
            lines.append("当前设置为只识别不记录；主人确认后可用 add_reading 记录。")
        elif (
            saved is None
            and accepted
            and not is_same_day
            and missing_without_baseline
        ):
            missing_labels = "、".join(
                METER_LABELS[t] for t in missing_without_baseline
            )
            lines.append(
                f"缺少 {missing_labels} 的读数且没有历史记录可沿用，"
                "请补拍或直接告诉我数值。"
            )

        if saved is not None:
            lines.append("如需修正，可用 update_reading 修改。")
        return "\n".join(lines)


class RentalToolInput(BaseModel):
    """租房水电参数。action: scan_meter 拍照识别抄表 / add_reading 添加抄表 / list_readings 查询 / summary 月度汇总 / update_reading 修改 / delete_reading 删除 / get_config 查看单价 / update_config 修改单价"""
    action: Literal[
        "scan_meter",
        "add_reading",
        "list_readings",
        "summary",
        "update_reading",
        "delete_reading",
        "get_config",
        "update_config",
    ] = Field(description="操作类型")
    reading_id: Optional[int] = Field(None, description="抄表记录ID（update_reading/delete_reading 时必填）")
    reading_date: Optional[str] = Field(None, description="抄表日期，格式：YYYY-MM-DD（add_reading 时必填；scan_meter 默认今天）")
    electricity_reading: Optional[float] = Field(None, description="电表读数（度，add_reading 时必填）")
    cold_water_reading: Optional[float] = Field(None, description="凉水表读数（吨，add_reading 时必填）")
    hot_water_reading: Optional[float] = Field(None, description="热水表读数（吨，add_reading 时必填）")
    attachment_ids: Optional[str] = Field(None, description="照片附件 id，逗号分隔（scan_meter 用；不传则使用本条消息上传的所有图片）")
    save_scanned: Optional[bool] = Field(None, description="scan_meter 识别后是否直接写入数据库，默认 true")
    notes: Optional[str] = Field(None, description="备注（可选）")
    start_date: Optional[str] = Field(None, description="开始日期，格式：YYYY-MM-DD（list_readings 用，默认30天前）")
    end_date: Optional[str] = Field(None, description="结束日期，格式：YYYY-MM-DD（list_readings 用，默认今天）")
    limit: Optional[int] = Field(None, description="返回条数（list_readings 用，默认30）")
    year: Optional[int] = Field(None, description="年份（summary 用，默认当前年）")
    electricity_price: Optional[float] = Field(None, description="电费单价（元/度，update_config 用，仅管理员）")
    cold_water_price: Optional[float] = Field(None, description="凉水单价（元/吨，update_config 用，仅管理员）")
    hot_water_price: Optional[float] = Field(None, description="热水单价（元/吨，update_config 用，仅管理员）")
    scope: Optional[str] = Field(None, description="可见范围（personal: 仅自己可见, shared: 共享，默认shared）")
    shared_with: Optional[str] = Field(None, description="指定共享成员，账号ID或昵称，逗号分隔（可选，仅scope=shared时生效）")


@tool("rental_tool", args_schema=RentalToolInput)
@_guard_tool
async def rental_tool(
    action: str,
    reading_id: Optional[int] = None,
    reading_date: Optional[str] = None,
    electricity_reading: Optional[float] = None,
    cold_water_reading: Optional[float] = None,
    hot_water_reading: Optional[float] = None,
    attachment_ids: Optional[str] = None,
    save_scanned: Optional[bool] = None,
    notes: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    limit: Optional[int] = None,
    year: Optional[int] = None,
    electricity_price: Optional[float] = None,
    cold_water_price: Optional[float] = None,
    hot_water_price: Optional[float] = None,
    scope: Optional[str] = None,
    shared_with: Optional[str] = None,
) -> str:
    """租房水电管理（抄表记录、月度费用汇总与单价配置）。action 可选值：scan_meter（上传水电表照片自动识别并记录）/ add_reading（手动添加抄表）/ list_readings（查询抄表）/ summary（月度汇总）/ update_reading（修改）/ delete_reading（删除）/ get_config（查看单价）/ update_config（修改单价，仅管理员）。

    scan_meter 说明：主人发来水电表照片时使用。不传 attachment_ids 时默认读取本条消息里的所有图片；
    凉水表通常为蓝色、热水表通常为红色、电表外观明显不同。识别结果会按上次读数校验，
    低于上次读数或置信度不足的结果不会写入；没拍到的表会沿用上次读数，并在回复里说明。"""
    account_id = _account_id()
    group_id = _group_id()
    _check_scope(scope)
    _check_readings(electricity_reading, cold_water_reading, hot_water_reading)

    if action == "scan_meter":
        return await _handle_rental_scan(
            account_id=account_id,
            group_id=group_id,
            reading_date=reading_date,
            attachment_ids=attachment_ids,
            notes=notes,
            scope=scope,
            shared_with=shared_with,
            save_scanned=True if save_scanned is None else bool(save_scanned),
        )

    if action == "add_reading":
        if not reading_date or electricity_reading is None or cold_water_reading is None or hot_water_reading is None:
            return "❌ add_reading 操作需要 reading_date、electricity_reading、cold_water_reading、hot_water_reading 参数"
        async with async_session_factory() as session:
            target_date = _parse_date(reading_date, "抄表日期")

            # 检查同一天是否已有记录
            existing = await session.execute(
                select(MeterReading).where(
                    MeterReading.created_by == account_id,
                    MeterReading.reading_date == target_date,
                )
            )
            if existing.scalar_one_or_none():
                return f"⚠️ {reading_date} 已有抄表记录，请使用更新功能或选择其他日期"

            shared_with_json = await _resolve_shared_with(session, shared_with, scope, group_id)
            reading = MeterReading(
                reading_date=target_date,
                electricity_reading=electricity_reading,
                cold_water_reading=cold_water_reading,
                hot_water_reading=hot_water_reading,
                notes=notes,
                scope=scope if scope is not None else "shared",
                shared_with=shared_with_json,
                created_by=account_id,
                group_id=group_id if (scope in (None, "shared") and not shared_with_json) else None,
            )
            session.add(reading)
            await session.flush()
            await notification_service.notify_new_share(
                session, reading, actor_id=account_id, domain="rental"
            )
            await session.commit()
            await session.refresh(reading)
            return (
                f"✅ 已记录 {reading_date} 抄表数据 [{reading.id}]：\n"
                f"  电表: {electricity_reading} 度\n"
                f"  凉水: {cold_water_reading} 吨\n"
                f"  热水: {hot_water_reading} 吨"
            )

    if action == "list_readings":
        async with async_session_factory() as session:
            # 可见：自己创建的 + 组内共享 + 指定共享给自己的
            query = select(MeterReading).where(
                build_access_filter(MeterReading, account_id, group_id)
            )

            if start_date:
                start = _parse_date(start_date, "开始日期")
            else:
                start = _today_shanghai() - timedelta(days=30)

            if end_date:
                end = _parse_date(end_date, "结束日期")
            else:
                end = _today_shanghai()

            if start > end:
                raise ValueError("开始日期不能晚于结束日期")

            query = query.where(MeterReading.reading_date >= start, MeterReading.reading_date <= end)
            query = query.order_by(MeterReading.reading_date.desc()).limit(
                _normalize_limit(limit, 30, 500)
            )

            result = await session.execute(query)
            readings = result.scalars().all()

            if not readings:
                return "🔌💧 暂无抄表记录"

            lines = [f"🔌💧 抄表记录 ({start} ~ {end})："]
            for r in readings:
                date_str = r.reading_date.strftime("%m-%d")
                note = f" — {r.notes}" if r.notes else ""
                lines.append(
                    f"  • [{r.id}] {date_str} 电:{r.electricity_reading}度 "
                    f"凉水:{r.cold_water_reading}吨 热水:{r.hot_water_reading}吨{note}"
                )
            return "\n".join(lines)

    if action == "summary":
        from ..config import get_settings

        if year is not None and (year < 2000 or year > 2100):
            raise ValueError("年份必须在 2000-2100 之间")
        async with async_session_factory() as session:
            settings = get_settings()
            target_year = year or _today_shanghai().year

            query_start = date(target_year - 1, 12, 1)
            query_end = date(target_year, 12, 31)

            # 可见：自己创建的 + 组内共享 + 指定共享给自己的
            query = select(MeterReading).where(
                build_access_filter(MeterReading, account_id, group_id)
            )

            query = query.where(
                MeterReading.reading_date >= query_start,
                MeterReading.reading_date <= query_end,
            ).order_by(MeterReading.reading_date)

            result = await session.execute(query)
            all_readings = list(result.scalars().all())

            if not all_readings:
                return "🔌💧 暂无抄表数据，无法生成汇总"

            prices = {
                "electricity_price": settings.ELECTRICITY_PRICE,
                "cold_water_price": settings.COLD_WATER_PRICE,
                "hot_water_price": settings.HOT_WATER_PRICE,
            }

            months_data, statistics, estimated_month = compute_monthly_breakdown(
                all_readings, target_year, prices,
            )

            if not months_data:
                return f"🔌💧 {target_year}年 暂无足够数据生成月度汇总（需要至少2条抄表记录）"

            lines = [f"🔌💧 {target_year}年 水电月度汇总（日均速率分配法）：", ""]

            total_elec_cost = 0.0
            total_cold_cost = 0.0
            total_hot_cost = 0.0

            for m in months_data:
                total_elec_cost += m["electricity_cost"]
                total_cold_cost += m["cold_water_cost"]
                total_hot_cost += m["hot_water_cost"]

                est_mark = " 📊" if m["is_estimated"] else ""
                days_info = f" {m['days_covered']}/{m['days_in_month']}天"
                lines.append(
                    f"  {m['month']}月{est_mark}: "
                    f"电 {m['electricity_usage']}度({m['electricity_cost']:.1f}元) | "
                    f"凉水 {m['cold_water_usage']}吨({m['cold_water_cost']:.1f}元) | "
                    f"热水 {m['hot_water_usage']}吨({m['hot_water_cost']:.1f}元) | "
                    f"合计 {m['total_cost']:.1f}元 | {days_info}"
                )

            grand_total = total_elec_cost + total_cold_cost + total_hot_cost
            lines.append("")
            lines.append(
                f"💰 {target_year}年总计: 电费{total_elec_cost:.1f}元 "
                f"+ 凉水{total_cold_cost:.1f}元 "
                f"+ 热水{total_hot_cost:.1f}元 "
                f"= {grand_total:.1f}元"
            )

            lines.append("")
            lines.append(
                f"📊 月均（{statistics['total_months']}个月）: "
                f"电 {statistics['avg_electricity_usage']}度 "
                f"凉水 {statistics['avg_cold_water_usage']}吨 "
                f"热水 {statistics['avg_hot_water_usage']}吨 "
                f"¥{statistics['avg_total_cost']:.1f}"
            )
            lines.append(
                f"💡 单价：电 {prices['electricity_price']} 元/度 · "
                f"凉水 {prices['cold_water_price']} 元/吨 · "
                f"热水 {prices['hot_water_price']} 元/吨"
            )

            if estimated_month:
                lines.append(f"")
                lines.append(f"⚠️ {estimated_month}")

            return "\n".join(lines)

    if action == "update_reading":
        if reading_id is None:
            return "❌ update_reading 操作需要 reading_id 参数"
        async with async_session_factory() as session:
            reading = await session.get(MeterReading, reading_id)
            if not reading:
                return f"❌ 未找到抄表记录 ID: {reading_id}"

            if not _can_modify(reading, account_id):
                return "❌ 无权修改此抄表记录"

            before_share = notification_service.share_snapshot(reading)

            if reading_date is not None:
                new_date = _parse_date(reading_date, "抄表日期")
                existing = await session.execute(
                    select(MeterReading).where(
                        MeterReading.created_by == reading.created_by,
                        MeterReading.reading_date == new_date,
                        MeterReading.id != reading_id,
                    )
                )
                if existing.scalar_one_or_none():
                    return f"❌ 日期 {reading_date} 已有抄表记录，请先删除或修改那一条"
                reading.reading_date = new_date
            if electricity_reading is not None:
                reading.electricity_reading = electricity_reading
            if cold_water_reading is not None:
                reading.cold_water_reading = cold_water_reading
            if hot_water_reading is not None:
                reading.hot_water_reading = hot_water_reading
            if notes is not None:
                reading.notes = notes
            await _apply_sharing_update(
                session, reading, scope, shared_with, group_id, account_id
            )

            reading.updated_at = datetime.now(timezone.utc)
            await notification_service.notify_new_share(
                session, reading, actor_id=account_id, domain="rental", before=before_share
            )
            await session.commit()
            return f"✅ 已更新 {reading.reading_date} 的抄表记录"

    if action == "delete_reading":
        if reading_id is None:
            return "❌ delete_reading 操作需要 reading_id 参数"
        async with async_session_factory() as session:
            reading = await session.get(MeterReading, reading_id)
            if not reading:
                return f"❌ 未找到抄表记录 ID: {reading_id}"

            if not _can_modify(reading, account_id):
                return "❌ 无权删除此抄表记录"

            date_str = reading.reading_date
            await session.delete(reading)
            await session.commit()
            return f"✅ 已删除 {date_str} 的抄表记录"

    if action == "get_config":
        from ..config import get_settings

        settings = get_settings()
        return (
            "💡 当前水电单价：\n"
            f"  电：{settings.ELECTRICITY_PRICE} 元/度\n"
            f"  凉水：{settings.COLD_WATER_PRICE} 元/吨\n"
            f"  热水：{settings.HOT_WATER_PRICE} 元/吨"
        )

    if action == "update_config":
        if not current_is_admin.get():
            return "❌ 仅管理员可修改水电单价配置"
        if (
            electricity_price is None
            and cold_water_price is None
            and hot_water_price is None
        ):
            return "❌ 请提供 electricity_price / cold_water_price / hot_water_price 至少一项"
        for label, value in (
            ("电价", electricity_price),
            ("凉水价", cold_water_price),
            ("热水价", hot_water_price),
        ):
            if value is not None and value < 0:
                raise ValueError(f"{label}不能为负数")

        from ..config import get_settings

        settings = get_settings()
        if electricity_price is not None:
            settings.ELECTRICITY_PRICE = electricity_price
        if cold_water_price is not None:
            settings.COLD_WATER_PRICE = cold_water_price
        if hot_water_price is not None:
            settings.HOT_WATER_PRICE = hot_water_price
        return (
            "✅ 已更新水电单价（仅当前进程生效，重启后恢复 .env 配置）：\n"
            f"  电：{settings.ELECTRICITY_PRICE} 元/度\n"
            f"  凉水：{settings.COLD_WATER_PRICE} 元/吨\n"
            f"  热水：{settings.HOT_WATER_PRICE} 元/吨"
        )

    return f"❌ 未知操作: {action}，可选: scan_meter/add_reading/list_readings/summary/update_reading/delete_reading/get_config/update_config"


# ==================== 购物清单 ====================

class ShoppingToolInput(BaseModel):
    """购物清单参数。action: scan 拍照录入 / add 添加 / list 查询 / update 编辑 / toggle 切换购买状态 / delete 删除"""
    action: Literal["scan", "add", "list", "update", "toggle", "delete"] = Field(description="操作类型")
    attachment_ids: Optional[str] = Field(None, description="照片附件 id，逗号分隔（scan 用；不传则使用本条消息上传的所有图片）")
    item_id: Optional[int] = Field(None, description="清单项ID（update/toggle/delete 时必填）")
    name: Optional[str] = Field(None, description="物品名称（add 时必填）")
    notes: Optional[str] = Field(None, description="备注（可选；数量/规格也写这里，如'3个'、'500g'）")
    category: Optional[str] = Field(None, description="分类（online: 网购, offline: 线下，默认offline）")
    purchased: Optional[bool] = Field(None, description="购买状态：list 时筛选已购买/未购买；update 时可直接设置为 true/false")
    show_all: Optional[bool] = Field(None, description="list 时是否同时返回已购买和未购买的项目（默认False）")
    scope: Optional[str] = Field(None, description="可见范围（personal: 仅自己可见, shared: 共享，默认shared）")
    shared_with: Optional[str] = Field(None, description="指定共享成员，账号ID或昵称，逗号分隔（可选，仅scope=shared时生效）")


@tool("shopping_tool", args_schema=ShoppingToolInput)
@_guard_tool
async def shopping_tool(
    action: str,
    attachment_ids: Optional[str] = None,
    item_id: Optional[int] = None,
    name: Optional[str] = None,
    notes: Optional[str] = None,
    category: Optional[str] = None,
    purchased: Optional[bool] = None,
    show_all: Optional[bool] = None,
    scope: Optional[str] = None,
    shared_with: Optional[str] = None,
) -> str:
    """购物清单管理。action 可选值：scan（从购物清单/商品包装/购物车截图识别并添加）/ add（添加，如用户说"要买XX"时）/ list（查询）/ update（编辑）/ toggle（切换购买状态，如"买了XX"时）/ delete（删除）。"""
    account_id = _account_id()
    group_id = _group_id()
    _check_choice(category, ("online", "offline"), "分类")
    _check_scope(scope)

    if action == "scan":
        records, warnings, error = await _scan_domain_photos(
            account_id,
            attachment_ids,
            schema=photo_scan_service.SHOPPING_PHOTO_SCHEMA,
            rules=photo_scan_service.SHOPPING_PHOTO_RULES,
            records_key="items",
        )
        if error:
            return f"❌ {error}"
        if not records:
            return "\n".join(["📷 没有识别到购物清单内容。", *warnings])

        added: list[str] = []
        skipped = 0
        created_items: list[ShoppingItem] = []
        async with async_session_factory() as session:
            existing_result = await session.execute(
                select(ShoppingItem.name).where(
                    ShoppingItem.purchased == False,
                    build_access_filter(ShoppingItem, account_id, group_id),
                )
            )
            existing_names = {
                (name or "").strip().lower()
                for name in existing_result.scalars().all()
            }
            shared_with_json = await _resolve_shared_with(
                session, shared_with, scope, group_id
            )
            for rec in records:
                item_name = _photo_text(rec.get("name"))
                if not item_name:
                    skipped += 1
                    continue
                key = item_name.strip().lower()
                if key in existing_names:
                    warnings.append(
                        f"⚠️ 购物清单「{item_name}」已存在，已跳过"
                    )
                    skipped += 1
                    continue

                item_category = (_photo_text(rec.get("category")) or "").lower()
                if item_category not in ("online", "offline"):
                    item_category = "offline"
                item = ShoppingItem(
                    name=item_name[:200],
                    notes=_photo_text(rec.get("notes")),
                    category=item_category,
                    scope=scope if scope is not None else "shared",
                    shared_with=shared_with_json,
                    created_by=account_id,
                    group_id=(
                        group_id
                        if (scope in (None, "shared") and not shared_with_json)
                        else None
                    ),
                )
                session.add(item)
                await session.flush()
                created_items.append(item)
                existing_names.add(key)
                cat_emoji = "🛒" if item.category == "online" else "🏪"
                note = f"（{item.notes}）" if item.notes else ""
                added.append(f"  {cat_emoji} [{item.id}] {item.name}{note}")
            await notification_service.notify_new_shares(
                session, created_items, actor_id=account_id, domain="shopping"
            )
            await session.commit()

        if not added:
            return "\n".join(["📷 没有识别到可添加的购物清单项。", *warnings])

        lines = [f"📷 已从照片添加 {len(added)} 项购物清单：", *added, *warnings]
        if skipped:
            lines.append(f"另有 {skipped} 条重复或信息不完整，已跳过。")
        return "\n".join(lines)

    if action == "add":
        if not name:
            return "❌ add 操作需要 name 参数"
        async with async_session_factory() as session:
            shared_with_json = await _resolve_shared_with(session, shared_with, scope, group_id)
            item = ShoppingItem(
                name=name,
                notes=notes,
                category=category if category is not None else "offline",
                scope=scope if scope is not None else "shared",
                shared_with=shared_with_json,
                created_by=account_id,
                group_id=group_id if (scope in (None, "shared") and not shared_with_json) else None,
            )
            session.add(item)
            await session.flush()
            await notification_service.notify_new_share(
                session, item, actor_id=account_id, domain="shopping"
            )
            await session.commit()

            cat_emoji = "🛒" if item.category == "online" else "🏪"
            return f"{cat_emoji} 已添加购物清单「{name}」{'(' + notes + ')' if notes else ''}"

    if action == "list":
        show_purchased = bool(purchased)
        async with async_session_factory() as session:
            # 可见：自己创建的 + 组内共享 + 指定共享给自己的
            query = select(ShoppingItem).where(
                build_access_filter(ShoppingItem, account_id, group_id)
            )

            if category:
                query = query.where(ShoppingItem.category == category)

            if not show_all:
                query = query.where(ShoppingItem.purchased == show_purchased)
            query = query.order_by(ShoppingItem.created_at.desc())
            result = await session.execute(query)
            items = result.scalars().all()

            if not items:
                if show_all:
                    return "🛍️ 购物清单为空"
                return "🛍️ 购物清单为空" if not show_purchased else "✅ 暂无已购买项目"

            if show_all:
                label = "🛍️ 购物清单（全部）"
            elif show_purchased:
                label = "✅ 已购买"
            else:
                label = "🛍️ 购物清单"
            lines = [f"{label}："]
            for item in items:
                cat = "🛒" if item.category == "online" else "🏪"
                note = f" — {item.notes}" if item.notes else ""
                status = "✅" if item.purchased else ""
                lines.append(f"  {cat} {status} [{item.id}] {item.name}{note}")
            return "\n".join(lines)

    if action == "update":
        if item_id is None:
            return "❌ update 操作需要 item_id 参数"
        async with async_session_factory() as session:
            item = await session.get(ShoppingItem, item_id)
            if not item:
                return f"❌ 未找到购物清单项 ID: {item_id}"

            if not _can_modify(item, account_id):
                return "❌ 无权修改此购物清单项"

            before_share = notification_service.share_snapshot(item)

            if name is not None:
                item.name = name
            if notes is not None:
                item.notes = notes
            if category is not None:
                item.category = category
            if purchased is not None:
                item.purchased = purchased
            await _apply_sharing_update(
                session, item, scope, shared_with, group_id, account_id
            )

            item.updated_at = datetime.now(timezone.utc)
            await notification_service.notify_new_share(
                session, item, actor_id=account_id, domain="shopping", before=before_share
            )
            await session.commit()
            return f"✅ 已更新购物清单「{item.name}」"

    if action == "toggle":
        if item_id is None:
            return "❌ toggle 操作需要 item_id 参数"
        async with async_session_factory() as session:
            item = await session.get(ShoppingItem, item_id)
            if not item:
                return f"❌ 未找到购物清单项 ID: {item_id}"

            # 创建者、管理员，或共享成员（组内/指定）可标记购买
            if not _can_act(item, account_id, group_id):
                return "❌ 无权操作此购物清单项"

            item.purchased = not item.purchased
            item.updated_at = datetime.now(timezone.utc)
            await session.commit()

            status = "已购买 ✅" if item.purchased else "未购买 🔙"
            return f"🛍️「{item.name}」→ {status}"

    if action == "delete":
        if item_id is None:
            return "❌ delete 操作需要 item_id 参数"
        async with async_session_factory() as session:
            item = await session.get(ShoppingItem, item_id)
            if not item:
                return f"❌ 未找到购物清单项 ID: {item_id}"

            if not _can_modify(item, account_id):
                return "❌ 无权删除此购物清单项"

            name = item.name
            await session.delete(item)
            await session.commit()
            return f"🗑️ 已删除购物清单「{name}」"

    return f"❌ 未知操作: {action}，可选: add/list/update/toggle/delete"


# ==================== 家庭小馆 ====================

class OrderItemArg(BaseModel):
    """点单中的一道菜"""
    dish_id: Optional[int] = Field(None, description="菜单库里的菜品ID（推荐，来自 list_dishes）")
    dish_name: Optional[str] = Field(None, description="菜名；菜单库里没有的菜也可以直接写，会作为自定义菜加入菜单")
    quantity: int = Field(1, description="数量，1-99")
    notes: Optional[str] = Field(None, description="口味备注，如少辣、不要香菜")


class MenuToolInput(BaseModel):
    """家庭小馆（点菜）参数。action: scan 拍照录入菜品 / add_dish 添加菜品 / list_dishes 菜单库 / recommend 今天吃什么推荐 / update_dish 修改菜品 / delete_dish 删除菜品 / create_order 点菜生成菜单 / list_orders 菜单记录 / get_order 菜单详情 / delete_order 删除菜单 / add_order_items 加菜 / update_order_item 改菜 / remove_order_item 去菜 / update_order 改菜单 / generate_shopping_list 生成购物清单"""
    action: Literal[
        "scan",
        "add_dish",
        "list_dishes",
        "recommend",
        "update_dish",
        "delete_dish",
        "create_order",
        "list_orders",
        "get_order",
        "delete_order",
        "add_order_items",
        "update_order_item",
        "remove_order_item",
        "update_order",
        "generate_shopping_list",
    ] = Field(description="操作类型")
    attachment_ids: Optional[str] = Field(None, description="照片附件 id，逗号分隔（scan 用；不传则使用本条消息上传的所有图片）")
    dish_id: Optional[int] = Field(None, description="菜品ID（update_dish/delete_dish 时必填）")
    order_id: Optional[int] = Field(None, description="菜单ID（get_order/delete_order/add_order_items/update_order_item/remove_order_item/update_order/generate_shopping_list 时必填）")
    item_id: Optional[int] = Field(None, description="菜单中某道菜的ID（update_order_item/remove_order_item 时必填，可从 get_order 获取）")
    quantity: Optional[int] = Field(None, description="数量（update_order_item 用，1-99）")
    name: Optional[str] = Field(None, description="菜名（add_dish 时必填；update_dish 时可选；scan 时如果主人已经说了菜名，必须传入——照片只作为菜品图片，不传会因认不出菜名被跳过）")
    category: Optional[str] = Field(None, description="分类（meat 荤菜 / veg 素菜 / soup 汤羹 / cold 凉菜 / staple 主食 / dessert 甜点 / drink 饮品 / other 其他）")
    keyword: Optional[str] = Field(None, description="搜索关键词，匹配菜名/介绍/标签（list_dishes 用，可选）")
    description: Optional[str] = Field(None, description="菜品介绍（可选）")
    image_url: Optional[str] = Field(None, description="菜品图片地址（可选，通常由前端上传）")
    ingredients: Optional[str] = Field(None, description="食材/材料，格式：名称:数量，多项用逗号分隔，如：番茄:3个,鸡蛋:4个（可选）")
    tags: Optional[str] = Field(None, description="标签，逗号分隔，如：下饭,微辣（可选）")
    available: Optional[bool] = Field(None, description="是否可点（true 上架 / false 下架）")
    title: Optional[str] = Field(None, description="菜单标题（create_order/update_order 用，默认“M月D日 点菜”）")
    notes: Optional[str] = Field(None, description="菜单整体备注、口味要求（可选）")
    items: Optional[list[OrderItemArg]] = Field(None, description="要点的菜列表（create_order/add_order_items 时必填）。每项可用 dish_id 或 dish_name，quantity 默认1，notes 可选")
    scope: Optional[str] = Field(None, description="菜单可见范围（personal: 仅自己可见, shared: 共享，默认shared）；菜品始终在家庭组内共享，不受此参数影响")
    shared_with: Optional[str] = Field(None, description="菜单的指定共享成员，账号ID或昵称，逗号分隔（可选，仅菜单 scope=shared 时生效）")
    count: Optional[int] = Field(None, description="推荐菜品数量（recommend 用，默认3，范围1-6）")
    attempt: Optional[int] = Field(None, description="换一批时递增的尝试序号（recommend 用，默认0）")
    exclude_ids: Optional[str] = Field(None, description="尽量避开的菜品ID，逗号分隔（recommend 换一批时传上一批的菜品ID）")


def _to_shanghai(value: Optional[datetime]) -> Optional[datetime]:
    """把数据库里的 UTC 时间转成上海时间"""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(SHANGHAI_TZ)


async def _nickname_map(session: AsyncSession, ids: set[str]) -> dict[str, str]:
    """批量查询账号昵称"""
    int_ids = sorted({int(value) for value in ids if str(value).isdigit()})
    if not int_ids:
        return {}
    result = await session.execute(select(Account).where(Account.id.in_(int_ids)))
    return {str(account.id): account.nickname for account in result.scalars().all()}


def _format_order_lines(
    items: list[DishOrderItem], names: Optional[dict[str, str]] = None
) -> list[str]:
    """把菜单项格式化为多行文本"""
    lines: list[str] = []
    for item in items:
        line = f"  • [{item.id}] {item.dish_name} ×{item.quantity}"
        if item.notes:
            line += f"（{item.notes}）"
        if names and item.created_by in names:
            line += f" — {names[item.created_by]}"
        lines.append(line)
    return lines


def _ingredients_brief(raw: Optional[str], limit: int = 4) -> str:
    """菜单库列表里的食材简述"""
    ingredients = menu_service.ingredients_from_json(raw)
    if not ingredients:
        return ""
    parts = []
    for ingredient in ingredients[:limit]:
        amount = f" {ingredient['amount']}" if ingredient.get("amount") else ""
        parts.append(f"{ingredient['name']}{amount}")
    if len(ingredients) > limit:
        parts.append("等")
    return "、".join(parts)


@tool("menu_tool", args_schema=MenuToolInput)
@_guard_tool
async def menu_tool(
    action: str,
    attachment_ids: Optional[str] = None,
    dish_id: Optional[int] = None,
    order_id: Optional[int] = None,
    item_id: Optional[int] = None,
    quantity: Optional[int] = None,
    name: Optional[str] = None,
    category: Optional[str] = None,
    keyword: Optional[str] = None,
    description: Optional[str] = None,
    image_url: Optional[str] = None,
    ingredients: Optional[str] = None,
    tags: Optional[str] = None,
    available: Optional[bool] = None,
    title: Optional[str] = None,
    notes: Optional[str] = None,
    items: Optional[list] = None,
    scope: Optional[str] = None,
    shared_with: Optional[str] = None,
    count: Optional[int] = None,
    attempt: Optional[int] = None,
    exclude_ids: Optional[str] = None,
) -> str:
    """家庭小馆：管理菜单库和点单生成菜单。action 可选值：
    scan（上传菜品照片/菜谱照片，识别并加入家庭菜单库，照片会作为菜品图片。主人已经说了菜名时，把菜名传给 name——照片只作配图，不要因为认不出菜名就跳过）
    add_dish（上传菜品到家庭菜单库，需 name，可带 category/description/ingredients/tags；同组任何人都能管理菜品）
    list_dishes（查看家庭菜单库里有什么菜）
    recommend（今天吃什么：按荤素汤搭配推荐几道菜，自动避开最近点过的菜；不直接下单，主人确认后再用 create_order 点菜）
    update_dish / delete_dish（修改/删除菜单库里的菜，需 dish_id；同组任何人都可以操作）
    create_order（点菜并生成菜单，需 items；如用户说“点个番茄炒蛋和米饭”）
    list_orders（查看最近生成的菜单）
    get_order（查看某个菜单的详情，需 order_id）
    delete_order（删除整张菜单，需 order_id；仅创建者或管理员）
    add_order_items（往菜单里继续加菜，需 order_id + items）
    update_order_item（改某道菜的数量/口味备注，需 order_id + item_id）
    remove_order_item（从菜单里去掉某道菜，需 order_id + item_id）
    update_order（改菜单标题/备注/共享范围）
    generate_shopping_list（把菜单里的食材加入购物清单，需 order_id）
    """
    account_id = _account_id()
    group_id = _group_id()
    _check_scope(scope)
    if action in ("scan", "add_dish", "update_dish") and (
        scope == "personal" or shared_with
    ):
        return "❌ 菜品只按家庭组共享，不支持个人或指定共享"

    if action == "scan":
        if group_id is None:
            return "❌ 请先加入家庭组，菜品会共享给全家人"
        # 主人已经说了菜名时，照片只作为菜品图片，不能因为视觉模型认不出菜名就跳过
        user_dish_name = _photo_text(name)
        if user_dish_name:
            user_dish_name = user_dish_name[:100]
        records, warnings, error, images = await _scan_domain_photos_with_images(
            account_id,
            attachment_ids,
            schema=photo_scan_service.DISH_PHOTO_SCHEMA,
            rules=photo_scan_service.DISH_PHOTO_RULES,
            records_key="dish",
        )
        if error:
            return f"❌ {error}"
        if user_dish_name:
            _apply_user_dish_name(records, user_dish_name, images)
        if not records:
            lines = ["📷 没有识别到菜品。", *warnings]
            if not user_dish_name:
                lines.append(
                    "如果主人已经说了菜名，请把菜名作为 name 参数再调用一次 scan。"
                )
            return "\n".join(lines)

        added: list[str] = []
        skipped = 0
        async with async_session_factory() as session:
            existing_result = await session.execute(
                select(Dish.name).where(Dish.group_id == group_id)
            )
            existing_names = {
                (name or "").strip().lower()
                for name in existing_result.scalars().all()
            }
            for rec in records:
                dish_name = _photo_text(rec.get("name"))
                if not dish_name:
                    warnings.append(
                        "⚠️ 有一张照片看不出菜名，已跳过。"
                        "如果主人已经说了菜名，请把菜名作为 name 参数再 scan 一次。"
                    )
                    skipped += 1
                    continue
                if len(dish_name) > 100:
                    warnings.append(f"⚠️ 菜名「{dish_name[:20]}」过长，已跳过")
                    skipped += 1
                    continue
                key = dish_name.strip().lower()
                if key in existing_names:
                    warnings.append(f"⚠️ 菜单库已有「{dish_name}」，已跳过")
                    skipped += 1
                    continue

                dish_category = (
                    _photo_text(rec.get("category")) or "other"
                ).lower()
                try:
                    validate_category(dish_category)
                except ValueError:
                    dish_category = "other"

                description = _photo_text(rec.get("description"))
                if description and len(description) > 1000:
                    description = description[:1000]

                raw_ingredients = rec.get("ingredients")
                raw_tags = rec.get("tags")
                try:
                    parsed_ingredients = parse_ingredients_input(
                        raw_ingredients if isinstance(raw_ingredients, str) else ""
                    )
                except ValueError as exc:
                    warnings.append(f"⚠️ 「{dish_name}」食材信息不完整：{exc}")
                    parsed_ingredients = []
                try:
                    parsed_tags = parse_tags_input(
                        raw_tags if isinstance(raw_tags, str) else ""
                    )
                except ValueError as exc:
                    warnings.append(f"⚠️ 「{dish_name}」标签信息不完整：{exc}")
                    parsed_tags = []
                try:
                    dish_image = validate_image_url(
                        _photo_text(rec.get("_url"))
                    )
                except ValueError:
                    dish_image = None

                dish = Dish(
                    name=dish_name,
                    category=dish_category,
                    description=description,
                    image_url=dish_image,
                    ingredients=ingredients_to_json(parsed_ingredients),
                    tags=tags_to_json(parsed_tags),
                    available=True,
                    created_by=account_id,
                    group_id=group_id,
                )
                session.add(dish)
                await session.flush()
                existing_names.add(key)
                category_label = CATEGORY_LABELS.get(
                    dish_category, dish_category
                )
                added.append(f"  🍳 [{dish.id}] {dish_name}（{category_label}）")
            await session.commit()

        if not added:
            return "\n".join(["📷 没有识别到可加入菜单库的菜品。", *warnings])

        lines = [
            f"📷 已从照片加入菜单库 {len(added)} 道菜（照片已作为菜品图片）：",
            *added,
            *warnings,
        ]
        if skipped:
            lines.append(f"另有 {skipped} 条不完整或重复，已跳过。")
        return "\n".join(lines)

    if action == "add_dish":
        if not name or not name.strip():
            return "❌ add_dish 操作需要 name 参数"
        if group_id is None:
            return "❌ 请先加入家庭组，菜品会共享给全家人"
        dish_name = name.strip()
        if len(dish_name) > 100:
            return "❌ 菜名不能超过 100 个字符"
        try:
            dish_category = category or "other"
            validate_category(dish_category)
            dish_description = description.strip() or None if description else None
            if dish_description and len(dish_description) > 1000:
                raise ValueError("菜品介绍不能超过 1000 个字符")
            dish_image = validate_image_url(image_url)
            parsed_ingredients = parse_ingredients_input(ingredients)
            parsed_tags = parse_tags_input(tags)
        except ValueError as exc:
            return f"❌ {exc}"

        async with async_session_factory() as session:
            dish = Dish(
                name=dish_name,
                category=dish_category,
                description=dish_description,
                image_url=dish_image,
                ingredients=ingredients_to_json(parsed_ingredients),
                tags=tags_to_json(parsed_tags),
                available=available if available is not None else True,
                created_by=account_id,
                group_id=group_id,
            )
            session.add(dish)
            await session.commit()
            await session.refresh(dish)
            return f"🍳 已把「{dish.name}」加入菜单库 [{dish.id}]"

    if action == "list_dishes":
        if category is not None:
            try:
                validate_category(category)
            except ValueError as exc:
                return f"❌ {exc}"
        if group_id is None:
            return "📖 你还没有加入家庭组，菜单库需要家庭组才能使用"

        async with async_session_factory() as session:
            query = select(Dish).where(
                build_group_only_filter(Dish, group_id)
            )
            if category:
                query = query.where(Dish.category == category)
            if available is not None:
                query = query.where(Dish.available == available)
            if keyword and keyword.strip():
                pattern = f"%{keyword.strip()}%"
                query = query.where(or_(
                    Dish.name.like(pattern),
                    Dish.description.like(pattern),
                    Dish.tags.like(pattern),
                ))
            result = await session.execute(query.order_by(Dish.created_at.desc()).limit(200))
            dishes = menu_service.sort_dishes(list(result.scalars().all()))

            if not dishes:
                return "📖 菜单库还是空的，先上传几道菜吧（add_dish）"

            lines = [f"📖 菜单库（共 {len(dishes)} 道）："]
            current_category: Optional[str] = None
            for dish in dishes:
                if dish.category != current_category:
                    current_category = dish.category
                    lines.append(f"【{CATEGORY_LABELS.get(dish.category, dish.category)}】")
                line = f"  [{dish.id}] {dish.name}"
                if not dish.available:
                    line += "（已下架）"
                if dish.description:
                    text = dish.description.strip().replace("\n", " ")
                    if len(text) > 60:
                        text = text[:60] + "…"
                    line += f" — {text}"
                brief = _ingredients_brief(dish.ingredients)
                if brief:
                    line += f" · 材料：{brief}"
                dish_tags = menu_service.tags_from_json(dish.tags)
                if dish_tags:
                    line += f" · {'/'.join(dish_tags)}"
                lines.append(line)
            return "\n".join(lines)

    if action == "recommend":
        if group_id is None:
            return "❌ 请先加入家庭组，菜品会共享给全家人"
        excluded: set[int] = set()
        if exclude_ids:
            for piece in str(exclude_ids).split(","):
                piece = piece.strip()
                if not piece:
                    continue
                try:
                    excluded.add(int(piece))
                except ValueError:
                    return "❌ exclude_ids 必须是逗号分隔的菜品ID"

        async with async_session_factory() as session:
            result = await menu_service.recommend_dishes(
                session,
                account_id,
                group_id,
                count=count if count is not None else menu_service.RECOMMEND_DEFAULT_COUNT,
                attempt=attempt if attempt is not None else 0,
                exclude_ids=excluded,
            )

        if not result["items"]:
            return f"🍽️ {result.get('message') or '暂时没有可推荐的菜'}"

        lines = [f"🍽️ 今天吃什么（推荐 {result['count']} 道）："]
        for entry in result["items"]:
            dish = entry["dish"]
            lines.append(
                f"  [{dish.id}] {dish.name}（{entry['slot_label']}）— {entry['reason']}"
            )
        if result.get("message"):
            lines.append(f"提示：{result['message']}")
        lines.append(
            "喜欢的话可以直接用 create_order 按这些菜品ID 点菜；"
            "想换一批就把 attempt 加 1，并把这一批的菜品ID 放进 exclude_ids。"
        )
        return "\n".join(lines)

    if action == "update_dish":
        if dish_id is None:
            return "❌ update_dish 操作需要 dish_id 参数"
        try:
            new_name = name.strip() if name is not None else None
            if name is not None and not new_name:
                raise ValueError("菜名不能为空")
            if new_name and len(new_name) > 100:
                raise ValueError("菜名不能超过 100 个字符")
            if category is not None:
                validate_category(category)
            new_description = description.strip() or None if description is not None else None
            if new_description and len(new_description) > 1000:
                raise ValueError("菜品介绍不能超过 1000 个字符")
            new_image = validate_image_url(image_url) if image_url is not None else None
            new_ingredients = parse_ingredients_input(ingredients) if ingredients is not None else None
            new_tags = parse_tags_input(tags) if tags is not None else None
        except ValueError as exc:
            return f"❌ {exc}"

        async with async_session_factory() as session:
            dish = await session.get(Dish, dish_id)
            if not dish:
                return f"❌ 未找到菜品 ID: {dish_id}"
            if not _can_manage_dish(dish):
                return "❌ 无权修改此菜品"

            if name is not None:
                dish.name = new_name
            if category is not None:
                dish.category = category
            if description is not None:
                dish.description = new_description
            if image_url is not None:
                dish.image_url = new_image
            if ingredients is not None:
                dish.ingredients = ingredients_to_json(new_ingredients)
            if tags is not None:
                dish.tags = tags_to_json(new_tags)
            if available is not None:
                dish.available = available

            dish.updated_at = datetime.now(timezone.utc)
            await session.commit()
            return f"✅ 已更新菜品「{dish.name}」"

    if action == "delete_dish":
        if dish_id is None:
            return "❌ delete_dish 操作需要 dish_id 参数"
        async with async_session_factory() as session:
            dish = await session.get(Dish, dish_id)
            if not dish:
                return f"❌ 未找到菜品 ID: {dish_id}"
            if not _can_manage_dish(dish):
                return "❌ 无权删除此菜品"

            dish_name = dish.name
            # 历史菜单保留快照，仅解除对已删除菜品的引用
            await session.execute(
                update(DishOrderItem)
                .where(DishOrderItem.dish_id == dish_id)
                .values(dish_id=None)
            )
            await session.delete(dish)
            await session.commit()
            return f"🗑️ 已从菜单库删除「{dish_name}」（已生成的菜单不受影响）"

    if action == "create_order":
        if not items:
            return "❌ create_order 操作需要 items 参数（要点的菜）"

        async with async_session_factory() as session:
            shared_with_json = await _resolve_shared_with(session, shared_with, scope, group_id)
            try:
                order, order_items = await menu_service.create_order(
                    session,
                    account_id,
                    group_id,
                    title,
                    notes,
                    items,
                    scope=scope or "shared",
                    shared_with_json=shared_with_json,
                )
            except menu_service.MenuServiceError as exc:
                return f"❌ {exc.message}"

            lines = [f"🍽️ 已生成菜单「{order.title}」[{order.id}]"]
            lines.extend(_format_order_lines(order_items))
            lines.append(f"共 {len(order_items)} 道菜。想继续加菜可以说“再加个XX”。")
            return "\n".join(lines)

    if action == "list_orders":
        async with async_session_factory() as session:
            query = (
                select(DishOrder)
                .where(build_access_filter(DishOrder, account_id, group_id))
                .order_by(DishOrder.created_at.desc(), DishOrder.id.desc())
                .limit(10)
            )
            result = await session.execute(query)
            orders = list(result.scalars().all())
            if not orders:
                return "📋 还没有生成过菜单，点几道菜试试吧"

            items_by_order = await menu_service.fetch_items_by_order_ids(
                session, [order.id for order in orders]
            )
            lines = ["📋 最近的菜单："]
            for order in orders:
                order_items = items_by_order.get(order.id, [])
                created = _to_shanghai(order.created_at)
                created_label = created.strftime("%m-%d %H:%M") if created else ""
                lines.append(
                    f"  [{order.id}] {order.title} · "
                    f"{len(order_items)} 道菜 · {created_label}"
                )
                if order_items:
                    preview = "、".join(
                        f"{item.dish_name}×{item.quantity}" for item in order_items[:5]
                    )
                    if len(order_items) > 5:
                        preview += " 等"
                    lines.append(f"      {preview}")
            return "\n".join(lines)

    if action == "get_order":
        if order_id is None:
            return "❌ get_order 操作需要 order_id 参数"
        async with async_session_factory() as session:
            order = await session.get(DishOrder, order_id)
            if not order:
                return f"❌ 未找到菜单 ID: {order_id}"
            if not can_access_item(order, account_id, group_id):
                return "❌ 无权查看此菜单"

            order_items = await menu_service.fetch_order_items(session, order_id)
            names = await _nickname_map(
                session,
                {order.created_by} | {item.created_by for item in order_items},
            )
            created = _to_shanghai(order.created_at)
            created_label = created.strftime("%m-%d %H:%M") if created else ""
            lines = [
                f"🍽️ 菜单「{order.title}」[{order.id}]",
                f"点单人：{names.get(order.created_by, '未知')} · 生成时间：{created_label}",
            ]
            if order.notes:
                lines.append(f"备注：{order.notes}")
            if not order_items:
                lines.append("（菜单里还没有菜）")
            else:
                lines.extend(_format_order_lines(order_items, names))
            return "\n".join(lines)

    if action == "delete_order":
        if order_id is None:
            return "❌ delete_order 操作需要 order_id 参数"
        async with async_session_factory() as session:
            order = await session.get(DishOrder, order_id)
            if not order:
                return f"❌ 未找到菜单 ID: {order_id}"
            if not _can_modify(order, account_id):
                return "❌ 无权删除此菜单"

            title = order.title
            await session.execute(
                delete(DishOrderItem).where(DishOrderItem.order_id == order_id)
            )
            await session.delete(order)
            await session.commit()
            return f"🗑️ 已删除菜单「{title}」[{order_id}]"

    if action == "add_order_items":
        if order_id is None:
            return "❌ add_order_items 操作需要 order_id 参数"
        if not items:
            return "❌ add_order_items 操作需要 items 参数"

        async with async_session_factory() as session:
            order = await session.get(DishOrder, order_id)
            if not order:
                return f"❌ 未找到菜单 ID: {order_id}"
            if not _can_act(order, account_id, group_id):
                return "❌ 无权操作此菜单"

            existing_items = await menu_service.fetch_order_items(session, order_id)
            try:
                await menu_service.append_order_items(
                    session,
                    order,
                    existing_items,
                    items,
                    account_id,
                    group_id,
                )
            except menu_service.MenuServiceError as exc:
                return f"❌ {exc.message}"

            order_items = await menu_service.fetch_order_items(session, order_id)
            lines = [f"✅ 已加到菜单「{order.title}」："]
            lines.extend(_format_order_lines(order_items))
            return "\n".join(lines)

    if action == "update_order_item":
        if order_id is None or item_id is None:
            return "❌ update_order_item 操作需要 order_id 和 item_id 参数"
        if quantity is None and notes is None:
            return "❌ 请提供要修改的 quantity 或 notes"

        async with async_session_factory() as session:
            order = await session.get(DishOrder, order_id)
            if not order:
                return f"❌ 未找到菜单 ID: {order_id}"
            if not _can_act(order, account_id, group_id):
                return "❌ 无权操作此菜单"

            order_item = await session.get(DishOrderItem, item_id)
            if not order_item or order_item.order_id != order_id:
                return "❌ 这道菜不在该菜单中"
            if not (_can_modify(order, account_id) or order_item.created_by == account_id):
                return "❌ 无权修改这道菜"

            if quantity is not None:
                if quantity < 1 or quantity > menu_service.MAX_ITEM_QUANTITY:
                    return f"❌ 数量必须在 1 ~ {menu_service.MAX_ITEM_QUANTITY} 之间"
                order_item.quantity = quantity
            if notes is not None:
                cleaned_notes = notes.strip()
                if len(cleaned_notes) > 500:
                    return "❌ 备注不能超过 500 个字符"
                order_item.notes = cleaned_notes or None

            order.updated_at = datetime.now(timezone.utc)
            await session.commit()
            return (
                f"✅ 已更新「{order_item.dish_name}」：×{order_item.quantity}"
                + (f"（{order_item.notes}）" if order_item.notes else "")
            )

    if action == "remove_order_item":
        if order_id is None or item_id is None:
            return "❌ remove_order_item 操作需要 order_id 和 item_id 参数"
        async with async_session_factory() as session:
            order = await session.get(DishOrder, order_id)
            if not order:
                return f"❌ 未找到菜单 ID: {order_id}"
            if not _can_act(order, account_id, group_id):
                return "❌ 无权操作此菜单"

            order_item = await session.get(DishOrderItem, item_id)
            if not order_item or order_item.order_id != order_id:
                return "❌ 这道菜不在该菜单中"
            if not (_can_modify(order, account_id) or order_item.created_by == account_id):
                return "❌ 无权删除这道菜"

            dish_name = order_item.dish_name
            await session.delete(order_item)
            order.updated_at = datetime.now(timezone.utc)
            await session.commit()
            return f"🗑️ 已从菜单「{order.title}」去掉「{dish_name}」"

    if action == "update_order":
        if order_id is None:
            return "❌ update_order 操作需要 order_id 参数"
        if title is None and notes is None and scope is None and shared_with is None:
            return "❌ 请提供要修改的字段（title/notes/scope/shared_with）"
        try:
            if title is not None:
                if not title.strip():
                    raise ValueError("菜单标题不能为空")
                if len(title.strip()) > 100:
                    raise ValueError("菜单标题不能超过 100 个字符")
            if notes is not None and len(notes) > 500:
                raise ValueError("备注不能超过 500 个字符")
        except ValueError as exc:
            return f"❌ {exc}"

        async with async_session_factory() as session:
            order = await session.get(DishOrder, order_id)
            if not order:
                return f"❌ 未找到菜单 ID: {order_id}"
            if not _can_modify(order, account_id):
                return "❌ 无权修改此菜单"

            before_share = notification_service.share_snapshot(order)

            if title is not None:
                order.title = title.strip()
            if notes is not None:
                order.notes = notes.strip() or None

            if scope is not None or shared_with is not None:
                if scope is not None:
                    effective_scope = scope
                elif shared_with:
                    effective_scope = "shared"
                else:
                    effective_scope = order.scope

                if shared_with is None:
                    effective_shared = shared_with_from_json(order.shared_with)
                else:
                    resolved = await _resolve_shared_with(
                        session, shared_with, effective_scope, group_id
                    )
                    effective_shared = shared_with_from_json(resolved)

                if effective_scope == "personal":
                    order.scope = "personal"
                    order.shared_with = None
                    order.group_id = None
                elif effective_shared:
                    order.scope = "shared"
                    order.shared_with = shared_with_to_json(effective_shared)
                    order.group_id = None
                else:
                    order.scope = "shared"
                    order.shared_with = None
                    order.group_id = await creator_group_id(
                        session, order.created_by, account_id, group_id
                    )

            order.updated_at = datetime.now(timezone.utc)
            await notification_service.notify_new_share(
                session,
                order,
                actor_id=account_id,
                domain="menu_order",
                before=before_share,
            )
            await session.commit()
            return f"✅ 已更新菜单「{order.title}」"

    if action == "generate_shopping_list":
        if order_id is None:
            return "❌ generate_shopping_list 操作需要 order_id 参数"
        async with async_session_factory() as session:
            order = await session.get(DishOrder, order_id)
            if not order:
                return f"❌ 未找到菜单 ID: {order_id}"
            if not _can_act(order, account_id, group_id):
                return "❌ 无权操作此菜单"

            order_items = await menu_service.fetch_order_items(session, order_id)
            result = await menu_service.generate_order_shopping_list(
                session, order, order_items, account_id, group_id
            )

            if result["created"] == 0 and result["skipped_existing"] == 0:
                if result["items_without_ingredients"] > 0:
                    return "🛒 菜单里的菜还没有填写食材，无法生成购物清单"
                return "🛒 菜单里还没有可生成的食材"

            if result["created"] == 0:
                return (
                    "✅ 菜单食材都已在购物清单中"
                    f"（{result['skipped_existing']} 项已存在）"
                )

            parts = [f"🛒 已生成购物清单：新增 {result['created']} 项"]
            if result["skipped_existing"]:
                parts.append(f"跳过 {result['skipped_existing']} 项已存在")
            if result["items_without_ingredients"]:
                parts.append(f"{result['items_without_ingredients']} 道菜未填写食材")
            return "，".join(parts)

    return (
        "❌ 未知操作: "
        f"{action}，可选: add_dish/list_dishes/recommend/update_dish/delete_dish/"
        "create_order/list_orders/get_order/delete_order/add_order_items/update_order_item/"
        "remove_order_item/update_order/generate_shopping_list"
    )


# ==================== 愿望 / 礼物清单 ====================

class WishToolInput(BaseModel):
    """愿望 / 礼物清单参数。action: add 添加 / list 查看 / update 修改 / set_status 更新状态 / delete 删除。默认不共享（仅自己可见），传 shared_with 可指定共享给部分成员。"""
    action: Literal["add", "list", "update", "set_status", "delete"] = Field(description="操作类型")
    wish_id: Optional[int] = Field(None, description="愿望ID（update/set_status/delete 时必填，可从 list 获取）")
    title: Optional[str] = Field(None, description="愿望/礼物名称（add 时必填；update 时可选）")
    description: Optional[str] = Field(None, description="详细描述（可选）")
    url: Optional[str] = Field(None, description="商品链接（可选，http:// 或 https:// 开头）")
    price: Optional[float] = Field(None, description="预算或期望价格（可选）")
    category: Optional[str] = Field(None, description="分类：wish 心愿 / gift 礼物（默认 wish）")
    status: Optional[str] = Field(None, description="状态：wanted 想要 / planned 已准备 / received 已实现（默认 wanted；set_status 时必填）")
    shared_with: Optional[str] = Field(None, description="指定共享成员，账号ID或昵称，逗号分隔（可选；传了即共享给这些人；update 时传空字符串可取消共享）")
    scope: Optional[str] = Field(None, description="可见范围：personal 不共享（默认，仅自己可见）/ shared 指定共享（需同时传 shared_with）")


def _format_wish_shared(item: WishItem) -> str:
    if (item.scope or "personal") != "shared":
        return "不共享"
    ids = shared_with_from_json(item.shared_with)
    return f"仅共享给 {'、'.join(ids)}" if ids else "共享给未指定成员"


@tool("wish_tool", args_schema=WishToolInput)
@_guard_tool
async def wish_tool(
    action: str,
    wish_id: Optional[int] = None,
    title: Optional[str] = None,
    description: Optional[str] = None,
    url: Optional[str] = None,
    price: Optional[float] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    shared_with: Optional[str] = None,
    scope: Optional[str] = None,
) -> str:
    """愿望 / 礼物清单管理。默认不共享（仅自己可见）；传入 shared_with 可指定共享给部分成员（不支持组内共享），scope 传 personal 也可显式不共享。action 可选值：add（添加愿望/礼物，title 必填；默认不共享，传 shared_with 才共享）/ list（查看，可按 category/status 筛选）/ update（修改，可改标题等内容或共享范围）/ set_status（标记状态：wanted 想要 / planned 已准备 / received 已实现）/ delete（删除）。"""
    account_id = _account_id()
    group_id = _group_id()

    try:
        scope_norm = wish_service.validate_scope(scope)
    except wish_service.WishServiceError as exc:
        return f"❌ {exc.message}"

    if action == "add":
        try:
            wish_title = wish_service.validate_title(title)
            wish_description = wish_service.validate_description(description)
            wish_url = wish_service.validate_url(url)
            wish_price = wish_service.validate_price(price)
            wish_category = wish_service.validate_category(category)
            wish_status = wish_service.validate_status(status)
            effective_scope = wish_service.resolve_create_scope(
                scope_norm,
                has_targets=bool((shared_with or "").strip()),
            )
            async with async_session_factory() as session:
                shared_with_json = (
                    await wish_service.resolve_shared_with_string(
                        session,
                        shared_with,
                        creator_id=account_id,
                        creator_group_id=group_id,
                    )
                    if effective_scope == "shared"
                    else None
                )
                wish = WishItem(
                    title=wish_title,
                    description=wish_description,
                    url=wish_url,
                    price=wish_price,
                    category=wish_category,
                    status=wish_status,
                    scope=effective_scope,
                    shared_with=shared_with_json,
                    created_by=account_id,
                    group_id=None,
                )
                session.add(wish)
                await session.flush()
                await notification_service.notify_new_share(
                    session, wish, actor_id=account_id, domain="wish"
                )
                await session.commit()
                await session.refresh(wish)
                return (
                    f"🎁 已添加愿望「{wish.title}」[{wish.id}]"
                    f"（{wish_service.WISH_CATEGORY_LABELS.get(wish.category, wish.category)} · "
                    f"{wish_service.WISH_STATUS_LABELS.get(wish.status, wish.status)}，"
                    f"{_format_wish_shared(wish)}）"
                )
        except wish_service.WishServiceError as exc:
            return f"❌ {exc.message}"

    if action == "list":
        try:
            if status is not None:
                wish_service.validate_status(status)
            if category is not None:
                wish_service.validate_category(category)
        except wish_service.WishServiceError as exc:
            return f"❌ {exc.message}"
        async with async_session_factory() as session:
            query = select(WishItem).where(
                build_access_filter(WishItem, account_id, group_id)
            )
            if status is not None:
                query = query.where(WishItem.status == status)
            if category is not None:
                query = query.where(WishItem.category == category)
            query = query.order_by(WishItem.created_at.desc(), WishItem.id.desc()).limit(100)
            result = await session.execute(query)
            wishes = list(result.scalars().all())
            if not wishes:
                return "🎁 愿望清单还是空的，可以添加一个愿望或礼物"
            lines = [f"🎁 愿望清单（共 {len(wishes)} 条）："]
            for item in wishes:
                category_label = wish_service.WISH_CATEGORY_LABELS.get(
                    item.category, item.category
                )
                status_label = wish_service.WISH_STATUS_LABELS.get(
                    item.status, item.status
                )
                line = (
                    f"  [{item.id}] {item.title}（{category_label} · {status_label}"
                )
                if item.price is not None:
                    line += f" · ¥{item.price:g}"
                line += f" · {_format_wish_shared(item)}）"
                if item.url:
                    line += f" · 链接：{item.url}"
                if item.description:
                    text = item.description.strip().replace("\n", " ")
                    if len(text) > 60:
                        text = text[:60] + "…"
                    line += f" — {text}"
                lines.append(line)
            return "\n".join(lines)

    if action == "update":
        if wish_id is None:
            return "❌ update 操作需要 wish_id 参数"
        if all(
            value is None
            for value in (
                title, description, url, price, category, status, shared_with, scope
            )
        ):
            return "❌ 请提供要修改的内容（title/description/url/price/category/status/shared_with/scope）"
        async with async_session_factory() as session:
            wish = await session.get(WishItem, wish_id)
            if not wish:
                return f"❌ 未找到愿望 ID: {wish_id}"
            if not _can_modify(wish, account_id):
                return "❌ 无权修改此愿望"
            # 共享成员校验以愿望创建者（而非当前操作者）为准，管理员代改时不会拿错家庭组
            owner_id = str(wish.created_by)
            owner_group_id = await creator_group_id(
                session, owner_id, account_id, group_id
            )
            before_share = notification_service.share_snapshot(wish)
            try:
                if title is not None:
                    wish.title = wish_service.validate_title(title)
                if description is not None:
                    wish.description = wish_service.validate_description(description)
                if url is not None:
                    wish.url = wish_service.validate_url(url)
                if price is not None:
                    wish.price = wish_service.validate_price(price)
                if category is not None:
                    wish.category = wish_service.validate_category(category)
                if status is not None:
                    wish.status = wish_service.validate_status(status)
                if scope_norm == "personal":
                    wish.scope = "personal"
                    wish.shared_with = None
                elif scope_norm == "shared":
                    if shared_with is not None:
                        if not shared_with.strip():
                            raise wish_service.WishServiceError(
                                "共享时请至少选择一位共享成员"
                            )
                        wish.shared_with = await wish_service.resolve_shared_with_string(
                            session,
                            shared_with,
                            creator_id=owner_id,
                            creator_group_id=owner_group_id,
                        )
                    elif not shared_with_from_json(wish.shared_with):
                        raise wish_service.WishServiceError(
                            "共享时需要通过 shared_with 指定共享成员"
                        )
                    wish.scope = "shared"
                elif shared_with is not None:
                    if shared_with.strip():
                        wish.shared_with = await wish_service.resolve_shared_with_string(
                            session,
                            shared_with,
                            creator_id=owner_id,
                            creator_group_id=owner_group_id,
                        )
                        wish.scope = "shared"
                    else:
                        # 传空字符串表示取消共享
                        wish.scope = "personal"
                        wish.shared_with = None
            except wish_service.WishServiceError as exc:
                return f"❌ {exc.message}"
            wish.group_id = None
            wish.updated_at = datetime.now(timezone.utc)
            await notification_service.notify_new_share(
                session, wish, actor_id=account_id, domain="wish", before=before_share
            )
            await session.commit()
            return f"✅ 已更新愿望「{wish.title}」（{_format_wish_shared(wish)}）"

    if action == "set_status":
        if wish_id is None or not status:
            return "❌ set_status 操作需要 wish_id 和 status 参数"
        try:
            new_status = wish_service.validate_status(status)
        except wish_service.WishServiceError as exc:
            return f"❌ {exc.message}"
        async with async_session_factory() as session:
            wish = await session.get(WishItem, wish_id)
            if not wish:
                return f"❌ 未找到愿望 ID: {wish_id}"
            if not _can_act(wish, account_id, group_id):
                return "❌ 无权操作此愿望"
            wish.status = new_status
            wish.updated_at = datetime.now(timezone.utc)
            await session.commit()
            return (
                f"🎁「{wish.title}」→ "
                f"{wish_service.WISH_STATUS_LABELS.get(new_status, new_status)}"
            )

    if action == "delete":
        if wish_id is None:
            return "❌ delete 操作需要 wish_id 参数"
        async with async_session_factory() as session:
            wish = await session.get(WishItem, wish_id)
            if not wish:
                return f"❌ 未找到愿望 ID: {wish_id}"
            if not _can_modify(wish, account_id):
                return "❌ 无权删除此愿望"
            wish_title = wish.title
            await session.delete(wish)
            await session.commit()
            return f"🗑️ 已删除愿望「{wish_title}」"

    return f"❌ 未知操作: {action}，可选: add/list/update/set_status/delete"


# ==================== 长期记忆 ====================

class MemoryToolInput(BaseModel):
    """长期记忆参数。action: save 保存 / recall 检索或列出 / update 修改 / delete 删除"""
    action: Literal["save", "recall", "update", "delete"] = Field(description="操作类型")
    content: Optional[str] = Field(None, description="记忆内容，一条简洁的事实，如'主人喜欢喝美式咖啡'（save/update 时使用）")
    category: Optional[str] = Field(None, description="类型：user_fact 用户偏好/事实, important_date 重要日期, decision 决定, habit 习惯（save/update 时写入；recall 时作为筛选条件）")
    keywords: Optional[str] = Field(None, description="关键词，逗号分隔，用于后续检索，如'咖啡,偏好,饮品'（save/update 用）")
    query: Optional[str] = Field(None, description="搜索关键词（recall 用，可选；为空时列出最近的记忆）")
    memory_id: Optional[int] = Field(None, description="记忆ID（update/delete 时必填，可从 recall 获取）")
    scope: Optional[str] = Field(None, description="长期记忆目前只能家庭组共享；传 personal 会被拒绝，避免主人误以为可以单独保密")


@tool("memory_tool", args_schema=MemoryToolInput)
@_guard_tool
async def memory_tool(
    action: str,
    content: Optional[str] = None,
    category: Optional[str] = None,
    keywords: Optional[str] = None,
    query: Optional[str] = None,
    memory_id: Optional[int] = None,
    scope: Optional[str] = None,
) -> str:
    """长期记忆管理，记住用户提到的重要信息。记忆对家庭组可见，目前不支持仅自己可见。action 可选值：save（保存）/ recall（检索；不带 query 时列出最近记忆）/ update（修改）/ delete（删除）。"""
    account_id = _account_id()
    group_id = _group_id()
    _check_choice(category, MEMORY_CATEGORIES, "记忆类型")
    _check_choice(scope, ("personal", "shared"), "记忆共享范围")
    if scope == "personal":
        return "❌ 长期记忆只能对家庭组共享，无法单独保密；请不要保存需要保密的内容"

    if action == "save":
        if not content or not content.strip():
            return "❌ save 操作需要非空的 content 参数"
        async with async_session_factory() as session:
            account_id_int = int(account_id) if account_id.isdigit() else None
            if account_id_int is None:
                return "❌ 无法确定当前账户，请确保已登录"

            memory = Memory(
                content=content,
                category=category if category is not None else "user_fact",
                keywords=keywords,
                account_id=account_id_int,
                group_id=group_id,
            )
            session.add(memory)
            await session.commit()
            return f"🧠 已记住：「{content}」"

    if action == "recall":
        query_text = (query or "").strip()
        async with async_session_factory() as session:
            stmt = select(Memory)

            # 将 context var 中的字符串 account_id 转为 int 用于 Memory 查询
            account_id_int = int(account_id) if account_id.isdigit() else None

            if group_id is not None:
                stmt = stmt.where(or_(
                    Memory.group_id == group_id,
                    Memory.account_id == account_id_int,
                ))
            elif account_id_int is not None:
                stmt = stmt.where(Memory.account_id == account_id_int)
            if category is not None:
                stmt = stmt.where(Memory.category == category)

            stmt = stmt.order_by(Memory.created_at.desc()).limit(200)
            result = await session.execute(stmt)
            memories = result.scalars().all()

            if not memories:
                return "🔍 还没有保存过记忆"

            note = ""
            if query_text:
                scored = [
                    (score_memory_relevance(query_text, m.content or "", m.keywords), m)
                    for m in memories
                ]
                scored.sort(key=lambda pair: pair[0], reverse=True)
                top_memories = [
                    m for s, m in scored[:MAX_MEMORY_CONTEXT]
                    if s >= MIN_RELEVANCE_SCORE
                ]
                if not top_memories:
                    # 与 graph 自动注入一致：无相关命中时退回最近几条
                    top_memories = memories[:FALLBACK_MEMORY_COUNT]
                    note = f"（没有高相关记忆，以下是最新的 {len(top_memories)} 条）\n"
            else:
                top_memories = memories[:MAX_MEMORY_CONTEXT]
                note = f"（最近的 {len(top_memories)} 条记忆；可传 query 做相关性检索）\n"

            # 更新 last_used_at
            for m in top_memories:
                m.last_used_at = datetime.now(timezone.utc)
            await session.commit()

            lines = ["🧠 相关记忆：" if query_text else "🧠 记忆列表："]
            if note:
                lines[0] += note.rstrip()
            category_labels = {
                "user_fact": "📌", "important_date": "📅",
                "decision": "📌", "habit": "🔄",
            }
            for m in top_memories:
                emoji = category_labels.get(m.category, "📝")
                lines.append(f"  {emoji} [{m.id}] {m.content}")
            return "\n".join(lines)

    if action == "update":
        if memory_id is None:
            return "❌ update 操作需要 memory_id 参数"
        if content is None and category is None and keywords is None:
            return "❌ 请提供要修改的 content / category / keywords"
        async with async_session_factory() as session:
            memory = await session.get(Memory, memory_id)
            if not memory:
                return f"❌ 未找到记忆 ID: {memory_id}"

            account_id_int = int(account_id) if account_id.isdigit() else None
            if memory.account_id != account_id_int and not current_is_admin.get():
                return "❌ 无权修改此记忆"

            if content is not None:
                memory.content = content
            if category is not None:
                memory.category = category
            if keywords is not None:
                memory.keywords = keywords
            await session.commit()
            return f"✅ 已更新记忆「{memory.content}」"

    if action == "delete":
        if memory_id is None:
            return "❌ delete 操作需要 memory_id 参数"
        async with async_session_factory() as session:
            memory = await session.get(Memory, memory_id)
            if not memory:
                return f"❌ 未找到记忆 ID: {memory_id}"

            account_id_int = int(account_id) if account_id.isdigit() else None
            if memory.account_id != account_id_int and not current_is_admin.get():
                return "❌ 无权删除此记忆"

            content = memory.content
            await session.delete(memory)
            await session.commit()
            return f"🗑️ 已删除记忆「{content}」"

    return f"❌ 未知操作: {action}，可选: save/recall/update/delete"


# ==================== 查询工具 ====================

@tool
def get_current_time() -> str:
    """获取当前时间"""
    now = _now_shanghai()
    weekdays = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
    return (
        f"🕐 当前时间：{now.strftime('%Y-%m-%d %H:%M:%S')} "
        f"({weekdays[now.weekday()]})"
    )


@tool
def calculate(expression: str) -> str:
    """计算数学表达式。

    Args:
        expression: 数学表达式，如 "1 + 2 * 3"
    """
    try:
        if len(expression) > 200:
            return "❌ 表达式过长，请简化后再计算"
        if "**" in expression:
            return "❌ 暂不支持幂运算（**）"
        allowed_chars = set("0123456789+-*/.() ")
        if not all(c in allowed_chars for c in expression):
            return "❌ 表达式包含不允许的字符"
        result = eval(expression)
        return f"🔢 计算结果：{expression} = {result}"
    except Exception as e:
        return f"❌ 计算错误：{str(e)}"


# ==================== 工具集合 ====================

def get_all_tools():
    """获取所有工具（领域分发器 + 基础查询）"""
    return [
        schedule_tool,
        todo_tool,
        # 快递功能已停用：不注册 package_tool（文件保留以便恢复）
        # package_tool,
        anniversary_tool,
        work_log_tool,
        task_tool,
        rental_tool,
        shopping_tool,
        menu_tool,
        wish_tool,
        memory_tool,
        file_tool,
        image_tool,
        web_tool,
        get_current_time,
        calculate,
    ]
