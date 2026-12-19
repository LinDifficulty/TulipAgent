"""购物清单 API 路由"""
import json
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, field_validator
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models.shopping import ShoppingItem
from ..models.account import Account
from ..auth import get_current_account
from ..sharing_utils import (
    apply_router_sharing_update,
    build_access_filter, can_access_item, can_modify_item, creator_group_id,
    shared_with_to_json, shared_with_from_json,
)
from ..services.notification_service import notify_new_share, share_snapshot

router = APIRouter(prefix="/api/shopping", tags=["shopping"])


# ==================== 请求/响应模型 ====================

class ShoppingItemCreate(BaseModel):
    name: str
    notes: Optional[str] = None
    category: str = "offline"  # online=网购, offline=线下
    scope: str = "shared"      # personal/shared
    shared_with: Optional[list[str]] = None  # 指定共享用户 ID 列表

    @field_validator("category")
    @classmethod
    def check_category(cls, v: str) -> str:
        if v not in ("online", "offline"):
            raise ValueError("分类必须为 online / offline")
        return v

    @field_validator("scope")
    @classmethod
    def check_scope(cls, v: str) -> str:
        if v not in ("personal", "shared"):
            raise ValueError("可见范围必须为 personal / shared")
        return v


class ShoppingItemUpdate(BaseModel):
    name: Optional[str] = None
    notes: Optional[str] = None
    category: Optional[str] = None
    purchased: Optional[bool] = None
    scope: Optional[str] = None
    shared_with: Optional[list[str]] = None

    @field_validator("category")
    @classmethod
    def check_category(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in ("online", "offline"):
            raise ValueError("分类必须为 online / offline")
        return v

    @field_validator("scope")
    @classmethod
    def check_scope(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in ("personal", "shared"):
            raise ValueError("可见范围必须为 personal / shared")
        return v


class ShoppingItemResponse(BaseModel):
    id: int
    name: str
    notes: Optional[str]
    category: str
    purchased: bool
    scope: str
    shared_with: Optional[list[str]] = None
    created_by: str
    group_id: Optional[int]
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True

    @classmethod
    def from_orm_model(cls, item: ShoppingItem) -> "ShoppingItemResponse":
        return cls(
            id=item.id,
            name=item.name,
            notes=item.notes,
            category=item.category,
            purchased=item.purchased,
            scope=item.scope,
            shared_with=shared_with_from_json(item.shared_with),
            created_by=item.created_by,
            group_id=item.group_id,
            created_at=item.created_at,
            updated_at=item.updated_at,
        )


# ==================== 辅助函数 ====================

def check_item_access(item: ShoppingItem, account: Account) -> bool:
    """检查是否具有读取权限（所有者、同组共享、指定共享）"""
    return can_access_item(item, account.id, account.group_id)


# ==================== 路由 ====================

@router.post("/", response_model=ShoppingItemResponse)
async def create_item(
    data: ShoppingItemCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """创建购物清单项"""
    item = ShoppingItem(
        name=data.name,
        notes=data.notes,
        category=data.category,
        scope=data.scope,
        shared_with=shared_with_to_json(data.shared_with) if data.scope == "shared" else None,
        created_by=str(account.id),
        group_id=account.group_id if (data.scope == "shared" and not data.shared_with) else None,
    )
    db.add(item)
    await db.flush()
    await notify_new_share(db, item, actor_id=account.id, domain="shopping")
    await db.commit()
    await db.refresh(item)
    return ShoppingItemResponse.from_orm_model(item)


@router.get("/", response_model=list[ShoppingItemResponse])
async def list_items(
    category: Optional[str] = Query(None, description="按分类筛选 online/offline"),
    purchased: Optional[bool] = Query(None, description="按购买状态筛选"),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取购物清单列表（同组共享 + 指定用户共享 + 个人）"""
    query = select(ShoppingItem)

    query = query.where(build_access_filter(ShoppingItem, account.id, account.group_id))

    if category:
        query = query.where(ShoppingItem.category == category)
    if purchased is not None:
        query = query.where(ShoppingItem.purchased == purchased)

    query = query.order_by(ShoppingItem.created_at.desc())
    result = await db.execute(query)
    return [ShoppingItemResponse.from_orm_model(r) for r in result.scalars().all()]


@router.get("/{item_id}", response_model=ShoppingItemResponse)
async def get_item(
    item_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取单条购物清单项"""
    item = await db.get(ShoppingItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="购物清单项不存在")
    if not check_item_access(item, account):
        raise HTTPException(status_code=403, detail="无权查看此购物清单项")
    return ShoppingItemResponse.from_orm_model(item)


@router.put("/{item_id}", response_model=ShoppingItemResponse)
async def update_item(
    item_id: int,
    data: ShoppingItemUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """更新购物清单项"""
    item = await db.get(ShoppingItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="购物清单项不存在")

    is_owner = item.created_by == str(account.id)
    is_admin = account.role == "admin"
    if not is_owner and not is_admin:
        raise HTTPException(status_code=403, detail="无权修改此购物清单项")

    before_share = share_snapshot(item)

    if data.name is not None:
        item.name = data.name
    if data.notes is not None:
        item.notes = data.notes
    if data.category is not None:
        item.category = data.category
    if data.purchased is not None:
        item.purchased = data.purchased
    apply_router_sharing_update(
        item,
        scope=data.scope,
        shared_with=data.shared_with,
        group_id=await creator_group_id(
            db, item.created_by, str(account.id), account.group_id
        ),
        fields_set=data.model_fields_set,
    )

    item.updated_at = datetime.now(timezone.utc)
    await notify_new_share(
        db, item, actor_id=account.id, domain="shopping", before=before_share
    )
    await db.commit()
    await db.refresh(item)
    return ShoppingItemResponse.from_orm_model(item)


@router.post("/{item_id}/purchase", response_model=ShoppingItemResponse)
async def toggle_purchased(
    item_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """切换购物清单项的购买状态"""
    item = await db.get(ShoppingItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="购物清单项不存在")

    if not (account.role == "admin" or can_access_item(item, account.id, account.group_id)):
        raise HTTPException(status_code=403, detail="无权操作此购物清单项")

    item.purchased = not item.purchased
    item.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(item)
    return ShoppingItemResponse.from_orm_model(item)


@router.delete("/{item_id}")
async def delete_item(
    item_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """删除购物清单项"""
    item = await db.get(ShoppingItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="购物清单项不存在")

    if not can_modify_item(item, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权删除此购物清单项")

    await db.delete(item)
    await db.commit()
    return {"status": "ok", "message": f"已删除「{item.name}」"}
