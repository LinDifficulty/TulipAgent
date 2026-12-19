import { AbilityConstant, UIAbility, Want } from '@kit.AbilityKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { window } from '@kit.ArkUI';

const DOMAIN = 0x0000;

export default class EntryAbility extends UIAbility {
  /** 系统通知点击打开 App 时，把 Want 里的 link 交给页面（Index.ets 通过 @StorageLink 监听） */
  private handleWantLink(want: Want): void {
    if (!want || !want.parameters) {
      return;
    }
    const link = want.parameters.link;
    if (typeof link === 'string' && link.length > 0) {
      AppStorage.setOrCreate('pendingLink', link as string);
    }
  }

  onCreate(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    hilog.info(DOMAIN, 'TulipAgent', '%{public}s', 'Ability onCreate');
    this.handleWantLink(want);
  }

  onNewWant(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    hilog.info(DOMAIN, 'TulipAgent', '%{public}s', 'Ability onNewWant');
    this.handleWantLink(want);
  }

  onDestroy(): void {
    hilog.info(DOMAIN, 'TulipAgent', '%{public}s', 'Ability onDestroy');
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    hilog.info(DOMAIN, 'TulipAgent', '%{public}s', 'Ability onWindowStageCreate');

    windowStage.loadContent('pages/Index', (err) => {
      if (err.code) {
        hilog.error(DOMAIN, 'TulipAgent', 'Failed to load the content. Cause: %{public}s', JSON.stringify(err));
        return;
      }
      hilog.info(DOMAIN, 'TulipAgent', 'Succeeded in loading the content.');
    });
  }

  onWindowStageDestroy(): void {
    hilog.info(DOMAIN, 'TulipAgent', '%{public}s', 'Ability onWindowStageDestroy');
  }

  onForeground(): void {
    hilog.info(DOMAIN, 'TulipAgent', '%{public}s', 'Ability onForeground');
  }

  onBackground(): void {
    hilog.info(DOMAIN, 'TulipAgent', '%{public}s', 'Ability onBackground');
  }
}
