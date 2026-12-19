"""Agent 上下文 - 通过 contextvars 向工具传递账户信息"""
from contextvars import ContextVar

# 当前账户信息，由 chat router 在调用 agent 前设置
current_account_id: ContextVar[str | None] = ContextVar("current_account_id", default=None)
current_group_id: ContextVar[int | None] = ContextVar("current_group_id", default=None)
current_is_admin: ContextVar[bool] = ContextVar("current_is_admin", default=False)

# 本轮对话中 file_tool 生成的文件列表（router 初始化为 []，工具追加）
current_generated_files: ContextVar[list | None] = ContextVar(
    "current_generated_files", default=None
)

# 本条用户消息携带的附件 id（chat router 设置；rental_tool 的 scan_meter 默认读取它们）
current_attachment_ids: ContextVar[tuple[int, ...]] = ContextVar(
    "current_attachment_ids", default=()
)

# 电话模式情景（chat router 设置；None 表示普通文字聊天，非 None 时系统提示附加通话口吻要求）
current_call_scenario: ContextVar[str | None] = ContextVar(
    "current_call_scenario", default=None
)
