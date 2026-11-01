"""共享功能通用工具 — 用于所有路由的 shared_with 查询和权限检查"""
import json
from typing import Optional
from sqlalchemy import false, or_


def shared_with_contains(shared_with_str: Optional[str], account_id: str) -> bool:
    """检查 account_id 是否在 shared_with JSON 数组中"""
    if not shared_with_str:
        return False
    try:
        ids = json.loads(shared_with_str)
        return account_id in ids
    except (json.JSONDecodeError, TypeError):
        return False


def shared_with_to_json(account_ids: Optional[list[str]]) -> Optional[str]:
    """将账号 ID 列表转为 JSON 字符串，用于存储到数据库"""
    if not account_ids:
        return None
    return json.dumps(account_ids, ensure_ascii=False)


def shared_with_from_json(shared_with_str: Optional[str]) -> list[str]:
    """将数据库 JSON 字符串解析为账号 ID 列表"""
    if not shared_with_str:
        return []
    try:
        return json.loads(shared_with_str)
    except (json.JSONDecodeError, TypeError):
        return []


def build_access_filter(model, account_id: str, group_id: Optional[int]):
    """
    构建列表查询的访问过滤条件。
    用户可以看到：
    1. 自己创建的
    2. 组内共享的（group_id 匹配）
    3. 指定共享给自己的（shared_with 包含自己的 ID）
    """
    conditions = [model.created_by == str(account_id)]
    if group_id is not None:
        conditions.append(model.group_id == group_id)
    # shared_with LIKE 匹配：JSON 数组中包含 account_id
    conditions.append(model.shared_with.like(f'%"{account_id}"%'))
    return or_(*conditions)


def can_access_item(item, account_id: str, group_id: Optional[int]) -> bool:
    """
    检查用户是否有权查看/操作某个项目。
    权限来源：创建者、组内共享、指定共享
    """
    if item.created_by == str(account_id):
        return True
    if group_id is not None and item.group_id == group_id:
        return True
    if shared_with_contains(item.shared_with, str(account_id)):
        return True
    return False


def can_modify_item(item, account_id: str, is_admin: bool) -> bool:
    """检查用户是否有权修改/删除某个项目（仅创建者或管理员）"""
    return item.created_by == str(account_id) or is_admin


def build_group_only_filter(model, group_id: Optional[int]):
    """
    构建「只按家庭组共享」数据的列表过滤条件（菜单库菜品就是这种模型）。

    数据归属家庭组而不是某个用户：同组所有成员都能看到并管理；
    没有加入家庭组的账号看不到任何数据。
    """
    if group_id is None:
        return false()
    return model.group_id == group_id


def can_access_group_item(item, group_id: Optional[int]) -> bool:
    """检查用户是否有权查看某个「只按家庭组共享」的项目"""
    return group_id is not None and item.group_id == group_id


def can_modify_group_item(item, group_id: Optional[int], is_admin: bool = False) -> bool:
    """检查用户是否有权修改/删除某个「只按家庭组共享」的项目。

    同组任何成员都可以修改，不区分创建者；管理员可跨组处理。
    """
    return is_admin or can_access_group_item(item, group_id)
