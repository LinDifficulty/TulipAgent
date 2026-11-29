"use client";

/* eslint-disable @next/next/no-img-element */

import { ImagePreview } from "@/components/ui/image-preview";
import {
  chatFileDownloadUrl,
  chatFileUrl,
  type ChatAttachmentInfo,
} from "@/lib/api";
import {
  fileKindLabel,
  formatFileSize,
  type PendingAttachment,
} from "@/lib/chat-files";
import {
  Download,
  File,
  FileArchive,
  FileAudio,
  FileImage,
  FileSpreadsheet,
  FileText,
  FileVideo,
  Loader2,
  X,
  type LucideIcon,
} from "lucide-react";

const SPREADSHEET_EXTENSIONS = new Set([
  ".xls",
  ".xlsx",
  ".csv",
  ".tsv",
  ".ods",
]);
const ARCHIVE_EXTENSIONS = new Set([
  ".zip",
  ".rar",
  ".7z",
  ".tar",
  ".gz",
  ".tgz",
  ".bz2",
  ".xz",
]);
const AUDIO_EXTENSIONS = new Set([
  ".mp3",
  ".wav",
  ".flac",
  ".aac",
  ".ogg",
  ".m4a",
  ".wma",
  ".amr",
  ".opus",
]);
const VIDEO_EXTENSIONS = new Set([
  ".mp4",
  ".mov",
  ".mkv",
  ".avi",
  ".webm",
  ".flv",
  ".wmv",
  ".m4v",
  ".3gp",
]);
const TEXT_EXTENSIONS = new Set([
  ".txt",
  ".md",
  ".markdown",
  ".pdf",
  ".doc",
  ".docx",
  ".rtf",
  ".json",
  ".xml",
  ".yaml",
  ".yml",
  ".html",
  ".htm",
  ".css",
  ".js",
  ".ts",
  ".py",
  ".java",
  ".go",
  ".rs",
  ".sh",
  ".bat",
  ".log",
  ".sql",
  ".ini",
  ".cfg",
  ".conf",
  ".toml",
]);

function extensionOf(filename: string): string {
  const name = (filename || "").toLowerCase();
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot) : "";
}

/** 按扩展名/MIME 选择文件卡片图标 */
function fileIcon(filename: string, mimeType?: string): LucideIcon {
  const mime = (mimeType || "").toLowerCase();
  const ext = extensionOf(filename);

  if (fileKindLabel(filename) === "image" || mime.startsWith("image/")) {
    return FileImage;
  }
  if (
    SPREADSHEET_EXTENSIONS.has(ext) ||
    mime.includes("spreadsheet") ||
    mime.includes("excel") ||
    mime.includes("csv")
  ) {
    return FileSpreadsheet;
  }
  if (
    ARCHIVE_EXTENSIONS.has(ext) ||
    mime.includes("zip") ||
    mime.includes("compressed") ||
    mime.includes("x-rar") ||
    mime.includes("x-7z")
  ) {
    return FileArchive;
  }
  if (mime.startsWith("audio/") || AUDIO_EXTENSIONS.has(ext)) {
    return FileAudio;
  }
  if (mime.startsWith("video/") || VIDEO_EXTENSIONS.has(ext)) {
    return FileVideo;
  }
  if (
    TEXT_EXTENSIONS.has(ext) ||
    mime.startsWith("text/") ||
    mime.includes("pdf") ||
    mime.includes("word") ||
    mime.includes("json") ||
    mime.includes("xml") ||
    mime.includes("javascript")
  ) {
    return FileText;
  }
  return File;
}

/** 消息气泡内的附件展示：图片缩略图（可点开大图）+ 文件下载卡片 */
export function ChatAttachments({
  attachments,
  onImageLoad,
}: {
  attachments: ChatAttachmentInfo[];
  /** 图片加载完成回调（用于保持消息列表贴底） */
  onImageLoad?: () => void;
}) {
  if (!attachments || attachments.length === 0) return null;

  const images = attachments.filter((att) => att.kind === "image");
  const files = attachments.filter((att) => att.kind !== "image");

  return (
    <div className="space-y-1.5">
      {images.length === 1 && (
        <ImagePreview
          src={chatFileUrl(images[0].url)}
          alt={images[0].filename}
          className="block h-[220px] w-[220px] max-w-full cursor-zoom-in overflow-hidden rounded-xl bg-primary-foreground/10"
        >
          <img
            src={chatFileUrl(images[0].url)}
            alt={images[0].filename}
            onLoad={onImageLoad}
            className="h-full w-full object-cover"
          />
        </ImagePreview>
      )}

      {images.length > 1 && (
        <div className="grid grid-cols-2 gap-1.5">
          {images.map((att) => (
            <div key={att.id} className="overflow-hidden rounded-lg">
              <ImagePreview
                src={chatFileUrl(att.url)}
                alt={att.filename}
                className="block h-24 w-full cursor-zoom-in"
              >
                <img
                  src={chatFileUrl(att.url)}
                  alt={att.filename}
                  onLoad={onImageLoad}
                  className="h-24 w-full object-cover"
                />
              </ImagePreview>
            </div>
          ))}
        </div>
      )}

      {files.length > 0 && (
        <div className="space-y-1.5">
          {files.map((att) => {
            const Icon = fileIcon(att.filename, att.mime_type);
            return (
              <a
                key={att.id}
                href={chatFileDownloadUrl(att.url, att.filename)}
                download={att.filename}
                rel="noopener noreferrer"
                className="flex w-[240px] max-w-full items-center gap-2.5 rounded-xl border border-primary-foreground/20 bg-primary-foreground/15 px-3 py-2 text-current transition-colors hover:bg-primary-foreground/25"
              >
                <Icon className="h-5 w-5 shrink-0 opacity-80" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px] font-medium leading-tight">
                    {att.filename}
                  </span>
                  <span className="mt-0.5 block text-[11px] leading-tight opacity-70">
                    {formatFileSize(att.size)}
                  </span>
                </span>
                <Download className="h-4 w-4 shrink-0 opacity-70" />
              </a>
            );
          })}
        </div>
      )}
    </div>
  );
}

/** 输入框上方的待发送附件胶囊 */
export function PendingAttachments({
  attachments,
  onRemove,
}: {
  attachments: PendingAttachment[];
  onRemove: (localId: string) => void;
}) {
  if (attachments.length === 0) return null;

  return (
    <div className="flex flex-wrap gap-2">
      {attachments.map((item) => {
        const uploading = item.status === "uploading";
        const removeLabel = `移除附件 ${item.file.name}`;

        if (item.previewUrl) {
          return (
            <div
              key={item.localId}
              className="relative h-14 w-14 shrink-0 overflow-hidden rounded-lg border border-border bg-muted"
            >
              <img
                src={item.previewUrl}
                alt={item.file.name}
                className="h-full w-full object-cover"
              />
              {uploading && (
                <div className="absolute inset-0 flex items-center justify-center bg-black/40">
                  <Loader2 className="h-4 w-4 animate-spin text-white" />
                </div>
              )}
              <button
                type="button"
                onClick={() => onRemove(item.localId)}
                aria-label={removeLabel}
                className="absolute right-0 top-0 flex h-7 w-7 items-center justify-center rounded-bl-lg bg-black/55 text-white transition-colors hover:bg-black/75"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          );
        }

        const Icon = fileIcon(item.file.name, item.file.type);
        return (
          <div
            key={item.localId}
            className="relative flex max-w-[240px] items-center gap-2 rounded-lg border border-border bg-muted/60 py-1.5 pl-2 pr-8"
          >
            <Icon className="h-4 w-4 shrink-0 text-muted-foreground" />
            <span className="min-w-0 flex-1">
              <span className="block truncate text-xs font-medium text-foreground">
                {item.file.name}
              </span>
              <span className="block text-[10px] leading-tight text-muted-foreground">
                {formatFileSize(item.file.size)}
              </span>
            </span>
            {uploading && (
              <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-muted-foreground" />
            )}
            <button
              type="button"
              onClick={() => onRemove(item.localId)}
              aria-label={removeLabel}
              className="absolute right-0.5 top-0.5 flex h-7 w-7 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted-foreground/15 hover:text-foreground"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
