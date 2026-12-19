"""工作台偏好 API 路由 — 按账号持久化模块顺序与显隐状态

前端原先只把工作台模块顺序/显隐保存在 localStorage，现在同步到数据库，
同一账号在不同设备上可以共享同一份配置。

- GET  /api/workbench/preferences：读取当前账号的配置；从未保存过时返回
  {"modules": null}，由前端补齐默认模块（null 与已保存的空列表 [] 区分）。
- PUT  /api/workbench/preferences：整体替换当前账号的配置，保留顺序，单行 upsert。

模块的合法清单由前端维护，后端不硬编码模块 key，只校验 key 的格式、长度、
数量与唯一性，确保以后新增模块无需改动后端。
"""
import re
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_account
from ..database import get_db
from ..models.account import Account
from ..models.workbench_preference import WorkbenchPreference

router = APIRouter(prefix="/api/workbench", tags=["工作台"])

# 模块 key 格式：小写字母开头，后续只允许小写字母、数字、下划线和连字符
MODULE_KEY_PATTERN = r"^[a-z][a-z0-9_-]*$"
_MODULE_KEY_RE = re.compile(MODULE_KEY_PATTERN)
MODULE_KEY_MIN_LENGTH = 1
MODULE_KEY_MAX_LENGTH = 64
MAX_MODULES = 100


# ==================== 请求/响应模型 ====================

class ModulePreferenceItem(BaseModel):
    """单个工作台模块的顺序/显隐配置"""
    key: str = Field(
        min_length=MODULE_KEY_MIN_LENGTH,
        max_length=MODULE_KEY_MAX_LENGTH,
        pattern=MODULE_KEY_PATTERN,
    )
    visible: bool = True


class WorkbenchPreferencesUpdate(BaseModel):
    """更新工作台模块偏好（整体替换；modules 必填，清空需显式传 []）"""
    modules: list[ModulePreferenceItem] = Field(max_length=MAX_MODULES)

    @model_validator(mode="after")
    def check_unique_keys(self) -> "WorkbenchPreferencesUpdate":
        seen: set[str] = set()
        for item in self.modules:
            if item.key in seen:
                raise ValueError("模块配置中存在重复的模块")
            seen.add(item.key)
        return self


class WorkbenchPreferencesResponse(BaseModel):
    """工作台模块偏好响应；modules 为 null 表示该账号从未保存过配置"""
    modules: Optional[list[ModulePreferenceItem]] = None


# ==================== 辅助函数 ====================

async def _get_preference(
    db: AsyncSession, account_id: int
) -> Optional[WorkbenchPreference]:
    """查询指定账号的工作台偏好行"""
    result = await db.execute(
        select(WorkbenchPreference).where(
            WorkbenchPreference.account_id == account_id
        )
    )
    return result.scalar_one_or_none()


def _normalize_modules(raw) -> list[ModulePreferenceItem]:
    """把数据库里读出的任意值整理为合法的模块列表。

    对历史/损坏数据保持宽容：跳过非对象、非法 key、超长 key、重复 key 的条目；
    只有明确等于 False 的 visible 才视为隐藏，其余一律按显示处理。
    这样即使数据库里出现脏数据，GET 也不会因响应校验失败而返回 500。
    """
    if not isinstance(raw, list):
        return []
    seen: set[str] = set()
    modules: list[ModulePreferenceItem] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        key = entry.get("key")
        if not isinstance(key, str):
            continue
        if not (MODULE_KEY_MIN_LENGTH <= len(key) <= MODULE_KEY_MAX_LENGTH):
            continue
        if not _MODULE_KEY_RE.fullmatch(key) or key in seen:
            continue
        seen.add(key)
        modules.append(
            ModulePreferenceItem(
                key=key,
                visible=entry.get("visible") is not False,
            )
        )
    return modules


async def _update_existing(
    db: AsyncSession,
    preference: WorkbenchPreference,
    modules: list[dict],
) -> None:
    """更新已有偏好行并提交（显式刷新 updated_at）"""
    preference.modules = modules
    preference.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(preference)


# ==================== 路由 ====================

@router.get("/preferences", response_model=WorkbenchPreferencesResponse)
async def get_preferences(
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取当前账号的工作台模块偏好；从未保存过时 modules 为 null"""
    preference = await _get_preference(db, account.id)
    if preference is None:
        # null 表示「从未保存过」，与「已保存但为空列表」区分开：
        # 前端只在从未保存时才把旧版 localStorage 缓存迁移上来
        return WorkbenchPreferencesResponse(modules=None)
    return WorkbenchPreferencesResponse(modules=_normalize_modules(preference.modules))


@router.put("/preferences", response_model=WorkbenchPreferencesResponse)
async def update_preferences(
    data: WorkbenchPreferencesUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """保存当前账号的工作台模块偏好（整体替换，保留顺序）"""
    # 提前取出账号 ID：回滚会让同一会话里的 account 对象过期，之后再访问会触发异步懒加载
    account_id = account.id
    modules = [item.model_dump() for item in data.modules]

    preference = await _get_preference(db, account_id)
    if preference is None:
        preference = WorkbenchPreference(account_id=account_id, modules=modules)
        db.add(preference)
        try:
            await db.commit()
        except IntegrityError:
            # 并发请求同时为同一账号插入配置：回滚后改为更新已存在的那一行
            await db.rollback()
            preference = await _get_preference(db, account_id)
            if preference is None:
                raise HTTPException(
                    status_code=500, detail="保存工作台配置失败，请稍后重试"
                )
            await _update_existing(db, preference, modules)
        else:
            await db.refresh(preference)
    else:
        await _update_existing(db, preference, modules)

    return WorkbenchPreferencesResponse(modules=_normalize_modules(preference.modules))
