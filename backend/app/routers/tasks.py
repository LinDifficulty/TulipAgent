"""工作任务 API 路由"""
from datetime import datetime, date, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, field_validator
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models.task import Task
from ..models.account import Account
from ..auth import get_current_account

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


# ==================== 请求/响应模型 ====================

class TaskCreate(BaseModel):
    content: str
    start_date: Optional[str] = None  # YYYY-MM-DD, 默认今天
    end_date: Optional[str] = None    # YYYY-MM-DD, 默认空
    priority: str = "medium"          # low / medium / high
    progress: int = 0                 # 0-100

    @field_validator("priority")
    @classmethod
    def check_priority(cls, v: str) -> str:
        if v not in ("low", "medium", "high"):
            raise ValueError("优先级必须为 low / medium / high")
        return v

    @field_validator("progress")
    @classmethod
    def check_progress(cls, v: int) -> int:
        if v < 0 or v > 100:
            raise ValueError("进度必须在 0-100 之间")
        return v


class TaskUpdate(BaseModel):
    content: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    priority: Optional[str] = None
    progress: Optional[int] = None

    @field_validator("priority")
    @classmethod
    def check_priority(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in ("low", "medium", "high"):
            raise ValueError("优先级必须为 low / medium / high")
        return v

    @field_validator("progress")
    @classmethod
    def check_progress(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and (v < 0 or v > 100):
            raise ValueError("进度必须在 0-100 之间")
        return v


class TaskResponse(BaseModel):
    id: int
    content: str
    start_date: date
    end_date: Optional[date]
    priority: str
    progress: int
    archived: bool
    created_by: str
    group_id: Optional[int]
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


# ==================== 辅助函数 ====================

def parse_date(date_str: Optional[str]) -> Optional[date]:
    """将 YYYY-MM-DD 字符串解析为 date，失败抛 422"""
    if date_str is None:
        return None
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=422, detail=f"日期格式错误: {date_str}，应为 YYYY-MM-DD")


def check_task_access(task: Task, account: Account) -> bool:
    """检查是否具有读取权限（仅所有者）"""
    return task.created_by == str(account.id)


# ==================== 路由 ====================

@router.post("/", response_model=TaskResponse)
async def create_task(
    data: TaskCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """创建工作任务"""
    task = Task(
        content=data.content,
        start_date=parse_date(data.start_date) or date.today(),
        end_date=parse_date(data.end_date),
        priority=data.priority,
        progress=data.progress,
        created_by=str(account.id),
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)
    return task


@router.get("/", response_model=list[TaskResponse])
async def list_tasks(
    priority: Optional[str] = Query(None, description="按优先级筛选 low/medium/high"),
    archived: bool = Query(False, description="是否查询已归档任务"),
    limit: int = Query(200, ge=1, le=500),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取工作任务列表（仅自己的）"""
    query = select(Task).where(Task.created_by == str(account.id))

    # 按归档状态过滤
    query = query.where(Task.archived == archived)

    if priority:
        query = query.where(Task.priority == priority)

    query = query.order_by(Task.start_date.desc()).limit(limit)
    result = await db.execute(query)
    return result.scalars().all()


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
    if not check_task_access(task, account):
        raise HTTPException(status_code=403, detail="无权查看此工作任务")
    return task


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
    if task.created_by != str(account.id):
        raise HTTPException(status_code=403, detail="无权修改此工作任务")

    update_data = data.model_dump(exclude_unset=True)

    if data.content is not None:
        task.content = data.content
    if data.start_date is not None:
        task.start_date = parse_date(data.start_date)
    # end_date: distinguish "not sent" from "explicitly set to null (cleared)"
    if data.end_date is not None:
        task.end_date = parse_date(data.end_date)
    elif "end_date" in update_data:
        task.end_date = None  # explicitly cleared
    if data.priority is not None:
        task.priority = data.priority
    if data.progress is not None:
        task.progress = data.progress

    task.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(task)
    return task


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
    if task.created_by != str(account.id):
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

    is_owner = task.created_by == str(account.id)
    is_admin = account.role == "admin"
    if not is_owner and not is_admin:
        raise HTTPException(status_code=403, detail="无权操作此工作任务")

    task.archived = True
    task.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(task)
    return task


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

    is_owner = task.created_by == str(account.id)
    is_admin = account.role == "admin"
    if not is_owner and not is_admin:
        raise HTTPException(status_code=403, detail="无权操作此工作任务")

    task.archived = False
    task.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(task)
    return task
