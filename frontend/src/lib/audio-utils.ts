/**
 * 电话模式语音采集与断句（VAD）工具（浏览器 / Android WebView / ArkWeb）
 *
 * 把麦克风音频实时转换成 16kHz 单声道 16-bit PCM，在本地按音量门限做端点检测：
 * 检测到开始说话后持续累积，停顿超过 SILENCE_END_MS 就切成一段完整话语（WAV），
 * 交给上层立刻调用 DeepSeek ASR 转写。浏览器有 getUserMedia 时用 Web Audio 采集；
 * Android App 远程加载明文 HTTP 页面没有 getUserMedia，回退到原生 AudioRecord 流式采集。
 */

import { startNativeVoiceStream } from "./native-bridge";

const TARGET_SAMPLE_RATE = 16000;
const FRAME_MS = 40;
const FRAME_SAMPLES = (TARGET_SAMPLE_RATE * FRAME_MS) / 1000; // 640
const PRE_ROLL_FRAMES = 7; // 说话开始前保留约 280ms，避免吞掉第一个字
const END_SILENCE_FRAMES = Math.ceil(650 / FRAME_MS); // 停顿约 0.65s 判定说完（像真人对话一样快速接话）
const MIN_SPEECH_FRAMES = Math.ceil(160 / FRAME_MS); // 少于 160ms 视为杂音
const SPEECH_CONFIRM_FRAMES = 2; // 连续 2 帧超过门限才进入说话状态
const MAX_UTTERANCE_FRAMES = Math.ceil(25000 / FRAME_MS); // 超过 25s 强制切段
const BASE_RMS_THRESHOLD = 0.016;
const MAX_RMS_THRESHOLD = 0.085;
// 说话过程中的「边说边转写」预览：每隔约 1.4s 把当前已说的整段音频送去识别
const PREVIEW_INTERVAL_FRAMES = Math.ceil(1400 / FRAME_MS);
const PREVIEW_MIN_SPEECH_FRAMES = Math.ceil(560 / FRAME_MS);
// AI 播报期间的「开口打断」检测：要求更响、持续更久，避免把扬声器回声当成用户说话
const BARGE_IN_THRESHOLD = 0.05;
const BARGE_IN_CONFIRM_FRAMES = 3;

const nowMs = () => Date.now();

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

function writeAscii(view: DataView, offset: number, text: string) {
  for (let i = 0; i < text.length; i += 1) {
    view.setUint8(offset + i, text.charCodeAt(i));
  }
}

/** 把 16-bit PCM 样本编码成 WAV Blob */
export function encodeWavFromPcm(
  pcm: Int16Array,
  sampleRate = TARGET_SAMPLE_RATE
): Blob {
  const dataSize = pcm.length * 2;
  const buffer = new ArrayBuffer(44 + dataSize);
  const view = new DataView(buffer);
  writeAscii(view, 0, "RIFF");
  view.setUint32(4, 36 + dataSize, true);
  writeAscii(view, 8, "WAVE");
  writeAscii(view, 12, "fmt ");
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // PCM format
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  writeAscii(view, 36, "data");
  view.setUint32(40, dataSize, true);
  for (let i = 0; i < pcm.length; i += 1) {
    view.setInt16(44 + i * 2, pcm[i], true);
  }
  return new Blob([buffer], { type: "audio/wav" });
}

function floatToInt16(samples: Float32Array): Int16Array {
  const out = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    out[i] = Math.round(s < 0 ? s * 0x8000 : s * 0x7fff);
  }
  return out;
}

function computeRms(frame: Int16Array): number {
  let sum = 0;
  for (let i = 0; i < frame.length; i += 1) {
    const value = frame[i] / 32768;
    sum += value * value;
  }
  return Math.sqrt(sum / frame.length);
}

function concatInt16(a: Int16Array, b: Int16Array): Int16Array {
  if (a.length === 0) return b;
  if (b.length === 0) return a;
  const out = new Int16Array(a.length + b.length);
  out.set(a, 0);
  out.set(b, a.length);
  return out;
}

function concatFrames(frames: Int16Array[]): Int16Array {
  let total = 0;
  for (const frame of frames) total += frame.length;
  const out = new Int16Array(total);
  let offset = 0;
  for (const frame of frames) {
    out.set(frame, offset);
    offset += frame.length;
  }
  return out;
}

export function pcmBytesToInt16(bytes: Uint8Array): Int16Array {
  const count = Math.floor(bytes.byteLength / 2);
  const view = new DataView(bytes.buffer, bytes.byteOffset, count * 2);
  const out = new Int16Array(count);
  for (let i = 0; i < count; i += 1) {
    out[i] = view.getInt16(i * 2, true);
  }
  return out;
}

/** 线性插值重采样器（例如 48kHz / 44.1kHz → 16kHz），跨数据块保持相位连续 */
class LinearResampler {
  private readonly ratio: number;
  private nextIndex = 0;
  private baseIndex = 0;
  private prevSample = 0;

  constructor(inputRate: number, outputRate: number) {
    this.ratio = inputRate / outputRate;
  }

  process(input: Int16Array): Int16Array {
    if (input.length === 0) return input;
    const end = this.baseIndex + input.length;
    const out: number[] = [];
    let index = this.nextIndex;
    while (index + 1 < end) {
      const floor = Math.floor(index);
      const i0 = floor - this.baseIndex;
      const frac = index - floor;
      const s0 = i0 < 0 ? this.prevSample : input[i0];
      const s1 = i0 + 1 < 0 ? this.prevSample : input[i0 + 1];
      out.push(Math.round(s0 + (s1 - s0) * frac));
      index += this.ratio;
    }
    this.nextIndex = index;
    this.prevSample = input[input.length - 1];
    this.baseIndex = end;
    return Int16Array.from(out);
  }
}

interface VadCallbacks {
  onUtterance: (wav: Blob) => void;
  /** 说话过程中的临时转写素材（整段已说话音频的快照，约每 1.4 秒一次） */
  onPreview?: (wav: Blob) => void;
  onLevel?: (level: number) => void;
  onSpeechChange?: (speaking: boolean) => void;
}

/**
 * 端点检测器：把连续的 16kHz PCM 切成一段段「话语」。
 * - 自适应底噪门限：安静时缓慢跟踪环境噪声，避免把风扇声当成人声
 * - 说话前保留一小段 pre-roll，说话后保留停顿尾巴，整段编码成 WAV 输出
 * - 说话期间定期回调 onPreview（整段快照），用于「边说边出字」的实时字幕
 * - setBargeIn(true) 进入「监听打断」模式：提高门限，AI 播报时检测用户是否开口
 */
class UtteranceDetector {
  private carry = new Int16Array(0);
  private preRoll: Int16Array[] = [];
  private utterance: Int16Array[] = [];
  private inSpeech = false;
  private voicedRun = 0;
  private silenceFrames = 0;
  private speechFrames = 0;
  private totalFrames = 0;
  private framesSincePreview = 0;
  private noiseFloor = 0.004;
  private lastLevelEmit = 0;
  private paused = false;
  private bargeIn = false;

  constructor(private readonly callbacks: VadCallbacks) {}

  push(chunk: Int16Array) {
    if (this.paused || chunk.length === 0) return;
    const merged = concatInt16(this.carry, chunk);
    let offset = 0;
    while (merged.length - offset >= FRAME_SAMPLES) {
      const frame = merged.slice(offset, offset + FRAME_SAMPLES);
      offset += FRAME_SAMPLES;
      this.processFrame(frame);
    }
    this.carry = merged.slice(offset);
  }

  private processFrame(frame: Int16Array) {
    const rms = computeRms(frame);
    const now = nowMs();
    if (this.callbacks.onLevel && now - this.lastLevelEmit >= 70) {
      this.lastLevelEmit = now;
      this.callbacks.onLevel(clamp(Math.sqrt(rms / 0.12), 0, 1));
    }
    const baseThreshold = clamp(
      this.noiseFloor * 3.0,
      BASE_RMS_THRESHOLD,
      MAX_RMS_THRESHOLD
    );
    const threshold = this.bargeIn
      ? Math.max(baseThreshold, BARGE_IN_THRESHOLD)
      : baseThreshold;
    const confirmFrames = this.bargeIn
      ? BARGE_IN_CONFIRM_FRAMES
      : SPEECH_CONFIRM_FRAMES;
    const voiced = rms >= threshold;

    if (!this.inSpeech) {
      if (!voiced) {
        this.noiseFloor = this.noiseFloor * 0.96 + rms * 0.04;
        this.voicedRun = 0;
        this.preRoll.push(frame);
        if (this.preRoll.length > PRE_ROLL_FRAMES) this.preRoll.shift();
        return;
      }
      this.voicedRun += 1;
      this.preRoll.push(frame);
      if (this.preRoll.length > PRE_ROLL_FRAMES + confirmFrames) {
        this.preRoll.shift();
      }
      if (this.voicedRun >= confirmFrames) {
        this.inSpeech = true;
        this.utterance = this.preRoll.slice();
        this.preRoll = [];
        this.silenceFrames = 0;
        this.totalFrames = 0;
        this.framesSincePreview = 0;
        this.speechFrames = this.voicedRun;
        this.voicedRun = 0;
        this.callbacks.onSpeechChange?.(true);
      }
      return;
    }

    this.utterance.push(frame);
    this.totalFrames += 1;
    this.framesSincePreview += 1;
    if (voiced) {
      this.silenceFrames = 0;
      this.speechFrames += 1;
    } else {
      this.silenceFrames += 1;
    }

    if (
      this.callbacks.onPreview &&
      this.framesSincePreview >= PREVIEW_INTERVAL_FRAMES &&
      this.speechFrames >= PREVIEW_MIN_SPEECH_FRAMES
    ) {
      this.framesSincePreview = 0;
      const snapshot = concatFrames(this.utterance);
      if (snapshot.length > 0) {
        this.callbacks.onPreview(encodeWavFromPcm(snapshot, TARGET_SAMPLE_RATE));
      }
    }

    if (this.silenceFrames >= END_SILENCE_FRAMES || this.totalFrames >= MAX_UTTERANCE_FRAMES) {
      if (this.speechFrames >= MIN_SPEECH_FRAMES) {
        this.finalize();
      } else {
        this.resetSpeech();
      }
    }
  }

  private finalize() {
    const pcm = concatFrames(this.utterance);
    this.resetSpeech();
    if (pcm.length > 0) {
      this.callbacks.onUtterance(encodeWavFromPcm(pcm, TARGET_SAMPLE_RATE));
    }
  }

  private resetSpeech() {
    const wasInSpeech = this.inSpeech;
    this.inSpeech = false;
    this.utterance = [];
    this.preRoll = [];
    this.voicedRun = 0;
    this.silenceFrames = 0;
    this.speechFrames = 0;
    this.totalFrames = 0;
    this.framesSincePreview = 0;
    this.carry = new Int16Array(0);
    if (wasInSpeech) this.callbacks.onSpeechChange?.(false);
  }

  pause() {
    this.paused = true;
    this.resetSpeech();
  }

  resume() {
    this.paused = false;
    this.resetSpeech();
  }

  /**
   * 开关「监听打断」模式：
   * - true：AI 正在思考/说话，提高门限检测用户是否直接开口（用于打断 AI）
   * - false：普通聆听模式
   * 打开时会清空尚未成句的采集状态；关闭时保留正在进行的语句（打断后继续转写用）。
   */
  setBargeIn(enabled: boolean) {
    if (this.bargeIn === enabled) return;
    this.bargeIn = enabled;
    if (enabled) {
      this.resetSpeech();
    }
  }

  flush() {
    if (this.inSpeech) {
      this.finalize();
    }
  }
}

export interface VoiceCallListenerHandle {
  /** 暂停监听并丢弃当前半句话（例如已静音） */
  pause(): void;
  /** 恢复监听（会重新计算底噪） */
  resume(): void;
  /** 立即把正在说的话切成一段输出（手动发送时用） */
  flush(): void;
  /**
   * 开关「监听打断」模式：AI 思考/播报时打开，提高门限检测用户是否直接开口，
   * 检测到后 onSpeechChange(true) 会立即通知上层打断 AI。
   */
  setBargeIn(enabled: boolean): void;
  /** 停止采集并释放麦克风 */
  stop(): void;
}

export interface VoiceCallListenerOptions {
  /** 检测到一段完整话语（16kHz 单声道 16-bit PCM WAV） */
  onUtterance: (wav: Blob) => void;
  /** 说话过程中的临时转写素材（约每 1.4 秒一次，整段已说话音频） */
  onPreview?: (wav: Blob) => void;
  /** 实时音量 0~1（已节流，约 14 次/秒） */
  onLevel?: (level: number) => void;
  /** 说话状态变化（开始/结束） */
  onSpeechChange?: (speaking: boolean) => void;
  /** 采集过程中出现错误（如原生录音线程异常） */
  onError?: (error: Error) => void;
}

/** 浏览器是否支持 Web Audio 实时采集（安全上下文 / localhost / ArkWeb） */
export function isWebVoiceSupported(): boolean {
  if (typeof window === "undefined" || typeof navigator === "undefined") {
    return false;
  }
  const w = window as unknown as {
    AudioContext?: typeof AudioContext;
    webkitAudioContext?: typeof AudioContext;
  };
  const hasAudioContext = !!(w.AudioContext || w.webkitAudioContext);
  return (
    hasAudioContext &&
    !!navigator.mediaDevices &&
    typeof navigator.mediaDevices.getUserMedia === "function"
  );
}

function stopTracks(stream: MediaStream) {
  stream.getTracks().forEach((track) => {
    try {
      track.stop();
    } catch {
      // 忽略
    }
  });
}

async function startWebVoiceListener(
  options: VoiceCallListenerOptions
): Promise<VoiceCallListenerHandle> {
  if (!isWebVoiceSupported()) {
    throw new Error("当前环境不支持录音");
  }
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });

  const w = window as unknown as {
    AudioContext?: typeof AudioContext;
    webkitAudioContext?: typeof AudioContext;
  };
  const AudioContextCtor = w.AudioContext || w.webkitAudioContext;
  if (!AudioContextCtor) {
    stopTracks(stream);
    throw new Error("当前环境不支持音频处理");
  }

  let audioCtx: AudioContext;
  try {
    audioCtx = new AudioContextCtor({ sampleRate: TARGET_SAMPLE_RATE });
  } catch {
    audioCtx = new AudioContextCtor();
  }
  if (audioCtx.state === "suspended") {
    try {
      await audioCtx.resume();
    } catch {
      // 某些 WebView 需要用户手势才能恢复，后续有声音时仍会触发
    }
  }

  const sourceRate = audioCtx.sampleRate || TARGET_SAMPLE_RATE;
  const detector = new UtteranceDetector(options);
  const resampler =
    sourceRate === TARGET_SAMPLE_RATE
      ? null
      : new LinearResampler(sourceRate, TARGET_SAMPLE_RATE);

  const source = audioCtx.createMediaStreamSource(stream);
  const processor = audioCtx.createScriptProcessor(2048, 1, 1);
  processor.onaudioprocess = (event) => {
    const input = event.inputBuffer.getChannelData(0);
    const pcm = floatToInt16(input);
    detector.push(resampler ? resampler.process(pcm) : pcm);
  };
  // 必须接到 destination 才会触发 onaudioprocess；增益为 0，避免把麦克风声音放出来
  const muteGain = audioCtx.createGain();
  muteGain.gain.value = 0;
  source.connect(processor);
  processor.connect(muteGain);
  muteGain.connect(audioCtx.destination);

  let stopped = false;
  const cleanup = () => {
    if (stopped) return;
    stopped = true;
    detector.pause();
    try {
      processor.onaudioprocess = null;
    } catch {
      // 忽略
    }
    try {
      source.disconnect();
      processor.disconnect();
      muteGain.disconnect();
    } catch {
      // 忽略
    }
    stopTracks(stream);
    void audioCtx.close().catch(() => {});
  };

  return {
    pause: () => detector.pause(),
    resume: () => {
      if (audioCtx.state === "suspended") {
        void audioCtx.resume().catch(() => {});
      }
      detector.resume();
    },
    flush: () => detector.flush(),
    setBargeIn: (enabled: boolean) => detector.setBargeIn(enabled),
    stop: cleanup,
  };
}

const NATIVE_POLL_INTERVAL_MS = 80;

async function startNativeVoiceListener(
  options: VoiceCallListenerOptions
): Promise<VoiceCallListenerHandle> {
  const stream = await startNativeVoiceStream();
  if (!stream) {
    throw new Error("当前环境不支持录音，请使用新版浏览器或 App");
  }
  const detector = new UtteranceDetector(options);
  let stopped = false;
  let timer: number | null = null;
  let oddByte: number | null = null;
  let errorReported = false;

  const tick = () => {
    timer = null;
    if (stopped) return;
    stream
      .pull()
      .then((bytes) => {
        if (stopped) return;
        if (bytes.length > 0) {
          let pending = bytes;
          if (oddByte !== null) {
            const merged = new Uint8Array(bytes.length + 1);
            merged[0] = oddByte;
            merged.set(bytes, 1);
            pending = merged;
            oddByte = null;
          }
          if (pending.length % 2 === 1) {
            oddByte = pending[pending.length - 1];
            pending = pending.subarray(0, pending.length - 1);
          }
          if (pending.length >= 2) {
            detector.push(pcmBytesToInt16(pending));
          }
        }
        if (!stopped) timer = window.setTimeout(tick, NATIVE_POLL_INTERVAL_MS);
      })
      .catch((error: unknown) => {
        if (stopped) return;
        if (!errorReported) {
          errorReported = true;
          options.onError?.(
            error instanceof Error ? error : new Error("麦克风采集出错")
          );
        }
        stopped = true;
        detector.pause();
        void stream.stop().catch(() => {});
      });
  };
  timer = window.setTimeout(tick, NATIVE_POLL_INTERVAL_MS);

  return {
    pause: () => detector.pause(),
    resume: () => detector.resume(),
    flush: () => detector.flush(),
    setBargeIn: (enabled: boolean) => detector.setBargeIn(enabled),
    stop: () => {
      if (stopped) return;
      stopped = true;
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
      detector.pause();
      void stream.stop().catch(() => {});
    },
  };
}

/**
 * 开始电话模式的实时语音监听：浏览器优先用 Web Audio；
 * 不可用时（例如 Android App 远程加载明文 HTTP 页面）回退到原生 AudioRecord 流式采集。
 */
export async function startVoiceCallListener(
  options: VoiceCallListenerOptions
): Promise<VoiceCallListenerHandle> {
  if (isWebVoiceSupported()) {
    return startWebVoiceListener(options);
  }
  return startNativeVoiceListener(options);
}

/** 时长格式化：0:07 / 1:50 */
export function formatDuration(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const minutes = Math.floor(safe / 60);
  const seconds = safe % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}
