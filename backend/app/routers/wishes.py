"""愿望 / 礼物清单 API 路由 — 默认不共享，可选指定共享

- 创建时默认不共享（scope="personal"，仅创建者自己可见）；可通过 shared_with 指定共享成员；
- 数据不会挂到家庭组（group_id 恒为 None），不支持组内共享：
  - scope=personal：仅创建者自己可见，shared_with 为空；
  - scope=shared：仅创建者和 shared_with 中指定的成员可见（至少一位成员）；
- 创建者 / 管理员可编辑、删除；可见成员（含被共享的伴侣）可更新状态。
"""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_account
from ..database import get_db
from ..models.account import Account
from ..models.wish import WishItem
from ..services import wish_service
from ..services.notification_service import notify_new_share, share_snapshot
from ..sharing_utils import (
    build_access_filter,
    can_access_item,
    can_modify_item,
    creator_group_id,
    shared_with_from_json,
    shared_with_to_json,
)

router = APIRouter(prefix="/api/wishes", tags=["wishes"])


class WishCreate(BaseModel):
    title: str
    description: Optional[str] = None
    url: Optional[str] = None
    price: Optional[float] = None
    category: str = "wish"       # wish=心愿, gift=礼物
    status: str = "wanted"       # wanted=想要, planned=已准备, received=已实现
    shared_with: list[str] = Field(default_factory=list)  # 指定共享成员（可选，传了即视为共享）
    scope: Optional[str] = None  # personal=不共享（默认）/ shared=指定共享


class WishUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    url: Optional[str] = None
    price: Optional[float] = None
    category: Optional[str] = None
    status: Optional[str] = None
    shared_with: Optional[list[str]] = None
    scope: Optional[str] = None


class WishStatusUpdate(BaseModel):
    status: str


class WishResponse(BaseModel):
    id: int
    title: str
    description: Optional[str] = None
    url: Optional[str] = None
    price: Optional[float] = None
    category: str
    status: str
    scope: str
    shared_with: list[str] = Field(default_factory=list)
    created_by: str
    created_at: datetime
    updated_at: Optional[datetime] = None

    @classmethod
    def from_orm_model(cls, item: WishItem) -> "WishResponse":
        return cls(
            id=item.id,
            title=item.title,
            description=item.description,
            url=item.url,
            price=item.price,
            category=item.category,
            status=item.status,
            scope=item.scope,
            shared_with=shared_with_from_json(item.shared_with),
            created_by=item.created_by,
            created_at=item.created_at,
            updated_at=item.updated_at,
        )


async def _resolve_targets_json(
    db: AsyncSession,
    raw_targets: list[str],
    *,
    creator_id: str,
    creator_group_id: Optional[int],
) -> Optional[str]:
    """校验指定共享成员并转换为 JSON 字符串（至少一位）。

    成员校验以愿望创建者（而不是当前操作者）为准，避免管理员代改时
    拿管理员自己的家庭组做同组校验。
    """
    targets = await wish_service.resolve_target_accounts(
        db,
        raw_targets,
        creator_id=creator_id,
        creator_group_id=creator_group_id,
    )
    return shared_with_to_json([str(target.id) for target in targets])


@router.post("/", response_model=WishResponse)
async def create_wish(
    data: WishCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """创建一条愿望 / 礼物（默认不共享，可指定共享成员）"""
    try:
        title = wish_service.validate_title(data.title)
        description = wish_service.validate_description(data.description)
        url = wish_service.validate_url(data.url)
        price = wish_service.validate_price(data.price)
        category = wish_service.validate_category(data.category)
        status = wish_service.validate_status(data.status)
        scope = wish_service.validate_scope(data.scope)
        effective_scope = wish_service.resolve_create_scope(
            scope,
            has_targets=any(str(item).strip() for item in data.shared_with),
        )
        shared_with_json = (
            await _resolve_targets_json(
                db,
                data.shared_with,
                creator_id=str(account.id),
                creator_group_id=account.group_id,
            )
            if effective_scope == "shared"
            else None
        )
    except wish_service.WishServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    item = WishItem(
        title=title,
        description=description,
        url=url,
        price=price,
        category=category,
        status=status,
        scope=effective_scope,
        shared_with=shared_with_json,
        created_by=str(account.id),
        group_id=None,
    )
    db.add(item)
    await db.flush()
    await notify_new_share(db, item, actor_id=account.id, domain="wish")
    await db.commit()
    await db.refresh(item)
    return WishResponse.from_orm_model(item)


@router.get("/", response_model=list[WishResponse])
async def list_wishes(
    status: Optional[str] = Query(None, description="按状态筛选 wanted/planned/received"),
    category: Optional[str] = Query(None, description="按分类筛选 wish/gift"),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取当前账号可见的愿望 / 礼物列表"""
    if status is not None:
        try:
            wish_service.validate_status(status)
        except wish_service.WishServiceError as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc
    if category is not None:
        try:
            wish_service.validate_category(category)
        except wish_service.WishServiceError as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc

    query = select(WishItem).where(
        build_access_filter(WishItem, account.id, account.group_id)
    )
    if status:
        query = query.where(WishItem.status == status)
    if category:
        query = query.where(WishItem.category == category)
    query = query.order_by(WishItem.created_at.desc(), WishItem.id.desc())
    result = await db.execute(query)
    return [WishResponse.from_orm_model(item) for item in result.scalars().all()]


@router.get("/{wish_id}", response_model=WishResponse)
async def get_wish(
    wish_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取单条愿望 / 礼物"""
    item = await db.get(WishItem, wish_id)
    if not item:
        raise HTTPException(status_code=404, detail="愿望不存在")
    if not can_access_item(item, account.id, account.group_id):
        raise HTTPException(status_code=403, detail="无权查看此愿望")
    return WishResponse.from_orm_model(item)


@router.put("/{wish_id}", response_model=WishResponse)
async def update_wish(
    wish_id: int,
    data: WishUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """编辑愿望 / 礼物（创建者或管理员）"""
    item = await db.get(WishItem, wish_id)
    if not item:
        raise HTTPException(status_code=404, detail="愿望不存在")
    if not can_modify_item(item, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权修改此愿望")

    before_share = share_snapshot(item)
    owner_id = item.created_by
    owner_group_id = await creator_group_id(
        db, owner_id, str(account.id), account.group_id
    )
    fields_set = data.model_fields_set
    try:
        scope = (
            wish_service.validate_scope(data.scope)
            if "scope" in fields_set
            else None
        )
        if "title" in fields_set and data.title is not None:
            item.title = wish_service.validate_title(data.title)
        if "description" in fields_set:
            item.description = wish_service.validate_description(data.description)
        if "url" in fields_set:
            item.url = wish_service.validate_url(data.url)
        if "price" in fields_set:
            item.price = wish_service.validate_price(data.price)
        if "category" in fields_set and data.category is not None:
            item.category = wish_service.validate_category(data.category)
        if "status" in fields_set and data.status is not None:
            item.status = wish_service.validate_status(data.status)

        if scope == "personal":
            # 显式不共享：清空共享成员
            item.scope = "personal"
            item.shared_with = None
        elif scope == "shared":
            if "shared_with" in fields_set:
                item.shared_with = await _resolve_targets_json(
                    db,
                    data.shared_with or [],
                    creator_id=owner_id,
                    creator_group_id=owner_group_id,
                )
            elif not shared_with_from_json(item.shared_with):
                raise wish_service.WishServiceError("共享时请至少选择一位共享成员")
            item.scope = "shared"
        elif "shared_with" in fields_set:
            raw_targets = data.shared_with or []
            if any(str(value).strip() for value in raw_targets):
                item.shared_with = await _resolve_targets_json(
                    db,
                    raw_targets,
                    creator_id=owner_id,
                    creator_group_id=owner_group_id,
                )
                item.scope = "shared"
            else:
                # 清空共享成员即取消共享
                item.scope = "personal"
                item.shared_with = None
    except wish_service.WishServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    # 愿望清单永远不挂家庭组（不支持组内共享）
    item.group_id = None
    item.updated_at = datetime.now(timezone.utc)
    await notify_new_share(
        db, item, actor_id=account.id, domain="wish", before=before_share
    )
    await db.commit()
    await db.refresh(item)
    return WishResponse.from_orm_model(item)


@router.post("/{wish_id}/status", response_model=WishResponse)
async def update_wish_status(
    wish_id: int,
    data: WishStatusUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """更新状态（创建者、共享成员或管理员都可以标记：想要 / 已准备 / 已实现）"""
    item = await db.get(WishItem, wish_id)
    if not item:
        raise HTTPException(status_code=404, detail="愿望不存在")
    if not (
        account.role == "admin"
        or can_access_item(item, account.id, account.group_id)
    ):
        raise HTTPException(status_code=403, detail="无权操作此愿望")
    try:
        item.status = wish_service.validate_status(data.status)
    except wish_service.WishServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    item.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(item)
    return WishResponse.from_orm_model(item)


@router.delete("/{wish_id}")
async def delete_wish(
    wish_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """删除愿望 / 礼物（创建者或管理员）"""
    item = await db.get(WishItem, wish_id)
    if not item:
        raise HTTPException(status_code=404, detail="愿望不存在")
    if not can_modify_item(item, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权删除此愿望")
    title = item.title
    await db.delete(item)
    await db.commit()
    return {"status": "ok", "message": f"已删除愿望「{title}」"}
