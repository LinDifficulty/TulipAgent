// 菜品图片上传前的预处理。
//
// 为什么需要：
// 1. 手机相机拍的照片通常 2~10MB，公网部署常见的 Nginx 默认限制只有 1MB，
//    请求会在到达后端前就被 413 拒绝（返回 HTML，前端只能看到“上传失败”）。
// 2. 安卓 WebView / 相册应用给出的 MIME 可能是 image/heic、image/jpg、
//    application/octet-stream，直接上传会被后端按类型拒绝。
//
// 这里统一把图片解码后重编码为 JPEG，并把尺寸/体积压到 1MB 以内，
// 既绕开反向代理限制，也统一了格式与 Content-Type。

/** 压缩后的目标体积：留在 Nginx 默认 1MB 限制之内 */
const TARGET_BYTES = 900 * 1024;
/** 原图已经足够小、格式也合规时直接上传，避免无谓的画质损失 */
const KEEP_ORIGINAL_BYTES = 700 * 1024;
/** 压缩后的最长边 */
const MAX_DIMENSION = 1600;
/** 大图解码前的保护阈值，避免手机上一次性分配过多内存 */
const MAX_SOURCE_BYTES = 40 * 1024 * 1024;

const ALLOWED_TYPES = new Set([
  "image/jpeg",
  "image/jpg",
  "image/pjpeg",
  "image/png",
  "image/webp",
  "image/gif",
]);

const HEIC_TYPES = new Set([
  "image/heic",
  "image/heif",
  "image/heic-sequence",
  "image/heif-sequence",
]);

const COMPRESS_QUALITIES = [0.86, 0.8, 0.74, 0.68, 0.6];

function isImageLike(type: string): boolean {
  return (
    type === "" ||
    type === "application/octet-stream" ||
    type.startsWith("image/")
  );
}

function looksLikeHeic(file: File): boolean {
  return (
    HEIC_TYPES.has((file.type || "").toLowerCase()) ||
    /\.(heic|heif)$/i.test(file.name || "")
  );
}

function outputName(name: string): string {
  const base = name.replace(/\.[^./\\]+$/, "").trim() || "dish";
  return `${base}.jpg`;
}

function canvasToBlob(
  canvas: HTMLCanvasElement,
  quality: number
): Promise<Blob | null> {
  return new Promise((resolve) => {
    canvas.toBlob((blob) => resolve(blob), "image/jpeg", quality);
  });
}

function drawSource(
  source: CanvasImageSource,
  width: number,
  height: number
): HTMLCanvasElement | null {
  if (!width || !height) return null;

  const scale = Math.min(1, MAX_DIMENSION / Math.max(width, height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));

  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  // JPEG 不支持透明，先铺白底，避免 PNG 透明区域变黑
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  // 现代 WebView/浏览器在绘制时会按 EXIF 方向自动旋转
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
  return canvas;
}

/**
 * 优先用 createImageBitmap 在解码阶段就降采样：
 * 4800 万像素的手机照片如果按原分辨率解码，会占用数百 MB 内存，
 * 低端机 WebView 可能直接 OOM。resizeWidth 会保持宽高比。
 */
async function renderWithImageBitmap(
  file: File
): Promise<HTMLCanvasElement | null> {
  if (typeof createImageBitmap !== "function") return null;

  let bitmap: ImageBitmap | null = null;
  try {
    bitmap = await createImageBitmap(file, {
      resizeWidth: MAX_DIMENSION,
      resizeQuality: "high",
      imageOrientation: "from-image",
    });
  } catch {
    try {
      bitmap = await createImageBitmap(file);
    } catch {
      return null;
    }
  }

  try {
    return drawSource(bitmap, bitmap.width, bitmap.height);
  } finally {
    bitmap.close();
  }
}

/** 老 WebView 的兜底路径：<img> 解码后绘制 */
async function renderWithImageElement(
  file: File
): Promise<HTMLCanvasElement | null> {
  const url = URL.createObjectURL(file);
  const img = new Image();
  try {
    img.src = url;

    let loaded = true;
    try {
      await img.decode();
    } catch {
      // Chromium 的 decode() 对合法大图也可能因为内存预算抛错，
      // 以 load 事件为准再确认一次
      loaded = await new Promise<boolean>((resolve) => {
        if (img.complete) {
          resolve(img.naturalWidth > 0);
          return;
        }
        const cleanup = () => {
          img.removeEventListener("load", onLoad);
          img.removeEventListener("error", onError);
        };
        const onLoad = () => {
          cleanup();
          resolve(true);
        };
        const onError = () => {
          cleanup();
          resolve(false);
        };
        img.addEventListener("load", onLoad);
        img.addEventListener("error", onError);
      });
    }

    if (!loaded) return null;
    return drawSource(
      img,
      img.naturalWidth || img.width,
      img.naturalHeight || img.height
    );
  } catch {
    return null;
  } finally {
    URL.revokeObjectURL(url);
  }
}

async function renderToCanvas(file: File): Promise<HTMLCanvasElement | null> {
  const viaBitmap = await renderWithImageBitmap(file);
  if (viaBitmap) return viaBitmap;
  return renderWithImageElement(file);
}

function downscale(source: HTMLCanvasElement, ratio: number): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(source.width * ratio));
  canvas.height = Math.max(1, Math.round(source.height * ratio));
  const ctx = canvas.getContext("2d");
  if (!ctx) return source;
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
  return canvas;
}

async function compressCanvas(source: HTMLCanvasElement): Promise<Blob> {
  let current = source;
  for (let round = 0; round < 3; round++) {
    for (const quality of COMPRESS_QUALITIES) {
      const blob = await canvasToBlob(current, quality);
      if (blob && blob.size <= TARGET_BYTES) return blob;
    }
    current = downscale(current, 0.75);
  }

  const fallback = await canvasToBlob(current, 0.55);
  if (!fallback) throw new Error("图片处理失败，请重试");
  return fallback;
}

/**
 * 把用户选择的图片转成适合上传的 JPEG File：
 * 压缩到 1MB 以内、修正 MIME、最长边不超过 1600px。
 */
export async function prepareImageForUpload(file: File): Promise<File> {
  if (file.size > MAX_SOURCE_BYTES) {
    throw new Error("图片文件过大，请换一张图片");
  }

  const type = (file.type || "").toLowerCase();

  // 已经是合规的小图（或小 GIF）时不重新编码，保留原画质/动画
  if (ALLOWED_TYPES.has(type) && file.size <= KEEP_ORIGINAL_BYTES) {
    return file;
  }

  if (!isImageLike(type)) {
    throw new Error("请选择图片文件（JPG / PNG / WebP）");
  }

  const canvas = await renderToCanvas(file);
  if (!canvas) {
    // 浏览器无法解码。此时只能上传原图，但只允许小于压缩目标的原图——
    // 更大的文件在默认 1MB 的 Nginx 限制下必然 413，直接给出可操作的提示更好。
    if (ALLOWED_TYPES.has(type) && file.size <= TARGET_BYTES) {
      return file;
    }
    if (looksLikeHeic(file)) {
      throw new Error(
        "暂不支持 HEIC / HEIF 格式，请在相册里选择 JPG 图片，或在相机设置中关闭「高效图片」"
      );
    }
    throw new Error("无法读取这张图片，请换一张 JPG / PNG 图片试试");
  }

  const blob = await compressCanvas(canvas);
  if (blob.size > TARGET_BYTES) {
    throw new Error("图片处理后仍然过大，请换一张图片");
  }

  return new File([blob], outputName(file.name), {
    type: "image/jpeg",
    lastModified: Date.now(),
  });
}
