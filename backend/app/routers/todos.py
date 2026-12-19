"""待办事项 API 路由"""
import json
from datetime import datetime, date, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, or_, case
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import Todo
from ..models.account import Account
from ..auth import get_current_account
from ..sharing_utils import (
    apply_router_sharing_update,
    build_access_filter, can_access_item, can_modify_item, creator_group_id,
    shared_with_to_json, shared_with_from_json,
)
from ..services.notification_service import notify_new_share, share_snapshot

router = APIRouter(prefix="/api/todos", tags=["todos"])


class TodoCreate(BaseModel):
    """创建待办请求"""
    title: str
    description: Optional[str] = None
    due_date: Optional[str] = None  # YYYY-MM-DD
    priority: str = "medium"  # low/medium/high
    scope: str = "shared"  # personal/shared
    shared_with: Optional[list[str]] = None  # 指定共享用户 ID 列表


class TodoUpdate(BaseModel):
    """更新待办请求"""
    title: Optional[str] = None
    description: Optional[str] = None
    due_date: Optional[str] = None
    priority: Optional[str] = None
    completed: Optional[bool] = None
    scope: Optional[str] = None
    shared_with: Optional[list[str]] = None


class TodoResponse(BaseModel):
    """待办响应"""
    id: int
    title: str
    description: Optional[str]
    due_date: Optional[date]
    priority: str
    scope: str
    completed: bool
    completed_at: Optional[datetime]
    deleted: bool
    shared_with: Optional[list[str]] = None
    created_by: str
    created_at: datetime

    class Config:
        from_attributes = True

    @classmethod
    def from_orm_model(cls, todo: Todo) -> "TodoResponse":
        """从 ORM 模型构建响应，解析 shared_with JSON"""
        return cls(
            id=todo.id,
            title=todo.title,
            description=todo.description,
            due_date=todo.due_date,
            priority=todo.priority,
            scope=todo.scope,
            completed=todo.completed,
            completed_at=todo.completed_at,
            deleted=todo.deleted,
            shared_with=shared_with_from_json(todo.shared_with),
            created_by=todo.created_by,
            created_at=todo.created_at,
        )


@router.post("/", response_model=TodoResponse)
async def create_todo(
    todo_data: TodoCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """创建待办"""
    todo = Todo(
        title=todo_data.title,
        description=todo_data.description,
        due_date=datetime.strptime(todo_data.due_date, "%Y-%m-%d").date() if todo_data.due_date else None,
        priority=todo_data.priority,
        scope=todo_data.scope,
        shared_with=shared_with_to_json(todo_data.shared_with) if todo_data.scope == "shared" else None,
        created_by=str(account.id),
        group_id=account.group_id if (todo_data.scope == "shared" and not todo_data.shared_with) else None,
    )
    db.add(todo)
    await db.flush()
    await notify_new_share(db, todo, actor_id=account.id, domain="todo")
    await db.commit()
    await db.refresh(todo)
    return TodoResponse.from_orm_model(todo)


@router.get("/", response_model=list[TodoResponse])
async def list_todos(
    completed: bool = False,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取待办列表（同组共享 + 指定用户共享 + 个人）"""
    query = select(Todo)

    # 按用户组和指定用户过滤
    query = query.where(build_access_filter(Todo, account.id, account.group_id))

    # 始终过滤已删除的待办
    query = query.where(Todo.deleted == False)

    if completed:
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
    result = await db.execute(query)
    return [TodoResponse.from_orm_model(t) for t in result.scalars().all()]


@router.put("/{todo_id}", response_model=TodoResponse)
async def update_todo(
    todo_id: int,
    todo_data: TodoUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """更新待办"""
    todo = await db.get(Todo, todo_id)
    if not todo:
        raise HTTPException(status_code=404, detail="待办不存在")

    # 权限检查：仅创建者或管理员可编辑
    if not can_modify_item(todo, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权修改此待办")

    before_share = share_snapshot(todo)

    if todo_data.title is not None:
        todo.title = todo_data.title
    if todo_data.description is not None:
        todo.description = todo_data.description
    if todo_data.due_date is not None:
        if todo_data.due_date.strip() == "":
            todo.due_date = None
        else:
            todo.due_date = datetime.strptime(todo_data.due_date, "%Y-%m-%d").date()
    if todo_data.priority is not None:
        todo.priority = todo_data.priority
    if todo_data.completed is not None:
        todo.completed = todo_data.completed
        if todo_data.completed:
            todo.completed_at = datetime.now(timezone.utc)
        else:
            todo.completed_at = None
    apply_router_sharing_update(
        todo,
        scope=todo_data.scope,
        shared_with=todo_data.shared_with,
        group_id=await creator_group_id(
            db, todo.created_by, str(account.id), account.group_id
        ),
        fields_set=todo_data.model_fields_set,
    )

    await notify_new_share(
        db, todo, actor_id=account.id, domain="todo", before=before_share
    )
    await db.commit()
    await db.refresh(todo)
    return TodoResponse.from_orm_model(todo)


@router.post("/{todo_id}/complete", response_model=TodoResponse)
async def complete_todo(
    todo_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """完成待办"""
    todo = await db.get(Todo, todo_id)
    if not todo:
        raise HTTPException(status_code=404, detail="待办不存在")

    # 权限检查：创建者、管理员，或共享成员可操作
    if not (account.role == "admin" or can_access_item(todo, account.id, account.group_id)):
        raise HTTPException(status_code=403, detail="无权操作此待办")

    todo.completed = True
    todo.completed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(todo)
    return TodoResponse.from_orm_model(todo)


@router.post("/{todo_id}/restore", response_model=TodoResponse)
async def restore_todo(
    todo_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """恢复已归档的待办"""
    todo = await db.get(Todo, todo_id)
    if not todo:
        raise HTTPException(status_code=404, detail="待办不存在")

    # 权限检查：创建者、管理员，或共享成员可操作
    if not (account.role == "admin" or can_access_item(todo, account.id, account.group_id)):
        raise HTTPException(status_code=403, detail="无权操作此待办")

    todo.completed = False
    todo.completed_at = None
    await db.commit()
    await db.refresh(todo)
    return TodoResponse.from_orm_model(todo)


@router.delete("/{todo_id}")
async def delete_todo(
    todo_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """删除待办"""
    todo = await db.get(Todo, todo_id)
    if not todo:
        raise HTTPException(status_code=404, detail="待办不存在")

    # 权限检查：仅创建者或管理员可删除
    if not can_modify_item(todo, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权删除此待办")

    title = todo.title  # commit 前取出，避免 expire_on_commit=True 的会话触发惰性加载
    todo.deleted = True
    await db.commit()
    return {"status": "ok", "message": f"已删除「{title}」"}
