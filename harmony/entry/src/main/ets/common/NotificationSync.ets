import { common, wantAgent, Want, WantAgent } from '@kit.AbilityKit';
import { preferences } from '@kit.ArkData';
import { http } from '@kit.NetworkKit';
import { notificationManager } from '@kit.NotificationKit';
import { workScheduler } from '@kit.BackgroundTasksKit';
import { hilog } from '@kit.PerformanceAnalysisKit';

const DOMAIN: number = 0x0000;
const TAG: string = 'TulipSync';
const PREF_NAME: string = 'tulip_native';
const BUNDLE_NAME: string = 'com.tulipagent.app';
const ABILITY_NAME: string = 'EntryAbility';
const WORK_ABILITY_NAME: string = 'EntryWorkScheduler';
const WORK_ID: number = 1001;
// WorkScheduler 最小重复周期为 20 分钟，这里取 30 分钟
const REPEAT_CYCLE_MS: number = 30 * 60 * 1000;
const MAX_POSTS_PER_POLL: number = 3;

export interface NotificationLinkData {
  tab?: string;
  module?: string;
  session_id?: string;
  dialog?: string;
}

export interface NotificationItem {
  id: number;
  kind?: string;
  title: string;
  body?: string;
  link?: NotificationLinkData;
  read?: boolean;
}

let cachedPref: preferences.Preferences | null = null;

export async function getNativePref(context: common.Context): Promise<preferences.Preferences> {
  if (cachedPref === null) {
    try {
      const options: preferences.Options = { name: PREF_NAME };
      cachedPref = await preferences.getPreferences(context, options);
    } catch (err) {
      hilog.error(DOMAIN, TAG, 'getPreferences failed: %{public}s', JSON.stringify(err));
      throw new Error('getPreferences failed');
    }
  }
  return cachedPref;
}

export async function readPrefString(context: common.Context, key: string, defValue: string): Promise<string> {
  try {
    const pref = await getNativePref(context);
    const value = await pref.get(key, defValue);
    return typeof value === 'string' ? value : defValue;
  } catch (err) {
    return defValue;
  }
}

export async function writePrefString(context: common.Context, key: string, value: string): Promise<void> {
  try {
    const pref = await getNativePref(context);
    await pref.put(key, value);
    await pref.flush();
  } catch (err) {
    hilog.error(DOMAIN, TAG, 'writePrefString %{public}s failed: %{public}s', key, JSON.stringify(err));
  }
}

export async function writePrefNumber(context: common.Context, key: string, value: number): Promise<void> {
  try {
    const pref = await getNativePref(context);
    await pref.put(key, value);
    await pref.flush();
  } catch (err) {
    hilog.error(DOMAIN, TAG, 'writePrefNumber %{public}s failed: %{public}s', key, JSON.stringify(err));
  }
}

export async function removePrefKeys(context: common.Context, keys: string[]): Promise<void> {
  try {
    const pref = await getNativePref(context);
    for (let i = 0; i < keys.length; i++) {
      await pref.delete(keys[i]);
    }
    await pref.flush();
  } catch (err) {
    hilog.error(DOMAIN, TAG, 'removePrefKeys failed: %{public}s', JSON.stringify(err));
  }
}

/** 读取已通知水位（最后弹过系统通知的通知 id） */
export async function getLastNotifiedId(context: common.Context): Promise<number> {
  try {
    const pref = await getNativePref(context);
    const value = await pref.get('last_notified_id', 0);
    return typeof value === 'number' ? value : 0;
  } catch (err) {
    return 0;
  }
}

/** 推进已通知水位（只增不减） */
export async function bumpLastNotifiedId(context: common.Context, id: number): Promise<void> {
  const current = await getLastNotifiedId(context);
  if (id > current) {
    await writePrefNumber(context, 'last_notified_id', id);
  }
}

async function httpGet(url: string, token: string): Promise<string | null> {
  const request = http.createHttp();
  try {
    const headers: Record<string, string> = {
      'Authorization': 'Bearer ' + token,
      'Accept': 'application/json'
    };
    const options: http.HttpRequestOptions = {
      method: http.RequestMethod.GET,
      header: headers,
      connectTimeout: 10000,
      readTimeout: 15000
    };
    const response = await request.request(url, options);
    if (response.responseCode === 200 && typeof response.result === 'string') {
      return response.result as string;
    }
    return null;
  } catch (err) {
    return null;
  } finally {
    request.destroy();
  }
}

/**
 * 发布一条系统本地通知；点击后打开 EntryAbility 并带上 parameters.link。
 * 返回是否发布成功（用户关闭了通知权限时会返回 false）。
 */
export async function publishLocalNotification(
  context: common.Context,
  id: number,
  title: string,
  body: string,
  linkJson: string
): Promise<boolean> {
  try {
    let agent: WantAgent | undefined = undefined;
    if (linkJson.length > 0) {
      try {
        const params: Record<string, Object> = { 'link': linkJson };
        const want: Want = {
          bundleName: BUNDLE_NAME,
          abilityName: ABILITY_NAME,
          parameters: params
        };
        const info: wantAgent.WantAgentInfo = {
          wants: [want],
          actionType: wantAgent.OperationType.START_ABILITY,
          requestCode: id > 0 ? id : 1,
          wantAgentFlags: [wantAgent.WantAgentFlags.UPDATE_PRESENT_FLAG]
        };
        agent = await wantAgent.getWantAgent(info);
      } catch (err) {
        hilog.warn(DOMAIN, TAG, 'getWantAgent failed: %{public}s', JSON.stringify(err));
      }
    }
    const normalContent: notificationManager.NotificationBasicContent = {
      title: title.length > 0 ? title : 'TulipAgent',
      text: body,
      additionalText: ''
    };
    const content: notificationManager.NotificationContent = {
      notificationContentType: notificationManager.ContentType.NOTIFICATION_CONTENT_BASIC_TEXT,
      normal: normalContent
    };
    const request: notificationManager.NotificationRequest = {
      id: id > 0 ? id : Math.floor(Date.now() % 1000000) + 100000,
      content: content
    };
    if (agent !== undefined) {
      request.wantAgent = agent;
    }
    await notificationManager.publish(request);
    return true;
  } catch (err) {
    hilog.warn(DOMAIN, TAG, 'publish notification failed: %{public}s', JSON.stringify(err));
    return false;
  }
}

/**
 * 拉取一次未读通知（弹出新的系统通知）并刷新离线快照。
 * 由 WorkScheduler 后台任务、前台同步与登录后立即同步调用。
 */
export async function pollNativeOnce(context: common.Context): Promise<void> {
  const token = await readPrefString(context, 'token', '');
  const apiBase = await readPrefString(context, 'api_base', '');
  if (token.length === 0 || apiBase.length === 0) {
    return;
  }
  const base = apiBase.endsWith('/') ? apiBase.substring(0, apiBase.length - 1) : apiBase;

  // 1) 未读通知
  try {
    const body = await httpGet(base + '/api/notifications/?unread_only=true&limit=10', token);
    if (body !== null) {
      const items: NotificationItem[] = JSON.parse(body) as NotificationItem[];
      const lastId = await getLastNotifiedId(context);
      let maxSeen = lastId;
      const fresh: NotificationItem[] = [];
      for (let i = 0; i < items.length; i++) {
        const item = items[i];
        if (item.id > maxSeen) {
          maxSeen = item.id;
        }
        if (item.id > lastId && item.read !== true) {
          fresh.push(item);
        }
      }
      fresh.sort((a: NotificationItem, b: NotificationItem) => a.id - b.id);
      const limit = Math.min(fresh.length, MAX_POSTS_PER_POLL);
      for (let i = 0; i < limit; i++) {
        const item = fresh[i];
        let linkJson = '';
        if (item.link !== undefined && item.link !== null) {
          linkJson = JSON.stringify(item.link);
        }
        const text = item.body !== undefined ? item.body : '';
        await publishLocalNotification(context, item.id, item.title, text, linkJson);
      }
      if (maxSeen > lastId) {
        await writePrefNumber(context, 'last_notified_id', maxSeen);
      }
    }
  } catch (err) {
    hilog.warn(DOMAIN, TAG, 'poll notifications failed: %{public}s', JSON.stringify(err));
  }

  // 2) 离线快照（只读，断网时备用）
  try {
    const snapshot = await httpGet(base + '/api/offline/snapshot', token);
    if (snapshot !== null && snapshot.length > 0) {
      await writePrefString(context, 'offline_snapshot', snapshot);
      await writePrefNumber(context, 'offline_saved_at', Date.now());
    }
  } catch (err) {
    hilog.warn(DOMAIN, TAG, 'poll offline snapshot failed: %{public}s', JSON.stringify(err));
  }
}

function buildWorkInfo(): workScheduler.WorkInfo {
  const info: workScheduler.WorkInfo = {
    workId: WORK_ID,
    bundleName: BUNDLE_NAME,
    abilityName: WORK_ABILITY_NAME,
    isRepeat: true,
    repeatCycleTime: REPEAT_CYCLE_MS,
    isPersisted: true
  };
  return info;
}

/** 启动后台定时轮询（WorkScheduler，约每 30 分钟唤醒一次） */
export function startBackgroundSync(): void {
  try {
    workScheduler.startWork(buildWorkInfo());
  } catch (err) {
    hilog.warn(DOMAIN, TAG, 'startWork failed: %{public}s', JSON.stringify(err));
  }
}

export function stopBackgroundSync(): void {
  try {
    workScheduler.stopWork(buildWorkInfo(), true);
  } catch (err) {
    hilog.warn(DOMAIN, TAG, 'stopWork failed: %{public}s', JSON.stringify(err));
  }
}
