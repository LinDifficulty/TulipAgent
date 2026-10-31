/**
 * 生成 Android 应用图标与启动图。
 *
 * 图标来源：src/app/icon.png（Web 端正在使用的原版 logo）。
 * 原图是 RGB 图片，透明棋盘格和「豆包AI生成」水印都被烤进了像素里，
 * 这里先清理成白底干净图，再按 Android 各密度裁剪输出。
 *
 * 用法：npm run android:assets
 * 输出：android/app/src/main/res/ 下的 mipmap-* 与 drawable-* 目录。
 */
import sharp from "sharp";
import { mkdir } from "node:fs/promises";
import path from "node:path";

const RES = path.resolve("android/app/src/main/res");
const SOURCE = path.resolve("src/app/icon.png");

/** 去掉棋盘格背景与水印，并裁剪到 logo 内容的方形区域 */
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

  // 以内容中心裁一个正方形，留 1% 边距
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

function whiteCanvas(width, height) {
  return sharp({
    create: { width, height, channels: 4, background: "#ffffff" },
  });
}

function maskSvg(size, shape) {
  if (shape === "round") {
    return Buffer.from(
      `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}"><circle cx="${size / 2}" cy="${size / 2}" r="${size / 2}" fill="#fff"/></svg>`
    );
  }
  return Buffer.from(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}"><rect width="${size}" height="${size}" rx="${Math.round(size * 0.22)}" fill="#fff"/></svg>`
  );
}

/** 旧版图标：白底 + logo（正方形或圆形裁切） */
async function renderLegacyIcon(size, logo, shape) {
  const inner = Math.round(size * 0.9);
  const logoBuffer = await sharp(logo).resize(inner, inner).png().toBuffer();
  const offset = Math.round((size - inner) / 2);

  const base = await whiteCanvas(size, size)
    .composite([{ input: logoBuffer, left: offset, top: offset }])
    .png()
    .toBuffer();

  return sharp(base)
    .composite([{ input: maskSvg(size, shape), blend: "dest-in" }])
    .png()
    .toBuffer();
}

/** 自适应图标前景：108dp 画布，logo 保持在 66dp 安全圆内 */
async function renderAdaptiveForeground(size, logo) {
  const inner = Math.round((size * 66) / 108);
  const logoBuffer = await sharp(logo).resize(inner, inner).png().toBuffer();
  const offset = Math.round((size - inner) / 2);

  return whiteCanvas(size, size)
    .composite([{ input: logoBuffer, left: offset, top: offset }])
    .png()
    .toBuffer();
}

async function renderSplash(width, height, logo) {
  const logoSize = Math.round(Math.min(width, height) * 0.42);
  const logoBuffer = await sharp(logo).resize(logoSize, logoSize).png().toBuffer();

  return whiteCanvas(width, height)
    .composite([
      {
        input: logoBuffer,
        left: Math.round((width - logoSize) / 2),
        top: Math.round((height - logoSize) / 2),
      },
    ])
    .png()
    .toBuffer();
}

const densities = {
  mdpi: { legacy: 48, foreground: 108 },
  hdpi: { legacy: 72, foreground: 162 },
  xhdpi: { legacy: 96, foreground: 216 },
  xxhdpi: { legacy: 144, foreground: 324 },
  xxxhdpi: { legacy: 192, foreground: 432 },
};

const splashes = {
  drawable: { width: 480, height: 320 },
  "drawable-port-mdpi": { width: 320, height: 480 },
  "drawable-port-hdpi": { width: 480, height: 800 },
  "drawable-port-xhdpi": { width: 720, height: 1280 },
  "drawable-port-xxhdpi": { width: 960, height: 1600 },
  "drawable-port-xxxhdpi": { width: 1280, height: 1920 },
  "drawable-land-mdpi": { width: 480, height: 320 },
  "drawable-land-hdpi": { width: 800, height: 480 },
  "drawable-land-xhdpi": { width: 1280, height: 720 },
  "drawable-land-xxhdpi": { width: 1600, height: 960 },
  "drawable-land-xxxhdpi": { width: 1920, height: 1280 },
};

async function write(buffer, output) {
  await mkdir(path.dirname(output), { recursive: true });
  await sharp(buffer).png().toFile(output);
}

async function main() {
  const logo = await loadLogo();

  for (const [density, sizes] of Object.entries(densities)) {
    const dir = path.join(RES, `mipmap-${density}`);
    await write(await renderLegacyIcon(sizes.legacy, logo, "square"), path.join(dir, "ic_launcher.png"));
    await write(await renderLegacyIcon(sizes.legacy, logo, "round"), path.join(dir, "ic_launcher_round.png"));
    await write(await renderAdaptiveForeground(sizes.foreground, logo), path.join(dir, "ic_launcher_foreground.png"));
  }

  for (const [dirName, { width, height }] of Object.entries(splashes)) {
    await write(await renderSplash(width, height, logo), path.join(RES, dirName, "splash.png"));
  }

  console.log("Android 图标与启动图已生成（使用原版 logo）。");
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
