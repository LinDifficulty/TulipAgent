import type { ChatAttachmentInfo } from "./api";

/** 单条消息最多附带的文件数（与后端 MAX_ATTACHMENTS_PER_MESSAGE 一致） */
export const MAX_CHAT_ATTACHMENTS = 6;
/** 单个附件大小上限（与后端 CHAT_UPLOAD_MAX_MB 默认值一致） */
export const MAX_CHAT_ATTACHMENT_BYTES = 20 * 1024 * 1024;

/** 输入框上方待发送的附件（本地状态，尚未成为消息的一部分） */
export interface PendingAttachment {
  /** 本地唯一 ID，用于更新/移除 */
  localId: string;
  /** 用户选择的原始文件 */
  file: File;
  /** 图片预览的 object URL；非图片为 null */
  previewUrl: string | null;
  status: "uploading" | "ready" | "error";
  /** 上传成功后的服务端附件信息 */
  uploaded?: ChatAttachmentInfo;
  error?: string;
}

/** 与后端 human_size 保持一致：B / KB / MB，保留一位小数 */
export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const IMAGE_EXTENSION_RE =
  /\.(jpe?g|png|webp|gif|heic|heif|bmp|avif|svg|tiff?)$/i;
const HEIC_EXTENSION_RE = /\.(heic|heif)$/i;

/**
 * 是否为图片文件。
 * 部分安卓 WebView / 相册给出的 MIME 是空或 application/octet-stream，
 * 所以 MIME 判断之外再用扩展名兜底（HEIC 也按图片处理，交给
 * prepareImageForUpload 给出中文提示）。
 */
export function isImageFile(file: File): boolean {
  const type = (file.type || "").toLowerCase();
  if (type.startsWith("image/")) return true;
  return IMAGE_EXTENSION_RE.test(file.name || "");
}

/** HEIC/HEIF 在浏览器与安卓 WebView 中通常无法解码，需要单独提示 */
export function isHeicFile(file: File): boolean {
  const type = (file.type || "").toLowerCase();
  return (
    type.includes("heic") ||
    type.includes("heif") ||
    HEIC_EXTENSION_RE.test(file.name || "")
  );
}

/** 根据文件名推断展示类型（服务端 kind 缺失/异常时兜底） */
export function fileKindLabel(filename: string): "image" | "file" {
  return IMAGE_EXTENSION_RE.test(filename || "") ? "image" : "file";
}
