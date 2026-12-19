"""纪念日 API 路由"""
import json
from datetime import datetime, date, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import Anniversary
from ..models.account import Account
from ..auth import get_current_account
from ..sharing_utils import (
    apply_router_sharing_update,
    build_access_filter, can_access_item, can_modify_item, creator_group_id,
    shared_with_to_json, shared_with_from_json,
)
from ..services.notification_service import notify_new_share, share_snapshot

router = APIRouter(prefix="/api/anniversaries", tags=["anniversaries"])


class AnniversaryCreate(BaseModel):
    """创建纪念日请求"""
    title: str
    description: Optional[str] = None
    date: str  # YYYY-MM-DD
    repeat_rule: str = "yearly"  # yearly/monthly/none
    calendar_type: str = "solar"  # solar=公历, lunar=农历
    scope: str = "shared"  # personal/shared
    shared_with: Optional[list[str]] = None


class AnniversaryUpdate(BaseModel):
    """更新纪念日请求"""
    title: Optional[str] = None
    description: Optional[str] = None
    date: Optional[str] = None
    repeat_rule: Optional[str] = None
    calendar_type: Optional[str] = None
    scope: Optional[str] = None
    shared_with: Optional[list[str]] = None


class AnniversaryResponse(BaseModel):
    """纪念日响应"""
    id: int
    title: str
    description: Optional[str]
    date: date
    repeat_rule: str
    calendar_type: str
    scope: str
    shared_with: Optional[list[str]] = None
    created_by: str

    class Config:
        from_attributes = True

    @classmethod
    def from_orm_model(cls, item: Anniversary) -> "AnniversaryResponse":
        return cls(
            id=item.id,
            title=item.title,
            description=item.description,
            date=item.date,
            repeat_rule=item.repeat_rule,
            calendar_type=item.calendar_type,
            scope=item.scope,
            shared_with=shared_with_from_json(item.shared_with),
            created_by=item.created_by,
        )


@router.post("/", response_model=AnniversaryResponse)
async def create_anniversary(
    data: AnniversaryCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """创建纪念日"""
    anniversary = Anniversary(
        title=data.title,
        description=data.description,
        date=datetime.strptime(data.date, "%Y-%m-%d").date(),
        repeat_rule=data.repeat_rule,
        calendar_type=data.calendar_type,
        scope=data.scope,
        shared_with=shared_with_to_json(data.shared_with) if data.scope == "shared" else None,
        created_by=str(account.id),
        group_id=account.group_id if (data.scope == "shared" and not data.shared_with) else None,
    )
    db.add(anniversary)
    await db.flush()
    await notify_new_share(db, anniversary, actor_id=account.id, domain="anniversary")
    await db.commit()
    await db.refresh(anniversary)
    return AnniversaryResponse.from_orm_model(anniversary)


@router.get("/", response_model=list[AnniversaryResponse])
async def list_anniversaries(
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取纪念日列表（同组共享 + 指定用户共享 + 个人）"""
    query = select(Anniversary)

    query = query.where(build_access_filter(Anniversary, account.id, account.group_id))

    query = query.order_by(Anniversary.date)
    result = await db.execute(query)
    return [AnniversaryResponse.from_orm_model(r) for r in result.scalars().all()]


@router.get("/{anniversary_id}", response_model=AnniversaryResponse)
async def get_anniversary(
    anniversary_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取单个纪念日"""
    anniversary = await db.get(Anniversary, anniversary_id)
    if not anniversary:
        raise HTTPException(status_code=404, detail="纪念日不存在")

    # 权限检查：自己创建的、同组共享的、或指定共享的均可访问
    if not can_access_item(anniversary, account.id, account.group_id):
        raise HTTPException(status_code=403, detail="无权访问此纪念日")

    return AnniversaryResponse.from_orm_model(anniversary)


@router.put("/{anniversary_id}", response_model=AnniversaryResponse)
async def update_anniversary(
    anniversary_id: int,
    data: AnniversaryUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """更新纪念日"""
    anniversary = await db.get(Anniversary, anniversary_id)
    if not anniversary:
        raise HTTPException(status_code=404, detail="纪念日不存在")

    # 权限检查：仅创建者或管理员可修改
    if not can_modify_item(anniversary, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权修改此纪念日")

    before_share = share_snapshot(anniversary)

    if data.title is not None:
        anniversary.title = data.title
    if data.description is not None:
        anniversary.description = data.description
    if data.date is not None:
        anniversary.date = datetime.strptime(data.date, "%Y-%m-%d").date()
    if data.repeat_rule is not None:
        anniversary.repeat_rule = data.repeat_rule
    if data.calendar_type is not None:
        anniversary.calendar_type = data.calendar_type
    apply_router_sharing_update(
        anniversary,
        scope=data.scope,
        shared_with=data.shared_with,
        group_id=await creator_group_id(
            db, anniversary.created_by, str(account.id), account.group_id
        ),
        fields_set=data.model_fields_set,
    )

    anniversary.updated_at = datetime.now(timezone.utc)
    await notify_new_share(
        db, anniversary, actor_id=account.id, domain="anniversary", before=before_share
    )
    await db.commit()
    await db.refresh(anniversary)
    return AnniversaryResponse.from_orm_model(anniversary)


@router.delete("/{anniversary_id}")
async def delete_anniversary(
    anniversary_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """删除纪念日"""
    anniversary = await db.get(Anniversary, anniversary_id)
    if not anniversary:
        raise HTTPException(status_code=404, detail="纪念日不存在")

    # 权限检查：仅创建者或管理员可删除
    if not can_modify_item(anniversary, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权删除此纪念日")

    title = anniversary.title
    await db.delete(anniversary)
    await db.commit()
    return {"status": "ok", "message": f"已删除纪念日「{title}」"}

