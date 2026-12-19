/**
 * 生成 HarmonyOS 应用图标（与 Android 使用同一份原版 logo）。
 *
 * 用法（在 frontend/ 下）：npm run harmony:assets
 * 输出：
 *   ../harmony/AppScope/resources/base/media/{background,foreground}.png  (1024x1024，分层图标)
 *   ../harmony/entry/src/main/resources/base/media/startIcon.png         (512x512，启动页图标)
 *
 * 注意：前景图使用「不透明白底 + 居中 logo」而不是透明底白色图形，
 * 这样即使桌面只渲染前景层或主题背景不是蓝色，图标也不会变成一片空白。
 */
import sharp from "sharp";
import { mkdir } from "node:fs/promises";
import path from "node:path";

const SOURCE = path.resolve("src/app/icon.png");
const APP_MEDIA = path.resolve("../harmony/AppScope/resources/base/media");
const ENTRY_MEDIA = path.resolve("../harmony/entry/src/main/resources/base/media");

/** 去掉棋盘格背景与水印，并裁剪到 logo 内容的方形区域（与 Android 脚本一致） */
async function loadLogo() {
  const { data, info } = await sharp(SOURCE)
    .ensureAlpha()
    .raw()
    .toBuffer({ resolveWithObject: true });
  const { width, height, channels } = info;
  const cx = width / 2;
  const cy = height / 2;

  let minX = width;
  let minY = height;
  let maxX = 0;
  let maxY = 0;

  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * channels;
      const r = data[i];
      const g = data[i + 1];
      const b = data[i + 2];
      const max = Math.max(r, g, b);
      const min = Math.min(r, g, b);
      const distance = Math.hypot(x - cx, y - cy);

      // 近白/浅灰 = 棋盘格或水印；距离圆心过远 = 圆环外的水印残留
      if ((min >= 226 && max - min <= 16) || distance > 1050) {
        data[i] = 255;
        data[i + 1] = 255;
        data[i + 2] = 255;
        data[i + 3] = 255;
      } else {
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (x > maxX) maxX = x;
        if (y > maxY) maxY = y;
      }
    }
  }

  const content = Math.max(maxX - minX + 1, maxY - minY + 1);
  const margin = Math.round(content * 0.01);
  const side = Math.min(content + margin * 2, width, height);
  const left = Math.round((minX + maxX) / 2 - side / 2);
  const top = Math.round((minY + maxY) / 2 - side / 2);

  return sharp(data, { raw: { width, height, channels } })
    .extract({ left: Math.max(0, left), top: Math.max(0, top), width: side, height: side })
    .png()
    .toBuffer();
}

async function write(buffer, output) {
  await mkdir(path.dirname(output), { recursive: true });
  await sharp(buffer).png().toFile(output);
}

/** 生成 size×size 的白底图标，logo 占 canvas*ratio */
async function renderIcon(size, logo, ratio) {
  const inner = Math.round(size * ratio);
  const logoBuffer = await sharp(logo).resize(inner, inner).png().toBuffer();
  const offset = Math.round((size - inner) / 2);
  return sharp({
    create: { width: size, height: size, channels: 4, background: "#ffffff" },
  })
    .composite([{ input: logoBuffer, left: offset, top: offset }])
    .png()
    .toBuffer();
}

async function main() {
  const logo = await loadLogo();

  // 分层图标：背景为纯白，前景为白底 + logo（logo 占 60%，保证居中安全区）
  const background = await sharp({
    create: { width: 1024, height: 1024, channels: 4, background: "#ffffff" },
  }).png().toBuffer();
  await write(background, path.join(APP_MEDIA, "background.png"));
  await write(await renderIcon(1024, logo, 0.6), path.join(APP_MEDIA, "foreground.png"));

  // 启动页图标
  await write(await renderIcon(512, logo, 0.9), path.join(ENTRY_MEDIA, "startIcon.png"));

  console.log("HarmonyOS 图标已生成（使用原版 logo）。");
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
