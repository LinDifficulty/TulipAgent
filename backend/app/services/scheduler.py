"""定时任务调度器 — 扫描到期提醒并写入站内通知"""
import logging
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from ..config import get_settings
from ..database import async_session_factory
from .notification_service import scan_reminders

logger = logging.getLogger(__name__)

# 全局调度器实例
scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")


# ==================== 快递状态刷新（已停用，按需求注释掉） ====================
#
# import json
# from datetime import timezone
# from sqlalchemy import select
# from ..models import Package
# from .package_service import refresh_package_status
#
#
# async def refresh_all_packages():
#     """刷新所有快递状态（包括已签收和查询失败的）"""
#     async with async_session_factory() as session:
#         query = select(Package)
#         result = await session.execute(query)
#         packages = result.scalars().all()
#         if not packages:
#             logger.info("没有需要刷新的快递")
#             return
#         refreshed = 0
#         for pkg in packages:
#             try:
#                 data = await refresh_package_status(
#                     pkg.carrier_code or "unknown", pkg.tracking_number, pkg.phone
#                 )
#                 pkg.status = data["status"]
#                 pkg.last_update = data["last_update"]
#                 pkg.tracking_info = json.dumps(
#                     data["tracking_info"], ensure_ascii=False
#                 )
#                 pkg.updated_at = datetime.now(timezone.utc)
#                 refreshed += 1
#             except Exception as e:
#                 logger.error(f"刷新快递 {pkg.tracking_number} 失败: {e}")
#         await session.commit()
#         logger.info(f"快递状态刷新完成，成功 {refreshed}/{len(packages)}")


async def scan_reminders_job() -> None:
    """每分钟扫描一次到期提醒（日程 / 待办 / 纪念日 / 工作任务）"""
    try:
        async with async_session_factory() as session:
            counts = await scan_reminders(session)
            created = sum(counts.values())
            if created:
                logger.info("提醒扫描完成：新建 %s 条通知 %s", created, counts)
    except Exception:
        logger.exception("提醒扫描任务失败")


def start_scheduler():
    """启动定时任务调度器"""
    if scheduler.running:
        return

    settings = get_settings()
    interval = max(10, int(settings.NOTIFICATION_SCAN_INTERVAL_SECONDS or 60))

    # 到期提醒扫描（替代已停用的快递刷新任务）
    scheduler.add_job(
        scan_reminders_job,
        trigger=IntervalTrigger(seconds=interval),
        id="scan_reminders",
        name="扫描到期提醒",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(),  # 启动后立即扫描一次，之后按间隔执行
    )

    scheduler.start()
    logger.info("定时任务调度器已启动，每 %s 秒扫描到期提醒", interval)


def stop_scheduler():
    """停止定时任务调度器"""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("定时任务调度器已停止")
