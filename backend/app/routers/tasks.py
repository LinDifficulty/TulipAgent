"""工作任务 API 路由"""
from datetime import datetime, date, timedelta, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models.task import Task
from ..models.account import Account
from ..auth import get_current_account
from ..sharing_utils import (
    build_access_filter,
    can_access_item,
    can_modify_item,
    creator_group_id,
    shared_with_to_json,
    shared_with_from_json,
)
from ..services.notification_service import notify_new_share, share_snapshot

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

SHANGHAI_TZ = timezone(timedelta(hours=8))
PRIORITIES = ("low", "medium", "high")


def _today_shanghai() -> date:
    return datetime.now(SHANGHAI_TZ).date()


# ==================== 请求/响应模型 ====================

class TaskCreate(BaseModel):
    content: str
    start_date: Optional[str] = None  # YYYY-MM-DD, 默认今天
    end_date: Optional[str] = None    # YYYY-MM-DD, 默认空
    priority: str = "medium"          # low / medium / high
    progress: int = 0                 # 0-100
    scope: str = "shared"             # personal / shared
    shared_with: Optional[list[str]] = None

    @field_validator("priority")
    @classmethod
    def check_priority(cls, v: str) -> str:
        if v not in PRIORITIES:
            raise ValueError("优先级必须为 low / medium / high")
        return v

    @field_validator("progress")
    @classmethod
    def check_progress(cls, v: int) -> int:
        if v < 0 or v > 100:
            raise ValueError("进度必须在 0-100 之间")
        return v

    @field_validator("scope")
    @classmethod
    def check_scope(cls, v: str) -> str:
        if v not in ("personal", "shared"):
            raise ValueError("可见范围必须为 personal / shared")
        return v


class TaskUpdate(BaseModel):
    content: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    priority: Optional[str] = None
    progress: Optional[int] = None
    scope: Optional[str] = None
    shared_with: Optional[list[str]] = None

    @field_validator("priority")
    @classmethod
    def check_priority(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in PRIORITIES:
            raise ValueError("优先级必须为 low / medium / high")
        return v

    @field_validator("progress")
    @classmethod
    def check_progress(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and (v < 0 or v > 100):
            raise ValueError("进度必须在 0-100 之间")
        return v

    @field_validator("scope")
    @classmethod
    def check_scope(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in ("personal", "shared"):
            raise ValueError("可见范围必须为 personal / shared")
        return v


class TaskResponse(BaseModel):
    id: int
    content: str
    start_date: date
    end_date: Optional[date]
    priority: str
    progress: int
    archived: bool
    scope: str
    shared_with: list[str] = Field(default_factory=list)
    created_by: str
    group_id: Optional[int]
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True

    @classmethod
    def from_orm_model(cls, task: Task) -> "TaskResponse":
        return cls(
            id=task.id,
            content=task.content,
            start_date=task.start_date,
            end_date=task.end_date,
            priority=task.priority,
            progress=task.progress,
            archived=task.archived,
            scope=task.scope,
            shared_with=shared_with_from_json(task.shared_with),
            created_by=task.created_by,
            group_id=task.group_id,
            created_at=task.created_at,
            updated_at=task.updated_at,
        )


# ==================== 辅助函数 ====================

def parse_date(date_str: Optional[str]) -> Optional[date]:
    """将 YYYY-MM-DD 字符串解析为 date，失败抛 422"""
    if date_str is None:
        return None
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=422, detail=f"日期格式错误: {date_str}，应为 YYYY-MM-DD")


# ==================== 路由 ====================

@router.post("/", response_model=TaskResponse)
async def create_task(
    data: TaskCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """创建工作任务"""
    shared_with_json = (
        shared_with_to_json(data.shared_with)
        if data.scope == "shared" and data.shared_with
        else None
    )
    task = Task(
        content=data.content,
        start_date=parse_date(data.start_date) or _today_shanghai(),
        end_date=parse_date(data.end_date),
        priority=data.priority,
        progress=data.progress,
        scope=data.scope,
        shared_with=shared_with_json,
        created_by=str(account.id),
        group_id=(
            account.group_id
            if data.scope == "shared" and not shared_with_json
            else None
        ),
    )
    db.add(task)
    await db.flush()
    await notify_new_share(db, task, actor_id=account.id, domain="task")
    await db.commit()
    await db.refresh(task)
    return TaskResponse.from_orm_model(task)


@router.get("/", response_model=list[TaskResponse])
async def list_tasks(
    priority: Optional[str] = Query(None, description="按优先级筛选 low/medium/high"),
    archived: bool = Query(False, description="是否查询已归档任务"),
    limit: int = Query(200, ge=1, le=500),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取工作任务列表（同组共享 + 指定用户共享 + 个人）"""
    query = select(Task).where(
        build_access_filter(Task, str(account.id), account.group_id)
    )

    # 按归档状态过滤
    query = query.where(Task.archived == archived)

    if priority:
        query = query.where(Task.priority == priority)

    query = query.order_by(Task.start_date.desc()).limit(limit)
    result = await db.execute(query)
    return [TaskResponse.from_orm_model(task) for task in result.scalars().all()]


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取单条工作任务"""
    task = await db.get(Task, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="工作任务不存在")
    if not can_access_item(task, account.id, account.group_id):
        raise HTTPException(status_code=403, detail="无权查看此工作任务")
    return TaskResponse.from_orm_model(task)


@router.put("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: int,
    data: TaskUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """更新工作任务"""
    task = await db.get(Task, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="工作任务不存在")
    if not can_modify_item(task, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权修改此工作任务")

    before_share = share_snapshot(task)
    fields = data.model_fields_set

    if "content" in fields and data.content is not None:
        content = data.content.strip()
        if not content:
            raise HTTPException(status_code=422, detail="任务内容不能为空")
        task.content = content
    if "start_date" in fields and data.start_date is not None:
        task.start_date = parse_date(data.start_date) or _today_shanghai()
    # end_date: distinguish "not sent" from "explicitly set to null (cleared)"
    if "end_date" in fields:
        task.end_date = parse_date(data.end_date)
    if "priority" in fields and data.priority is not None:
        task.priority = data.priority
    if "progress" in fields and data.progress is not None:
        task.progress = data.progress

    if "scope" in fields or "shared_with" in fields:
        effective_scope = (
            data.scope
            if "scope" in fields and data.scope is not None
            else (
                "shared"
                if "shared_with" in fields and data.shared_with
                else task.scope
            )
        )
        if "shared_with" in fields:
            effective_shared = (
                shared_with_to_json(data.shared_with)
                if data.shared_with
                else None
            )
        else:
            effective_shared = task.shared_with

        if effective_scope == "personal":
            task.scope = "personal"
            task.shared_with = None
            task.group_id = None
        else:
            task.scope = "shared"
            task.shared_with = effective_shared
            task.group_id = (
                None
                if effective_shared
                else await creator_group_id(
                    db, task.created_by, str(account.id), account.group_id
                )
            )

    task.updated_at = datetime.now(timezone.utc)
    await notify_new_share(
        db, task, actor_id=account.id, domain="task", before=before_share
    )
    await db.commit()
    await db.refresh(task)
    return TaskResponse.from_orm_model(task)


@router.delete("/{task_id}")
async def delete_task(
    task_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """删除工作任务"""
    task = await db.get(Task, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="工作任务不存在")
    if not can_modify_item(task, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权删除此工作任务")

    await db.delete(task)
    await db.commit()
    return {"status": "ok", "message": "已删除工作任务"}


@router.post("/{task_id}/archive", response_model=TaskResponse)
async def archive_task(
    task_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """归档已完成的工作任务"""
    task = await db.get(Task, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="工作任务不存在")

    if not can_modify_item(task, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权操作此工作任务")

    task.archived = True
    task.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(task)
    return TaskResponse.from_orm_model(task)


@router.post("/{task_id}/restore", response_model=TaskResponse)
async def restore_task(
    task_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """恢复已归档的工作任务"""
    task = await db.get(Task, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="工作任务不存在")

    if not can_modify_item(task, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权操作此工作任务")

    task.archived = False
    task.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(task)
    return TaskResponse.from_orm_model(task)
