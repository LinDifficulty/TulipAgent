import { WorkSchedulerExtensionAbility, workScheduler } from '@kit.BackgroundTasksKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { pollNativeOnce } from '../common/NotificationSync';

const DOMAIN: number = 0x0000;
const TAG: string = 'TulipWork';

/**
 * WorkScheduler 后台任务：系统约每 30 分钟唤醒一次，
 * 拉取未读通知并弹出系统本地通知，同时刷新离线快照。
 */
export default class EntryWorkScheduler extends WorkSchedulerExtensionAbility {
  onWorkStart(work: workScheduler.WorkInfo): void {
    hilog.info(DOMAIN, TAG, 'Work start: %{public}d', work.workId);
    pollNativeOnce(this.context).catch((err: Error) => {
      hilog.error(DOMAIN, TAG, 'Poll failed: %{public}s', err.message);
    });
  }

  onWorkStop(work: workScheduler.WorkInfo): void {
    hilog.info(DOMAIN, TAG, 'Work stop: %{public}d', work.workId);
  }
}
