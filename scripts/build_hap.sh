#!/usr/bin/env bash
# 构建 HarmonyOS NEXT HAP（未签名）
#
# 依赖本机安装的 DevEco Studio（自带 HarmonyOS SDK / hvigor / ohpm）。
# 用法：
#   bash scripts/build_hap.sh [debug|release]   # 默认 release
#
# 产物：dist/TulipAgent-<versionName>-<buildMode>-unsigned.hap
# 签名请在 DevEco Studio 中配置自动签名，或给 harmony/build-profile.json5 添加 signingConfigs 后重新构建。
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HARMONY_DIR="$ROOT_DIR/harmony"
BUILD_MODE="${1:-release}"

if [ "$BUILD_MODE" != "debug" ] && [ "$BUILD_MODE" != "release" ]; then
  echo "❌ 构建模式只能是 debug 或 release: $BUILD_MODE" >&2
  exit 1
fi

DEVECO_HOME="${DEVECO_HOME:-/c/Program Files/Huawei/DevEco Studio}"
if [ ! -d "$DEVECO_HOME" ]; then
  echo "❌ 找不到 DevEco Studio 安装目录: $DEVECO_HOME（可通过 DEVECO_HOME 环境变量指定）" >&2
  exit 1
fi
if [ ! -x "$DEVECO_HOME/tools/hvigor/bin/hvigorw" ]; then
  echo "❌ 找不到 hvigorw: $DEVECO_HOME/tools/hvigor/bin/hvigorw" >&2
  exit 1
fi

if [ -z "${DEVECO_SDK_HOME:-}" ]; then
  if command -v cygpath >/dev/null 2>&1; then
    export DEVECO_SDK_HOME="$(cygpath -w "$DEVECO_HOME/sdk")"
  else
    export DEVECO_SDK_HOME="$DEVECO_HOME/sdk"
  fi
fi

cd "$HARMONY_DIR"
"$DEVECO_HOME/tools/hvigor/bin/hvigorw" assembleHap \
  --mode module -p product=default -p buildMode="$BUILD_MODE" --no-daemon

HAP_SRC="$HARMONY_DIR/entry/build/default/outputs/default/entry-default-unsigned.hap"
if [ ! -f "$HAP_SRC" ]; then
  echo "❌ 构建产物不存在: $HAP_SRC" >&2
  exit 1
fi

VERSION_NAME="$(grep -o '"versionName": *"[^"]*"' "$HARMONY_DIR/AppScope/app.json5" | head -1 | sed 's/.*"\([^"]*\)"$/\1/')"
VERSION_NAME="${VERSION_NAME:-unknown}"
mkdir -p "$ROOT_DIR/dist"
OUT="$ROOT_DIR/dist/TulipAgent-${VERSION_NAME}-${BUILD_MODE}-unsigned.hap"
cp -f "$HAP_SRC" "$OUT"

echo "✅ HAP 构建完成（未签名）: $OUT"
