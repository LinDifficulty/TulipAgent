#!/usr/bin/env bash
# 发布 Android APK 到应用内自更新通道。
#
# 用法：
#   bash scripts/publish_apk.sh <apk文件> [选项]
#
# 选项：
#   --changelog "文本"        更新说明；可多次传入，或一次传入多行文本
#   --force                   强制更新（客户端弹窗不可跳过）
#   --min-version-code N      低于该 versionCode 的客户端强制更新
#   --version-code N          覆盖 frontend/android/version.properties 的 VERSION_CODE
#   --version-name X          覆盖 frontend/android/version.properties 的 VERSION_NAME
#   --dest DIR                输出目录（默认 data/files/releases/android）
#   --remote user@host:DIR    通过 ssh/scp 同步到服务器目录
#
# 生成的 latest.json 由后端 GET /api/app/update 读取，APK 通过 /files 静态托管。
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION_FILE="$ROOT_DIR/frontend/android/version.properties"

APK_PATH=""
VERSION_CODE=""
VERSION_NAME=""
FORCE=0
MIN_VERSION_CODE=""
DEST="$ROOT_DIR/data/files/releases/android"
REMOTE=""
CHANGELOG_LINES=()

usage() {
  cat <<'EOF'
用法: bash scripts/publish_apk.sh <apk文件> [选项]

选项:
  --changelog "文本"        更新说明；可多次传入，或一次传入多行文本
  --force                   强制更新（客户端弹窗不可跳过）
  --min-version-code N      低于该 versionCode 的客户端强制更新
  --version-code N          覆盖 version.properties 里的 VERSION_CODE
  --version-name X          覆盖 version.properties 里的 VERSION_NAME
  --dest DIR                输出目录（默认 data/files/releases/android）
  --remote user@host:DIR    通过 ssh/scp 同步到服务器目录

示例:
  bash scripts/publish_apk.sh frontend/android/app/build/outputs/apk/release/app-release.apk \
    --changelog "支持应用内自更新" --changelog "优化聊天体验" \
    --remote root@47.93.205.87:/path/to/TulipAgent/data/files/releases/android
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --changelog)
      [ $# -ge 2 ] || { echo "❌ --changelog 缺少内容" >&2; exit 1; }
      CHANGELOG_LINES+=("$2"); shift 2 ;;
    --force) FORCE=1; shift ;;
    --min-version-code)
      [ $# -ge 2 ] || { echo "❌ --min-version-code 缺少参数" >&2; exit 1; }
      MIN_VERSION_CODE="$2"; shift 2 ;;
    --version-code)
      [ $# -ge 2 ] || { echo "❌ --version-code 缺少参数" >&2; exit 1; }
      VERSION_CODE="$2"; shift 2 ;;
    --version-name)
      [ $# -ge 2 ] || { echo "❌ --version-name 缺少参数" >&2; exit 1; }
      VERSION_NAME="$2"; shift 2 ;;
    --dest)
      [ $# -ge 2 ] || { echo "❌ --dest 缺少参数" >&2; exit 1; }
      DEST="$2"; shift 2 ;;
    --remote)
      [ $# -ge 2 ] || { echo "❌ --remote 缺少参数" >&2; exit 1; }
      REMOTE="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    -*)
      echo "❌ 未知参数: $1" >&2; usage >&2; exit 1 ;;
    *)
      if [ -n "$APK_PATH" ]; then echo "❌ 多余参数: $1" >&2; exit 1; fi
      APK_PATH="$1"; shift ;;
  esac
done

if [ -z "$APK_PATH" ]; then
  usage >&2
  exit 1
fi
if [ ! -f "$APK_PATH" ]; then
  echo "❌ 找不到 APK 文件: $APK_PATH" >&2
  exit 1
fi

# 未显式指定时，从 version.properties 读取版本号
if [ -f "$VERSION_FILE" ]; then
  while IFS='=' read -r key value; do
    key="$(printf '%s' "$key" | tr -d ' \r')"
    value="$(printf '%s' "$value" | tr -d ' \r')"
    case "$key" in
      VERSION_CODE) [ -n "$VERSION_CODE" ] || VERSION_CODE="$value" ;;
      VERSION_NAME) [ -n "$VERSION_NAME" ] || VERSION_NAME="$value" ;;
    esac
  done < "$VERSION_FILE"
fi
if ! [[ "$VERSION_CODE" =~ ^[0-9]+$ ]]; then
  echo "❌ VERSION_CODE 无效: ${VERSION_CODE:-<空>}（请在 $VERSION_FILE 配置）" >&2
  exit 1
fi
if [ -z "$VERSION_NAME" ]; then
  echo "❌ VERSION_NAME 不能为空" >&2
  exit 1
fi
if ! [[ "$VERSION_NAME" =~ ^[A-Za-z0-9._-]+$ ]]; then
  echo "❌ VERSION_NAME 只允许字母、数字、点、下划线和中划线: $VERSION_NAME" >&2
  exit 1
fi
if [ -n "$MIN_VERSION_CODE" ] && ! [[ "$MIN_VERSION_CODE" =~ ^[0-9]+$ ]]; then
  echo "❌ --min-version-code 必须是数字: $MIN_VERSION_CODE" >&2
  exit 1
fi

if command -v sha256sum >/dev/null 2>&1; then
  SHA256="$(sha256sum "$APK_PATH" | awk '{print $1}')"
elif command -v shasum >/dev/null 2>&1; then
  SHA256="$(shasum -a 256 "$APK_PATH" | awk '{print $1}')"
else
  echo "❌ 找不到 sha256sum / shasum 命令" >&2
  exit 1
fi
SIZE="$(stat -c%s "$APK_PATH" 2>/dev/null || stat -f%z "$APK_PATH")"

APK_NAME="tulipagent-${VERSION_NAME}-${VERSION_CODE}.apk"
mkdir -p "$DEST"
DEST_APK="$DEST/$APK_NAME"
SRC_ABS="$(cd "$(dirname "$APK_PATH")" && pwd)/$(basename "$APK_PATH")"
DEST_ABS="$(cd "$DEST" && pwd)/$APK_NAME"
if [ "$SRC_ABS" != "$DEST_ABS" ]; then
  cp -f "$APK_PATH" "$DEST_APK"
fi

PYTHON_BIN="${PYTHON:-python}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python3"
fi
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "❌ 找不到 python，无法生成 latest.json" >&2
  exit 1
fi

"$PYTHON_BIN" - "$DEST/latest.json" "$VERSION_CODE" "$VERSION_NAME" "$APK_NAME" "$SHA256" "$SIZE" "$FORCE" "$MIN_VERSION_CODE" ${CHANGELOG_LINES[@]+"${CHANGELOG_LINES[@]}"} <<'PY'
import json
import sys

out, version_code, version_name, apk, sha256, size, force, min_code, *changelog = sys.argv[1:]
lines = []
for item in changelog:
    lines.extend(line.strip() for line in item.splitlines() if line.strip())

manifest = {
    "version_code": int(version_code),
    "version_name": version_name,
    "apk": apk,
    "sha256": sha256,
    "size": int(size),
    "changelog": lines,
    "force": force == "1",
}
if min_code.strip():
    manifest["min_version_code"] = int(min_code)

with open(out, "w", encoding="utf-8") as fh:
    json.dump(manifest, fh, ensure_ascii=False, indent=2)
    fh.write("\n")
PY

if [ -n "$REMOTE" ]; then
  REMOTE_HOST="${REMOTE%%:*}"
  REMOTE_DIR="${REMOTE#*:}"
  if [ "$REMOTE_HOST" = "$REMOTE" ] || [ -z "$REMOTE_DIR" ]; then
    echo "❌ --remote 格式应为 user@host:/目标目录" >&2
    exit 1
  fi
  echo "==> 上传到 $REMOTE_HOST:$REMOTE_DIR"
  ssh "$REMOTE_HOST" "mkdir -p '$REMOTE_DIR'"
  scp "$DEST_APK" "$DEST/latest.json" "$REMOTE_HOST:$REMOTE_DIR/"
fi

echo "✅ 发布完成"
echo "   APK:     $DEST_APK ($SIZE bytes)"
echo "   SHA-256: $SHA256"
echo "   版本:    v$VERSION_NAME (versionCode=$VERSION_CODE, force=$FORCE)"
echo "   清单:    $DEST/latest.json"
