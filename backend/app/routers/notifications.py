"""消息通知 API 路由 — 通知列表、未读数、已读 / 删除"""
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_account
from ..database import get_db
from ..models.account import Account
from ..models.notification import Notification
from ..services.notification_service import link_from_json

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    """SQLite 取出的 UTC 时间没有时区信息，补上时区让前端能正确换算本地时间"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class NotificationResponse(BaseModel):
    """通知响应"""
    id: int
    kind: str
    title: str
    body: Optional[str] = None
    link: Optional[dict[str, Any]] = None
    read: bool
    read_at: Optional[datetime] = None
    created_at: datetime

    @classmethod
    def from_orm_model(cls, item: Notification) -> "NotificationResponse":
        return cls(
            id=item.id,
            kind=item.kind,
            title=item.title,
            body=item.body,
            link=link_from_json(item.link),
            read=item.read_at is not None,
            read_at=_as_utc(item.read_at),
            created_at=_as_utc(item.created_at) or datetime.now(timezone.utc),
        )


@router.get("/", response_model=list[NotificationResponse])
async def list_notifications(
    unread_only: bool = Query(False, description="只看未读"),
    limit: int = Query(50, ge=1, le=200),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取当前账号的通知列表（最新在前）"""
    query = select(Notification).where(Notification.account_id == account.id)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    query = query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit)
    result = await db.execute(query)
    return [NotificationResponse.from_orm_model(item) for item in result.scalars().all()]


@router.get("/unread-count")
async def get_unread_count(
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """当前账号未读通知数量"""
    count = await db.scalar(
        select(func.count(Notification.id)).where(
            Notification.account_id == account.id,
            Notification.read_at.is_(None),
        )
    )
    return {"count": int(count or 0)}


@router.post("/read-all")
async def mark_all_read(
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """全部标记为已读"""
    result = await db.execute(
        update(Notification)
        .where(Notification.account_id == account.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(timezone.utc))
    )
    await db.commit()
    return {"updated": int(result.rowcount or 0)}


@router.delete("/read")
async def clear_read(
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """清空已读通知"""
    result = await db.execute(
        delete(Notification).where(
            Notification.account_id == account.id,
            Notification.read_at.is_not(None),
        )
    )
    await db.commit()
    return {"deleted": int(result.rowcount or 0)}


@router.post("/{notification_id}/read", response_model=NotificationResponse)
async def mark_read(
    notification_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """标记单条通知为已读"""
    item = await db.get(Notification, notification_id)
    if not item or item.account_id != account.id:
        raise HTTPException(status_code=404, detail="通知不存在")
    if item.read_at is None:
        item.read_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(item)
    return NotificationResponse.from_orm_model(item)


@router.delete("/{notification_id}")
async def delete_notification(
    notification_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """删除单条通知"""
    item = await db.get(Notification, notification_id)
    if not item or item.account_id != account.id:
        raise HTTPException(status_code=404, detail="通知不存在")
    await db.delete(item)
    await db.commit()
    return {"status": "ok"}
