"""家庭小馆业务逻辑 — 菜单库、点单快照、购物清单生成，供 router 和 agent 工具共用

菜单库菜品只归属家庭组（不绑定用户），同组任何人都可以上传和修改；
点单生成的菜单仍支持 personal / shared / 指定共享。
"""
import hashlib
import json
import random
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.account import Account
from ..models.dish import Dish
from ..models.dish_order import DishOrder, DishOrderItem
from ..models.shopping import ShoppingItem
from ..sharing_utils import build_access_filter, build_group_only_filter
from .notification_service import notify_new_share

SHANGHAI_TZ = timezone(timedelta(hours=8))

CATEGORY_ORDER = {
    "meat": 0,
    "veg": 1,
    "soup": 2,
    "cold": 3,
    "staple": 4,
    "dessert": 5,
    "drink": 6,
    "other": 7,
}
CATEGORY_LABELS = {
    "meat": "荤菜",
    "veg": "素菜",
    "soup": "汤羹",
    "cold": "凉菜",
    "staple": "主食",
    "dessert": "甜点",
    "drink": "饮品",
    "other": "其他",
}
VALID_CATEGORIES = tuple(CATEGORY_ORDER)

MAX_INGREDIENTS = 20
MAX_INGREDIENT_NAME = 50
MAX_INGREDIENT_AMOUNT = 20
MAX_TAGS = 10
MAX_TAG_LENGTH = 20
MAX_ORDER_LINES = 50
MAX_ITEM_QUANTITY = 99


class MenuServiceError(Exception):
    """业务校验错误，status_code 供路由层转换为 HTTP 状态码"""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# ==================== 时间与校验 ====================

def now_shanghai() -> datetime:
    return datetime.now(SHANGHAI_TZ)


def default_order_title() -> str:
    now = now_shanghai()
    return f"{now.month}月{now.day}日 点菜"


def validate_category(value: Optional[str]) -> Optional[str]:
    if value is not None and value not in VALID_CATEGORIES:
        raise ValueError("分类必须为 meat / veg / soup / cold / staple / dessert / drink / other")
    return value


def normalize_name(value: str) -> str:
    """菜名/食材名称归一化键：NFKC + 去首尾空格 + casefold"""
    return unicodedata.normalize("NFKC", value).strip().casefold()


def validate_ingredients(items: Optional[list[dict]]) -> list[dict]:
    """校验并清洗食材列表，返回 {name, amount} 数组"""
    if not items:
        return []
    if len(items) > MAX_INGREDIENTS:
        raise ValueError(f"最多添加 {MAX_INGREDIENTS} 种食材")

    cleaned: list[dict] = []
    for item in items:
        name = (item.get("name") or "").strip()
        amount = (item.get("amount") or "").strip() or None
        if not name:
            raise ValueError("食材名称不能为空")
        if len(name) > MAX_INGREDIENT_NAME:
            raise ValueError(f"食材名称不能超过 {MAX_INGREDIENT_NAME} 个字符")
        if amount and len(amount) > MAX_INGREDIENT_AMOUNT:
            raise ValueError(f"食材数量不能超过 {MAX_INGREDIENT_AMOUNT} 个字符")
        cleaned.append({"name": name, "amount": amount})
    return cleaned


def parse_ingredients_input(raw: Optional[str]) -> list[dict]:
    """解析 Agent 输入：番茄:3个,鸡蛋:4个（也支持中文冒号/竖线/换行）"""
    if not raw or not raw.strip():
        return []

    parts = [p.strip() for p in re.split(r"[,，;；\n]+", raw) if p.strip()]
    items: list[dict] = []
    for part in parts:
        pieces = re.split(r"[:：|｜]", part, maxsplit=1)
        name = pieces[0].strip()
        amount = pieces[1].strip() if len(pieces) > 1 else None
        items.append({"name": name, "amount": amount or None})
    return validate_ingredients(items)


def validate_tags(tags: Optional[list[str]]) -> list[str]:
    if not tags:
        return []
    if len(tags) > MAX_TAGS:
        raise ValueError(f"最多添加 {MAX_TAGS} 个标签")

    cleaned: list[str] = []
    for tag in tags:
        value = (tag or "").strip()
        if not value:
            continue
        if len(value) > MAX_TAG_LENGTH:
            raise ValueError(f"标签不能超过 {MAX_TAG_LENGTH} 个字符")
        if value not in cleaned:
            cleaned.append(value)
    return cleaned


def parse_tags_input(raw: Optional[str]) -> list[str]:
    """解析 Agent 输入：下饭,微辣（逗号/顿号/斜杠分隔）"""
    if not raw or not raw.strip():
        return []
    parts = re.split(r"[,，、/／;；]+", raw)
    return validate_tags(parts)


def ingredients_from_json(raw: Optional[str]) -> list[dict]:
    """从数据库 TEXT 解析食材 JSON，容错返回 []"""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, list):
        return []

    result: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        amount = item.get("amount")
        result.append({
            "name": name,
            "amount": str(amount).strip() if amount else None,
        })
    return result


def ingredients_to_json(items: Optional[list[dict]]) -> Optional[str]:
    """把食材列表编码为数据库 TEXT；空列表返回 None"""
    cleaned = validate_ingredients(items)
    if not cleaned:
        return None
    return json.dumps(cleaned, ensure_ascii=False)


def tags_from_json(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    return [str(item).strip() for item in data if str(item).strip()]


def tags_to_json(tags: Optional[list[str]]) -> Optional[str]:
    cleaned = validate_tags(tags)
    if not cleaned:
        return None
    return json.dumps(cleaned, ensure_ascii=False)


def validate_image_url(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    url = value.strip()
    if not url:
        return None
    if len(url) > 500:
        raise ValueError("图片地址不能超过 500 个字符")
    if not (url.startswith("/") or url.startswith("http://") or url.startswith("https://")):
        raise ValueError("图片地址格式不正确")
    return url


async def creator_group_id(
    session: AsyncSession,
    created_by: str,
    current_account_id: str,
    current_group_id: Optional[int],
) -> Optional[int]:
    """组内共享时取创建者当前所在组，避免管理员代改时错迁到管理员自己的组"""
    if created_by == str(current_account_id):
        return current_group_id
    try:
        account = await session.get(Account, int(created_by))
    except (TypeError, ValueError):
        return None
    return account.group_id if account else None


def resolve_group_id_for_share(
    scope: str,
    shared_with_json: Optional[str],
    group_id: Optional[int],
) -> Optional[int]:
    """写入共享不变量：个人/指定共享不挂组，组内共享挂当前组"""
    if scope != "shared" or shared_with_json:
        return None
    return group_id


# ==================== 点单 ====================

def _field(item: Any, name: str, default: Any = None) -> Any:
    """兼容 Pydantic 模型和 dict 两种输入"""
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _clean_notes(value: Any) -> Optional[str]:
    if value is None:
        return None
    notes = str(value).strip()
    if not notes:
        return None
    if len(notes) > 500:
        raise MenuServiceError("备注不能超过 500 个字符")
    return notes


def _validate_quantity(value: Any) -> int:
    try:
        quantity = int(value)
    except (TypeError, ValueError):
        raise MenuServiceError("数量必须为整数")
    if quantity < 1 or quantity > MAX_ITEM_QUANTITY:
        raise MenuServiceError(f"数量必须在 1 ~ {MAX_ITEM_QUANTITY} 之间")
    return quantity


def _merge_snapshots(snapshots: list[dict]) -> list[dict]:
    """合并同一道菜（菜名 + 备注相同）的数量，避免菜单里出现重复行"""
    merged: dict[tuple[str, Optional[str]], dict] = {}
    for snapshot in snapshots:
        key = (
            str(snapshot["dish_id"]) if snapshot["dish_id"] else normalize_name(snapshot["dish_name"]),
            snapshot["notes"],
        )
        existing = merged.get(key)
        if existing is None:
            merged[key] = snapshot
        else:
            existing["quantity"] = min(
                MAX_ITEM_QUANTITY, existing["quantity"] + snapshot["quantity"]
            )
    return list(merged.values())


async def _visible_dishes(
    session: AsyncSession,
    group_id: Optional[int],
) -> list[Dish]:
    """菜单库是家庭组共享的：同组所有成员看到的是同一份菜单"""
    result = await session.execute(
        select(Dish).where(build_group_only_filter(Dish, group_id))
    )
    return list(result.scalars().all())


async def resolve_order_items(
    session: AsyncSession,
    group_id: Optional[int],
    raw_items: Optional[list[Any]],
) -> list[dict]:
    """把点单请求解析为菜品快照。

    - 传 dish_id：必须可见且在架
    - 只传 dish_name：优先匹配菜单库中的同名菜；匹配不到则作为自定义菜写入菜单
    """
    if not raw_items:
        raise MenuServiceError("请至少点一道菜")
    if len(raw_items) > MAX_ORDER_LINES:
        raise MenuServiceError(f"一份菜单最多 {MAX_ORDER_LINES} 道菜")

    dishes = await _visible_dishes(session, group_id)
    by_id = {dish.id: dish for dish in dishes}
    # 同名的下架菜也记录下来，用于给出更准确的提示
    by_name: dict[str, Dish] = {}
    for dish in sorted(dishes, key=lambda d: (not d.available, d.id)):
        by_name.setdefault(normalize_name(dish.name), dish)

    snapshots: list[dict] = []
    for raw in raw_items:
        dish_id = _field(raw, "dish_id")
        dish_name = (_field(raw, "dish_name") or "").strip()
        raw_quantity = _field(raw, "quantity", 1)
        quantity = _validate_quantity(1 if raw_quantity is None else raw_quantity)
        notes = _clean_notes(_field(raw, "notes"))

        dish: Optional[Dish] = None
        if dish_id is not None:
            try:
                dish_id_int = int(dish_id)
            except (TypeError, ValueError):
                raise MenuServiceError("菜品 ID 格式不正确")
            dish = by_id.get(dish_id_int)
            if dish is None:
                existing = await session.get(Dish, dish_id_int)
                if existing is None:
                    raise MenuServiceError(f"菜品 ID {dish_id_int} 不存在", 404)
                raise MenuServiceError("无权点这道菜", 403)
        elif dish_name:
            if len(dish_name) > 100:
                raise MenuServiceError("菜名不能超过 100 个字符")
            dish = by_name.get(normalize_name(dish_name))
        else:
            raise MenuServiceError("请指定菜品（dish_id 或 dish_name）")

        if dish is not None:
            if not dish.available:
                raise MenuServiceError(f"「{dish.name}」已下架，暂时不能点")
            snapshots.append({
                "dish_id": dish.id,
                "dish_name": dish.name,
                "image_url": dish.image_url,
                "category": dish.category,
                "ingredients": dish.ingredients,
                "quantity": quantity,
                "notes": notes,
            })
        else:
            # 菜单库里没有的自定义菜，仍然允许点，方便聊天时直接说想吃什么
            snapshots.append({
                "dish_id": None,
                "dish_name": dish_name,
                "image_url": None,
                "category": "other",
                "ingredients": None,
                "quantity": quantity,
                "notes": notes,
            })

    return _merge_snapshots(snapshots)


async def create_order(
    session: AsyncSession,
    account_id: str,
    group_id: Optional[int],
    title: Optional[str],
    notes: Optional[str],
    raw_items: Optional[list[Any]],
    scope: str = "shared",
    shared_with_json: Optional[str] = None,
) -> tuple[DishOrder, list[DishOrderItem]]:
    """创建一次点单（生成菜单）"""
    snapshots = await resolve_order_items(session, group_id, raw_items)

    clean_title = (title or "").strip() or default_order_title()
    if len(clean_title) > 100:
        raise MenuServiceError("菜单标题不能超过 100 个字符")

    order = DishOrder(
        title=clean_title,
        notes=_clean_notes(notes),
        scope=scope,
        shared_with=shared_with_json,
        created_by=account_id,
        group_id=resolve_group_id_for_share(scope, shared_with_json, group_id),
    )
    session.add(order)
    await session.flush()

    items = [
        DishOrderItem(
            order_id=order.id,
            created_by=account_id,
            **snapshot,
        )
        for snapshot in snapshots
    ]
    session.add_all(items)
    await notify_new_share(session, order, actor_id=account_id, domain="menu_order")
    await session.commit()
    await session.refresh(order)
    return order, items


async def fetch_items_by_order_ids(
    session: AsyncSession,
    order_ids: list[int],
) -> dict[int, list[DishOrderItem]]:
    """批量读取菜单项，避免列表接口 N+1 查询"""
    if not order_ids:
        return {}
    result = await session.execute(
        select(DishOrderItem)
        .where(DishOrderItem.order_id.in_(order_ids))
        .order_by(DishOrderItem.created_at, DishOrderItem.id)
    )
    grouped: dict[int, list[DishOrderItem]] = {order_id: [] for order_id in order_ids}
    for item in result.scalars().all():
        grouped.setdefault(item.order_id, []).append(item)
    return grouped


async def fetch_order_items(
    session: AsyncSession,
    order_id: int,
) -> list[DishOrderItem]:
    result = await session.execute(
        select(DishOrderItem)
        .where(DishOrderItem.order_id == order_id)
        .order_by(DishOrderItem.created_at, DishOrderItem.id)
    )
    return list(result.scalars().all())


async def append_order_items(
    session: AsyncSession,
    order: DishOrder,
    items: list[DishOrderItem],
    raw_items: Optional[list[Any]],
    account_id: str,
    group_id: Optional[int],
) -> list[DishOrderItem]:
    """继续往菜单里加菜；同名同备注的菜合并数量"""
    snapshots = await resolve_order_items(session, group_id, raw_items)
    existing_by_key: dict[tuple[str, Optional[str]], DishOrderItem] = {}
    for item in items:
        key = (
            str(item.dish_id) if item.dish_id else normalize_name(item.dish_name),
            item.notes,
        )
        existing_by_key.setdefault(key, item)

    added: list[DishOrderItem] = []
    for snapshot in snapshots:
        key = (
            str(snapshot["dish_id"]) if snapshot["dish_id"] else normalize_name(snapshot["dish_name"]),
            snapshot["notes"],
        )
        existing = existing_by_key.get(key)
        if existing is not None:
            existing.quantity = min(
                MAX_ITEM_QUANTITY, existing.quantity + snapshot["quantity"]
            )
            added.append(existing)
        else:
            item = DishOrderItem(
                order_id=order.id,
                created_by=account_id,
                **snapshot,
            )
            session.add(item)
            added.append(item)
            existing_by_key[key] = item

    order.updated_at = datetime.now(timezone.utc)
    await session.commit()
    for item in added:
        await session.refresh(item)
    return added


# ==================== 购物清单 ====================

async def _existing_shopping_names(
    session: AsyncSession,
    account_id: str,
    group_id: Optional[int],
) -> set[str]:
    """当前用户可见的、未购买的购物项名称归一化集合"""
    result = await session.execute(
        select(ShoppingItem).where(
            build_access_filter(ShoppingItem, account_id, group_id),
            ShoppingItem.purchased == False,  # noqa: E712
        )
    )
    return {normalize_name(item.name) for item in result.scalars().all()}


def _build_shopping_note(order: DishOrder, group: dict) -> Optional[str]:
    parts: list[str] = []
    if group["amounts"]:
        parts.append("数量：" + "、".join(group["amounts"]))

    sources = group["sources"]
    if sources:
        shown = "；".join(sources[:3])
        if len(sources) > 3:
            shown += f" 等{len(sources)}道菜"
        parts.append(f"来自菜单：{order.title}·{shown}")

    return "｜".join(parts) or None


async def generate_order_shopping_list(
    session: AsyncSession,
    order: DishOrder,
    items: list[DishOrderItem],
    account_id: str,
    group_id: Optional[int],
) -> dict:
    """把菜单里的食材写入购物清单（与未购买的同名项去重）。

    生成的购物项沿用菜单的可见范围，避免个人菜单的食材泄露到组内清单。
    """
    existing_names = await _existing_shopping_names(session, account_id, group_id)

    groups: dict[str, dict] = {}
    items_without_ingredients = 0

    for item in items:
        ingredients = ingredients_from_json(item.ingredients)
        if not ingredients:
            items_without_ingredients += 1
            continue

        for ingredient in ingredients:
            key = normalize_name(ingredient["name"])
            group = groups.get(key)
            if group is None:
                group = {
                    "name": ingredient["name"],
                    "amounts": [],
                    "sources": [],
                    "exists": key in existing_names,
                }
                groups[key] = group

            amount = ingredient.get("amount")
            if amount and amount not in group["amounts"]:
                group["amounts"].append(amount)

            source = item.dish_name
            if item.quantity > 1:
                source += f" ×{item.quantity}"
            if source not in group["sources"]:
                group["sources"].append(source)

    created: list[ShoppingItem] = []
    skipped_existing = 0
    for group in groups.values():
        if group["exists"]:
            skipped_existing += 1
            continue

        shopping_item = ShoppingItem(
            name=group["name"][:200],
            notes=_build_shopping_note(order, group),
            category="offline",
            purchased=False,
            scope=order.scope,
            shared_with=order.shared_with,
            created_by=str(account_id),
            group_id=order.group_id,
        )
        session.add(shopping_item)
        created.append(shopping_item)

    if created:
        await session.commit()
        for shopping_item in created:
            await session.refresh(shopping_item)

    return {
        "created": len(created),
        "skipped_existing": skipped_existing,
        "items_without_ingredients": items_without_ingredients,
        "items": created,
    }


# ==================== 视图辅助 ====================

def sort_dishes(dishes: list[Dish]) -> list[Dish]:
    """按分类、可点状态、创建时间排序"""
    return sorted(
        dishes,
        key=lambda dish: (
            CATEGORY_ORDER.get(dish.category, 99),
            not dish.available,
            -(dish.id or 0),
        ),
    )


# ==================== 今天吃什么：菜品推荐 ====================

RECOMMEND_DEFAULT_COUNT = 3
RECOMMEND_MIN_COUNT = 1
RECOMMEND_MAX_COUNT = 6
RECOMMEND_RECENT_ORDERS = 30
RECOMMEND_RECENT_WINDOW_DAYS = 14
RECOMMEND_HALF_LIFE_DAYS = 2.5
RECOMMEND_RECENCY_WEIGHT = 2.0
RECOMMEND_FREQ_WEIGHT = 0.15
RECOMMEND_FREQ_PENALTY_CAP = 0.6
RECOMMEND_EXCLUDE_WEIGHT = 5.0
RECOMMEND_TAG_OVERLAP_WEIGHT = 0.25
RECOMMEND_TAG_PENALTY_CAP = 0.75
RECOMMEND_INGREDIENT_OVERLAP_WEIGHT = 0.2
RECOMMEND_INGREDIENT_PENALTY_CAP = 0.6

# 常见调味料 / 厨房常备品：不算「食材重复」，避免番茄炒蛋和番茄汤被误判
_PANTRY_STAPLES = frozenset(
    normalize_name(name)
    for name in (
        "盐", "油", "食用油", "糖", "白糖", "冰糖", "生抽", "老抽", "酱油", "料酒",
        "葱", "小葱", "大葱", "香葱", "姜", "生姜", "蒜", "大蒜", "水", "清水",
        "淀粉", "生粉", "蚝油", "醋", "陈醋", "香醋", "鸡精", "味精", "胡椒粉",
        "白胡椒", "黑胡椒", "花椒", "八角", "桂皮", "香叶", "辣椒", "干辣椒",
        "豆瓣酱", "甜面酱", "番茄酱", "芝麻", "香油", "辣椒油",
    )
)

# 一餐的槽位计划：前几项优先保证荤素汤的搭配，菜数多时再增加第二道荤 / 素
_SLOT_PLANS: dict[int, list[str]] = {
    1: ["meat", "veg", "soup", "staple", "cold", "other", "dessert", "drink"],
    2: ["meat", "veg", "soup", "staple", "cold", "other", "dessert", "drink"],
    3: ["meat", "veg", "soup", "staple", "cold", "other", "dessert", "drink"],
    4: ["meat", "veg", "soup", "staple", "cold", "dessert", "drink", "other"],
    5: ["meat", "veg", "soup", "staple", "cold", "meat", "veg", "other", "dessert", "drink"],
    6: ["meat", "veg", "soup", "staple", "cold", "meat", "veg", "other", "dessert", "drink"],
}
_MEAL_ORDER = ["meat", "veg", "soup", "staple", "cold", "other", "dessert", "drink"]
_SLOT_REASONS = {
    "meat": "荤菜解馋",
    "veg": "素菜清爽",
    "soup": "配个汤羹",
    "staple": "主食垫肚",
    "cold": "凉菜开胃",
    "dessert": "来点甜的",
    "drink": "配杯饮品",
    "other": "换个口味",
}


def _as_shanghai(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(SHANGHAI_TZ)


def _recommend_seed(
    group_id: Optional[int],
    today_iso: str,
    attempt: int,
    count: int,
    exclude_ids: set[int],
) -> int:
    material = f"{group_id}:{today_iso}:{attempt}:{count}"
    if exclude_ids:
        material += ":" + ",".join(str(i) for i in sorted(exclude_ids))
    return int(hashlib.sha256(material.encode("utf-8")).hexdigest()[:16], 16)


async def recommend_dishes(
    session: AsyncSession,
    account_id: str,
    group_id: Optional[int],
    count: int = RECOMMEND_DEFAULT_COUNT,
    attempt: int = 0,
    exclude_ids: Optional[set[int]] = None,
    *,
    now: Optional[datetime] = None,
    seed: Optional[int] = None,
) -> dict[str, Any]:
    """「今天吃什么」推荐：按荤素汤搭配挑菜，避开最近点过的菜。

    同一天 + 同一 attempt 的结果是确定的（同输入 → 同一批推荐）；
    前端点「换一批」时递增 attempt 并把上一批菜品放进 exclude_ids。
    """
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = RECOMMEND_DEFAULT_COUNT
    count = max(RECOMMEND_MIN_COUNT, min(RECOMMEND_MAX_COUNT, count))
    try:
        attempt = max(0, int(attempt))
    except (TypeError, ValueError):
        attempt = 0
    excluded: set[int] = set()
    for value in exclude_ids or set():
        try:
            excluded.add(int(value))
        except (TypeError, ValueError):
            continue

    empty: dict[str, Any] = {
        "items": [],
        "count": 0,
        "attempt": attempt,
        "limited": False,
        "fallback": False,
        "message": None,
        "seed": seed or 0,
    }

    if group_id is None:
        empty["message"] = "请先加入家庭组，菜品会共享给全家人"
        return empty

    candidates = list(
        (
            await session.execute(
                select(Dish).where(
                    build_group_only_filter(Dish, group_id),
                    Dish.available == True,  # noqa: E712
                )
            )
        ).scalars().all()
    )
    candidates.sort(key=lambda dish: dish.id)
    if not candidates:
        empty["message"] = "菜单库还没有可点的菜，先去商家管理上传几道吧"
        return empty

    now_local = now or now_shanghai()
    if now_local.tzinfo is None:
        now_local = now_local.replace(tzinfo=SHANGHAI_TZ)
    else:
        now_local = now_local.astimezone(SHANGHAI_TZ)

    # ---------- 最近点单历史（只统计当前账号可见的菜单） ----------
    by_id = {dish.id: dish for dish in candidates}
    by_name = {normalize_name(dish.name): dish for dish in candidates}

    last_ordered_at: dict[int, datetime] = {}
    recent_order_ids: dict[int, set[int]] = {}
    oldest_window = now_local - timedelta(days=RECOMMEND_RECENT_WINDOW_DAYS)

    orders = list(
        (
            await session.execute(
                select(DishOrder)
                .where(build_access_filter(DishOrder, account_id, group_id))
                .order_by(DishOrder.created_at.desc(), DishOrder.id.desc())
                .limit(RECOMMEND_RECENT_ORDERS)
            )
        ).scalars().all()
    )
    if orders:
        items_by_order = await fetch_items_by_order_ids(
            session, [order.id for order in orders]
        )
        for order in orders:
            ordered_at = _as_shanghai(order.created_at)
            if ordered_at is None:
                continue
            for item in items_by_order.get(order.id, []):
                dish: Optional[Dish] = None
                if item.dish_id is not None:
                    dish = by_id.get(item.dish_id)
                if dish is None:
                    dish = by_name.get(normalize_name(item.dish_name))
                if dish is None:
                    continue
                dish_id = dish.id
                previous = last_ordered_at.get(dish_id)
                if previous is None or ordered_at > previous:
                    last_ordered_at[dish_id] = ordered_at
                if ordered_at >= oldest_window:
                    recent_order_ids.setdefault(dish_id, set()).add(order.id)

    def age_days(dish_id: int) -> Optional[float]:
        ordered_at = last_ordered_at.get(dish_id)
        if ordered_at is None:
            return None
        return max(0.0, (now_local - ordered_at).total_seconds() / 86400.0)

    recency_penalty: dict[int, float] = {}
    freq_penalty: dict[int, float] = {}
    for dish in candidates:
        age = age_days(dish.id)
        if age is None:
            recency_penalty[dish.id] = 0.0
        else:
            recency_penalty[dish.id] = RECOMMEND_RECENCY_WEIGHT * (
                0.5 ** (age / RECOMMEND_HALF_LIFE_DAYS)
            )
        freq_penalty[dish.id] = min(
            RECOMMEND_FREQ_PENALTY_CAP,
            RECOMMEND_FREQ_WEIGHT * len(recent_order_ids.get(dish.id, set())),
        )

    # ---------- 同一天同一批次的确定性随机抖动 ----------
    if seed is None:
        seed = _recommend_seed(
            group_id, now_local.date().isoformat(), attempt, count, excluded
        )
    rng = random.Random(seed)
    jitter = {dish.id: rng.random() for dish in candidates}

    dish_tags: dict[int, set[str]] = {
        dish.id: {normalize_name(tag) for tag in tags_from_json(dish.tags) if tag}
        for dish in candidates
    }
    dish_ingredients: dict[int, set[str]] = {}
    for dish in candidates:
        names = set()
        for ingredient in ingredients_from_json(dish.ingredients):
            key = normalize_name(str(ingredient.get("name") or ""))
            if key and key not in _PANTRY_STAPLES:
                names.add(key)
        dish_ingredients[dish.id] = names

    # ---------- 按槽位挑菜 ----------
    plan = _SLOT_PLANS[count]
    selected: list[dict[str, Any]] = []
    used_ids: set[int] = set()
    used_categories: set[str] = set()
    selected_tags: set[str] = set()
    selected_ingredients: set[str] = set()
    fallback_used = False

    for preferred in plan:
        if len(selected) >= count:
            break
        remaining = [dish for dish in candidates if dish.id not in used_ids]
        if not remaining:
            break

        def in_category(category: str) -> list[Dish]:
            return [dish for dish in remaining if dish.category == category]

        slot_category: Optional[str] = None
        if in_category(preferred):
            slot_category = preferred
        else:
            fallback_used = True
            for category in plan:
                if category not in used_categories and in_category(category):
                    slot_category = category
                    break
            if slot_category is None:
                for category in _MEAL_ORDER:
                    if in_category(category):
                        slot_category = category
                        break
            if slot_category is None:
                slot_category = remaining[0].category

        pool = in_category(slot_category)

        def score(dish: Dish) -> float:
            value = jitter[dish.id] - recency_penalty[dish.id] - freq_penalty[dish.id]
            tag_overlap = len(dish_tags[dish.id] & selected_tags)
            value -= min(
                RECOMMEND_TAG_PENALTY_CAP,
                RECOMMEND_TAG_OVERLAP_WEIGHT * tag_overlap,
            )
            ingredient_overlap = len(dish_ingredients[dish.id] & selected_ingredients)
            value -= min(
                RECOMMEND_INGREDIENT_PENALTY_CAP,
                RECOMMEND_INGREDIENT_OVERLAP_WEIGHT * ingredient_overlap,
            )
            if dish.id in excluded:
                value -= RECOMMEND_EXCLUDE_WEIGHT
            return value

        pool.sort(key=lambda dish: (-score(dish), dish.id))
        chosen = pool[0]
        used_ids.add(chosen.id)
        used_categories.add(slot_category)

        shared_tags = len(dish_tags[chosen.id] & selected_tags)
        shared_ingredients = len(dish_ingredients[chosen.id] & selected_ingredients)
        overlap = shared_tags > 0 or shared_ingredients > 0
        age = age_days(chosen.id)
        recent = age is not None and age < 2.0

        slot_phrase = _SLOT_REASONS.get(slot_category, "换换口味")
        if age is None:
            recency_phrase = "最近没点过，尝个鲜"
        elif age >= 7:
            recency_phrase = f"{int(age)} 天没吃了，换换口味"
        elif age >= 2:
            recency_phrase = "有些日子没吃了"
        else:
            recency_phrase = "最近点过，但可选的菜不多"

        reason_parts = [slot_phrase, recency_phrase]
        if selected and not overlap:
            reason_parts.append("和前面的菜不重样")

        selected.append(
            {
                "dish": chosen,
                "slot": slot_category,
                "slot_label": CATEGORY_LABELS.get(slot_category, "其他"),
                "reason": "，".join(reason_parts[:3]),
                "flags": {
                    "slot": slot_category,
                    "recent": recent,
                    "excluded": chosen.id in excluded,
                    "overlap": overlap,
                },
            }
        )
        selected_tags |= dish_tags[chosen.id]
        selected_ingredients |= dish_ingredients[chosen.id]

    messages: list[str] = []
    limited = len(candidates) < count
    if limited:
        messages.append(f"菜单库只有 {len(candidates)} 道可点菜，已全部推荐")
    if excluded and any(item["dish"].id in excluded for item in selected):
        messages.append("可点的菜不多，没能完全避开上一批")
    if selected and all(item["flags"]["recent"] for item in selected):
        messages.append("最近常点的菜偏多，可以多上传几道新菜")

    return {
        "items": selected,
        "count": len(selected),
        "attempt": attempt,
        "limited": limited,
        "fallback": fallback_used or any(item["flags"]["recent"] for item in selected),
        "message": "；".join(messages) if messages else None,
        "seed": seed,
    }