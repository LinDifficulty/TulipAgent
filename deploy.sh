#!/usr/bin/env bash
# TulipAgent 一键部署
#
# 用法（在服务器仓库根目录执行）：
#   bash deploy.sh            # 拉取最新代码，自动判断只需重建哪个服务
#   bash deploy.sh backend    # 强制只重建后端
#   bash deploy.sh frontend   # 强制只重建前端
#   bash deploy.sh --all      # 强制重建前后端
#   bash deploy.sh --no-pull  # 不执行 git pull（代码已手动更新时）
#
# 原理：记录上次部署的 commit，对比本次改动涉及的文件，
# 只重建受影响的服务；依赖层 / npm 缓存会被 Docker 复用，不会重新下载全部依赖。
set -euo pipefail

cd "$(dirname "$0")"

# ---- 前置检查 ----
command -v docker >/dev/null 2>&1 || {
    echo "❌ 未找到 docker 命令，请先安装 Docker" >&2
    exit 1
}
docker compose version >/dev/null 2>&1 || {
    echo "❌ 需要 Docker Compose v2（docker compose 命令）" >&2
    exit 1
}
if [ ! -f .env ]; then
    echo "❌ 未找到 .env 文件，请先执行：" >&2
    echo "   cp .env.production.example .env" >&2
    echo "   然后填写 LLM API Key 等配置" >&2
    exit 1
fi

STAMP_FILE=".git/tulipagent-last-deploy"
DO_PULL=1
FORCE=""

usage() {
    echo "用法: bash deploy.sh [backend|frontend|--all|--no-pull]"
}

for arg in "$@"; do
    case "$arg" in
        --no-pull) DO_PULL=0 ;;
        --all) FORCE="all" ;;
        backend|frontend) FORCE="$arg" ;;
        -h|--help) usage; exit 0 ;;
        *) echo "未知参数: $arg" >&2; usage; exit 1 ;;
    esac
done

IS_GIT_REPO=0
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    IS_GIT_REPO=1
fi

if [ "$DO_PULL" = 1 ] && [ "$IS_GIT_REPO" = 1 ]; then
    echo "==> 拉取最新代码"
    if ! git pull --ff-only; then
        echo "❌ git pull 失败：请检查本地是否有未提交改动，或使用 --no-pull 跳过拉取" >&2
        exit 1
    fi
fi

NEW_COMMIT=""
if [ "$IS_GIT_REPO" = 1 ]; then
    NEW_COMMIT="$(git rev-parse HEAD)"
fi

NEED_BACKEND=0
NEED_FRONTEND=0

if [ "$FORCE" = "all" ] || [ -z "$NEW_COMMIT" ]; then
    NEED_BACKEND=1
    NEED_FRONTEND=1
elif [ "$FORCE" = "backend" ]; then
    NEED_BACKEND=1
elif [ "$FORCE" = "frontend" ]; then
    NEED_FRONTEND=1
else
    OLD_COMMIT="$(cat "$STAMP_FILE" 2>/dev/null || true)"
    if [ -z "$OLD_COMMIT" ] || ! git cat-file -e "${OLD_COMMIT}^{commit}" 2>/dev/null; then
        echo "==> 没有上次部署记录，本次重建全部服务"
        NEED_BACKEND=1
        NEED_FRONTEND=1
    else
        CHANGED="$(git diff --name-only "$OLD_COMMIT" "$NEW_COMMIT")"
        if [ -z "$CHANGED" ]; then
            echo "==> 代码无变化"
        else
            while IFS= read -r file; do
                [ -z "$file" ] && continue
                # 后端镜像相关
                case "$file" in
                    backend/*|main.py|pyproject.toml|Dockerfile.backend|.dockerignore|docker-compose.yml)
                        NEED_BACKEND=1 ;;
                esac
                # 前端镜像相关（docker-compose.yml 可能改 build args，前后端都重建）
                case "$file" in
                    frontend/*|Dockerfile.frontend|docker-compose.yml)
                        NEED_FRONTEND=1 ;;
                esac
            done <<< "$CHANGED"
        fi
    fi
fi

SERVICES=()
[ "$NEED_BACKEND" = 1 ] && SERVICES+=(backend)
[ "$NEED_FRONTEND" = 1 ] && SERVICES+=(frontend)

if [ ${#SERVICES[@]} -gt 0 ]; then
    echo "==> 重建并启动: ${SERVICES[*]}"
    docker compose up -d --build "${SERVICES[@]}"
else
    echo "==> 没有影响镜像的改动，仅同步容器状态"
    docker compose up -d
fi

# 部署成功后才记录本次 commit；失败时下次会重试
if [ -n "$NEW_COMMIT" ]; then
    echo "$NEW_COMMIT" > "$STAMP_FILE"
fi

echo "==> 清理旧镜像"
docker image prune -f >/dev/null 2>&1 || true

echo "==> 部署完成"
docker compose ps
