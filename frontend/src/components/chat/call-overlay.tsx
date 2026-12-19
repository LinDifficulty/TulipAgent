"use client";

import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { createPortal } from "react-dom";
import {
  ArrowUp,
  Check,
  LayoutGrid,
  Mic,
  MicOff,
  MoreHorizontal,
  RefreshCw,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import {
  createVoiceTtsStream,
  streamChatMessage,
  synthesizeVoice,
  transcribeVoice,
  type ChatStreamDone,
  type VoiceStatus,
  type VoiceTtsStream,
} from "@/lib/api";
import {
  formatDuration,
  pcmBytesToInt16,
  startVoiceCallListener,
  type VoiceCallListenerHandle,
} from "@/lib/audio-utils";
import { showToast } from "@/lib/toast";

/** 一轮电话对话的结果，用于同步到聊天消息列表 */
export interface CallTurnResult {
  userText: string;
  assistantText: string;
  reasoning: string;
  reasoningMs: number | null;
  sessionId: string;
}

interface CallOverlayProps {
  open: boolean;
  onClose: () => void;
  sessionId: string | null;
  voiceStatus: VoiceStatus | null;
  onTurnComplete: (turn: CallTurnResult) => void;
}

type CallStage =
  | "starting"
  | "listening"
  | "hearing"
  | "transcribing"
  | "thinking"
  | "speaking"
  | "muted"
  | "error";

type TurnPhase = "idle" | "thinking" | "speaking";

const SCENARIO_STORAGE_KEY = "tulip_call_scenario";
const AUTO_SPEAK_STORAGE_KEY = "tulip_call_autospeak";
const VOICE_STORAGE_KEY = "tulip_call_voice";
const BARGE_IN_STORAGE_KEY = "tulip_call_bargein";
// 说完后再等一小会儿就发送（豆包式的快速接话；期间用户继续说话会自动取消发送）
const AUTO_SEND_DELAY_MS = 220;
// DeepSeek 流式 TTS 输出 24kHz / 16-bit / 单声道 PCM
const DEEPSEEK_TTS_SAMPLE_RATE = 24000;

const CALL_SCENARIOS = [
  { id: "daily", label: "日常闲聊", hint: "像朋友煲电话粥一样轻松聊天" },
  { id: "comfort", label: "暖心陪伴", hint: "温柔倾听与安慰" },
  { id: "assistant", label: "效率助手", hint: "简洁高效地办事" },
  { id: "sleep", label: "睡前闲聊", hint: "轻声慢语，陪你入睡" },
] as const;
type ScenarioId = (typeof CALL_SCENARIOS)[number]["id"];
const DEFAULT_SCENARIO: ScenarioId = "daily";

const VOICE_OPTIONS = [
  { id: "stella", label: "温柔女声" },
  { id: "tide", label: "沉稳男声" },
] as const;
type VoiceId = (typeof VOICE_OPTIONS)[number]["id"];
const DEFAULT_VOICE: VoiceId = "stella";

function readStoredScenario(): ScenarioId {
  if (typeof window === "undefined") return DEFAULT_SCENARIO;
  try {
    const raw = window.localStorage.getItem(SCENARIO_STORAGE_KEY);
    if (raw && CALL_SCENARIOS.some((item) => item.id === raw)) {
      return raw as ScenarioId;
    }
  } catch {
    // 隐私模式等场景下 localStorage 不可用
  }
  return DEFAULT_SCENARIO;
}

function readStoredAutoSpeak(): boolean {
  if (typeof window === "undefined") return true;
  try {
    return window.localStorage.getItem(AUTO_SPEAK_STORAGE_KEY) !== "0";
  } catch {
    return true;
  }
}

function readStoredVoice(): VoiceId {
  if (typeof window === "undefined") return DEFAULT_VOICE;
  try {
    const raw = window.localStorage.getItem(VOICE_STORAGE_KEY);
    if (raw && VOICE_OPTIONS.some((item) => item.id === raw)) {
      return raw as VoiceId;
    }
  } catch {
    // 忽略
  }
  return DEFAULT_VOICE;
}

function readStoredBargeIn(): boolean {
  if (typeof window === "undefined") return true;
  try {
    return window.localStorage.getItem(BARGE_IN_STORAGE_KEY) !== "0";
  } catch {
    return true;
  }
}

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

function describeMicError(error: unknown): string {
  const name = (error as { name?: string } | null)?.name;
  if (name === "NotAllowedError" || name === "SecurityError") {
    return "没有麦克风权限，请在系统或浏览器设置中允许访问麦克风";
  }
  if (name === "NotFoundError" || name === "OverconstrainedError") {
    return "没有检测到可用的麦克风";
  }
  if (error instanceof Error && error.message) return error.message;
  return "无法打开麦克风，请检查是否被其他应用占用";
}

/** 拼接多段识别结果：前一段没有标点时补一个逗号 */
function joinTranscript(prev: string, next: string): string {
  const a = prev.trim();
  const b = next.trim();
  if (!a) return b;
  if (!b) return a;
  if (/[，。！？；：、,.!?;:…~～-]$/.test(a)) return `${a}${b}`;
  return `${a}，${b}`;
}

interface CallRuntime {
  toggleMute: () => void;
  hangUp: () => void;
  appendText: (text: string) => void;
  setAutoSpeak: (next: boolean) => void;
  setScenario: (next: ScenarioId) => void;
  setVoice: (next: VoiceId) => void;
  setBargeInEnabled: (next: boolean) => void;
}

/**
 * 电话模式全屏通话界面（仿豆包式实时语音对话）：
 * - 实时采集麦克风并在本地断句（VAD）：说话过程中约每 1.4 秒显示一次实时转写预览，停顿约 0.65 秒成句后立即识别
 * - 识别完成即自动发送（无需等待）；AI 回复流式显示，文字分段实时送入 DeepSeek 流式 TTS（WebSocket），
 *   返回的 24kHz PCM 音频边收边播（首帧到达即开口，失败时回退为整段 HTTP 合成）
 * - AI 思考/说话时用户可以直接开口打断（高门限 + 回声消除），也可以点麦克风打断或静音、打字发送、立即发送
 */
export function CallOverlay({
  open,
  onClose,
  sessionId,
  voiceStatus,
  onTurnComplete,
}: CallOverlayProps) {
  const ttsEnabled = !!(voiceStatus?.enabled && voiceStatus.tts);

  const [stage, setStageUi] = useState<CallStage>("starting");
  const [level, setLevelUi] = useState(0);
  const [pendingText, setPendingUi] = useState("");
  const [previewText, setPreviewUi] = useState("");
  const [userText, setUserTextUi] = useState("");
  const [assistantText, setAssistantTextUi] = useState("");
  const [hint, setHintUi] = useState("");
  const [muted, setMutedUi] = useState(false);
  const [autoSpeak, setAutoSpeakUi] = useState<boolean>(readStoredAutoSpeak);
  const [scenario, setScenarioUi] = useState<ScenarioId>(readStoredScenario);
  const [voiceId, setVoiceIdUi] = useState<VoiceId>(readStoredVoice);
  const [bargeIn, setBargeInUi] = useState<boolean>(readStoredBargeIn);
  const [callSeconds, setCallSecondsUi] = useState(0);
  const [scenarioOpen, setScenarioOpenUi] = useState(false);
  const [infoOpen, setInfoOpenUi] = useState(false);
  const [textInputOpen, setTextInputOpenUi] = useState(false);
  const [textValue, setTextValueUi] = useState("");

  const runtimeRef = useRef<CallRuntime | null>(null);
  const autoSpeakRef = useRef(autoSpeak);
  const scenarioRef = useRef<ScenarioId>(scenario);
  const voiceRef = useRef<VoiceId>(voiceId);
  const bargeInRef = useRef<boolean>(bargeIn);
  // 始终指向最新的 props，供会话闭包里的异步回调读取
  const latestRef = useRef({
    sessionId,
    ttsEnabled,
    onTurnComplete,
    onClose,
  });

  useEffect(() => {
    latestRef.current = { sessionId, ttsEnabled, onTurnComplete, onClose };
  }, [sessionId, ttsEnabled, onTurnComplete, onClose]);

  // 通话计时
  useEffect(() => {
    if (!open) return;
    const startedAt = Date.now();
    const timer = window.setInterval(() => {
      setCallSecondsUi(Math.floor((Date.now() - startedAt) / 1000));
    }, 500);
    return () => window.clearInterval(timer);
  }, [open]);

  // 一次通话的完整生命周期（打开时初始化，关闭/卸载时清理）
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!open) return;

    setStageUi("starting");
    setLevelUi(0);
    setPendingUi("");
    setPreviewUi("");
    setUserTextUi("");
    setAssistantTextUi("");
    setHintUi("");
    setMutedUi(false);
    setCallSecondsUi(0);
    setScenarioOpenUi(false);
    setInfoOpenUi(false);
    setTextInputOpenUi(false);
    setTextValueUi("");
    /* eslint-enable react-hooks/set-state-in-effect */

    let disposed = false;
    let cleanedUp = false;
    let mutedLocal = false;
    let hearing = false;
    let turnPhase: TurnPhase = "idle";
    let pending = "";
    let previewSeq = 0;
    let previewInFlight: AbortController | null = null;
    let asrInFlight = 0;
    let asrChain: Promise<void> = Promise.resolve();
    const asrControllers = new Set<AbortController>();
    let listener: VoiceCallListenerHandle | null = null;
    let turnAbort: AbortController | null = null;
    let currentSessionId: string | null = latestRef.current.sessionId;
    let autoSpeakLocal = autoSpeakRef.current;
    let scenarioLocal = scenarioRef.current;
    let voiceLocal: VoiceId = voiceRef.current;
    let bargeInLocal = bargeInRef.current;
    let autoSendTimer: number | null = null;
    let starting = false;
    const ttsAvailable = !!latestRef.current.ttsEnabled;

    // ===== 流式播报状态（WebSocket 流式 TTS → 24kHz PCM 直接排程播放；失败时回退整段 HTTP 合成） =====
    let speechGen = 0;
    let speechKind: "idle" | "ws" | "fallback" = "idle";
    let speechWsFailed = false;
    let speechSession: VoiceTtsStream | null = null;
    let speechTurnText = "";
    let wsFinishReceived = false;
    let fallbackDone = false;
    let speechDoneForTurn = false;
    let speechStarted = false;
    let speechAudioScheduled = false;
    let speechErrorShown = false;
    let streamFinished = false;
    let audio: HTMLAudioElement | null = null;
    let audioUrl: string | null = null;
    let stopCurrentPlayback: (() => void) | null = null;
    let audioCtx: AudioContext | null = null;
    let nextPlayTime = 0;
    let pcmOddByte: number | null = null;
    const activeSources = new Set<AudioBufferSourceNode>();
    let wakeLock: { release: () => Promise<void> } | null = null;

    // 通话期间尽量保持屏幕常亮（支持 Wake Lock 的浏览器/WebView 生效）
    async function acquireWakeLock() {
      try {
        const api = (
          navigator as unknown as {
            wakeLock?: {
              request: (type: string) => Promise<{ release: () => Promise<void> }>;
            };
          }
        ).wakeLock;
        if (!api) return;
        const sentinel = await api.request("screen");
        if (disposed) {
          void sentinel.release().catch(() => {});
          return;
        }
        wakeLock = sentinel;
      } catch {
        // 不支持或被拒绝时忽略
      }
    }

    function updateStage(next: CallStage) {
      if (!disposed) setStageUi(next);
    }

    function updateHint(next: string) {
      if (!disposed) setHintUi(next);
    }

    function updateMuted(next: boolean) {
      mutedLocal = next;
      if (!disposed) setMutedUi(next);
    }

    function setPendingText(next: string) {
      pending = next;
      if (!disposed) setPendingUi(next);
    }

    function setPreview(next: string) {
      if (!disposed) setPreviewUi(next);
    }

    function clearAutoSend() {
      if (autoSendTimer !== null) {
        window.clearTimeout(autoSendTimer);
        autoSendTimer = null;
      }
    }

    function cancelPreview() {
      previewSeq += 1;
      if (previewInFlight) {
        try {
          previewInFlight.abort();
        } catch {
          // 忽略
        }
        previewInFlight = null;
      }
    }

    function stopAudio() {
      const stopper = stopCurrentPlayback;
      stopCurrentPlayback = null;
      if (audio) {
        try {
          audio.pause();
        } catch {
          // 忽略
        }
        audio.onended = null;
        audio.onerror = null;
        audio.src = "";
        audio = null;
      }
      if (audioUrl) {
        URL.revokeObjectURL(audioUrl);
        audioUrl = null;
      }
      if (stopper) stopper();
    }

    function ensureAudioContext(): AudioContext | null {
      if (audioCtx) return audioCtx;
      const w = window as unknown as {
        AudioContext?: typeof AudioContext;
        webkitAudioContext?: typeof AudioContext;
      };
      const Ctor = w.AudioContext || w.webkitAudioContext;
      if (!Ctor) return null;
      try {
        audioCtx = new Ctor();
      } catch {
        return null;
      }
      return audioCtx;
    }

    function stopScheduledSources() {
      for (const source of activeSources) {
        try {
          source.onended = null;
          source.stop();
          source.disconnect();
        } catch {
          // 忽略已结束的音源
        }
      }
      activeSources.clear();
      nextPlayTime = 0;
      pcmOddByte = null;
    }

    /** 取消当前所有播报（关闭流式连接、停掉已排程的 PCM 音频与兜底播放） */
    function cancelSpeech() {
      speechGen += 1;
      if (speechSession) {
        try {
          speechSession.close();
        } catch {
          // 忽略
        }
        speechSession = null;
      }
      stopScheduledSources();
      stopAudio();
      speechKind = "idle";
      speechWsFailed = false;
      speechTurnText = "";
      wsFinishReceived = false;
      speechDoneForTurn = false;
      speechStarted = false;
      speechAudioScheduled = false;
      speechErrorShown = false;
      fallbackDone = false;
    }

    function finishSpeechTurn() {
      if (disposed || speechDoneForTurn) return;
      speechDoneForTurn = true;
      finishTurn();
    }

    /** 回复文字与语音都结束时收尾（等待流式 finish 事件与已排程音频播完） */
    function checkSpeechComplete() {
      if (disposed || speechDoneForTurn || !streamFinished) return;
      if (speechKind === "ws") {
        if (!wsFinishReceived || activeSources.size > 0) return;
        finishSpeechTurn();
        return;
      }
      if (speechKind === "fallback") {
        if (!fallbackDone) return;
        finishSpeechTurn();
        return;
      }
      if (activeSources.size > 0) return;
      finishSpeechTurn();
    }

    function handleTtsAudio(gen: number, buffer: ArrayBuffer) {
      if (disposed || gen !== speechGen) return;
      const bytes = new Uint8Array(buffer);
      if (bytes.length === 0) return;
      let chunk = bytes;
      if (pcmOddByte !== null) {
        // 上一帧末尾剩了半个采样：与当前帧首字节拼成完整 16-bit 采样
        const merged = new Uint8Array(bytes.length + 1);
        merged[0] = pcmOddByte;
        merged.set(bytes, 1);
        chunk = merged;
        pcmOddByte = null;
      }
      if (chunk.length % 2 === 1) {
        pcmOddByte = chunk[chunk.length - 1];
        chunk = chunk.subarray(0, chunk.length - 1);
      }
      if (chunk.length < 2) return;
      const pcm = pcmBytesToInt16(chunk);
      const ctx = ensureAudioContext();
      if (!ctx) return;
      if (ctx.state === "suspended") {
        void ctx.resume().catch(() => {});
      }
      const audioBuffer = ctx.createBuffer(1, pcm.length, DEEPSEEK_TTS_SAMPLE_RATE);
      const channel = audioBuffer.getChannelData(0);
      for (let i = 0; i < pcm.length; i += 1) {
        channel[i] = pcm[i] / 32768;
      }
      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      source.connect(ctx.destination);
      // 留一点缓冲余量，连续到达的 PCM 帧首尾无缝衔接
      const startAt = Math.max(ctx.currentTime + 0.05, nextPlayTime);
      nextPlayTime = startAt + audioBuffer.duration;
      activeSources.add(source);
      source.onended = () => {
        activeSources.delete(source);
        try {
          source.disconnect();
        } catch {
          // 忽略
        }
        if (gen !== speechGen) return;
        checkSpeechComplete();
      };
      try {
        source.start(startAt);
      } catch {
        activeSources.delete(source);
        return;
      }
      speechAudioScheduled = true;
      if (!speechStarted) {
        speechStarted = true;
        turnPhase = "speaking";
        updateStage("speaking");
      }
    }

    function handleTtsFinish(
      gen: number,
      result: { code: string; message: string }
    ) {
      if (disposed || gen !== speechGen) return;
      wsFinishReceived = true;
      speechSession = null;
      if (result.code !== "success" && !speechErrorShown) {
        if (result.code === "content_filter") {
          speechErrorShown = true;
          showToast("回复内容无法语音播报", "info", 3000);
        } else if (!speechAudioScheduled) {
          speechErrorShown = true;
          showToast(
            result.message || "语音播报失败，请稍后再试",
            "error",
            3000
          );
        }
      }
      checkSpeechComplete();
    }

    function handleTtsError(gen: number) {
      if (disposed || gen !== speechGen) return;
      speechSession = null;
      const hadAudio = speechAudioScheduled;
      speechKind = "idle";
      speechWsFailed = true;
      // 不在这里提示：未播过音频时会在回复结束后自动回退到整段 HTTP 合成，
      // 兜底也失败时再由 startFallbackSpeech 统一提示
      if (!streamFinished) return; // 回复还在生成：继续收集文字，结束时再回退/收尾
      if (!hadAudio && speechTurnText.trim() && autoSpeakLocal && ttsAvailable) {
        void startFallbackSpeech(speechTurnText.trim());
        return;
      }
      checkSpeechComplete();
    }

    /** 建立流式 TTS 连接；失败时标记回退（整段 HTTP 合成） */
    function startWsSpeech(): boolean {
      if (speechWsFailed) return false;
      speechGen += 1;
      const gen = speechGen;
      speechKind = "ws";
      speechTurnText = "";
      wsFinishReceived = false;
      speechDoneForTurn = false;
      speechStarted = false;
      speechAudioScheduled = false;
      speechErrorShown = false;
      pcmOddByte = null;
      nextPlayTime = 0;
      try {
        speechSession = createVoiceTtsStream(voiceLocal, {
          onAudio: (buffer) => handleTtsAudio(gen, buffer),
          onFinish: (result) => handleTtsFinish(gen, result),
          onError: () => handleTtsError(gen),
        });
      } catch {
        speechSession = null;
        speechKind = "idle";
        speechWsFailed = true;
        return false;
      }
      return true;
    }

    /** 流式连接不可用时的兜底：HTTP 一次性合成整段回复并用 <audio> 播放 */
    async function startFallbackSpeech(text: string) {
      if (disposed) return;
      speechGen += 1;
      const gen = speechGen;
      if (speechSession) {
        try {
          speechSession.close();
        } catch {
          // 忽略
        }
        speechSession = null;
      }
      stopScheduledSources();
      stopAudio();
      speechKind = "fallback";
      speechWsFailed = true;
      wsFinishReceived = false;
      fallbackDone = false;
      speechAudioScheduled = false;
      try {
        const blob = await synthesizeVoice(text, voiceLocal);
        if (disposed || gen !== speechGen) return;
        const url = URL.createObjectURL(blob);
        const player = new Audio(url);
        audio = player;
        audioUrl = url;
        let settled = false;
        const settle = () => {
          if (settled) return;
          settled = true;
          if (stopCurrentPlayback === settle) stopCurrentPlayback = null;
          if (audio === player) {
            try {
              player.pause();
            } catch {
              // 忽略
            }
            player.onended = null;
            player.onerror = null;
            audio = null;
          }
          if (audioUrl === url) {
            URL.revokeObjectURL(url);
            audioUrl = null;
          }
          if (gen !== speechGen || disposed) return;
          fallbackDone = true;
          checkSpeechComplete();
        };
        stopCurrentPlayback = settle;
        player.onended = settle;
        player.onerror = settle;
        if (!speechStarted) {
          speechStarted = true;
          speechAudioScheduled = true;
          speechTurnText = text;
          turnPhase = "speaking";
          updateStage("speaking");
        }
        try {
          await player.play();
        } catch (error: unknown) {
          const name = (error as { name?: string } | null)?.name;
          if (name === "NotAllowedError" && !speechErrorShown) {
            speechErrorShown = true;
            showToast("声音播放被系统拦截，请点击一下屏幕", "info", 3000);
          }
          settle();
          return;
        }
        if (disposed || gen !== speechGen) {
          try {
            player.pause();
          } catch {
            // 忽略
          }
        }
      } catch (error: unknown) {
        if (disposed || gen !== speechGen) return;
        if (!speechErrorShown) {
          speechErrorShown = true;
          showToast(errorMessage(error, "语音播报失败，请稍后再试"), "error", 3000);
        }
        fallbackDone = true;
        checkSpeechComplete();
      }
    }

    /** 回复流结束：把剩余文字送入 TTS 并等待播完（或直接收尾） */
    function finalizeSpeechAfterStream(sawDeltas: boolean, finalText: string) {
      if (!autoSpeakLocal || !ttsAvailable) {
        finishSpeechTurn();
        return;
      }
      // 有些模型/兜底回复只在 done 里给出完整文本而没有增量
      if (!sawDeltas && finalText) {
        if (speechKind === "idle" && !speechWsFailed) startWsSpeech();
        speechTurnText = finalText;
        if (speechKind === "ws" && speechSession) {
          speechSession.sendText(finalText);
        }
      }
      streamFinished = true;
      if (speechKind === "ws") {
        if (speechSession) speechSession.finishText();
        // 等待剩余音频与 finish 事件；首段音频到达前状态先显示「正在回复」
        if (!speechStarted) updateStage("thinking");
        checkSpeechComplete();
        return;
      }
      if (speechKind === "fallback") {
        checkSpeechComplete();
        return;
      }
      // 流式连接失败或没有可播报文本
      if (!speechAudioScheduled && speechTurnText.trim()) {
        void startFallbackSpeech(speechTurnText.trim());
        return;
      }
      checkSpeechComplete();
    }

    function deriveIdleStage(): CallStage {
      if (hearing) return "hearing";
      if (asrInFlight > 0) return "transcribing";
      return "listening";
    }

    function maybeScheduleAutoSend(delay = AUTO_SEND_DELAY_MS) {
      clearAutoSend();
      if (disposed || turnPhase !== "idle" || mutedLocal || hearing) return;
      if (asrInFlight > 0 || !pending.trim()) return;
      autoSendTimer = window.setTimeout(() => {
        autoSendTimer = null;
        void sendNow();
      }, delay);
    }

    function resumeListeningAfterTurn() {
      if (disposed) return;
      turnPhase = "idle";
      streamFinished = false;
      speechDoneForTurn = false;
      listener?.setBargeIn(false);
      if (pending.trim()) {
        // AI 回复期间用户输入了文字：接着进入下一轮
        if (!mutedLocal && listener) listener.resume();
        if (!mutedLocal && !listener) void startListener();
        updateStage(mutedLocal ? "muted" : "listening");
        maybeScheduleAutoSend(400);
        return;
      }
      if (mutedLocal) {
        updateStage("muted");
        return;
      }
      if (!listener) {
        void startListener();
        return;
      }
      listener.resume();
      updateStage("listening");
      maybeScheduleAutoSend();
    }

    function finishTurn() {
      resumeListeningAfterTurn();
    }

    /** 中止当前一轮（用户点麦克风/打字打断）：取消请求、清掉播报，回到聆听 */
    function interruptTurn() {
      const controller = turnAbort;
      turnAbort = null;
      if (controller) controller.abort();
      cancelSpeech();
      streamFinished = false;
      turnPhase = "idle";
      cancelPreview();
      setPreview("");
      if (!disposed) setAssistantTextUi("");
      if (mutedLocal) updateMuted(false);
      resumeListeningAfterTurn();
    }

    /** 用户直接开口打断 AI：保留正在采集的这句话继续转写，不重置麦克风 */
    function performBargeIn() {
      const controller = turnAbort;
      turnAbort = null;
      if (controller) controller.abort();
      cancelSpeech();
      streamFinished = false;
      turnPhase = "idle";
      listener?.setBargeIn(false);
      clearAutoSend();
      cancelPreview();
      setPreview("");
      if (!disposed) {
        setAssistantTextUi("");
        setUserTextUi("");
        setHintUi("");
        updateStage("hearing");
      }
    }

    async function sendTurn(text: string) {
      if (disposed || turnPhase !== "idle") return;
      clearAutoSend();
      cancelSpeech();
      streamFinished = false;
      turnPhase = "thinking";
      setPendingText("");
      setPreview("");
      updateHint("");
      if (!disposed) {
        setUserTextUi(text);
        setAssistantTextUi("");
      }
      updateStage("thinking");
      // AI 思考/说话期间：默认不关闭麦克风，切到高门限的打断监听模式（用户直接开口即可打断）；
      // 关闭「开口打断」时改为暂停监听，避免扬声器回声误触发
      if (!mutedLocal) {
        if (bargeInLocal) listener?.setBargeIn(true);
        else listener?.pause();
      }

      const controller = new AbortController();
      turnAbort = controller;
      let streamed = "";
      let sawDeltas = false;
      let finalText = "";
      let doneReceived = false;

      try {
        await streamChatMessage(
          {
            message: text,
            session_id: currentSessionId || undefined,
            call_mode: true,
            call_scenario: scenarioLocal,
          },
          {
            onSession: (sid) => {
              currentSessionId = sid;
            },
            onDelta: (chunk) => {
              sawDeltas = true;
              streamed += chunk;
              if (!disposed) setAssistantTextUi(streamed);
              if (autoSpeakLocal && ttsAvailable) {
                // 边生成边把文字分段送入流式 TTS，音频第一帧到达即开始播放
                if (speechKind === "idle" && !speechWsFailed) startWsSpeech();
                speechTurnText += chunk;
                if (speechKind === "ws" && speechSession) {
                  speechSession.sendText(chunk);
                }
              }
            },
            onDemote: () => {
              // 模型在调用工具前先输出了话：撤回文字并取消已入队的播报
              streamed = "";
              if (!disposed) setAssistantTextUi("");
              cancelSpeech();
              if (turnPhase === "speaking") {
                turnPhase = "thinking";
                updateStage("thinking");
              }
            },
            onDone: (result: ChatStreamDone) => {
              doneReceived = true;
              finalText = result.response || streamed;
              if (result.session_id) currentSessionId = result.session_id;
              if (!disposed) setAssistantTextUi(finalText);
              latestRef.current.onTurnComplete({
                userText: text,
                assistantText: finalText,
                reasoning: result.reasoning || "",
                reasoningMs: result.reasoning_ms,
                sessionId: currentSessionId || result.session_id || "",
              });

              // 有些模型/兜底回复只在 done 里给出完整文本而没有增量
              finalizeSpeechAfterStream(sawDeltas, finalText);
            },
          },
          controller.signal
        );
      } catch (error) {
        if (controller.signal.aborted) {
          // 用户打断（或挂断），状态由发起方恢复
          return;
        }
        if (disposed) return;
        if (turnAbort === controller) turnAbort = null;
        cancelSpeech();
        streamFinished = false;
        const message = errorMessage(error, "发送失败，请再说一次");
        updateHint(message);
        showToast(message, "error", 4000);
        resumeListeningAfterTurn();
        return;
      }

      if (turnAbort === controller) turnAbort = null;
      if (disposed || controller.signal.aborted) return;
      if (!doneReceived) {
        // 理论兜底：连接异常结束时恢复聆听
        finishTurn();
      }
    }

    async function sendNow() {
      clearAutoSend();
      if (disposed || turnPhase !== "idle") return;
      // 把正在说的话先切段，并等所有识别结果回来
      listener?.flush();
      await asrChain.catch(() => {});
      if (disposed || turnPhase !== "idle") return;
      const text = pending.trim();
      if (!text) return;
      void sendTurn(text);
    }

    function schedulePreview(wav: Blob) {
      if (disposed || turnPhase !== "idle" || mutedLocal || !hearing) return;
      if (previewInFlight) return; // 上一次预览还没回来就跳过，避免堆积请求
      const controller = new AbortController();
      previewInFlight = controller;
      const seq = previewSeq;
      transcribeVoice(wav, controller.signal)
        .then((result) => {
          if (disposed || controller.signal.aborted || seq !== previewSeq) return;
          const text = (result.text || "").trim();
          if (text) setPreview(text);
        })
        .catch(() => {
          // 预览失败静默忽略，等最终整段识别
        })
        .finally(() => {
          if (previewInFlight === controller) previewInFlight = null;
        });
    }

    function handleSpeechChange(speaking: boolean) {
      if (disposed) return;
      hearing = speaking;
      if (speaking) {
        if (turnPhase !== "idle") {
          // 用户直接开口打断 AI
          performBargeIn();
          return;
        }
        clearAutoSend();
        updateHint("");
        cancelPreview();
        setPreview("");
        if (!disposed) {
          setUserTextUi("");
          setAssistantTextUi("");
        }
        if (!mutedLocal) updateStage("hearing");
      } else if (turnPhase === "idle" && !mutedLocal) {
        updateStage(deriveIdleStage());
        maybeScheduleAutoSend();
      }
    }

    function handleUtterance(wav: Blob) {
      if (disposed || turnPhase !== "idle") return;
      clearAutoSend();
      // 让进行中的预览请求失效；先保留预览文字直到最终识别返回，避免字幕闪烁
      cancelPreview();
      asrInFlight += 1;
      if (!hearing) updateStage("transcribing");
      const controller = new AbortController();
      asrControllers.add(controller);
      const task = asrChain.then(async () => {
        if (disposed) return;
        try {
          const result = await transcribeVoice(wav, controller.signal);
          if (disposed || controller.signal.aborted) return;
          const text = (result.text || "").trim();
          if (text) {
            setPendingText(joinTranscript(pending, text));
            updateHint("");
          }
          setPreview("");
        } catch (error) {
          if (disposed || controller.signal.aborted) return;
          if (error instanceof DOMException && error.name === "AbortError") return;
          showToast(errorMessage(error, "语音识别失败，请再说一次"), "error", 4000);
          updateHint("没听清，请再说一次");
          setPreview("");
        } finally {
          asrControllers.delete(controller);
          asrInFlight = Math.max(0, asrInFlight - 1);
          if (!disposed && turnPhase === "idle" && !mutedLocal && !hearing) {
            updateStage(deriveIdleStage());
            maybeScheduleAutoSend();
          }
        }
      });
      asrChain = task.catch(() => {});
    }

    function handleListenerError(error: Error) {
      if (disposed) return;
      if (listener) {
        try {
          listener.stop();
        } catch {
          // 忽略
        }
        listener = null;
      }
      hearing = false;
      cancelPreview();
      setPreview("");
      if (turnPhase !== "idle") return;
      updateHint(error.message || "麦克风采集中断，请重试");
      updateStage("error");
    }

    async function startListener() {
      if (disposed || starting || listener) return;
      starting = true;
      updateHint("");
      updateStage("starting");
      try {
        const handle = await startVoiceCallListener({
          onUtterance: (wav) => handleUtterance(wav),
          onPreview: (wav) => schedulePreview(wav),
          onLevel: (value) => {
            if (!disposed) setLevelUi(value);
          },
          onSpeechChange: (speaking) => handleSpeechChange(speaking),
          onError: (error) => handleListenerError(error),
        });
        if (disposed) {
          handle.stop();
          return;
        }
        listener = handle;
        if (mutedLocal) handle.pause();
        updateStage(mutedLocal ? "muted" : "listening");
        if (pending.trim() && !mutedLocal) maybeScheduleAutoSend();
      } catch (error) {
        if (disposed) return;
        updateHint(describeMicError(error));
        updateStage("error");
      } finally {
        starting = false;
      }
    }

    function toggleMute() {
      if (disposed) return;
      if (!listener) {
        // 麦克风尚未打开或已中断：点麦克风重新尝试
        void startListener();
        return;
      }
      if (turnPhase !== "idle") {
        // 打断 AI 的思考/播报，立刻开始聆听
        interruptTurn();
        return;
      }
      if (mutedLocal) {
        updateMuted(false);
        listener.resume();
        updateHint("");
        updateStage("listening");
        maybeScheduleAutoSend();
      } else {
        clearAutoSend();
        updateMuted(true);
        listener.pause();
        hearing = false;
        cancelPreview();
        setPreview("");
        updateHint("");
        updateStage("muted");
      }
    }

    function appendText(text: string) {
      if (disposed) return;
      const cleaned = text.trim();
      if (!cleaned) return;
      updateHint("");
      setPendingText(joinTranscript(pending, cleaned));
      if (turnPhase === "idle") {
        void sendNow();
      }
    }

    function cleanup() {
      if (cleanedUp) return;
      cleanedUp = true;
      clearAutoSend();
      if (turnAbort) {
        const controller = turnAbort;
        turnAbort = null;
        controller.abort();
      }
      cancelPreview();
      for (const controller of asrControllers) {
        try {
          controller.abort();
        } catch {
          // 忽略
        }
      }
      asrControllers.clear();
      asrInFlight = 0;
      asrChain = Promise.resolve();
      cancelSpeech();
      streamFinished = false;
      if (audioCtx) {
        try {
          void audioCtx.close().catch(() => {});
        } catch {
          // 忽略
        }
        audioCtx = null;
      }
      if (listener) {
        try {
          listener.stop();
        } catch {
          // 忽略
        }
        listener = null;
      }
      if (wakeLock) {
        void wakeLock.release().catch(() => {});
        wakeLock = null;
      }
      runtimeRef.current = null;
    }

    function hangUp() {
      if (disposed) return;
      disposed = true;
      cleanup();
      latestRef.current.onClose();
    }

    runtimeRef.current = {
      toggleMute,
      hangUp,
      appendText,
      setAutoSpeak: (next: boolean) => {
        autoSpeakLocal = next;
        autoSpeakRef.current = next;
        if (!next) {
          // 关闭自动播报：立刻停止正在播放的语音
          cancelSpeech();
          if (streamFinished) {
            streamFinished = false;
            finishTurn();
          } else if (turnPhase === "speaking") {
            turnPhase = "thinking";
            updateStage("thinking");
          }
        }
      },
      setScenario: (next: ScenarioId) => {
        scenarioLocal = next;
        scenarioRef.current = next;
      },
      setVoice: (next: VoiceId) => {
        voiceLocal = next;
        voiceRef.current = next;
      },
      setBargeInEnabled: (next: boolean) => {
        bargeInLocal = next;
        bargeInRef.current = next;
        if (!listener || turnPhase === "idle" || mutedLocal) return;
        if (next) {
          listener.setBargeIn(true);
          listener.resume();
        } else {
          listener.setBargeIn(false);
          listener.pause();
        }
      },
    };

    void startListener();
    void acquireWakeLock();

    return () => {
      disposed = true;
      cleanup();
    };
  }, [open]);

  const handleToggleAutoSpeak = () => {
    const next = !autoSpeak;
    setAutoSpeakUi(next);
    autoSpeakRef.current = next;
    try {
      window.localStorage.setItem(AUTO_SPEAK_STORAGE_KEY, next ? "1" : "0");
    } catch {
      // 忽略
    }
    runtimeRef.current?.setAutoSpeak(next);
  };

  const handleSelectScenario = (id: ScenarioId) => {
    setScenarioUi(id);
    scenarioRef.current = id;
    try {
      window.localStorage.setItem(SCENARIO_STORAGE_KEY, id);
    } catch {
      // 忽略
    }
    runtimeRef.current?.setScenario(id);
    setScenarioOpenUi(false);
  };

  const handleSelectVoice = (id: VoiceId) => {
    setVoiceIdUi(id);
    voiceRef.current = id;
    try {
      window.localStorage.setItem(VOICE_STORAGE_KEY, id);
    } catch {
      // 忽略
    }
    runtimeRef.current?.setVoice(id);
  };

  const handleToggleBargeIn = () => {
    const next = !bargeIn;
    setBargeInUi(next);
    bargeInRef.current = next;
    try {
      window.localStorage.setItem(BARGE_IN_STORAGE_KEY, next ? "1" : "0");
    } catch {
      // 忽略
    }
    runtimeRef.current?.setBargeInEnabled(next);
  };

  const handleTextSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = textValue.trim();
    if (!text) return;
    setTextValueUi("");
    setTextInputOpenUi(false);
    runtimeRef.current?.appendText(text);
  };

  if (!open || typeof document === "undefined") return null;

  const scenarioMeta =
    CALL_SCENARIOS.find((item) => item.id === scenario) || CALL_SCENARIOS[0];

  let statusText = "";
  switch (stage) {
    case "starting":
      statusText = "正在连接…";
      break;
    case "listening":
      statusText = "你可以开始说话";
      break;
    case "hearing":
      statusText = "正在聆听…";
      break;
    case "transcribing":
      statusText = "正在识别…";
      break;
    case "thinking":
      statusText = assistantText ? "正在回复…" : "正在思考…";
      break;
    case "speaking":
      statusText = "AI 正在说话，直接开口或点麦克风可打断";
      break;
    case "muted":
      statusText = "已静音，点麦克风继续";
      break;
    case "error":
      statusText = hint || "麦克风不可用，点麦克风重试";
      break;
  }
  if (hint && stage !== "error" && stage !== "speaking" && stage !== "thinking") {
    statusText = hint;
  }

  const orbActive =
    stage === "speaking" ||
    stage === "hearing" ||
    stage === "thinking" ||
    stage === "transcribing";
  const dotsAnimated = orbActive || stage === "starting";
  const orbScale =
    1 +
    (stage === "hearing" ? level * 0.1 : stage === "speaking" ? 0.03 : 0);

  const micLabel =
    stage === "error"
      ? "重试打开麦克风"
      : stage === "speaking" || stage === "thinking"
        ? "打断并说话"
        : muted
          ? "取消静音"
          : "静音";

  let micIcon = <Mic className="h-6 w-6" />;
  if (stage === "error") {
    micIcon = <RefreshCw className="h-5 w-5" />;
  } else if (stage === "muted" || muted) {
    micIcon = <MicOff className="h-6 w-6" />;
  }

  // 实时字幕：已确认的多段转写 + 当前这句话的实时预览
  const liveTranscript = joinTranscript(pendingText, previewText);
  const showLiveTranscript = liveTranscript.length > 0;

  const rootBackground =
    "radial-gradient(120% 75% at 12% 0%, #fbd5ea 0%, rgba(251, 213, 234, 0) 55%), radial-gradient(110% 70% at 88% 6%, #d8d1ff 0%, rgba(216, 209, 255, 0) 55%), radial-gradient(130% 85% at 50% 105%, #d3e4ff 0%, rgba(211, 228, 255, 0) 60%), linear-gradient(180deg, #f9e3f3 0%, #ebe2fb 45%, #e3e9fd 100%)";
  const orbBackground =
    "radial-gradient(circle at 30% 24%, #ffe0ee 0%, #f7b8ea 26%, #c8a4ff 54%, #ffb59c 78%, #ffd4c4 100%)";
  const orbShadow =
    "0 0 70px rgba(236, 160, 224, 0.55), inset 0 0 24px rgba(255, 255, 255, 0.65)";

  return createPortal(
    <div
      className="call-screen-bg fixed inset-0 z-[70] flex select-none flex-col overflow-hidden font-sans text-slate-700"
      style={{
        position: "fixed",
        top: 0,
        right: 0,
        bottom: 0,
        left: 0,
        zIndex: 70,
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
        background: rootBackground,
      }}
    >
      {/* 透明遮罩：Android 硬件返回键通过 back-navigation 点击这里 → 挂断 */}
      <div
        className="absolute inset-0 pointer-events-none"
        onClick={() => runtimeRef.current?.hangUp()}
        aria-hidden="true"
      />

      {/* 顶部栏 */}
      <div
        className="relative z-10 flex shrink-0 items-center justify-between px-5 pb-2"
        style={{ paddingTop: "calc(env(safe-area-inset-top, 0px) + 14px)" }}
      >
        <button
          type="button"
          onClick={() => {
            setInfoOpenUi((value) => !value);
            setScenarioOpenUi(false);
          }}
          aria-label="通话说明"
          title="通话说明"
          className="flex h-10 w-10 items-center justify-center rounded-full bg-white/45 text-slate-600 shadow-sm backdrop-blur-md transition active:scale-95"
        >
          <MoreHorizontal className="h-5 w-5" />
        </button>
        <button
          type="button"
          onClick={() => {
            setScenarioOpenUi((value) => !value);
            setInfoOpenUi(false);
          }}
          aria-label="选择情景"
          aria-haspopup="menu"
          aria-expanded={scenarioOpen}
          className="inline-flex h-10 items-center gap-1.5 rounded-full bg-white/45 px-4 text-[14px] font-medium text-slate-700 shadow-sm backdrop-blur-md transition active:scale-95"
        >
          <LayoutGrid className="h-4 w-4 text-slate-500" />
          {scenarioMeta.label}
        </button>
        <button
          type="button"
          onClick={() => setTextInputOpenUi((value) => !value)}
          aria-label="文字输入"
          title="文字输入"
          className={`flex h-10 w-10 items-center justify-center rounded-full shadow-sm backdrop-blur-md transition active:scale-95 ${
            textInputOpen
              ? "bg-slate-800 text-white"
              : "bg-white/45 text-[14px] font-semibold text-slate-600"
          }`}
        >
          字
        </button>
      </div>

      {/* 弹出层遮罩 */}
      {(infoOpen || scenarioOpen) && (
        <div
          className="absolute inset-0 z-20"
          onClick={() => {
            setInfoOpenUi(false);
            setScenarioOpenUi(false);
          }}
        />
      )}

      {infoOpen && (
        <div
          className="absolute left-4 right-4 z-30 mx-auto max-w-sm rounded-2xl border border-white/60 bg-white/95 p-4 text-[13px] leading-relaxed text-slate-600 shadow-xl backdrop-blur-xl animate-fade-in"
          style={{ top: "calc(env(safe-area-inset-top, 0px) + 68px)" }}
        >
          <p className="mb-1.5 text-sm font-semibold text-slate-800">电话模式</p>
          <ul className="space-y-1">
            <li>· 直接说话即可，边说话边出字；停顿一下会自动发送</li>
            <li>· AI 回复逐句语音播报，随时可以直接开口或点麦克风打断</li>
            <li>· 点黑色箭头立即发送；点右上角「字」可切换为打字</li>
          </ul>
          <div className="mt-3 space-y-2.5 border-t border-slate-200/70 pt-2.5">
            <div>
              <p className="mb-1.5 text-xs font-medium text-slate-500">播报音色</p>
              <div className="flex gap-2">
                {VOICE_OPTIONS.map((option) => (
                  <button
                    key={option.id}
                    type="button"
                    onClick={() => handleSelectVoice(option.id)}
                    disabled={!ttsEnabled}
                    className={`ml-0 flex-1 rounded-xl px-3 py-2 text-xs font-medium transition active:scale-95 disabled:opacity-40 ${
                      voiceId === option.id
                        ? "bg-slate-800 text-white"
                        : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-xs font-medium text-slate-600">开口打断</p>
                <p className="text-[11px] text-slate-400">
                  AI 说话时直接开口即可打断；如果回声误触发可关闭
                </p>
              </div>
              <button
                type="button"
                onClick={handleToggleBargeIn}
                role="switch"
                aria-checked={bargeIn}
                className={`ml-0 shrink-0 rounded-full px-3 py-1.5 text-xs font-medium transition active:scale-95 ${
                  bargeIn
                    ? "bg-emerald-100 text-emerald-700"
                    : "bg-slate-100 text-slate-500"
                }`}
              >
                {bargeIn ? "已开启" : "已关闭"}
              </button>
            </div>
          </div>
        </div>
      )}

      {scenarioOpen && (
        <div
          className="absolute left-1/2 z-30 w-64 -translate-x-1/2 overflow-hidden rounded-2xl border border-white/60 bg-white/95 shadow-xl backdrop-blur-xl animate-fade-in"
          style={{ top: "calc(env(safe-area-inset-top, 0px) + 68px)" }}
          role="menu"
        >
          {CALL_SCENARIOS.map((item) => {
            const active = item.id === scenario;
            return (
              <button
                key={item.id}
                type="button"
                role="menuitem"
                onClick={() => handleSelectScenario(item.id)}
                className={`ml-0 flex w-full items-start gap-2 px-4 py-3 text-left transition ${
                  active ? "bg-purple-50" : "hover:bg-white/70"
                }`}
              >
                <div className="min-w-0 flex-1">
                  <p
                    className={`text-sm font-medium ${
                      active ? "text-purple-600" : "text-slate-700"
                    }`}
                  >
                    {item.label}
                  </p>
                  <p className="mt-0.5 text-[11px] text-slate-400">{item.hint}</p>
                </div>
                {active && (
                  <Check className="mt-0.5 h-4 w-4 shrink-0 text-purple-500" />
                )}
              </button>
            );
          })}
        </div>
      )}

      {/* 中部：光球 + 状态 + 实时转写 / 回复 */}
      <div className="relative z-10 flex min-h-0 flex-1 flex-col items-center justify-center px-7">
        <div className="relative flex h-[176px] w-[176px] items-center justify-center sm:h-[214px] sm:w-[214px]">
          {orbActive && (
            <>
              <span
                className="call-ring absolute inset-[10px] rounded-full"
                style={{ border: "1.5px solid rgba(255, 255, 255, 0.65)" }}
              />
              <span
                className="call-ring absolute inset-[10px] rounded-full"
                style={{
                  border: "1.5px solid rgba(255, 255, 255, 0.65)",
                  animationDelay: "0.9s",
                }}
              />
              <span
                className="call-ring absolute inset-[10px] rounded-full"
                style={{
                  border: "1.5px solid rgba(255, 255, 255, 0.65)",
                  animationDelay: "1.8s",
                }}
              />
            </>
          )}
          <div
            className="flex h-full w-full items-center justify-center"
            style={{
              transform: `scale(${orbScale})`,
              transition: "transform 90ms linear",
            }}
          >
            <div
              className={`call-orb h-[150px] w-[150px] rounded-full sm:h-[182px] sm:w-[182px] ${
                stage === "speaking" ? "call-orb-active" : ""
              }`}
              style={{ background: orbBackground, boxShadow: orbShadow }}
            />
          </div>
        </div>

        {/* 三个圆点指示 */}
        <div className="mt-6 flex items-center gap-1.5">
          {[0, 1, 2].map((index) => (
            <span
              key={index}
              className={`h-[5px] w-[5px] rounded-full bg-slate-400/80 ${
                dotsAnimated ? "call-dot" : "opacity-50"
              }`}
              style={
                dotsAnimated ? { animationDelay: `${index * 0.18}s` } : undefined
              }
            />
          ))}
        </div>

        <p className="mt-3 text-center text-[15px] font-medium tracking-wide text-slate-600">
          {statusText}
        </p>
        <p className="mt-1 text-[11px] tabular-nums text-slate-400">
          {formatDuration(callSeconds)}
        </p>

        {/* 字幕区：实时转写（预览+已确认） / 上一句用户输入 / AI 回复 */}
        <div className="mt-4 w-full max-w-sm text-center">
          {showLiveTranscript ? (
            <p className="line-clamp-3 text-[16px] leading-relaxed text-slate-700">
              {liveTranscript}
              {stage === "hearing" && (
                <span className="ml-0.5 inline-block h-4 w-[2px] animate-pulse rounded bg-slate-500 align-middle" />
              )}
            </p>
          ) : userText ? (
            <p className="line-clamp-2 text-[13px] leading-relaxed text-slate-500">
              我：{userText}
            </p>
          ) : null}
          {assistantText && (
            <p className="mt-2 line-clamp-5 text-[15px] leading-relaxed text-slate-800">
              {assistantText}
            </p>
          )}
        </div>
      </div>

      {/* 文字输入条（「字」按钮打开） */}
      {textInputOpen && (
        <form
          onSubmit={handleTextSubmit}
          className="relative z-10 mx-5 mb-3 flex shrink-0 items-center gap-2 rounded-full border border-white/60 bg-white/75 py-1.5 pl-5 pr-1.5 shadow-lg backdrop-blur-xl"
        >
          <input
            value={textValue}
            onChange={(event) => setTextValueUi(event.target.value)}
            placeholder="输入文字发给 AI…"
            enterKeyHint="send"
            autoComplete="off"
            autoCorrect="off"
            className="min-w-0 flex-1 bg-transparent text-[15px] text-slate-700 outline-none placeholder:text-slate-400"
          />
          <button
            type="submit"
            disabled={!textValue.trim()}
            aria-label="发送文字"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-slate-900 text-white transition active:scale-95 disabled:opacity-40"
          >
            <ArrowUp className="h-4 w-4" />
          </button>
        </form>
      )}

      {/* 底部三个圆形按钮：麦克风 / 自动播报 / 挂断 */}
      <div className="relative z-10 flex shrink-0 items-center justify-center gap-8 px-6 pb-2 pt-2">
        <button
          type="button"
          onClick={() => runtimeRef.current?.toggleMute()}
          aria-label={micLabel}
          title={micLabel}
          className={`flex h-14 w-14 items-center justify-center rounded-full border border-white/60 bg-white/45 shadow-md backdrop-blur-md transition active:scale-95 ${
            stage === "error"
              ? "text-slate-700"
              : muted || stage === "muted"
                ? "text-slate-400"
                : "text-slate-700"
          } ${
            stage === "speaking" || stage === "hearing" ? "call-mic-live" : ""
          }`}
        >
          {micIcon}
        </button>

        <button
          type="button"
          onClick={handleToggleAutoSpeak}
          disabled={!ttsEnabled}
          aria-label={autoSpeak ? "关闭自动播报" : "开启自动播报"}
          title={
            !ttsEnabled
              ? "语音播报不可用"
              : autoSpeak
                ? "自动播报：开"
                : "自动播报：关"
          }
          className={`flex h-14 w-14 items-center justify-center rounded-full border border-white/60 bg-white/45 shadow-md backdrop-blur-md transition active:scale-95 disabled:opacity-40 ${
            autoSpeak ? "text-slate-700" : "text-slate-400"
          }`}
        >
          {autoSpeak ? (
            <Volume2 className="h-6 w-6" />
          ) : (
            <VolumeX className="h-6 w-6" />
          )}
        </button>

        <button
          type="button"
          onClick={() => runtimeRef.current?.hangUp()}
          aria-label="挂断"
          title="挂断"
          className="flex h-14 w-14 items-center justify-center rounded-full bg-red-500 text-white shadow-lg shadow-red-500/30 transition hover:bg-red-600 active:scale-95"
        >
          <X className="h-6 w-6" />
        </button>
      </div>

      <p
        className="relative z-10 shrink-0 text-center text-[11px] text-slate-400"
        style={{ paddingBottom: "calc(env(safe-area-inset-bottom, 0px) + 12px)" }}
      >
        内容由 AI 生成
      </p>
    </div>,
    document.body
  );
}
