"""愿望 / 礼物清单业务逻辑 — 默认不共享，可选指定共享。

规则：
- 默认不共享（scope="personal"，仅创建者自己可见）；
- 指定共享时必须通过 shared_with 指定至少一位成员（scope="shared"），
  不支持组内共享，group_id 始终为空；
- 共享成员必须是有效账号，且与创建者在同一家庭组（没有家庭组时只能按账号 ID 指定）。
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.account import Account
from ..sharing_utils import shared_with_to_json

WISH_CATEGORIES = ("wish", "gift")
WISH_CATEGORY_LABELS = {"wish": "心愿", "gift": "礼物"}
WISH_STATUSES = ("wanted", "planned", "received")
WISH_STATUS_LABELS = {"wanted": "想要", "planned": "已准备", "received": "已实现"}
WISH_SCOPES = ("personal", "shared")

MAX_TITLE_LENGTH = 200
MAX_DESCRIPTION_LENGTH = 2000
MAX_URL_LENGTH = 1000
MAX_PRICE = 9_999_999.99


class WishServiceError(Exception):
    """愿望清单业务校验错误，status_code 供路由层转换为 HTTP 状态码"""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def validate_title(value: Optional[str]) -> str:
    title = (value or "").strip()
    if not title:
        raise WishServiceError("愿望名称不能为空")
    if len(title) > MAX_TITLE_LENGTH:
        raise WishServiceError(f"愿望名称不能超过 {MAX_TITLE_LENGTH} 个字符")
    return title


def validate_description(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if len(text) > MAX_DESCRIPTION_LENGTH:
        raise WishServiceError(f"描述不能超过 {MAX_DESCRIPTION_LENGTH} 个字符")
    return text


def validate_url(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    url = value.strip()
    if not url:
        return None
    if len(url) > MAX_URL_LENGTH:
        raise WishServiceError(f"链接不能超过 {MAX_URL_LENGTH} 个字符")
    if not re.match(r"^https?://", url, re.IGNORECASE):
        raise WishServiceError("链接必须以 http:// 或 https:// 开头")
    return url


def validate_price(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    try:
        price = float(value)
    except (TypeError, ValueError) as exc:
        raise WishServiceError("价格必须是数字") from exc
    if price < 0:
        raise WishServiceError("价格不能为负数")
    if price > MAX_PRICE:
        raise WishServiceError("价格超出允许范围")
    return round(price, 2)


def validate_category(value: Optional[str]) -> str:
    category = (value or "wish").strip()
    if category not in WISH_CATEGORIES:
        raise WishServiceError("分类必须为 wish（心愿）/ gift（礼物）")
    return category


def validate_status(value: Optional[str]) -> str:
    status = (value or "wanted").strip()
    if status not in WISH_STATUSES:
        raise WishServiceError("状态必须为 wanted（想要）/ planned（已准备）/ received（已实现）")
    return status


def validate_scope(value: Optional[str]) -> Optional[str]:
    """校验可见范围；None 表示未传（由调用方按场景决定默认值）。"""
    if value is None:
        return None
    scope = value.strip()
    if scope not in WISH_SCOPES:
        raise WishServiceError("可见范围必须为 personal（不共享）或 shared（指定共享）")
    return scope


def resolve_create_scope(scope: Optional[str], *, has_targets: bool) -> str:
    """创建时的可见范围：未传 scope 时，指定了共享成员就是 shared，否则默认 personal。"""
    normalized = validate_scope(scope)
    if normalized is not None:
        return normalized
    return "shared" if has_targets else "personal"


def _is_active(account: Account) -> bool:
    return bool(getattr(account, "is_active", True))


async def resolve_target_accounts(
    session: AsyncSession,
    raw_ids: Iterable[str],
    *,
    creator_id: str,
    creator_group_id: Optional[int],
) -> list[Account]:
    """校验并返回指定共享的成员账号列表（按输入顺序去重，排除自己）。"""
    cleaned = [str(item).strip() for item in raw_ids if str(item).strip()]
    if not cleaned:
        raise WishServiceError("共享时请至少选择一位共享成员")

    invalid = [item for item in cleaned if not item.isdigit()]
    if invalid:
        raise WishServiceError(f"无效的共享成员：{'、'.join(invalid)}")

    ordered = list(dict.fromkeys(cleaned))
    ordered = [item for item in ordered if item != str(creator_id)]
    if not ordered:
        raise WishServiceError("请至少选择一位其他成员作为共享对象")

    result = await session.execute(
        select(Account).where(
            Account.id.in_([int(item) for item in ordered]),
            Account.is_active == True,  # noqa: E712
        )
    )
    accounts = {str(account.id): account for account in result.scalars().all()}
    missing = [item for item in ordered if item not in accounts]
    if missing:
        raise WishServiceError(f"未找到共享成员：{'、'.join(missing)}")

    if creator_group_id is not None:
        outsiders = [
            accounts[item].nickname or item
            for item in ordered
            if accounts[item].group_id != creator_group_id
        ]
        if outsiders:
            raise WishServiceError(f"只能共享给同组成员：{'、'.join(outsiders)}")

    return [accounts[item] for item in ordered]


async def resolve_shared_with_string(
    session: AsyncSession,
    raw: Optional[str],
    *,
    creator_id: str,
    creator_group_id: Optional[int],
) -> str:
    """解析 Agent / 表单传入的 shared_with（逗号分隔的账号 ID 或同组昵称）。"""
    text = (raw or "").strip()
    if not text:
        raise WishServiceError("共享时需要通过 shared_with 指定共享成员")

    parts = [
        part.strip().lstrip("@")
        for part in re.split(r"[,，、;；]+", text)
        if part.strip()
    ]
    if not parts:
        raise WishServiceError("共享时需要通过 shared_with 指定共享成员")

    ids: list[str] = []
    nicknames: list[str] = []
    for part in parts:
        if part.isdigit():
            ids.append(part)
        else:
            nicknames.append(part)

    if nicknames:
        if creator_group_id is None:
            raise WishServiceError("创建者没有家庭组，请改用账号ID指定共享成员")
        result = await session.execute(
            select(Account).where(
                Account.group_id == creator_group_id,
                Account.nickname.in_(nicknames),
                Account.is_active == True,  # noqa: E712
            )
        )
        found = {account.nickname: str(account.id) for account in result.scalars().all()}
        missing = [nickname for nickname in nicknames if nickname not in found]
        if missing:
            raise WishServiceError(
                f"未找到共享成员：{'、'.join(missing)}（请确认昵称，或改用账号ID）"
            )
        ids.extend(found[nickname] for nickname in nicknames)

    accounts = await resolve_target_accounts(
        session,
        ids,
        creator_id=creator_id,
        creator_group_id=creator_group_id,
    )
    return shared_with_to_json([str(account.id) for account in accounts])
