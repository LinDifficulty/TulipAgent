import { audio } from '@kit.AudioKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { hilog } from '@kit.PerformanceAnalysisKit';

const DOMAIN: number = 0x0000;
const TAG: string = 'TulipVoice';
export const VOICE_STREAM_SAMPLE_RATE: number = 16000;
// 未拉取数据时的本地缓存上限（约 30 秒 16kHz 单声道 PCM16），防止前端异常时内存增长
const MAX_QUEUED_BYTES: number = VOICE_STREAM_SAMPLE_RATE * 2 * 30;

export type VoiceStreamState = 'idle' | 'starting' | 'capturing' | 'error';

/**
 * 电话模式原生流式录音（对应 Android 的 VoiceCapture）：
 * AudioCapturer 以 16kHz 单声道 16-bit PCM 持续采集，前端定时拉取增量做本地断句（VAD）。
 * 明文 HTTP 页面在 ArkWeb 中不是安全上下文，没有 navigator.mediaDevices，只能走这里。
 */
export class VoiceCapture {
  private capturer: audio.AudioCapturer | null = null;
  private chunks: Uint8Array[] = [];
  private queuedBytes: number = 0;
  private state: VoiceStreamState = 'idle';
  private errorMessage: string = '';
  // 会话号：停止/重新开始后，尚未完成的 start() 会自动放弃已创建的采集器
  private session: number = 0;

  getState(): VoiceStreamState {
    return this.state;
  }

  getErrorMessage(): string {
    return this.errorMessage;
  }

  isCapturing(): boolean {
    return this.state === 'capturing';
  }

  async start(): Promise<void> {
    if (this.state === 'starting' || this.state === 'capturing') {
      return;
    }
    const session = ++this.session;
    this.state = 'starting';
    this.errorMessage = '';
    this.chunks = [];
    this.queuedBytes = 0;

    let capturer: audio.AudioCapturer | null = null;
    try {
      try {
        capturer = await this.createCapturer(audio.SourceType.SOURCE_TYPE_VOICE_COMMUNICATION);
      } catch (err) {
        hilog.warn(DOMAIN, TAG, 'Voice communication source failed, fallback to mic: %{public}s', JSON.stringify(err));
        capturer = await this.createCapturer(audio.SourceType.SOURCE_TYPE_MIC);
      }
      if (session !== this.session) {
        await this.releaseCapturer(capturer);
        return;
      }
      const activeCapturer = capturer;
      activeCapturer.on('readData', (buffer: ArrayBuffer) => {
        if (this.capturer !== activeCapturer) {
          return;
        }
        const copy = new Uint8Array(buffer).slice();
        this.chunks.push(copy);
        this.queuedBytes += copy.length;
        while (this.queuedBytes > MAX_QUEUED_BYTES && this.chunks.length > 1) {
          const dropped = this.chunks.shift();
          if (dropped !== undefined) {
            this.queuedBytes -= dropped.length;
          }
        }
      });
      this.capturer = activeCapturer;
      await activeCapturer.start();
      if (session !== this.session) {
        return;
      }
      this.state = 'capturing';
    } catch (err) {
      const error = err as BusinessError;
      hilog.error(DOMAIN, TAG, 'Start audio capture failed: %{public}s', JSON.stringify(error));
      const failedCapturer = this.capturer;
      this.capturer = null;
      if (failedCapturer !== null) {
        await this.releaseCapturer(failedCapturer);
      } else if (capturer !== null) {
        await this.releaseCapturer(capturer);
      }
      if (session === this.session) {
        this.state = 'error';
        this.errorMessage = '无法开始录音，请检查麦克风权限或是否被占用';
      }
    }
  }

  private createCapturer(source: audio.SourceType): Promise<audio.AudioCapturer> {
    const streamInfo: audio.AudioStreamInfo = {
      samplingRate: audio.AudioSamplingRate.SAMPLE_RATE_16000,
      channels: audio.AudioChannel.CHANNEL_1,
      sampleFormat: audio.AudioSampleFormat.SAMPLE_FORMAT_S16LE,
      encodingType: audio.AudioEncodingType.ENCODING_TYPE_RAW
    };
    const capturerInfo: audio.AudioCapturerInfo = {
      source: source,
      capturerFlags: 0
    };
    const options: audio.AudioCapturerOptions = {
      streamInfo: streamInfo,
      capturerInfo: capturerInfo
    };
    return audio.createAudioCapturer(options);
  }

  /** 取出自上次调用以来采集到的 PCM16LE 字节 */
  drain(): Uint8Array {
    if (this.chunks.length === 0) {
      return new Uint8Array(0);
    }
    const merged = new Uint8Array(this.queuedBytes);
    let offset = 0;
    for (let i = 0; i < this.chunks.length; i++) {
      merged.set(this.chunks[i], offset);
      offset += this.chunks[i].length;
    }
    this.chunks = [];
    this.queuedBytes = 0;
    return merged;
  }

  /** 停止采集并返回剩余 PCM 字节 */
  stop(): Uint8Array {
    this.session += 1;
    const rest = this.drain();
    const capturer = this.capturer;
    this.capturer = null;
    this.state = 'idle';
    this.errorMessage = '';
    if (capturer !== null) {
      this.releaseCapturer(capturer);
    }
    return rest;
  }

  private async releaseCapturer(capturer: audio.AudioCapturer): Promise<void> {
    try {
      capturer.off('readData');
    } catch (err) {
      // 忽略
    }
    try {
      await capturer.stop();
    } catch (err) {
      // 可能尚未开始采集或已经停止，忽略
    }
    try {
      await capturer.release();
    } catch (err) {
      const error = err as BusinessError;
      hilog.warn(DOMAIN, TAG, 'Release capturer failed: %{public}s', JSON.stringify(error));
    }
  }
}
