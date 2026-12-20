"use client";

import {
  useState,
  useRef,
  useEffect,
  useLayoutEffect,
  useCallback,
  type DragEvent,
} from "react";
import { ChatMessage, Message } from "./chat-message";
import type { ThinkingPhase } from "./chat-thinking";
import { ChatInput } from "./chat-input";
import { CallOverlay, type CallTurnResult } from "./call-overlay";
import {
  streamChatMessage,
  getWelcomeMessage,
  getConversation,
  uploadChatAttachment,
  getVoiceStatus,
  synthesizeVoice,
  type ChatAttachmentInfo,
  type VoiceStatus,
} from "@/lib/api";
import {
  MAX_CHAT_ATTACHMENTS,
  MAX_CHAT_ATTACHMENT_BYTES,
  isHeicFile,
  isImageFile,
  type PendingAttachment,
} from "@/lib/chat-files";
import { prepareImageForUpload } from "@/lib/image-utils";
import { showToast } from "@/lib/toast";
import { v4 as uuidv4 } from "uuid";

const STORAGE_KEY = "tulip_last_session_id";

// SSR 阶段 useLayoutEffect 会告警；客户端用它保证贴底发生在首帧绘制之前
const useIsomorphicLayoutEffect =
  typeof window !== "undefined" ? useLayoutEffect : useEffect;

interface ChatContainerProps {
  sessionId: string | null;
  onSessionChange: (sessionId: string) => void;
}

/** 从任意异常里取出可展示的中文原因 */
function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

export function ChatContainer({ sessionId, onSessionChange }: ChatContainerProps) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [pending, setPending] = useState<PendingAttachment[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const messagesContainerRef = useRef<HTMLDivElement>(null);
  // 首次填充消息（打开历史会话/欢迎语）时直接贴底，不做平滑滚动
  const jumpToBottomRef = useRef(true);
  const loadedSessionRef = useRef<string | null>(null);
  const pendingRef = useRef<PendingAttachment[]>([]);
  const dragCounterRef = useRef(0);
  const uploadControllersRef = useRef(new Map<string, AbortController>());
  const mountedRef = useRef(true);
  // 流式回复的增量缓冲：按动画帧合并 setState，避免每个 token 都重渲染整页
  const streamBufferRef = useRef<{
    messageId: string;
    answer: string;
    trace: string;
  } | null>(null);
  const streamFrameRef = useRef<number | null>(null);
  const streamStartedAtRef = useRef<number | null>(null);
  const prevMessageCountRef = useRef(0);
  const lastAutoScrollRef = useRef(0);

  // ===== 语音能力（DeepSeek ASR 电话模式 / TTS 播报回复） =====
  const [voiceStatus, setVoiceStatus] = useState<VoiceStatus | null>(null);
  const [callOpen, setCallOpen] = useState(false);
  const [ttsLoadingId, setTtsLoadingId] = useState<string | null>(null);
  const [ttsPlayingId, setTtsPlayingId] = useState<string | null>(null);
  const ttsAudioRef = useRef<HTMLAudioElement | null>(null);
  const ttsUrlRef = useRef<string | null>(null);
  const ttsSeqRef = useRef(0);

  /** 同步更新 pending 状态与 ref，保证异步上传回调和卸载清理都能拿到最新值 */
  const updatePending = useCallback(
    (updater: (prev: PendingAttachment[]) => PendingAttachment[]) => {
      const next = updater(pendingRef.current);
      pendingRef.current = next;
      setPending(next);
    },
    []
  );

  /** 把缓冲的流式增量写入消息状态（按动画帧合并，降低渲染频率） */
  const flushStreamBuffer = useCallback(() => {
    if (streamFrameRef.current !== null) {
      cancelAnimationFrame(streamFrameRef.current);
      streamFrameRef.current = null;
    }
    const buffer = streamBufferRef.current;
    if (!buffer || !mountedRef.current) return;

    const { messageId, answer, trace } = buffer;
    buffer.answer = "";
    buffer.trace = "";
    if (!answer && !trace) return;

    setMessages((prev) =>
      prev.map((message) => {
        if (message.id !== messageId) return message;
        const content = message.content + answer;
        const thinking = (message.thinking ?? "") + trace;
        const phase: ThinkingPhase =
          content.length > 0 ? "answering" : message.phase ?? "thinking";
        return {
          ...message,
          content,
          thinking,
          phase,
          thinkingMs:
            message.thinkingMs ??
            (content.length > 0 && streamStartedAtRef.current !== null
              ? Date.now() - streamStartedAtRef.current
              : undefined),
        };
      })
    );
  }, []);

  const scheduleStreamFlush = useCallback(() => {
    if (streamFrameRef.current !== null) return;
    streamFrameRef.current = requestAnimationFrame(() => {
      streamFrameRef.current = null;
      flushStreamBuffer();
    });
  }, [flushStreamBuffer]);

  /** 丢弃尚未写入状态的流式缓冲（发送失败/组件卸载时） */
  const discardStreamBuffer = useCallback(() => {
    if (streamFrameRef.current !== null) {
      cancelAnimationFrame(streamFrameRef.current);
      streamFrameRef.current = null;
    }
    streamBufferRef.current = null;
  }, []);

  /**
   * 只滚动消息容器本身（不用 scrollIntoView，避免连带滚动祖先元素）。
   * behavior="auto" 用于历史会话首次填充：直接贴底，不做长距离平滑滚动动画。
   */
  const scrollToBottom = useCallback((behavior: ScrollBehavior = "smooth") => {
    const container = messagesContainerRef.current;
    if (!container) return;
    container.scrollTo({ top: container.scrollHeight, behavior });
  }, []);

  /** 图片加载/流式增量时，只有用户本来就在底部才继续贴底，避免打断向上翻阅 */
  const scrollIfNearBottom = useCallback(() => {
    const container = messagesContainerRef.current;
    if (!container) return;
    const distance =
      container.scrollHeight - container.scrollTop - container.clientHeight;
    if (distance >= 200) return;
    // 流式 token 每帧都会触发，节流一下，避免高频 smooth 滚动打架
    const now = Date.now();
    if (now - lastAutoScrollRef.current < 150) return;
    lastAutoScrollRef.current = now;
    scrollToBottom("smooth");
  }, [scrollToBottom]);

  // 新增消息时贴底；流式增量只在本就接近底部时跟随，避免打断向上翻阅。
  // 首次填充（打开会话/欢迎语）直接跳到底部，避免整屏消息平滑“扫”过去。
  useIsomorphicLayoutEffect(() => {
    if (messages.length !== prevMessageCountRef.current) {
      prevMessageCountRef.current = messages.length;
      const jump = jumpToBottomRef.current;
      jumpToBottomRef.current = false;
      scrollToBottom(jump ? "auto" : "smooth");
    } else {
      scrollIfNearBottom();
    }
  }, [messages, scrollToBottom, scrollIfNearBottom]);

  const loadWelcome = useCallback(async () => {
    try {
      const welcomeMsg = await getWelcomeMessage();
      setMessages([
        {
          id: "welcome",
          role: "assistant",
          content: welcomeMsg,
          timestamp: new Date(),
          phase: "done",
        },
      ]);
    } catch {
      setMessages([
        {
          id: "welcome",
          role: "assistant",
          content: "你好呀~ 我是 TulipAgent 🌷 有什么需要帮忙的吗？",
          timestamp: new Date(),
          phase: "done",
        },
      ]);
    }
  }, []);

  /** 停止当前语音播报（并让进行中的合成请求失效） */
  const stopTts = useCallback(() => {
    ttsSeqRef.current += 1;
    const audio = ttsAudioRef.current;
    if (audio) {
      try {
        audio.pause();
      } catch {
        // 忽略
      }
      audio.onended = null;
      audio.onerror = null;
      audio.src = "";
      ttsAudioRef.current = null;
    }
    if (ttsUrlRef.current) {
      URL.revokeObjectURL(ttsUrlRef.current);
      ttsUrlRef.current = null;
    }
    setTtsLoadingId(null);
    setTtsPlayingId(null);
  }, []);

  /** 播报 / 停止播报某条助手回复 */
  const toggleSpeak = useCallback(
    async (message: Message) => {
      if (ttsPlayingId === message.id || ttsLoadingId === message.id) {
        stopTts();
        return;
      }
      stopTts();
      const seq = ++ttsSeqRef.current;
      setTtsLoadingId(message.id);
      try {
        const blob = await synthesizeVoice(message.content);
        if (ttsSeqRef.current !== seq || !mountedRef.current) return;
        const url = URL.createObjectURL(blob);
        const audio = new Audio(url);
        ttsAudioRef.current = audio;
        ttsUrlRef.current = url;
        audio.onended = () => {
          if (ttsAudioRef.current === audio) stopTts();
        };
        audio.onerror = () => {
          if (ttsAudioRef.current === audio) {
            showToast("语音播报失败，请稍后再试", "error");
            stopTts();
          }
        };
        await audio.play();
        if (ttsSeqRef.current !== seq) {
          try {
            audio.pause();
          } catch {
            // 忽略
          }
          return;
        }
        setTtsLoadingId(null);
        setTtsPlayingId(message.id);
      } catch (error) {
        if (ttsSeqRef.current !== seq) return;
        setTtsLoadingId(null);
        showToast(errorMessage(error, "语音播报失败，请稍后再试"), "error", 4000);
      }
    },
    [stopTts, ttsLoadingId, ttsPlayingId]
  );

  // 查询语音能力；失败时保持隐藏语音按钮，但网络恢复/回到前台时重试，
  // 避免冷启动瞬间探测失败导致整个会话都没有电话模式入口
  useEffect(() => {
    let cancelled = false;
    let retryTimer: number | null = null;
    let retryDelay = 5000;

    const clearRetry = () => {
      if (retryTimer !== null) {
        window.clearTimeout(retryTimer);
        retryTimer = null;
      }
    };

    const probe = () => {
      clearRetry();
      getVoiceStatus()
        .then((status) => {
          if (!cancelled) setVoiceStatus(status);
        })
        .catch(() => {
          // 旧后端或探测失败：稍后重试（退避到最多 60 秒）
          if (cancelled) return;
          retryTimer = window.setTimeout(probe, retryDelay);
          retryDelay = Math.min(retryDelay * 2, 60000);
        });
    };

    const retryNow = () => {
      if (cancelled) return;
      retryDelay = 5000;
      probe();
    };
    const handleVisibility = () => {
      if (document.visibilityState === "visible") retryNow();
    };

    probe();
    window.addEventListener("online", retryNow);
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      cancelled = true;
      clearRetry();
      window.removeEventListener("online", retryNow);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, []);

  // 切换会话时停止播报
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    stopTts();
  }, [sessionId, stopTts]);
  /* eslint-enable react-hooks/set-state-in-effect */

  // 卸载时停止播报并释放音频地址
  useEffect(() => {
    return () => {
      stopTts();
      const audio = ttsAudioRef.current;
      if (audio) {
        try {
          audio.pause();
        } catch {
          // 忽略
        }
      }
      if (ttsUrlRef.current) {
        URL.revokeObjectURL(ttsUrlRef.current);
        ttsUrlRef.current = null;
      }
    };
  }, [stopTts]);

  // 加载会话消息
  const loadSession = useCallback(
    async (sid: string) => {
      setIsLoading(true);
      try {
        const data = await getConversation(sid);
        if (data.messages.length > 0) {
          const msgs: Message[] = [];
          data.messages.forEach((row) => {
            msgs.push({
              id: `user-${row.id}`,
              role: "user",
              content: row.message,
              timestamp: new Date(row.created_at),
              attachments: row.attachments ?? [],
            });
            msgs.push({
              id: `assistant-${row.id}`,
              role: "assistant",
              content: row.response,
              timestamp: new Date(row.created_at),
              thinking: row.reasoning ?? undefined,
              thinkingMs: row.reasoning_ms ?? undefined,
              phase: "done",
            });
          });
          setMessages(msgs);
        } else {
          await loadWelcome();
        }
      } catch {
        await loadWelcome();
      } finally {
        setIsLoading(false);
      }
    },
    [loadWelcome]
  );

  // 初始加载
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (sessionId && sessionId !== loadedSessionRef.current) {
      loadedSessionRef.current = sessionId;
      loadSession(sessionId);
    } else if (!sessionId) {
      loadedSessionRef.current = null;
      loadWelcome();
    }
  }, [sessionId, loadSession, loadWelcome]);
  /* eslint-enable react-hooks/set-state-in-effect */

  // 卸载时中止上传并释放所有未发送附件的预览 URL
  useEffect(() => {
    mountedRef.current = true;
    const controllers = uploadControllersRef.current;
    return () => {
      mountedRef.current = false;
      discardStreamBuffer();
      for (const controller of controllers.values()) {
        controller.abort();
      }
      controllers.clear();
      for (const item of pendingRef.current) {
        if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
      }
      pendingRef.current = [];
    };
  }, [discardStreamBuffer]);

  const removeAttachment = useCallback(
    (localId: string) => {
      const controller = uploadControllersRef.current.get(localId);
      if (controller) {
        controller.abort();
        uploadControllersRef.current.delete(localId);
      }
      const target = pendingRef.current.find((item) => item.localId === localId);
      if (target?.previewUrl) URL.revokeObjectURL(target.previewUrl);
      updatePending((prev) => prev.filter((item) => item.localId !== localId));
    },
    [updatePending]
  );

  const addFiles = useCallback(
    (files: File[]) => {
      if (files.length === 0) return;

      const remaining = MAX_CHAT_ATTACHMENTS - pendingRef.current.length;
      if (remaining <= 0) {
        showToast("最多上传 6 个附件", "info");
        return;
      }

      // 同步占位，避免连续两次选择文件时突破数量上限
      const accepted: PendingAttachment[] = [];
      for (const file of files) {
        if (accepted.length >= remaining) {
          showToast("最多上传 6 个附件", "info");
          break;
        }
        if (file.size > MAX_CHAT_ATTACHMENT_BYTES) {
          showToast(`「${file.name}」超过 20MB，暂不支持上传`, "error");
          continue;
        }
        accepted.push({
          localId: uuidv4(),
          file,
          previewUrl: isImageFile(file) ? URL.createObjectURL(file) : null,
          status: "uploading",
        });
      }
      if (accepted.length === 0) return;

      updatePending((prev) => [...prev, ...accepted]);

      // 顺序处理：避免手机同时解码/压缩多张大图导致内存峰值
      void (async () => {
        for (const item of accepted) {
          if (!mountedRef.current) break;

          let prepared = item.file;
          let previewUrl = item.previewUrl;

          if (isImageFile(item.file)) {
            try {
              prepared = await prepareImageForUpload(item.file);
            } catch (error) {
              if (isHeicFile(item.file)) {
                // HEIC 是浏览器/WebView 普遍无法解码的格式，提示用户换图
                if (mountedRef.current) {
                  showToast(
                    errorMessage(error, "暂不支持该图片格式，请换一张 JPG / PNG 图片"),
                    "error",
                    4000
                  );
                }
                removeAttachment(item.localId);
                continue;
              }
              // 其它无法解码的“图片”（TIFF/SVG/AVIF 等）退化为普通文件上传
              if (previewUrl) {
                URL.revokeObjectURL(previewUrl);
                previewUrl = null;
                updatePending((prev) =>
                  prev.map((current) =>
                    current.localId === item.localId
                      ? { ...current, previewUrl: null }
                      : current
                  )
                );
              }
              prepared = item.file;
            }
          }

          const controller = new AbortController();
          uploadControllersRef.current.set(item.localId, controller);

          // 压缩期间用户可能已经移除了这一项，此时不再发起上传
          if (
            !mountedRef.current ||
            !pendingRef.current.some(
              (current) => current.localId === item.localId
            )
          ) {
            uploadControllersRef.current.delete(item.localId);
            continue;
          }

          try {
            const uploaded = await uploadChatAttachment(
              prepared,
              controller.signal
            );
            if (!mountedRef.current) break;
            // 用户可能在上传期间移除了这一项
            if (
              !pendingRef.current.some((current) => current.localId === item.localId)
            ) {
              continue;
            }
            updatePending((prev) =>
              prev.map((current) =>
                current.localId === item.localId
                  ? { ...current, status: "ready", uploaded }
                  : current
              )
            );
          } catch (error) {
            if (!mountedRef.current) break;
            if (controller.signal.aborted) continue;
            if (
              !pendingRef.current.some((current) => current.localId === item.localId)
            ) {
              continue;
            }
            removeAttachment(item.localId);
            showToast(
              errorMessage(error, "附件上传失败，请重试"),
              "error",
              4000
            );
          } finally {
            uploadControllersRef.current.delete(item.localId);
          }
        }
      })();
    },
    [removeAttachment, updatePending]
  );

  /** 发送消息并流式接收回复；返回是否成功，失败时保留输入文字和待发送附件供重试 */
  const handleSend = async (content: string): Promise<boolean> => {
    const current = pendingRef.current;
    if (current.some((item) => item.status === "uploading")) {
      showToast("附件还在上传中，请稍候", "info");
      return false;
    }

    const uploaded: ChatAttachmentInfo[] = current
      .filter((item) => item.status === "ready" && item.uploaded)
      .map((item) => item.uploaded!);
    const text = content.trim();
    if (!text && uploaded.length === 0) return false;
    // 发送新消息时停止之前的语音播报
    stopTts();

    const userMessage: Message = {
      id: uuidv4(),
      role: "user",
      content: text,
      timestamp: new Date(),
      attachments: uploaded,
    };

    // 点击发送后立即把附件移入消息气泡，清空输入框上方的待发送区
    for (const item of current) {
      if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
    }
    updatePending(() => []);

    const assistantId = uuidv4();
    const assistantMessage: Message = {
      id: assistantId,
      role: "assistant",
      content: "",
      thinking: "",
      timestamp: new Date(),
      phase: "thinking",
    };

    streamBufferRef.current = {
      messageId: assistantId,
      answer: "",
      trace: "",
    };
    streamStartedAtRef.current = Date.now();

    setMessages((prev) => [...prev, userMessage, assistantMessage]);
    setIsLoading(true);

    let streamedSessionId = "";

    try {
      await streamChatMessage(
        {
          message: text,
          session_id: sessionId || undefined,
          attachment_ids: uploaded.map((attachment) => attachment.id),
        },
        {
          onSession: (sid) => {
            streamedSessionId = sid;
          },
          onTrace: (chunk) => {
            const buffer = streamBufferRef.current;
            if (!buffer) return;
            buffer.trace += chunk;
            scheduleStreamFlush();
          },
          onDelta: (chunk) => {
            const buffer = streamBufferRef.current;
            if (!buffer) return;
            buffer.answer += chunk;
            scheduleStreamFlush();
          },
          onDemote: () => {
            // 当前轮先按答案流式显示，确认是工具调用前的中间文本后移入思考面板
            flushStreamBuffer();
            setMessages((prev) =>
              prev.map((message) => {
                if (message.id !== assistantId || !message.content) {
                  return message;
                }
                const thinking = message.thinking ?? "";
                const separator =
                  thinking && !thinking.endsWith("\n") ? "\n\n" : "";
                return {
                  ...message,
                  thinking: thinking + separator + message.content,
                  content: "",
                  phase: "thinking" as ThinkingPhase,
                  // 中间轮的“答案”不算数，等真正答案开始时重新计时
                  thinkingMs: undefined,
                };
              })
            );
          },
          onDone: (result) => {
            flushStreamBuffer();
            if (mountedRef.current) {
              setMessages((prev) =>
                prev.map((message) => {
                  if (message.id !== assistantId) return message;
                  return {
                    ...message,
                    content: result.response || message.content,
                    thinking:
                      result.reasoning || message.thinking || undefined,
                    thinkingMs: result.reasoning_ms ?? message.thinkingMs,
                    phase: "done" as ThinkingPhase,
                  };
                })
              );
            }

            const finalSessionId = result.session_id || streamedSessionId;
            if (finalSessionId && !sessionId) {
              // 标记为已加载，避免 page 更新 sessionId 后重新拉取并覆盖当前消息
              loadedSessionRef.current = finalSessionId;
              onSessionChange(finalSessionId);
              if (typeof window !== "undefined") {
                localStorage.setItem(STORAGE_KEY, finalSessionId);
              }
            }
          },
        }
      );
      return true;
    } catch (error) {
      // 发送失败：撤回乐观消息，把附件恢复到输入框上方并重新生成预览，
      // 输入框文字由 ChatInput 保留，用户可以直接重试
      discardStreamBuffer();
      const restored = current.map((item) => ({
        ...item,
        previewUrl: item.previewUrl
          ? URL.createObjectURL(item.file)
          : null,
      }));
      if (mountedRef.current) {
        updatePending(() => restored);
        setMessages((prev) =>
          prev.filter(
            (item) => item.id !== userMessage.id && item.id !== assistantId
          )
        );
      }
      showToast(errorMessage(error, "发送失败，请稍后再试"), "error", 5000);
      return false;
    } finally {
      discardStreamBuffer();
      streamStartedAtRef.current = null;
      setIsLoading(false);
    }
  };

  /** 电话模式完成一轮对话：把用户语音转写文字和 AI 回复写入消息列表并同步会话 */
  const handleCallTurnComplete = useCallback(
    (turn: CallTurnResult) => {
      const userMessage: Message = {
        id: uuidv4(),
        role: "user",
        content: turn.userText,
        timestamp: new Date(),
      };
      const assistantMessage: Message = {
        id: uuidv4(),
        role: "assistant",
        content: turn.assistantText,
        timestamp: new Date(),
        thinking: turn.reasoning || undefined,
        thinkingMs: turn.reasoningMs ?? undefined,
        phase: "done",
      };
      jumpToBottomRef.current = true;
      setMessages((prev) => [...prev, userMessage, assistantMessage]);

      const finalSessionId = turn.sessionId;
      if (finalSessionId && finalSessionId !== sessionId) {
        // 标记为已加载，避免 page 更新 sessionId 后重新拉取并覆盖当前消息
        loadedSessionRef.current = finalSessionId;
        onSessionChange(finalSessionId);
        if (typeof window !== "undefined") {
          localStorage.setItem(STORAGE_KEY, finalSessionId);
        }
      }
    },
    [sessionId, onSessionChange]
  );

  /** 打开电话模式：先停掉聊天区正在播放的语音播报 */
  const handleStartCall = useCallback(() => {
    stopTts();
    setCallOpen(true);
  }, [stopTts]);

  const handleDragEnter = (event: DragEvent<HTMLDivElement>) => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    event.stopPropagation();
    // 回复中不显示拖拽浮层，drop 时再提示
    if (isLoading) return;
    dragCounterRef.current += 1;
    setIsDragging(true);
  };

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    event.stopPropagation();
    event.dataTransfer.dropEffect = "copy";
  };

  const handleDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    if (dragCounterRef.current === 0) return;
    dragCounterRef.current -= 1;
    if (dragCounterRef.current === 0) setIsDragging(false);
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    event.stopPropagation();
    dragCounterRef.current = 0;
    setIsDragging(false);
    if (isLoading) {
      showToast("请等待当前回复完成", "info");
      return;
    }
    const files = Array.from(event.dataTransfer.files);
    if (files.length > 0) addFiles(files);
  };

  const uploading = pending.some((item) => item.status === "uploading");
  const voiceEnabled = !!(voiceStatus?.enabled && voiceStatus.asr);
  const ttsEnabled = !!(voiceStatus?.enabled && voiceStatus.tts);
  // 流式回复时由消息里的思考面板承担加载态，不再显示额外的打字指示器
  const hasStreamingReply = messages.some(
    (message) =>
      message.role === "assistant" &&
      (message.phase === "thinking" || message.phase === "answering")
  );

  return (
    <div
      className="flex flex-col h-full relative"
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      {/* 消息列表 */}
      <div
        ref={messagesContainerRef}
        className="flex-1 overflow-y-auto px-4 md:px-6 py-4 md:py-5 space-y-0.5 scroll-container"
      >
        {messages.map((message, i) => (
          <div
            key={message.id}
            className="animate-fade-in-up"
            style={{ animationDelay: `${Math.min(i * 50, 250)}ms` }}
          >
            <ChatMessage
              message={message}
              onMediaLoad={scrollIfNearBottom}
              canSpeak={ttsEnabled}
              speechState={
                ttsPlayingId === message.id
                  ? "playing"
                  : ttsLoadingId === message.id
                    ? "loading"
                    : "idle"
              }
              onToggleSpeech={() => void toggleSpeak(message)}
            />
          </div>
        ))}

        {/* Typing indicator（历史加载或等待首包时） */}
        {isLoading && !hasStreamingReply && (
          <div className="flex gap-3 py-3 animate-fade-in">
            <div className="flex h-9 w-9 md:h-10 md:w-10 shrink-0 items-center justify-center rounded-full bg-secondary text-secondary-foreground">
              <svg
                className="h-4 w-4 md:h-[18px] md:w-[18px] animate-pulse"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
              >
                <path d="M12 8V12L15 15" strokeLinecap="round" />
                <circle cx="12" cy="12" r="10" />
              </svg>
            </div>
            <div className="bg-card border border-border/80 rounded-2xl rounded-tl-md px-5 py-3.5 shadow-sm">
              <div className="flex items-center gap-1.5">
                {[0, 1, 2].map((i) => (
                  <span
                    key={i}
                    className="inline-block w-[7px] h-[7px] rounded-full bg-primary/40"
                    style={{
                      animation: `typing-pulse 1.4s ease-in-out ${i * 0.2}s infinite`,
                    }}
                  />
                ))}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* 拖拽文件浮层 */}
      {isDragging && (
        <div className="pointer-events-none absolute inset-0 z-30 flex items-center justify-center bg-background/70 backdrop-blur-sm">
          <div className="rounded-2xl border-2 border-dashed border-primary/50 bg-card px-6 py-5 text-sm font-medium text-foreground shadow-lg">
            松开即可添加文件
          </div>
        </div>
      )}

      <ChatInput
        onSend={handleSend}
        disabled={isLoading}
        attachments={pending}
        onAddFiles={addFiles}
        onRemoveAttachment={removeAttachment}
        uploading={uploading}
        callEnabled={voiceEnabled}
        onStartCall={handleStartCall}
      />

      <CallOverlay
        open={callOpen}
        onClose={() => setCallOpen(false)}
        sessionId={sessionId}
        voiceStatus={voiceStatus}
        onTurnComplete={handleCallTurnComplete}
      />
    </div>
  );
}
