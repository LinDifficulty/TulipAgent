"""API 路由"""
from .chat import router as chat_router
from .events import router as events_router
from .todos import router as todos_router
# 快递功能已按需求停用（注释掉相关入口，文件保留以便恢复）
# from .packages import router as packages_router
from .anniversaries import router as anniversaries_router
from .work_logs import router as work_logs_router
from .rentals import router as rentals_router
from .tasks import router as tasks_router
from .llm import router as llm_router
from .auth import router as auth_router
from .admin import router as admin_router
from .memory import router as memory_router
from .shopping import router as shopping_router
from .menu import router as menu_router
from .app_update import router as app_update_router
from .workbench import router as workbench_router
from .notifications import router as notifications_router
from .wishes import router as wishes_router
from .voice import router as voice_router
from .search import router as search_router
from .offline import router as offline_router

__all__ = [
    "chat_router",
    "events_router",
    "todos_router",
    # "packages_router",
    "anniversaries_router",
    "work_logs_router",
    "rentals_router",
    "tasks_router",
    "llm_router",
    "auth_router",
    "admin_router",
    "memory_router",
    "shopping_router",
    "menu_router",
    "app_update_router",
    "workbench_router",
    "notifications_router",
    "wishes_router",
    "voice_router",
    "search_router",
    "offline_router",
]
